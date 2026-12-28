#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
epic-claimer 内嵌 Web 管理界面服务（纯 Python 标准库 http.server）。

- 与领取守护进程同进程运行（daemon_loop 里 start_servers(...)）；也可用 `epic-claimer.py --web` 单独预览界面。
- 通过飞牛统一网关访问：默认只监听 unix socket（${TRIM_APPDEST}/app.sock、${TRIM_PKGVAR}/app.sock，可用
  WEB_SOCKETS 覆盖），不占用任何 TCP 端口，登录态由飞牛统一校验，应用自身不需要访问令牌；支持反向代理前缀
  /app/epic-claimer。仅 WEB_TCP=1（或 `--web` 本地预览）时才额外监听 TCP，用于开发调试。
- 只提供只读状态接口 + 受限写接口：立即领取（排队给守护进程）、发送测试通知（写一条记录）、保存设置
  （只允许白名单键写回 epic-claimer.env）、导入 Epic 登录态（Cookie 只经 CDP 写入飞牛 Chrome 浏览器，不落盘）。
"""

import atexit
import json
import os
import socket
import socketserver
import threading
import time
import traceback
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer, HTTPServer
from socketserver import ThreadingMixIn
try:  # Windows 的 socketserver 没有 UnixStreamServer（仅影响本地开发/测试，fnOS 上可用）
    from socketserver import UnixStreamServer
except ImportError:  # pragma: no cover
    UnixStreamServer = None
from urllib.parse import parse_qs, quote, urlparse

import epic_agent_api

DEFAULT_WEB_PORT = 39393
MAX_BODY_BYTES = 256 * 1024
PREFIXES = ("/app/epic-claimer",)
STATIC_TYPES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/app.css": ("app.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "application/javascript; charset=utf-8"),
    "/favicon.svg": ("favicon.svg", "image/svg+xml"),
}
TESTABLE_EVENTS = ("test", "claim_success", "claim_failed", "login_lost", "unreachable", "heartbeat")
STATUS_TEXT = {
    "pending": "待领取",
    "claimed": "已领取",
    "already_owned": "已在库",
    "failed": "领取失败",
    "unavailable_region": "所在地区不可领",
    "dry_run": "试运行未点击",
    "skipped": "已跳过",
    "missed": "已错过",
    "upcoming": "即将免费",
}
CLAIMED_LIKE = ("claimed", "already_owned")
MAX_RUN_TIMES = 12


# ---------------------------------------------------------------------------
# 小工具
# ---------------------------------------------------------------------------
def web_dir(epic):
    return os.path.join(os.path.dirname(os.path.abspath(epic.__file__)), "ui")


def gateway_base_path(request_path=""):
    """统一网关子路径前缀（如 /app/epic-claimer）；独立运行 / 根路径返回 ""。

    优先使用启动脚本导出的 EPIC_BASE_PATH（与 xiaomi-camera-viewer 的 CAM_BASE_PATH 相同做法），
    其次根据请求原始路径是否带网关前缀推断。页面 HTML 会注入 <base href="<前缀>/">，
    保证在 /app/epic-claimer（无尾斜杠）下 index.html 里的相对路径 app.css / app.js 也能正确解析。
    """
    env = (os.environ.get("EPIC_BASE_PATH") or os.environ.get("WEB_BASE_PATH") or "").strip()
    if env.startswith("/") and env.strip("/"):
        return "/" + env.strip("/")
    for prefix in PREFIXES:
        if request_path == prefix or request_path.startswith(prefix + "/"):
            return prefix
    return ""


def _iso(epoch):
    if not epoch:
        return ""
    return datetime.fromtimestamp(float(epoch)).astimezone().isoformat(timespec="seconds")


def _iso_ts(raw):
    """把 ISO 时间字符串转成秒级时间戳；解析失败返回 0。"""
    if not raw:
        return 0.0
    try:
        return float(datetime.fromisoformat(str(raw).replace("Z", "+00:00")).timestamp())
    except (ValueError, OSError):
        return 0.0


def normalize_run_times(value):
    """把界面输入的 "09:20, 21:20" 规范成 "09:20,21:20"；非法抛 ValueError。"""
    if isinstance(value, (list, tuple)):
        parts = [str(v).strip() for v in value]
    else:
        parts = [p.strip() for p in str(value or "").replace("，", ",").replace(";", ",").split(",")]
    out = []
    for part in parts:
        if not part:
            continue
        bits = part.split(":")
        if len(bits) != 2 or not bits[0].isdigit() or not bits[1].isdigit():
            raise ValueError(f"时间格式应为 HH:MM（24 小时制），无法识别「{part}」")
        hh, mm = int(bits[0]), int(bits[1])
        if not (0 <= hh <= 23 and 0 <= mm <= 59):
            raise ValueError(f"时间超出范围：「{part}」")
        out.append(f"{hh:02d}:{mm:02d}")
    out = sorted(set(out))
    if not out:
        raise ValueError("至少填写一个每日检查时间，例如 09:20,21:20")
    if len(out) > MAX_RUN_TIMES:
        raise ValueError(f"每日检查时间最多 {MAX_RUN_TIMES} 个")
    return ",".join(out)


def normalize_daily_check_time(value):
    """每日状态检查时间：空字符串表示关闭；否则规范成 HH:MM；非法抛 ValueError。"""
    s = str(value or "").strip().replace("：", ":")
    if not s:
        return ""
    bits = s.split(":")
    if len(bits) != 2 or not bits[0].isdigit() or not bits[1].isdigit():
        raise ValueError(f"时间格式应为 HH:MM（24 小时制），无法识别「{s}」")
    hh, mm = int(bits[0]), int(bits[1])
    if not (0 <= hh <= 23 and 0 <= mm <= 59):
        raise ValueError(f"时间超出范围：「{s}」")
    return f"{hh:02d}:{mm:02d}"


def upcoming_runs(epic, now_dt, run_times, count=5):
    """列出接下来 count 次计划运行（epoch 列表，升序）。"""
    out = []
    if not run_times:
        return out
    now_ts = now_dt.timestamp()
    day = now_dt.replace(hour=0, minute=0, second=0, microsecond=0)
    for _ in range(15):
        for hh, mm in run_times:
            ts = day.replace(hour=hh, minute=mm).timestamp()
            if ts > now_ts + 1:
                out.append(ts)
        if len(out) >= count:
            break
        day = day + timedelta(days=1)
    return sorted(out)[:count]


def store_url(slug):
    if slug:
        return f"https://store.epicgames.com/zh-CN/p/{slug}"
    return "https://store.epicgames.com/zh-CN/free-games"


def _round_matches(entry, game):
    if not entry:
        return False
    prev_end = entry.get("promo_end") or ""
    cur_end = game.get("end") or ""
    return (not prev_end) or (not cur_end) or prev_end == cur_end


def enrich_game(epic, state, game, now_ts, upcoming=False, library=None):
    """给免费游戏条目附上「本软件是否已领取 / 是否已在 Epic 库 / 失败原因 / 剩余时间」等状态字段。"""
    entry = (state.data.get("offers") or {}).get(game.get("offer_id") or "") or {}
    status = "pending"
    reason, detail, updated_at = "", "", ""
    status_source = "none"
    if _round_matches(entry, game) and entry.get("status") in ("claimed", "already_owned", "failed", "unavailable_region"):
        status = entry["status"]
        reason, detail, updated_at = entry.get("reason") or "", entry.get("detail") or "", entry.get("updated_at") or ""
        if status == "claimed":
            status_source = "app"
        elif status == "already_owned":
            status_source = "library" if "订单历史" in detail else "local"
        else:
            status_source = "local"
    in_library = False if upcoming else bool(library and epic.library_has(library, game))
    library_checked_at = "" if upcoming else ((library or {}).get("synced_at") or "")
    if not upcoming and in_library:
        if status in ("pending", "failed", "missed", "unavailable_region"):
            # Epic 账号库（订单历史）已拥有：不再显示待领取/失败/已错过，也无需再次走结算页
            status = "already_owned"
            status_source = "library"
            reason, detail = "", ""
            updated_at = library_checked_at
        elif status == "already_owned" and status_source == "local":
            # 历史本地记录已拥有，但当前账号库缓存也能确认：展示为账号库来源
            status_source = "library"
            updated_at = updated_at or library_checked_at
    end_epoch = game.get("end_epoch")
    start_epoch = game.get("start_epoch")
    if upcoming:
        status = "upcoming"
        status_source = "none"
    elif status in ("pending", "failed") and end_epoch and float(end_epoch) < now_ts:
        status = "missed"
        status_source = "none"
    item = {
        "offer_id": game.get("offer_id"),
        "namespace": game.get("namespace"),
        "title": game.get("title"),
        "slug": game.get("slug") or "",
        "description": game.get("description") or "",
        "image": game.get("image") or "",
        "start": game.get("start") or "",
        "end": game.get("end") or "",
        "start_epoch": float(start_epoch) if start_epoch else None,
        "end_epoch": float(end_epoch) if end_epoch else None,
        "remaining_seconds": max(0, int(float(end_epoch) - now_ts)) if end_epoch else None,
        "starts_in_seconds": max(0, int(float(start_epoch) - now_ts)) if start_epoch else None,
        "status": status,
        "status_text": STATUS_TEXT.get(status, status),
        "status_source": status_source,
        "in_library": in_library,
        "library_checked_at": library_checked_at,
        "reason": reason,
        "detail": epic.truncate(detail, 200),
        "updated_at": updated_at,
        "claimed_by_app": status == "claimed",
        "store_url": store_url(game.get("slug")),
    }
    return item


# ---------------------------------------------------------------------------
# Web 上下文：共享持久的实时免费列表缓存（60 秒）
# ---------------------------------------------------------------------------
class WebContext:
    def __init__(self, epic, cfg, log, runner=None):
        self.epic = epic
        self.cfg = cfg
        self.log = log
        self.runner = runner
        self.state_path = os.path.join(cfg.data_dir, "state.json")
        self.lock = threading.Lock()
        self.probe_lock = threading.Lock()
        self.import_lock = threading.Lock()
        self.live_cache = {"ts": 0.0, "current": [], "upcoming": [], "error": "", "ok": False}
        self.agent_store = None
        self.agent_server = None
        try:
            epic.set_giveaway_catalog_runtime_path(cfg.data_dir)
        except Exception:  # noqa: BLE001
            pass

    # ---- 数据读取 ----
    def load_state(self):
        return self.epic.State.load(self.state_path)

    def free_games(self, state, force=False):
        """优先实时拉取 Epic 免费列表（缓存 60s）；失败时回退到 state.last_offers。"""
        now_ts = time.time()
        with self.lock:
            cache = dict(self.live_cache)
            need = force or (now_ts - cache["ts"] > 60) or not cache["ts"]
        if need:
            try:
                payload = self.epic.fetch_free_games(self.cfg, timeout=12)
                games = self.epic.parse_free_games(payload, self.epic.now_local())
                fresh = {"ts": now_ts, "current": games["current"], "upcoming": games["upcoming"], "error": "", "ok": True}
            except Exception as exc:  # noqa: BLE001
                fresh = {"ts": now_ts, "current": cache.get("current") or [], "upcoming": cache.get("upcoming") or [], "error": str(exc), "ok": False}
            with self.lock:
                self.live_cache = fresh
            cache = fresh
        source = "live" if cache.get("ok") else "cache"
        cur, up = cache.get("current") or [], cache.get("upcoming") or []
        if not cur and not up:
            last = state.data.get("last_offers") or {}
            cur, up = last.get("current") or [], last.get("upcoming") or []
            source = "state" if (cur or up) else "none"
        return cur, up, source, cache.get("error") or ""

    # ---- 序列化 ----
    def lean_last_run(self, state):
        lr = state.data.get("last_run") or {}
        results = []
        for r in lr.get("results") or []:
            st = r.get("status") or ""
            results.append({
                "offer_id": r.get("offer_id"), "title": r.get("title"),
                "status": "pending" if st == "dry_run" else st,
                "status_text": STATUS_TEXT.get(st, st),
                "reason": r.get("reason") or "", "detail": self.epic.truncate(r.get("detail") or "", 200),
            })
        return {
            "time": lr.get("time") or "",
            "status": lr.get("status") or "",
            "trigger": lr.get("trigger") or "",
            "trigger_text": lr.get("trigger_text") or "",
            "failures": int(lr.get("failures") or 0),
            "duration_s": lr.get("duration_s"),
            "results": results,
            "error": lr.get("error") or "",
            "pending": lr.get("pending"),
        }

    def config_view(self):
        cfg = self.cfg
        url = (cfg.get("WEBHOOK_URL") or "").strip()
        special = (cfg.get("WEBHOOK_SPECIAL_URL") or "").strip()
        return {
            "run_times": [f"{h:02d}:{m:02d}" for h, m in cfg.run_times()],
            "daily_check_time": (lambda t: f"{t[0]:02d}:{t[1]:02d}" if t else "")(cfg.daily_check_time()),
            "reminder_enabled": cfg.bool("REMINDER_ENABLED"),
            "reminder_count": cfg.int("REMINDER_COUNT", 3),
            "reminder_interval_min": cfg.int("REMINDER_INTERVAL_MIN", 60),
            "retry_cooldown_min": cfg.int("RETRY_COOLDOWN_MIN", 180),
            "notify_cooldown_hours": cfg.int("NOTIFY_COOLDOWN_HOURS", 12),
            "notify_success": cfg.bool("NOTIFY_SUCCESS"),
            "notify_failure": cfg.bool("NOTIFY_FAILURE"),
            "notify_login_lost": cfg.bool("NOTIFY_LOGIN_LOST"),
            "notify_unreachable": cfg.bool("NOTIFY_UNREACHABLE"),
            "notify_special_login_lost": cfg.bool("NOTIFY_SPECIAL_LOGIN_LOST"),
            "notify_special_unreachable": cfg.bool("NOTIFY_SPECIAL_UNREACHABLE"),
            "heartbeat_enabled": cfg.bool("HEARTBEAT_ENABLED"),
            "heartbeat_interval_min": cfg.int("HEARTBEAT_INTERVAL_MIN", 5),
            "dry_run": cfg.bool("DRY_RUN"),
            "claim_timeout": cfg.int("CLAIM_TIMEOUT", 75),
            "page_timeout": cfg.int("PAGE_TIMEOUT", 45),
            "webhook_configured": bool(url),
            "webhook_masked": self.epic.mask_secret(url),
            "webhook_special_configured": bool(special),
            "webhook_special_masked": self.epic.mask_secret(special),
            "cdp_base": self.epic.cdp_base(),
            "library_cache_hours": max(0, cfg.int("LIBRARY_CACHE_HOURS", 6)),
            "giveaway_update_hours": max(0, cfg.int("GIVEAWAY_UPDATE_HOURS", 24)),
            "log_rotate_hours": max(1, cfg.int("LOG_ROTATE_HOURS", 24)),
            "log_keep_files": max(1, cfg.int("LOG_KEEP_FILES", 14)),
            "journal_retention_days": max(0, cfg.int("JOURNAL_RETENTION_DAYS", 30)),
            "country": cfg.get("COUNTRY", "CN"),
            "locale": cfg.get("LOCALE", "zh-CN"),
        }

    def login_view(self, state):
        raw = state.data.get("login")
        if not isinstance(raw, dict) or not raw.get("state"):
            raw = self.epic.default_login_view("unknown", "尚未检测")
        else:
            raw = dict(raw)
            if not raw.get("hint"):
                raw["hint"] = self.epic.login_hint(raw.get("state"))
        raw["checked"] = bool(raw.get("checked_at"))
        return raw

    def library_view(self, state=None, library=None):
        lib = library if library is not None else self.epic.load_library(self.cfg)
        ttl = max(0, self.cfg.int("LIBRARY_CACHE_HOURS", 6))
        synced_ts = float(lib.get("synced_ts") or 0)
        return {
            "synced_at": lib.get("synced_at") or "",
            "synced_ts": synced_ts,
            "age_seconds": max(0, int(time.time() - synced_ts)) if synced_ts else None,
            "stale": self.epic.library_stale(self.cfg, lib),
            "cache_hours": ttl,
            "count": int(lib.get("count") or 0),
            "pages": int(lib.get("pages") or 0),
            "truncated": bool(lib.get("truncated")),
            "source": lib.get("source") or "",
            "last_error": lib.get("last_error") or "",
            "last_attempt_at": lib.get("last_attempt_at") or "",
            "has_data": synced_ts > 0,
        }

    def _account_probe(self, force_library=False):
        """探测 Chrome CDP → Epic 登录态 →（已登录且需要时）同步 Epic 账号库订单历史。"""
        with self.probe_lock:
            res = self.epic.probe_browser(self.cfg, self.log, want_library=True, force_library=force_library)
            login = res.get("login") or self.epic.default_login_view("unknown", "尚未检测")
            raw = res.get("library") if res.get("library_attempted") else None
            library_synced, library_error = False, ""
            now = self.epic.now_local()
            with self.lock:
                state = self.load_state()
                state.data["login"] = login
                if raw is not None:
                    if raw.get("ok"):
                        lib = self.epic.save_library_snapshot(
                            self.cfg, raw.get("items") or [], pages=raw.get("pages") or 0,
                            login_state=login.get("state") or "logged_in",
                            truncated=bool(raw.get("truncated")), next_page_token=raw.get("next_page_token") or "",
                        )
                        last = state.data.get("last_offers") or {}
                        marked = self.epic.apply_library_to_state(state, lib, last.get("current") or [], now)
                        library_synced = True
                        self.log(
                            f"Web 账号库同步完成：订单历史 {raw.get('pages') or 0} 页 / {len(raw.get('items') or [])} 条，"
                            f"共 {lib.get('count') or 0} 个条目，当前免费命中 {len(marked)} 个已在库"
                            + ("（达到分页或时间上限，可能仍有更早的订单未读完）" if lib.get("truncated") else "")
                        )
                    else:
                        library_error = raw.get("error") or "读取 Epic 账号库失败"
                        self.epic.record_library_error(self.cfg, library_error)
                        self.log(f"Web 账号库同步失败：{library_error}", "WARN")
                elif login.get("state") != "logged_in":
                    library_error = "需要先登录 Epic 账号，才能核对账号库"
                state.save()
            return {
                "ok": True,
                "login": login,
                "library": self.library_view(),
                "library_synced": library_synced,
                "library_error": library_error,
                "browser": res.get("browser") or "",
            }

    def api_login_check(self, payload=None):
        payload = payload or {}
        return 200, self._account_probe(force_library=bool(payload.get("force_library")))

    def api_library_sync(self, payload=None):
        return 200, self._account_probe(force_library=True)

    def schedule_view(self, state):
        epic = self.epic
        now_dt = epic.now_local()
        now_ts = time.time()
        rt = self.cfg.run_times()
        upcoming = upcoming_runs(epic, now_dt, rt, 5)
        nxt = float(state.data.get("next_run_ts") or 0)
        if not nxt or nxt < now_ts - 1:
            # 守护进程未运行或刚修改设置：按计划时间推算展示
            nxt = upcoming[0] if upcoming else 0
        retry = float(state.data.get("next_retry_ts") or 0)
        hhmm = self.cfg.daily_check_time()
        daily_ts = float(state.data.get("next_daily_check_ts") or 0)
        if hhmm and (not daily_ts or daily_ts < now_ts - 1):
            daily_ts = epic.compute_next_scheduled(now_dt, [hhmm])
        if not hhmm:
            daily_ts = 0
        active_reminders = []
        for rem in (state.data.get("reminders") or {}).values():
            if rem.get("status") == "active":
                active_reminders.append({
                    "title": rem.get("title") or "",
                    "count": int(rem.get("count") or 0),
                    "total": max(1, self.cfg.int("REMINDER_COUNT", 3)),
                    "next_at": rem.get("next_at") or "",
                    "next_ts": rem.get("next_ts") or 0,
                    "end": rem.get("end") or "",
                    "kind": rem.get("kind") or "",
                })
        return {
            "next_run_at": nxt or None,
            "next_run_iso": _iso(nxt) if nxt else "",
            "upcoming_runs": [{"epoch": ts, "iso": _iso(ts)} for ts in upcoming],
            "next_retry_at": retry if retry > now_ts else None,
            "next_retry_iso": _iso(retry) if retry > now_ts else "",
            "next_daily_check_at": daily_ts or None,
            "next_daily_check_iso": _iso(daily_ts) if daily_ts else "",
            "active_reminders": active_reminders,
        }

    # ---- 接口实现 ----
    def api_overview(self):
        state = self.load_state()
        now_ts = time.time()
        library = self.epic.load_library(self.cfg)
        cur, up, source, live_error = self.free_games(state)
        current = [enrich_game(self.epic, state, g, now_ts, library=library) for g in cur]
        upcoming = [enrich_game(self.epic, state, g, now_ts, upcoming=True, library=library) for g in up]
        counts = {
            "current": len(current),
            "claimed": sum(1 for g in current if g["status"] in CLAIMED_LIKE),
            "pending": sum(1 for g in current if g["status"] == "pending"),
            "failed": sum(1 for g in current if g["status"] == "failed"),
            "upcoming": len(upcoming),
        }
        run_state = self.runner.status() if self.runner else "idle"
        latest_journal = None
        try:
            runs = self.epic.list_journal_runs(self.epic.journal_root(self.cfg), limit=1)
            latest_journal = runs[0] if runs else None
        except Exception:  # noqa: BLE001
            pass
        return {
            "ok": True,
            "app": {"name": self.epic.APP_NAME, "version": self.epic.APP_VERSION},
            "now": self.epic.iso_local(),
            "now_epoch": now_ts,
            "daemon": {"active": self.runner is not None, "pid": os.getpid() if self.runner else None, "run_state": run_state},
            "config": self.config_view(),
            "schedule": self.schedule_view(state),
            "offers_source": source,
            "offers_error": live_error,
            "offers_updated_at": (state.data.get("last_offers") or {}).get("time") or "",
            "current": current,
            "upcoming": upcoming,
            "counts": counts,
            "last_run": self.lean_last_run(state),
            "manual": state.data.get("manual") or {},
            "login": self.login_view(state),
            "library": self.library_view(state, library),
            "latest_journal": latest_journal,
        }

    def api_history_free(self, limit=200):
        state = self.load_state()
        now_ts = time.time()
        library = self.epic.load_library(self.cfg)
        items = []
        for key, it in (state.data.get("offers_seen") or {}).items():
            game = dict(it)
            # 历史条目里用不到「即将免费」状态：按开始/结束时间与本地记录判断
            start_epoch = game.get("start_epoch")
            upcoming = bool(start_epoch and float(start_epoch) > now_ts)
            row = enrich_game(self.epic, state, game, now_ts, upcoming=upcoming, library=library)
            row["key"] = key
            items.append(row)
        items.sort(key=lambda r: (r.get("end_epoch") or r.get("start_epoch") or 0), reverse=True)
        total = len(items)
        return {"ok": True, "total": total, "limit": limit, "items": items[:limit],
                "library": self.library_view(state, library)}

    def _owned_records(self, state, library, catalog):
        """汇总「账号库订单 + 本软件领取记录」中的已拥有游戏，并映射到赠送历史目录条目。"""
        records = {}
        offers = (library or {}).get("offers") or {}
        for oid, meta in offers.items():
            if not isinstance(meta, dict):
                continue
            title = str(meta.get("title") or "")
            entry = self.epic.catalog_lookup(catalog, oid, title)
            if not entry:
                continue
            rec = {
                "source": "library",
                "offer_id": oid,
                "title": title,
                "acquired_at": meta.get("obtained_at") or "",
                "acquired_ts": float(meta.get("obtained_ts") or 0),
            }
            old = records.get(entry["key"])
            if old is None or (rec["acquired_ts"] and (not old["acquired_ts"] or rec["acquired_ts"] < old["acquired_ts"])):
                records[entry["key"]] = rec
        for h in (state.data.get("history") or []):
            title = str(h.get("title") or "")
            entry = self.epic.catalog_lookup(catalog, h.get("offer_id") or "", title)
            if not entry:
                continue
            ts = _iso_ts(h.get("time") or "")
            rec = {
                "source": "app",
                "offer_id": str(h.get("offer_id") or ""),
                "title": title,
                "acquired_at": h.get("time") or "",
                "acquired_ts": ts,
            }
            old = records.get(entry["key"])
            if old is None or old.get("source") != "app":
                records[entry["key"]] = rec
        return records

    def api_history_claimed(self):
        epic = self.epic
        state = self.load_state()
        library = epic.load_library(self.cfg)
        catalog = epic.get_giveaway_catalog()
        seen = {}
        for it in (state.data.get("offers_seen") or {}).values():
            if it.get("offer_id") and not seen.get(it["offer_id"]):
                seen[it["offer_id"]] = it
        items = []
        local_ids = set()
        local_titles = set()
        local_total = 0
        for h in reversed(state.data.get("history") or []):
            info = seen.get(h.get("offer_id") or "") or {}
            st = h.get("status") or "claimed"
            oid = h.get("offer_id") or ""
            title = h.get("title") or info.get("title") or ""
            if oid:
                local_ids.add(oid)
            tn = epic.normalize_game_title(title)
            if tn:
                local_titles.add(tn)
            local_total += 1
            acquired_ts = _iso_ts(h.get("time") or "")
            entry = epic.catalog_lookup(catalog, oid, title)
            items.append({
                "offer_id": oid,
                "title": title,
                "image": info.get("image") or "",
                "slug": info.get("slug") or "",
                "store_url": store_url(info.get("slug") or ""),
                "status": st,
                "status_text": "新领取" if st == "claimed" else "当时已在库",
                "time": h.get("time") or "",
                "acquired_at": h.get("time") or "",
                "acquired_ts": acquired_ts,
                "promo_end": h.get("promo_end") or "",
                "source": "app",
                "price": int(entry.get("price") or 0) if entry else 0,
                "currency": (entry or {}).get("currency") or "USD",
                "giveaway_title": (entry or {}).get("title") or "",
                "in_library": epic.library_has(library, {
                    "offer_id": h.get("offer_id"), "namespace": info.get("namespace") or "", "title": title,
                }, catalog),
            })
        # 账号库（Epic 订单历史）里已有、但本软件本地领取记录没有的游戏也列出来：
        # 入库时间取订单的 createdAtMillis（实际入库时间），用于倒序排序与展示。
        lib_items = []
        lib_total_matched = 0
        for oid, meta in (library.get("offers") or {}).items():
            if not isinstance(meta, dict) or oid in local_ids:
                continue
            info = seen.get(oid) or {}
            title = meta.get("title") or info.get("title") or "未命名游戏"
            tn = epic.normalize_game_title(title)
            if tn and tn in local_titles:
                continue
            lib_total_matched += 1
            image = info.get("image") or ""
            slug = info.get("slug") or ""
            ts = float(meta.get("obtained_ts") or 0)
            acquired_at = meta.get("obtained_at") or ""
            if not acquired_at and ts > 0:
                try:
                    acquired_at = epic.iso_local(datetime.fromtimestamp(ts))
                except (OSError, OverflowError, ValueError):
                    acquired_at = ""
            entry = epic.catalog_lookup(catalog, oid, title)
            lib_items.append({
                "offer_id": oid,
                "title": title,
                "image": image,
                "slug": slug,
                "store_url": store_url(slug),
                "status": "in_library",
                "status_text": "账号库已拥有",
                "time": "",
                "acquired_at": acquired_at,
                "acquired_ts": ts,
                "promo_end": "",
                "source": "library",
                "in_library": True,
                "price": int(entry.get("price") or 0) if entry else 0,
                "currency": (entry or {}).get("currency") or "USD",
                "giveaway_title": (entry or {}).get("title") or "",
            })
        items.extend(lib_items)
        # 同一游戏在订单历史里可能出现多次（重复领取 / 不同版本同名），列表按归一化标题合并，保留最早入库的一条
        merged = {}
        order = []
        for row in items:
            key = epic.normalize_game_title(row.get("title") or "") or row.get("offer_id") or ""
            if key not in merged:
                merged[key] = row
                order.append(key)
                continue
            old = merged[key]
            if old.get("source") == "app":
                continue
            if row.get("source") == "app":
                merged[key] = row
            elif row.get("acquired_ts") and (not old.get("acquired_ts") or row["acquired_ts"] < old["acquired_ts"]):
                merged[key] = row
        items = [merged[k] for k in order]
        # 按游戏实际入库时间倒序；没有入库时间的旧记录排在后面
        items.sort(key=lambda r: (-(r.get("acquired_ts") or 0), str(r.get("title") or "").lower()))
        owned_value = sum(int(r.get("price") or 0) for r in items if r.get("price"))
        unique_lib_total = sum(1 for r in items if r.get("source") == "library")
        return {
            "ok": True,
            "total": len(items),
            "local_total": local_total,
            "library_total": unique_lib_total,
            "library_order_count": len(library.get("offers") or {}),
            "owned_value_cents": owned_value,
            "currency": "USD",
            "library": self.library_view(state, library),
            "items": items,
        }

    def api_history_giveaways(self):
        """Epic 送过的 PC 游戏历史（来自内置快照），标记是否已在库，并附美区原价统计。"""
        epic = self.epic
        state = self.load_state()
        library = epic.load_library(self.cfg)
        catalog = epic.get_giveaway_catalog()
        records = self._owned_records(state, library, catalog)
        owned_titles = {}
        owned_base = {}
        owned_base_suffixed = {}
        for rec in records.values():
            title = rec.get("title") or ""
            tn = epic.normalize_game_title(title)
            bn = epic.base_game_title(title)
            if tn:
                owned_titles.setdefault(tn, rec)
            if bn:
                owned_base.setdefault(bn, rec)
                if bn != tn:
                    owned_base_suffixed.setdefault(bn, rec)
        items = []
        owned_count = 0
        catalog_value = 0
        owned_value = 0
        priced_count = 0
        owned_priced = 0
        for g in catalog.get("games") or []:
            price = int(g.get("price") or 0)
            if price:
                priced_count += 1
                catalog_value += price
            rec = records.get(g.get("key") or "")
            if rec is None:
                aliases = [g.get("title") or ""] + list(g.get("titles") or [])
                for t in aliases:
                    tn = epic.normalize_game_title(t)
                    bn = epic.base_game_title(t)
                    if tn and tn in owned_titles:
                        rec = owned_titles[tn]
                        break
                    if bn and bn != tn and bn in owned_base:
                        rec = owned_base[bn]
                        break
                    if bn and bn == tn and bn in owned_base_suffixed:
                        rec = owned_base_suffixed[bn]
                        break
            owned = rec is not None
            if owned:
                owned_count += 1
                if price:
                    owned_priced += 1
                    owned_value += price
            items.append({
                "key": g.get("key") or "",
                "title": g.get("title") or "",
                "titles": g.get("titles") or [g.get("title") or ""],
                "latest_date": g.get("latest_date") or "",
                "first_date": g.get("first_date") or "",
                "dates": g.get("dates") or [],
                "count": int(g.get("count") or 0),
                "link": g.get("link") or "",
                "price": price,
                "currency": g.get("currency") or "USD",
                "owned": owned,
                "owned_source": (rec or {}).get("source") or "",
                "acquired_at": (rec or {}).get("acquired_at") or "",
                "acquired_ts": (rec or {}).get("acquired_ts") or 0,
                "owned_title": (rec or {}).get("title") or "",
            })
        items.sort(key=lambda r: (r.get("latest_date") or "", str(r.get("title") or "").lower()), reverse=True)
        return {
            "ok": True,
            "total": len(items),
            "updated_at": catalog.get("updated_at") or "",
            "source_note": "Epic 历史赠送记录来自公开清单，原价为 Epic 美区标价，仅作参考",
            "stats": {
                "catalog_count": len(items),
                "priced_count": priced_count,
                "catalog_value_cents": catalog_value,
                "owned_count": owned_count,
                "owned_priced_count": owned_priced,
                "owned_value_cents": owned_value,
                "library_count": int(library.get("count") or 0),
                "currency": "USD",
                "updated_at": catalog.get("updated_at") or "",
            },
            "library": self.library_view(state, library),
            "sync": epic.giveaway_sync_view(self.cfg, state),
            "items": items,
        }

    def api_giveaway_catalog_refresh(self):
        """手动立即更新 Epic 历史赠送目录；全部来源失败时保留本地目录并返回 502。"""
        state = self.load_state()
        res = self.epic.refresh_giveaway_catalog(
            self.cfg, self.log, state=state, notify=True, force=True, trigger="manual",
        )
        history = self.api_history_giveaways()
        if res.get("ok"):
            msg = f"赠送目录已更新：{res.get('count')} 款（带原价 {res.get('priced_count')} 款，本次新增 {res.get('added')} 款）"
            return 200, {"ok": True, "message": msg, "result": res, "sync": history.get("sync"), "history": history}
        kept = res.get("kept_count") or 0
        msg = f"赠送目录更新失败，已继续使用本地现有目录（{kept} 款）"
        if res.get("notified"):
            msg += "；已发送「无法访问」通知"
        else:
            msg += "；未发送通知（请检查通知开关或 Webhook 配置）"
        return 502, {"ok": False, "message": msg, "result": res, "sync": history.get("sync"), "history": history}

    def api_notifications(self):
        state = self.load_state()
        last_run = self.lean_last_run(state)
        recent = list(reversed(state.data.get("notifications") or []))
        recent_failures = [r for r in last_run["results"] if r["status"] == "failed"]
        view = self.config_view()
        hb = state.data.get("heartbeat") or {}
        interval = max(1, self.cfg.int("HEARTBEAT_INTERVAL_MIN", 5))
        hb_next = None
        if self.cfg.bool("HEARTBEAT_ENABLED") and view["webhook_configured"] and hb.get("last_sent_ts"):
            hb_next = _iso(float(hb["last_sent_ts"]) + interval * 60)
        events = [
            {"event": "claim_success", "label": "领取成功", "desc": "成功领到新游戏时通知",
             "enabled": view["notify_success"], "special": False},
            {"event": "claim_failed", "label": "领取失败", "desc": "下单失败 / 找不到按钮 / 超时 / 脚本异常等；未领取到期提醒也通过此事件发送（kind=expiry_reminder）",
             "enabled": view["notify_failure"], "special": False},
            {"event": "login_lost", "label": "登录丢失", "desc": "Epic 未登录或被安全验证拦截，需要重新登录",
             "enabled": view["notify_login_lost"], "special": view["webhook_special_configured"] and view["notify_special_login_lost"]},
            {"event": "unreachable", "label": "无法访问", "desc": "Epic 免费列表接口请求失败、历史赠送目录全部来源同步失败或 Chrome CDP 不可达",
             "enabled": view["notify_unreachable"], "special": view["webhook_special_configured"] and view["notify_special_unreachable"]},
        ]
        return {
            "ok": True,
            "webhook_configured": view["webhook_configured"],
            "webhook_masked": view["webhook_masked"],
            "webhook_special_configured": view["webhook_special_configured"],
            "webhook_special_masked": view["webhook_special_masked"],
            "notify_cooldown_hours": self.cfg.int("NOTIFY_COOLDOWN_HOURS", 12),
            "notify_success": view["notify_success"],
            "events": events,
            "heartbeat": {
                "enabled": view["heartbeat_enabled"] and view["webhook_configured"],
                "configured": view["heartbeat_enabled"],
                "interval_min": interval,
                "last_ok": hb.get("last_ok") or "",
                "last_attempt": hb.get("last_attempt") or "",
                "last_error": hb.get("last_error") or "",
                "count": int(hb.get("count") or 0),
                "next_at": hb_next,
            },
            "recent": recent,
            "cooldown_entries": len(state.data.get("notify") or {}),
            "last_run": last_run,
            "recent_failures": recent_failures,
        }

    def logs_rotation_view(self):
        epic = self.epic
        meta = epic.read_log_meta(self.cfg)
        hours = max(1, self.cfg.int("LOG_ROTATE_HOURS", epic.LOG_ROTATE_HOURS_DEFAULT))
        keep = max(1, self.cfg.int("LOG_KEEP_FILES", epic.LOG_KEEP_FILES_DEFAULT))
        path = self.logs_file_path()
        last_ts = float(meta.get("last_rotate_ts") or 0)
        if not last_ts:
            try:
                last_ts = os.path.getmtime(path) if os.path.isfile(path) else time.time()
            except OSError:
                last_ts = time.time()
        next_ts = last_ts + hours * 3600
        return {
            "rotate_hours": hours,
            "keep_files": keep,
            "journal_retention_days": max(0, self.cfg.int("JOURNAL_RETENTION_DAYS", epic.JOURNAL_RETENTION_DAYS_DEFAULT)),
            "journal_keep_runs": epic.JOURNAL_KEEP_RUNS,
            "last_rotate_ts": last_ts,
            "last_rotate_at": meta.get("last_rotate_at") or _iso(last_ts) or "",
            "last_rotate_reason": meta.get("last_rotate_reason") or "",
            "last_archive": meta.get("last_archive") or "",
            "next_rotate_ts": next_ts,
            "next_rotate_at": _iso(next_ts) or "",
            "last_prune_at": meta.get("last_prune_at") or "",
        }

    def api_logs(self, lines=80):
        try:
            lines = max(1, min(500, int(lines)))
        except (TypeError, ValueError):
            lines = 80
        path = os.path.join(self.cfg.data_dir, "logs", "claimer.log")
        rotation = self.logs_rotation_view()
        archives = self.epic.list_log_archives(self.cfg)
        for a in archives:
            a["download_url"] = "api/logs/archive?name=" + quote(a.get("name") or "")
        base = {
            "ok": True,
            "path": path,
            "exists": False,
            "lines": [],
            "size": 0,
            "mtime": "",
            "mtime_ts": 0,
            "updated_at": "",
            "rotation": rotation,
            "archives": archives,
            "archive_count": len(archives),
        }
        if not os.path.exists(path):
            return base
        try:
            st = os.stat(path)
            with open(path, "rb") as fh:
                fh.seek(max(0, st.st_size - 192 * 1024))
                raw = fh.read().decode("utf-8", "replace")
            out = raw.splitlines()[-lines:]
            base.update({
                "exists": True,
                "lines": out,
                "size": st.st_size,
                "mtime": _iso(st.st_mtime),
                "mtime_ts": st.st_mtime,
                "updated_at": _iso(st.st_mtime) or "",
            })
            return base
        except OSError as exc:
            return dict(base, ok=False, error=str(exc))

    def api_log_rotate(self):
        """手动把当前 claimer.log 切割到 logs/archive/，按 LOG_KEEP_FILES 清理旧归档。"""
        path = self.logs_file_path()
        keep = max(1, self.cfg.int("LOG_KEEP_FILES", self.epic.LOG_KEEP_FILES_DEFAULT))
        res = self.epic.rotate_log_file(path, keep_files=keep, reason="manual")
        if not res:
            return 400, {"ok": False, "message": "当前没有可切割的日志（日志文件为空或还不存在）"}
        self.log(f"运行日志已手动切割归档：archive/{res['name']}（{res['size']} 字节，保留最近 {keep} 份）")
        data = self.api_logs(300)
        data.update({
            "ok": True,
            "rotated": res,
            "message": f"已切割并归档为 {res['name']}，新日志已重新开始记录",
        })
        return 200, data

    def log_archive_file(self, name):
        """校验并返回 logs/archive/claimer-*.log 的下载信息。"""
        base = os.path.basename(str(name or "").strip())
        if not base or base != str(name or "").strip() or not base.startswith("claimer-") or not base.endswith(".log"):
            return None
        archive = os.path.realpath(self.epic.logs_archive_dir(self.cfg))
        full = os.path.realpath(os.path.join(archive, base))
        if os.path.dirname(full) != archive or not os.path.isfile(full):
            return None
        return full, "text/plain; charset=utf-8", base

    def debug_dir(self):
        return os.path.join(self.cfg.data_dir, "debug")

    def logs_file_path(self):
        return os.path.join(self.cfg.data_dir, "logs", "claimer.log")

    def api_debug_files(self):
        """列出失败截图与页面快照（data_dir/debug 下的 png / txt），供界面查看与下载。"""
        d = self.debug_dir()
        items = []
        try:
            for name in os.listdir(d):
                if name.startswith("."):
                    continue
                p = os.path.join(d, name)
                if not os.path.isfile(p):
                    continue
                ext = os.path.splitext(name)[1].lower()
                if ext not in (".png", ".jpg", ".jpeg", ".txt", ".json"):
                    continue
                try:
                    st = os.stat(p)
                except OSError:
                    continue
                items.append({
                    "name": name,
                    "size": st.st_size,
                    "mtime": _iso(st.st_mtime),
                    "mtime_ts": st.st_mtime,
                    "kind": "image" if ext in (".png", ".jpg", ".jpeg") else "text",
                })
        except OSError:
            pass
        items.sort(key=lambda x: (x["mtime_ts"], x["name"]), reverse=True)
        return {"ok": True, "dir": d, "files": items[:60], "total": len(items)}

    def debug_file(self, name):
        """返回 (path, content_type, filename)；名字只允许 debug 目录下的单层文件名。"""
        base = os.path.basename(str(name or "").strip())
        if not base or base in (".", ".."):
            return None
        d = os.path.realpath(self.debug_dir())
        full = os.path.realpath(os.path.join(d, base))
        if os.path.dirname(full) != d or not os.path.isfile(full):
            return None
        ctype = {
            ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
            ".txt": "text/plain; charset=utf-8", ".json": "application/json; charset=utf-8",
        }.get(os.path.splitext(base)[1].lower(), "application/octet-stream")
        return full, ctype, base

    def api_settings_get(self):
        state = self.load_state()
        view = self.config_view()
        view["run_times_text"] = ",".join(view["run_times"])
        view["schedule"] = self.schedule_view(state)
        view["env_file"] = self.cfg.env_file
        view["ok"] = True
        return view

    def api_settings_save(self, payload):
        epic = self.epic
        if not isinstance(payload, dict):
            return 400, {"ok": False, "message": "请求格式错误", "errors": {}}
        errors, updates = {}, {}
        if "run_times" in payload:
            try:
                updates["RUN_TIMES"] = normalize_run_times(payload.get("run_times"))
            except ValueError as exc:
                errors["run_times"] = str(exc)
        if "daily_check_time" in payload:
            try:
                updates["DAILY_CHECK_TIME"] = normalize_daily_check_time(payload.get("daily_check_time"))
            except ValueError as exc:
                errors["daily_check_time"] = str(exc)

        def int_field(field, env_key, lo, hi, label):
            if field not in payload:
                return
            raw = payload.get(field)
            try:
                val = int(str(raw).strip())
                if not (lo <= val <= hi):
                    raise ValueError
                updates[env_key] = str(val)
            except (TypeError, ValueError):
                errors[field] = f"{label}应为 {lo}–{hi} 的整数"

        int_field("retry_cooldown_min", "RETRY_COOLDOWN_MIN", 5, 10080, "失败重试间隔（分钟）")
        int_field("reminder_count", "REMINDER_COUNT", 1, 12, "提醒次数")
        int_field("reminder_interval_min", "REMINDER_INTERVAL_MIN", 5, 1440, "提醒间隔（分钟）")
        int_field("notify_cooldown_hours", "NOTIFY_COOLDOWN_HOURS", 0, 720, "通知冷却（小时）")
        int_field("heartbeat_interval_min", "HEARTBEAT_INTERVAL_MIN", 1, 1440, "心跳间隔（分钟）")
        int_field("claim_timeout", "CLAIM_TIMEOUT", 20, 600, "下单等待超时（秒）")
        int_field("page_timeout", "PAGE_TIMEOUT", 10, 300, "页面加载超时（秒）")
        int_field("library_cache_hours", "LIBRARY_CACHE_HOURS", 0, 168, "账号库缓存时长（小时）")
        int_field("giveaway_update_hours", "GIVEAWAY_UPDATE_HOURS", 0, 168, "赠送目录更新周期（小时）")
        int_field("log_rotate_hours", "LOG_ROTATE_HOURS", 1, 168, "日志切割周期（小时）")
        int_field("log_keep_files", "LOG_KEEP_FILES", 1, 100, "日志归档保留份数")
        int_field("journal_retention_days", "JOURNAL_RETENTION_DAYS", 0, 365, "步骤轨迹保留天数")
        bool_fields = (
            ("notify_success", "NOTIFY_SUCCESS", "领取成功通知"),
            ("notify_failure", "NOTIFY_FAILURE", "领取失败通知"),
            ("notify_login_lost", "NOTIFY_LOGIN_LOST", "登录丢失通知"),
            ("notify_unreachable", "NOTIFY_UNREACHABLE", "无法访问通知"),
            ("notify_special_login_lost", "NOTIFY_SPECIAL_LOGIN_LOST", "登录丢失特殊渠道"),
            ("notify_special_unreachable", "NOTIFY_SPECIAL_UNREACHABLE", "无法访问特殊渠道"),
            ("heartbeat_enabled", "HEARTBEAT_ENABLED", "心跳"),
            ("reminder_enabled", "REMINDER_ENABLED", "未领取提醒"),
            ("dry_run", "DRY_RUN", "试运行模式"),
        )
        for field, env_key, label in bool_fields:
            if field in payload:
                updates[env_key] = "1" if bool(payload.get(field)) else "0"

        def url_field(url_key, clear_key, env_key, label):
            if payload.get(clear_key):
                updates[env_key] = None
                return
            raw_url = (payload.get(url_key) or "").strip()
            if raw_url:
                if any(c in raw_url for c in " \t\r\n") or not raw_url.lower().startswith(("http://", "https://")):
                    errors[url_key] = f"{label}应以 http:// 或 https:// 开头，且不能包含空白字符"
                else:
                    updates[env_key] = raw_url

        url_field("webhook_url", "clear_webhook", "WEBHOOK_URL", "统一接收 URL")
        url_field("webhook_special_url", "clear_special_webhook", "WEBHOOK_SPECIAL_URL", "特殊渠道接收 URL")
        if errors:
            return 400, {"ok": False, "message": "请修正标红的项目后再保存", "errors": errors}
        if not updates:
            return 200, {"ok": True, "message": "没有需要保存的修改", "settings": self.api_settings_get()}
        try:
            epic.update_env_file(self.cfg.env_file, updates)
        except OSError as exc:
            return 500, {"ok": False, "message": f"写入配置失败：{exc}", "errors": {}}
        fresh = epic.Config.load(self.cfg.data_dir)
        for key in epic.DEFAULTS:
            self.cfg[key] = fresh[key]
        epic.configure_cdp(self.cfg)
        if self.runner is not None:
            self.runner.wake.set()
        self.log(f"Web 设置已保存：{', '.join(sorted(k for k, v in updates.items() if v is not None))}"
                 + ("（清除 WEBHOOK_URL）" if "WEBHOOK_URL" in updates and updates["WEBHOOK_URL"] is None else "")
                 + ("（清除 WEBHOOK_SPECIAL_URL）" if "WEBHOOK_SPECIAL_URL" in updates and updates["WEBHOOK_SPECIAL_URL"] is None else ""))
        return 200, {"ok": True, "message": "已保存并立即生效", "settings": self.api_settings_get()}

    def api_action_run_now(self, payload):
        if self.runner is None:
            return 409, {"ok": False, "message": "当前是界面预览模式（--web），没有运行领取守护进程，无法立即执行"}
        dry = bool((payload or {}).get("dry_run"))
        if self.runner.trigger_run(dry_run=dry):
            self.log("Web 界面请求立即领取" + ("（试运行）" if dry else ""))
            return 200, {"ok": True, "queued": True, "message": "已开始检查并领取，稍后自动刷新结果"}
        return 409, {"ok": False, "message": "已有领取任务正在执行或排队中，请稍候"}

    def api_action_test_webhook(self, payload=None):
        epic = self.epic
        event = str((payload or {}).get("event") or "test").strip()
        if event not in TESTABLE_EVENTS:
            return 400, {"ok": False, "message": f"不支持的事件类型：{event}"}
        msg = epic.build_test_payload(event)
        if not (self.cfg.get("WEBHOOK_URL") or "").strip() and not (
            (self.cfg.get("WEBHOOK_SPECIAL_URL") or "").strip() and event in ("login_lost", "unreachable")
        ):
            return 400, {"ok": False, "message": "尚未配置 Webhook 接收 URL，请先在「设置」中填写统一渠道或特殊渠道"}
        state = self.load_state()
        ok = epic.deliver_notification(self.cfg, state, msg, self.log, force=True, note="已发送（界面测试）")
        try:
            state.save()
        except Exception:  # noqa: BLE001
            pass
        label = epic.event_label(event)
        return (200 if ok else 502), {
            "ok": ok,
            "sent": ok,
            "event": event,
            "message": (f"「{label}」测试消息已发送，可到 Webhook Hub 后台确认，并运行对应提醒任务" if ok
                        else f"「{label}」测试消息发送失败：请检查接收 URL 是否正确、Webhook Hub 是否可访问"),
        }

    def api_action_heartbeat(self):
        epic = self.epic
        if not (self.cfg.get("WEBHOOK_URL") or "").strip():
            return 400, {"ok": False, "message": "尚未配置统一渠道接收 URL，无法发送心跳"}
        state = self.load_state()
        ok = epic.maybe_send_heartbeat(self.cfg, state, self.log, self.runner, force=True)
        return (200 if ok else 502), {
            "ok": ok,
            "sent": ok,
            "message": "心跳已发送，可到 Webhook Hub「消息」里确认" if ok else "心跳发送失败：请检查统一渠道 URL 与 Webhook Hub 状态",
        }

    def api_session_import(self, payload):
        """导入从 Ego / Chrome 等浏览器导出的 Epic 登录 Cookie（只经 CDP 写入飞牛 Chrome 浏览器，不落盘）。"""
        if self.runner is not None and self.runner.status() != "idle":
            return 409, {"ok": False, "message": "领取任务正在运行，请等它结束后再导入 Epic 登录态"}
        cookies = (payload or {}).get("cookies")
        if not isinstance(cookies, list) or not cookies:
            return 400, {"ok": False, "message": "请求里没有 Cookie：请用导出的 epic-cookies.json 文件导入"}
        if not self.import_lock.acquire(blocking=False):
            return 409, {"ok": False, "message": "已有一次登录态导入正在进行，请稍候"}
        try:
            try:
                res = self.epic.import_cookies(self.cfg, self.log, cookies)
            except ValueError as exc:
                return 400, {"ok": False, "message": str(exc)}
            except Exception as exc:  # noqa: BLE001
                self.log(f"导入 Epic 登录态失败：{exc}", "ERROR")
                return 502, {"ok": False, "message": f"导入失败：{exc}"}
            ok = res.get("login_state") == "logged_in"
            if ok:
                try:
                    state = self.load_state()
                    self.epic.clear_alert_cooldowns(state)
                    state.save()
                except Exception:  # noqa: BLE001
                    pass
                message = f"登录态导入成功：已向飞牛 Chrome 浏览器写入 {res.get('imported', 0)} 个 Cookie，验证已登录 Epic"
            elif res.get("login_state") == "security_check":
                message = "Cookie 已写入，但 Epic 弹出安全验证：请在飞牛「Chrome 浏览器」里手动完成验证后再点「立即领取」"
            else:
                message = ("Cookie 已写入，但 Epic 仍未登录（可能 Ego 里登录的不是同一个账号/会话已过期）。"
                           "请确认在 Ego 打开 store.epicgames.com 能看到账号头像后重新导出再导入")
            return (200 if ok else 422), {
                "ok": ok,
                "message": message,
                "imported": res.get("imported", 0),
                "cleared": res.get("cleared", 0),
                "failed": res.get("failed", 0),
                "skipped": res.get("skipped", 0),
                "login_state": res.get("login_state", ""),
                "detail": res.get("detail", ""),
            }
        finally:
            self.import_lock.release()

    # ---- 运行轨迹（每步操作 + 截图） ----
    def api_journal_runs(self, limit=12):
        try:
            limit = max(1, min(50, int(limit)))
        except (TypeError, ValueError):
            limit = 12
        root = self.epic.journal_root(self.cfg)
        runs = self.epic.list_journal_runs(root, limit=limit)
        return {"ok": True, "dir": root, "total": len(runs), "runs": runs}

    def api_journal_run(self, run_id=""):
        root = self.epic.journal_root(self.cfg)
        rid = str(run_id or "").strip()
        if not rid:
            runs = self.epic.list_journal_runs(root, limit=1)
            if not runs:
                return 404, {"ok": False, "message": "还没有运行轨迹：执行一次领取后会自动记录每一步与截图"}
            rid = runs[0]["id"]
        data = self.epic.load_journal(root, rid)
        if not data:
            return 404, {"ok": False, "message": "运行轨迹不存在或已被自动清理（保留最近 30 次）"}
        real_id = data.get("id") or rid
        for st in data.get("steps") or []:
            if st.get("screenshot"):
                st["screenshot_url"] = f"api/journal/file?run={quote(real_id)}&name={quote(st['screenshot'])}"
        data["journal_dir"] = root
        data["download_url"] = f"api/journal/file?run={quote(real_id)}&name=journal.json&download=1"
        return 200, {"ok": True, "run": data}

    def journal_file(self, run_id, name):
        return self.epic.journal_file_path(self.epic.journal_root(self.cfg), run_id, name)

    # ---- Agent API 高权限临时 Key ----
    def api_agent_keys(self):
        server = self.agent_server.status() if self.agent_server else {}
        keys = self.agent_store.list_keys() if self.agent_store else []
        return {
            "ok": True,
            "keys": keys,
            "server": server,
            "default_ttl_minutes": epic_agent_api.DEFAULT_TTL_MINUTES,
            "min_ttl_minutes": epic_agent_api.MIN_TTL_MINUTES,
            "max_ttl_minutes": epic_agent_api.MAX_TTL_MINUTES,
            "default_port": epic_agent_api.DEFAULT_AGENT_PORT,
            "scopes": list(epic_agent_api.SCOPES),
            "scope_labels": epic_agent_api.SCOPE_LABELS,
            "has_store": self.agent_store is not None,
        }

    def api_agent_key_create(self, payload):
        if not self.agent_store or not self.agent_server:
            return 500, {"ok": False, "message": "Agent API 未初始化，请确认应用以守护进程模式启动"}
        payload = payload or {}
        try:
            rec, token = self.agent_store.create(
                name=payload.get("name"),
                ttl_minutes=payload.get("ttl_minutes", epic_agent_api.DEFAULT_TTL_MINUTES),
            )
        except ValueError as exc:
            return 400, {"ok": False, "message": str(exc)}
        except OSError as exc:
            return 500, {"ok": False, "message": f"保存 Key 失败：{exc}"}
        started = self.agent_server.ensure_started()
        status = self.agent_server.status()
        self.log(f"已生成 Agent API 高权限 Key：{rec['name']}（id={rec['id']}，有效期 {rec['ttl_minutes']} 分钟，权限 {','.join(rec['scopes'])}）")
        msg = f"已生成高权限 Key，有效期 {rec['ttl_minutes']} 分钟。明文只显示这一次，请立即复制保存"
        if not started:
            msg += f"。注意：Agent API 监听启动失败（{status.get('error') or '端口不可用'}），请检查端口占用或修改 AGENT_API_PORT"
        return 200, {"ok": True, "key": token, "record": rec, "server": status, "message": msg,
                     "keys": self.agent_store.list_keys()}

    def api_agent_key_revoke(self, payload):
        if not self.agent_store:
            return 500, {"ok": False, "message": "Agent API 未初始化"}
        key_id = str((payload or {}).get("id") or "").strip()
        if not key_id:
            return 400, {"ok": False, "message": "缺少要吊销的 Key id"}
        if not self.agent_store.revoke(key_id):
            return 404, {"ok": False, "message": "Key 不存在或已经吊销"}
        self.log(f"已吊销 Agent API Key：id={key_id}")
        if self.agent_server and self.agent_store.active_count() == 0:
            self.agent_server.stop()
            self.log("Agent 监控 API 已停止监听（当前没有有效 Key）")
        return 200, {"ok": True, "message": "已吊销该 Key，之后用它会返回 401",
                     "keys": self.agent_store.list_keys(),
                     "server": self.agent_server.status() if self.agent_server else {}}

    # ---------------------------------------------------------------------------
# HTTP 服务
# ---------------------------------------------------------------------------
class _TCPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def handle_error(self, request, client_address):
        pass


if UnixStreamServer is not None:
    class _UnixServer(ThreadingMixIn, UnixStreamServer):
        daemon_threads = True
        allow_reuse_address = True

        def handle_error(self, request, client_address):
            pass
else:  # pragma: no cover
    _UnixServer = None


def make_handler(ctx):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = "EpicClaimerWeb/1.0"

        def address_string(self):
            try:
                return self.client_address[0] or "unix"
            except Exception:  # noqa: BLE001
                return "unix"

        def log_message(self, fmt, *args):  # 静默访问日志
            pass

        # ---- 响应工具 ----
        def _send(self, code, body, ctype="application/json; charset=utf-8", extra=None, head_only=False):
            if isinstance(body, str):
                data = body.encode("utf-8")
            elif isinstance(body, (dict, list)):
                data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            else:
                data = body
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            if not head_only:
                try:
                    self.wfile.write(data)
                except (BrokenPipeError, ConnectionResetError):
                    pass

        def _json(self, code, payload):
            self._send(code, payload, "application/json; charset=utf-8")

        def _read_body(self):
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = 0
            if length <= 0:
                return {}
            if length > MAX_BODY_BYTES:
                raise ValueError("请求体过大")
            raw = self.rfile.read(length).decode("utf-8", "replace")
            if not raw.strip():
                return {}
            data = json.loads(raw)
            if not isinstance(data, dict):
                raise ValueError("请求体应为 JSON 对象")
            return data

        def _route(self, method, head_only=False):
            parsed = urlparse(self.path)
            raw_path = parsed.path
            path = raw_path
            for prefix in PREFIXES:
                if path == prefix:
                    path = "/"
                    break
                if path.startswith(prefix + "/"):
                    path = path[len(prefix):]
                    break
            qs = parse_qs(parsed.query)
            try:
                if method == "GET":
                    if path in STATIC_TYPES:
                        return self._serve_static(*STATIC_TYPES[path], head_only=head_only, raw_path=raw_path)
                    if path == "/api/health":
                        return self._json(200, {"ok": True, "app": ctx.epic.APP_NAME, "version": ctx.epic.APP_VERSION})
                    if path == "/api/debug/files":
                        return self._json(200, ctx.api_debug_files())
                    if path == "/api/debug/file":
                        found = ctx.debug_file((qs.get("name") or [""])[0])
                        if not found:
                            return self._json(404, {"ok": False, "error": "not found", "message": "诊断文件不存在"})
                        full, ctype, name = found
                        want_download = (qs.get("download") or [""])[0] in ("1", "true", "yes")
                        inline = ctype.startswith("image/") and not want_download
                        return self._serve_file(full, ctype, download_name=None if (inline and not want_download) else name,
                                                inline=inline, head_only=head_only)
                    if path == "/api/journal/runs":
                        return self._json(200, ctx.api_journal_runs((qs.get("limit") or ["12"])[0] or 12))
                    if path == "/api/journal/run":
                        code, payload = ctx.api_journal_run((qs.get("id") or [""])[0])
                        return self._json(code, payload)
                    if path == "/api/journal/file":
                        found = ctx.journal_file((qs.get("run") or [""])[0], (qs.get("name") or [""])[0])
                        if not found:
                            return self._json(404, {"ok": False, "error": "not found", "message": "轨迹文件不存在"})
                        full, ctype = found
                        want_download = (qs.get("download") or [""])[0] in ("1", "true", "yes")
                        inline = ctype.startswith("image/") and not want_download
                        return self._serve_file(full, ctype, download_name=None if inline else (qs.get("name") or [""])[0],
                                                inline=inline, head_only=head_only)
                    if path == "/api/agent-keys":
                        return self._json(200, ctx.api_agent_keys())
                    if path == "/api/logs/download":
                        full = ctx.logs_file_path()
                        if not os.path.isfile(full):
                            return self._json(404, {"ok": False, "error": "not found", "message": "日志文件还不存在"})
                        return self._serve_file(full, "text/plain; charset=utf-8", download_name="claimer.log",
                                                inline=False, head_only=head_only)
                    if path == "/api/logs/archive":
                        found = ctx.log_archive_file((qs.get("name") or [""])[0])
                        if not found:
                            return self._json(404, {"ok": False, "error": "not found", "message": "日志归档不存在"})
                        full, ctype, name = found
                        # inline=1 供日志页在右侧终端区域读取归档全文；默认仍作为附件下载
                        inline_view = (qs.get("inline") or [""])[0] in ("1", "true", "yes")
                        return self._serve_file(full, ctype, download_name=None if inline_view else name,
                                                inline=inline_view, head_only=head_only)
                    if path == "/api/overview":
                        return self._json(200, ctx.api_overview())
                    if path == "/api/history/free":
                        return self._json(200, ctx.api_history_free(int((qs.get("limit") or ["200"])[0] or 200)))
                    if path == "/api/history/claimed":
                        return self._json(200, ctx.api_history_claimed())
                    if path == "/api/history/giveaways":
                        return self._json(200, ctx.api_history_giveaways())
                    if path == "/api/notifications":
                        return self._json(200, ctx.api_notifications())
                    if path == "/api/logs":
                        return self._json(200, ctx.api_logs(int((qs.get("lines") or ["80"])[0] or 80)))
                    if path == "/api/settings":
                        return self._json(200, ctx.api_settings_get())
                    if os.path.splitext(path)[1].lower() in (".js", ".css", ".svg", ".png", ".ico", ".map"):
                        # 静态资源没命中时记一笔：多半是网关前缀下相对路径没解析对，方便排查页面「白屏 / 无样式」
                        ctx.log(f"Web 静态资源 404: raw={raw_path} path={path}", "WARN")
                    return self._json(404, {"ok": False, "error": "not found", "path": path})
                if method == "POST":
                    body = self._read_body()
                    if path == "/api/actions/run-now":
                        code, payload = ctx.api_action_run_now(body)
                        return self._json(code, payload)
                    if path == "/api/actions/test-webhook":
                        code, payload = ctx.api_action_test_webhook(body)
                        return self._json(code, payload)
                    if path == "/api/actions/heartbeat":
                        code, payload = ctx.api_action_heartbeat()
                        return self._json(code, payload)
                    if path == "/api/session/import":
                        code, payload = ctx.api_session_import(body)
                        return self._json(code, payload)
                    if path == "/api/login/check":
                        code, payload = ctx.api_login_check(body)
                        return self._json(code, payload)
                    if path == "/api/library/sync":
                        code, payload = ctx.api_library_sync(body)
                        return self._json(code, payload)
                    if path == "/api/settings":
                        code, payload = ctx.api_settings_save(body)
                        return self._json(code, payload)
                    if path == "/api/agent-keys":
                        code, payload = ctx.api_agent_key_create(body)
                        return self._json(code, payload)
                    if path == "/api/logs/rotate":
                        code, payload = ctx.api_log_rotate()
                        return self._json(code, payload)
                    if path == "/api/history/giveaways/refresh":
                        code, payload = ctx.api_giveaway_catalog_refresh()
                        return self._json(code, payload)
                    if path == "/api/agent-keys/revoke":
                        code, payload = ctx.api_agent_key_revoke(body)
                        return self._json(code, payload)
                    return self._json(404, {"ok": False, "error": "not found", "path": path})
                return self._json(405, {"ok": False, "error": "method not allowed"})
            except ValueError as exc:
                return self._json(400, {"ok": False, "error": str(exc)})
            except Exception as exc:  # noqa: BLE001
                ctx.log.error(f"Web 接口异常 {method} {path}: {exc}\n{traceback.format_exc()}")
                return self._json(500, {"ok": False, "error": "internal error"})

        def _serve_file(self, full, ctype, download_name=None, inline=True, head_only=False):
            try:
                with open(full, "rb") as fh:
                    data = fh.read()
            except OSError:
                return self._json(404, {"ok": False, "error": "not found"})
            extra = {"Cache-Control": "no-store"}
            if download_name:
                from urllib.parse import quote as _quote
                disp = "inline" if inline else "attachment"
                extra["Content-Disposition"] = f"{disp}; filename*=UTF-8''{_quote(download_name)}"
            return self._send(200, data, ctype, extra=extra, head_only=head_only)

        def _serve_static(self, filename, ctype, head_only=False, raw_path=""):
            full = os.path.join(web_dir(ctx.epic), filename)
            try:
                with open(full, "rb") as fh:
                    data = fh.read()
            except OSError:
                return self._json(500, {"ok": False, "error": "静态资源缺失，请重新安装应用"})
            extra = {}
            if filename.endswith(".html"):
                # 飞牛统一网关把应用挂在 /app/epic-claimer 下且地址可能没有尾斜杠：
                # 注入 <base href="<前缀>/"> 后，index.html 里的 app.css / app.js / favicon.svg 相对路径才会指向前缀根，
                # 否则浏览器会把 app.css 解析成 /app/app.css → 页面无样式、按钮无响应（参考 xiaomi-camera-viewer）。
                base = gateway_base_path(raw_path)
                html = data.decode("utf-8")
                if "<head>" in html:
                    html = html.replace("<head>", f'<head>\n<base href="{base}/">', 1)
                    data = html.encode("utf-8")
                extra["Content-Security-Policy"] = (
                    "default-src 'self'; img-src 'self' https: data:; style-src 'self'; script-src 'self'; "
                    "connect-src 'self'; base-uri 'self'; form-action 'none'; frame-ancestors 'self'"
                )
                extra["Cache-Control"] = "no-store"
            return self._send(200, data, ctype, extra=extra, head_only=head_only)

        def do_GET(self):
            self._route("GET")

        def do_HEAD(self):
            self._route("GET", head_only=True)

        def do_POST(self):
            self._route("POST")

    return Handler


def socket_paths(cfg, epic):
    """fnOS 桌面网关会查找 app 目录与 var 目录下的 app.sock。"""
    raw = (cfg.get("WEB_SOCKETS") or "").strip()
    if raw:
        return [p for p in raw.split(":") if p]
    paths = []
    for env_key in ("TRIM_APPDEST", "TRIM_PKGVAR"):
        base = os.environ.get(env_key)
        if base:
            p = os.path.join(base, "app.sock")
            if p not in paths:
                paths.append(p)
    return paths


class WebServers:
    def __init__(self):
        self.tcp = None
        self.unix = []      # [(server, path)]
        self.urls = []
        self._closed = False
        self.log = None
        self.agent_server = None

    def shutdown_all(self):
        if self._closed:
            return
        self._closed = True
        if self.agent_server is not None:
            try:
                self.agent_server.stop()
            except Exception:  # noqa: BLE001
                pass
        if self.tcp is not None:
            try:
                self.tcp.shutdown()
                self.tcp.server_close()
            except Exception:  # noqa: BLE001
                pass
        for srv, path in self.unix:
            try:
                srv.shutdown()
                srv.server_close()
            except Exception:  # noqa: BLE001
                pass
            try:
                if os.path.exists(path):
                    os.unlink(path)
            except OSError:
                pass


def start_servers(epic, cfg, log, runner=None, host=None, port=None, bind_sockets=True, tcp=None):
    ctx = WebContext(epic, cfg, log, runner)
    handler = make_handler(ctx)
    res = WebServers()
    res.log = log
    try:
        _, agent_srv = epic_agent_api.start_agent_api(epic, cfg, log, runner, ctx)
        res.agent_server = agent_srv
    except Exception as exc:  # noqa: BLE001
        log(f"Agent 监控 API 初始化失败（不影响页面与领取）：{exc}", "WARN")
    # 默认只监听飞牛统一网关的 unix socket（不占用任何 TCP 端口）；
    # 只有显式传 tcp=True（WEB_TCP=1）或 `--web` 本地预览显式给了 host/port 时才额外监听 TCP。
    if tcp is None:
        tcp = bool(host) or bool(port) or cfg.bool("WEB_TCP")
    if tcp:
        host = (host or (cfg.get("WEB_HOST") or "127.0.0.1")).strip()
        if port is None:
            port = cfg.int("WEB_PORT", 0) or int(os.environ.get("TRIM_SERVICE_PORT") or DEFAULT_WEB_PORT)
        port = int(port)
        try:
            tcp_srv = _TCPServer((host, port), handler)
            th = threading.Thread(target=tcp_srv.serve_forever, kwargs={"poll_interval": 0.3}, name="epic-claimer-web", daemon=True)
            th.start()
            res.tcp = tcp_srv
            res.urls.append(f"http://{host}:{port}/")
            log(f"Web 管理界面已监听 http://{host}:{port}/（WEB_TCP=1）")
        except OSError as exc:
            log(f"Web 管理界面无法监听 {host}:{port}: {exc}", "WARN")
    else:
        log(f"Web 管理界面不监听 TCP 端口，仅通过飞牛统一网关访问：{PREFIXES[0]}（unix socket）")
    if bind_sockets and _UnixServer is None:
        log("当前平台不支持 unix socket，跳过 fnOS 桌面网关 socket 监听", "WARN")
    if bind_sockets and _UnixServer is not None:
        for sp in socket_paths(cfg, epic):
            try:
                os.makedirs(os.path.dirname(sp), exist_ok=True)
                if os.path.exists(sp):
                    os.unlink(sp)
                srv = _UnixServer(sp, handler)
                try:
                    os.chmod(sp, 0o666)
                except OSError:
                    pass
                th = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.3}, name="epic-claimer-web-unix", daemon=True)
                th.start()
                res.unix.append((srv, sp))
                log(f"Web 管理界面已监听 unix socket {sp}")
            except Exception as exc:  # noqa: BLE001
                log(f"Web 管理界面无法监听 unix socket {sp}: {exc}", "WARN")
    if res.tcp is None and not res.unix:
        raise RuntimeError("Web 管理界面没有可用的监听地址（飞牛统一网关 unix socket 创建失败）")
    atexit.register(res.shutdown_all)
    return res