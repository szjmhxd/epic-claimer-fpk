#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Epic 免费游戏自动领取（飞牛 fnOS 原生 fpk，不依赖 Docker / 不内置浏览器）

思路（参考项目见 README 的「代码参考声明」）：
  1. 通过 Epic 公开的 freeGamesPromotions 接口拿到当前 / 即将免费的列表（纯 HTTP，无需登录）；
  2. 通过 CDP（Chrome DevTools Protocol）复用飞牛应用中心「Chrome 浏览器」（fygo-browser）
     里已经登录好的 Epic 会话，打开官方结算页（www.epicgames.com/store/purchase?offers=...）
     点击「下订单 / Place Order」完成 0 元下单；不读取、不落盘任何 Cookie / 密码；
  3. 领取失败（浏览器不可达、未登录、页面结构变化、验证码、超时……）时把结构化消息
     POST 到 Webhook Hub 的接收 URL，由 Webhook Hub 的定时任务转发到邮箱 / PushPlus 等渠道。

纯 Python 标准库实现（自带极简 WebSocket 客户端），无第三方依赖。

常用命令：
  python3 epic-claimer.py --check            # 只检查：免费列表 + CDP 连通性 + Epic 登录态
  python3 epic-claimer.py --once             # 领取当前免费游戏（单次）
  python3 epic-claimer.py --once --dry-run   # 只走到「准备点击下单」，不真正下单
  python3 epic-claimer.py --status           # 查看本地状态文件摘要
  python3 epic-claimer.py --test-webhook     # 发一条 Webhook Hub 测试消息
  python3 epic-claimer.py --daemon           # 守护进程：按计划时间 / 失败重试冷却自动运行
"""

import argparse
import base64
import json
import os
import re
import shutil
import socket
import struct
import sys
import threading
import time
import traceback
import unicodedata
import uuid
from datetime import datetime, timedelta
from urllib.parse import quote, urlparse
from urllib.request import Request, urlopen, ProxyHandler, build_opener

APP_NAME = "epic-claimer"
APP_VERSION = "1.11.1"

# ---------------------------------------------------------------------------
# 可被测试覆盖的 Epic 端点（保持模块级常量，便于单元测试替换为本地 mock 服务）
# ---------------------------------------------------------------------------
FREE_GAMES_API = "https://store-site-backend-static-ipv4.ak.epicgames.com/freeGamesPromotions"
EPIC_ACCOUNT_URL = "https://www.epicgames.com/account/personal"
# Epic 账号订单历史（含免费领取与购买），在已登录的账号页同源 fetch 读取，用于核对游戏是否已在库
EPIC_ORDER_HISTORY_URL = "https://accounts.epicgames.com/account/v2/payment/ajaxGetOrderHistory"
PURCHASE_URL_TEMPLATE = (
    "https://www.epicgames.com/store/purchase?highlightColor=0078f2"
    "&offers=1-{namespace}-{offer_id}&orderId&purchaseToken&showNavigation=true"
)

# 结算页主按钮候选文案（按优先级；越长越具体的放前面）
ORDER_BUTTON_LABELS = [
    "确认并下单", "确认下订单", "提交订单", "完成订单", "下订单", "下单",
    "确认订单", "确认购买", "立即下单", "立即购买", "确认领取", "免费领取", "领取游戏",
    "购买", "领取", "获取", "添加至库", "添加到库", "加入库",
    "place order", "confirm order", "complete order", "confirm purchase", "order now",
    "add to library", "buy now", "purchase", "checkout", "claim", "get",
]

ALREADY_OWNED_MARKERS = [
    "已在您的库中", "已在您的库", "已在您的收藏中", "已在库中", "已入库", "已拥有", "您已拥有",
    "已经拥有", "已添加到您的账户", "已加入库", "已领取",
    "already in your library", "in your library", "in library", "already owned",
    "you already own", "you own this", "already purchased", "already claimed",
]
UNAVAILABLE_MARKERS = [
    "unavailable in your region", "not available in your region",
    "在您的地区不可用", "您所在的地区不可用", "该产品在您所在地区不可用", "不在您所在地区销售",
]
LOGIN_MARKERS = ["/id/login", "id/login?redirect"]
SECURITY_CHECK_MARKERS = [
    "安全检查", "安全验证", "再进行一步操作", "verify you are human", "performing security verification",
    "just a moment", "checking your browser", "checking if the site connection is secure",
    "enable javascript and cookies to continue", "challenge-platform", "cf-challenge",
    "challenges.cloudflare.com",
]
CAPTCHA_MARKERS = [
    "h_captcha", "hcaptcha", "验证码", "人机验证", "captcha", "请完成验证", "verify to continue",
]
# 可见 iframe 里的安全验证 / 人机验证：跨域 iframe 的文本读不到，只能从 src / title 判断
SECURITY_FRAME_MARKERS = ["challenges.cloudflare.com", "cf-challenge", "turnstile"]
CAPTCHA_FRAME_MARKERS = ["hcaptcha", "recaptcha", "funcaptcha", "arkoselabs", "captcha"]
SUCCESS_MARKERS = [
    "感谢您的购买", "感谢您的订单", "订单已确认", "订单已提交", "订单已完成", "购买成功", "购买完成",
    "领取成功", "已添加至您的库", "已添加到您的库", "已添加至库",
    "thank you for your order", "thank you for your purchase", "order confirmed",
    "purchase complete", "order complete", "success",
]
ERROR_PHRASES = [
    "出现问题", "出错了", "发生错误", "无法完成", "无法处理", "请重试",
    "something went wrong", "failed to", "unable to", "error",
]
SUCCESS_URL_MARKERS = ["/purchase/success", "/purchase/confirm", "order-success", "/purchase/thank"]


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------
_LOCAL_OPENER = build_opener(ProxyHandler({}))  # 本机 CDP 不走代理
_HTTP_OPENER = build_opener()                   # 外网默认走系统代理设置


def now_local():
    return datetime.now().astimezone()


def iso_local(dt=None):
    dt = dt or now_local()
    return dt.isoformat(timespec="seconds")


def parse_iso(value):
    """解析 Epic 返回的 UTC 时间（形如 2026-12-24T16:00:00.000Z）。"""
    if not value:
        return None
    s = str(value).strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=now_local().tzinfo)
    return dt


def mask_secret(url):
    """把 Webhook URL 的末段 token 脱敏，避免日志泄露。"""
    if not url:
        return "(未配置)"
    try:
        u = urlparse(url)
        parts = [p for p in u.path.split("/") if p]
        if len(parts) >= 3:
            parts[-1] = parts[-1][:4] + "***" if len(parts[-1]) > 4 else "***"
        return f"{u.scheme}://{u.netloc}/" + "/".join(parts)
    except Exception:
        return "(已配置)"


def truncate(text, limit=800):
    text = (text or "").replace("\r", " ").strip()
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    return text[:limit] + "…"


# ---------------------------------------------------------------------------
# 日志（定时切割 / 归档 / 保留策略）
# ---------------------------------------------------------------------------
LOG_ROTATE_HOURS_DEFAULT = 24
LOG_KEEP_FILES_DEFAULT = 14
JOURNAL_RETENTION_DAYS_DEFAULT = 30


def logs_dir(cfg):
    return os.path.join(cfg.data_dir, "logs")


def logs_archive_dir(cfg):
    return os.path.join(logs_dir(cfg), "archive")


def _log_archive_dir(log_path):
    return os.path.join(os.path.dirname(log_path), "archive")


def _log_meta_path_for(log_path):
    return os.path.join(os.path.dirname(log_path), "maintenance.json")


def _read_log_meta(path):
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_log_meta(path, data):
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
    except OSError:
        pass


def read_log_meta(cfg):
    return _read_log_meta(os.path.join(logs_dir(cfg), "maintenance.json"))


def _ts_iso(ts):
    try:
        return iso_local(datetime.fromtimestamp(float(ts)).astimezone())
    except (OSError, OverflowError, TypeError, ValueError):
        return ""


def prune_log_archives(archive_dir, keep_files=LOG_KEEP_FILES_DEFAULT):
    """只保留 archive/ 下最近 keep_files 份 claimer-*.log。"""
    keep = max(1, int(keep_files or LOG_KEEP_FILES_DEFAULT))
    try:
        names = [n for n in os.listdir(archive_dir)
                 if n.startswith("claimer-") and n.endswith(".log")
                 and os.path.isfile(os.path.join(archive_dir, n))]
    except OSError:
        return 0
    names.sort(reverse=True)
    removed = 0
    for name in names[keep:]:
        try:
            os.remove(os.path.join(archive_dir, name))
            removed += 1
        except OSError:
            pass
    return removed


def list_log_archives(cfg):
    archive = os.path.join(logs_dir(cfg), "archive")
    out = []
    try:
        names = [n for n in os.listdir(archive)
                 if n.startswith("claimer-") and n.endswith(".log")
                 and os.path.isfile(os.path.join(archive, n))]
    except OSError:
        return out
    names.sort(reverse=True)
    for name in names:
        full = os.path.join(archive, name)
        try:
            st = os.stat(full)
        except OSError:
            continue
        out.append({
            "name": name,
            "size": st.st_size,
            "mtime": _ts_iso(st.st_mtime),
            "mtime_ts": st.st_mtime,
            "download_url": "",
        })
    return out


def rotate_log_file(log_path, keep_files=LOG_KEEP_FILES_DEFAULT, reason="auto", stamp=None):
    """把当前日志原子移动到 logs/archive/claimer-YYYYMMDD-HHMMSS.log，并清理超出保留份数的归档。"""
    if not log_path or not os.path.isfile(log_path):
        return None
    try:
        size = os.path.getsize(log_path)
    except OSError:
        return None
    if size <= 0:
        return None
    archive = _log_archive_dir(log_path)
    base = os.path.splitext(os.path.basename(log_path))[0] or "claimer"
    name_stamp = stamp or time.strftime("%Y%m%d-%H%M%S")
    try:
        os.makedirs(archive, exist_ok=True)
        dest_name = f"{base}-{name_stamp}.log"
        dest = os.path.join(archive, dest_name)
        idx = 1
        while os.path.exists(dest):
            idx += 1
            dest_name = f"{base}-{name_stamp}-{idx}.log"
            dest = os.path.join(archive, dest_name)
        os.replace(log_path, dest)
        st = os.stat(dest)
    except OSError:
        return None
    now = time.time()
    meta_path = _log_meta_path_for(log_path)
    meta = _read_log_meta(meta_path)
    meta.update({
        "last_rotate_ts": now,
        "last_rotate_at": _ts_iso(now),
        "last_rotate_reason": reason,
        "last_archive": dest_name,
    })
    _write_log_meta(meta_path, meta)
    removed = prune_log_archives(archive, keep_files)
    return {
        "name": dest_name,
        "size": st.st_size,
        "mtime": _ts_iso(st.st_mtime),
        "mtime_ts": st.st_mtime,
        "reason": reason,
        "removed_archives": removed,
    }


class Logger:
    def __init__(self, log_path=None, echo=True, max_bytes=2 * 1024 * 1024, keep_files=LOG_KEEP_FILES_DEFAULT):
        self.log_path = log_path
        self.echo = echo
        self.max_bytes = max_bytes
        self.keep_files = keep_files

    def _rotate(self):
        if not self.log_path:
            return
        try:
            if os.path.exists(self.log_path) and os.path.getsize(self.log_path) > self.max_bytes:
                rotate_log_file(self.log_path, keep_files=self.keep_files, reason="size")
        except OSError:
            pass

    def __call__(self, msg, level="INFO"):
        line = f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] [{level}] {msg}"
        if self.echo:
            try:
                print(line, flush=True)
            except Exception:
                pass
        if self.log_path:
            try:
                os.makedirs(os.path.dirname(self.log_path), exist_ok=True)
                self._rotate()
                with open(self.log_path, "a", encoding="utf-8") as fh:
                    fh.write(line + "\n")
            except OSError:
                pass

    def debug(self, msg):
        self(msg, "DEBUG")

    def warn(self, msg):
        self(msg, "WARN")

    def error(self, msg):
        self(msg, "ERROR")


def maintain_logs(cfg, log=None):
    """守护进程定期调用：到周期就切割 claimer.log，并按保留天数/次数清理步骤截图轨迹。"""
    now_ts = time.time()
    path = os.path.join(cfg.data_dir, "logs", "claimer.log")
    meta_path = _log_meta_path_for(path)
    meta = _read_log_meta(meta_path)
    changed = False
    hours = max(1, cfg.int("LOG_ROTATE_HOURS", LOG_ROTATE_HOURS_DEFAULT))
    last = float(meta.get("last_rotate_ts") or 0)
    if not last:
        try:
            last = os.path.getmtime(path) if os.path.isfile(path) else now_ts
        except OSError:
            last = now_ts
        meta["last_rotate_ts"] = last
        meta["last_rotate_at"] = _ts_iso(last)
        changed = True
    rotated = None
    try:
        due = now_ts - last >= hours * 3600
    except TypeError:
        due = False
    if due:
        rotated = rotate_log_file(path, keep_files=cfg.int("LOG_KEEP_FILES", LOG_KEEP_FILES_DEFAULT), reason="schedule")
        if rotated:
            if log:
                log(f"运行日志已按计划切割归档：archive/{rotated['name']}（{rotated['size']} 字节，每 {hours} 小时切割，保留 {max(1, cfg.int('LOG_KEEP_FILES', LOG_KEEP_FILES_DEFAULT))} 份）")
            meta = _read_log_meta(meta_path)
        else:
            # 到周期时当前日志不存在或为空：推进上次切割时间，避免随后第一条日志刚写入就被切走
            meta["last_rotate_ts"] = now_ts
            meta["last_rotate_at"] = _ts_iso(now_ts)
            meta["last_rotate_reason"] = "empty"
            changed = True
    days = max(0, cfg.int("JOURNAL_RETENTION_DAYS", JOURNAL_RETENTION_DAYS_DEFAULT))
    pruned = 0
    try:
        pruned = prune_journal_runs(journal_root(cfg), keep=JOURNAL_KEEP_RUNS, max_age_days=days, now_ts=now_ts)
    except Exception:  # noqa: BLE001
        pruned = 0
    if pruned:
        if log:
            log(f"已清理过期步骤截图轨迹 {pruned} 次（最多保留最近 {JOURNAL_KEEP_RUNS} 次，单次最多 {JOURNAL_MAX_SHOTS} 张截图）")
        meta.update({"last_prune_ts": now_ts, "last_prune_at": _ts_iso(now_ts), "last_pruned_count": pruned})
        changed = True
    if changed:
        _write_log_meta(meta_path, meta)
    return {"rotated": rotated, "pruned_journal": pruned, "meta": meta}


# ---------------------------------------------------------------------------
# 配置：环境变量 > 数据目录 epic-claimer.env > 默认值
# ---------------------------------------------------------------------------
DEFAULTS = {
    "CDP_BASE": "http://127.0.0.1:16002",   # 飞牛「Chrome 浏览器」CDP 网关（仅回环）
    "CDP_HOST_HEADER": "",                   # 留空则按 CDP_BASE 端口自动取 127.0.0.1:<port>
    "COUNTRY": "CN",
    "LOCALE": "zh-CN",
    "RUN_TIMES": "09:20,21:20",              # 每天定时领取的时刻（本地时间，逗号分隔）
    "DAILY_CHECK_TIME": "18:00",             # 每天下午状态检查时刻（本地时间 HH:MM；空 = 关闭）；遇安全验证后据此检查是否领取
    "REMINDER_ENABLED": "1",                 # 未领取到期提醒开关
    "REMINDER_COUNT": "3",                   # 每场限免最多提醒次数（到期最后一天 / 仅一天有效期）
    "REMINDER_INTERVAL_MIN": "60",           # 提醒间隔（分钟）
    "RETRY_COOLDOWN_MIN": "180",             # 有游戏未领到（失败/未登录）时的重试间隔（分钟）
    "CLAIM_TIMEOUT": "75",                   # 点击下单后等待订单结果的秒数
    "PAGE_TIMEOUT": "45",                    # 打开页面 / 等待按钮出现的秒数
    "LIBRARY_CACHE_HOURS": "6",              # Epic 账号库（订单历史）缓存小时数；期间直接查缓存，减少重复探测；0 = 每次刷新
    "GIVEAWAY_UPDATE_HOURS": "24",           # Epic 历史赠送目录自动更新周期（小时）；0 = 关闭（仍可在历史页手动更新）
    "LOG_ROTATE_HOURS": "24",                # 运行日志定时切割周期（小时）；到周期后归档到 logs/archive/
    "LOG_KEEP_FILES": "14",                  # 日志归档最多保留份数
    "JOURNAL_RETENTION_DAYS": "30",          # 每一步截图轨迹按天保留（同时最多 30 次）
    "MAX_CLAIMS_PER_RUN": "0",               # 单次最多尝试领取几个（0 = 不限）
    "WEBHOOK_URL": "",                       # 统一通知渠道：Webhook Hub 会话接收 URL（含 Token），留空则不发通知
    "WEBHOOK_SPECIAL_URL": "",               # 特殊渠道：登录丢失 / 无法访问等事件的独立接收 URL（额外发送）
    "WEBHOOK_TIMEOUT": "10",
    "NOTIFY_COOLDOWN_HOURS": "12",           # 同一事件 / 失败原因的通知冷却时间（小时）
    "NOTIFY_SUCCESS": "1",                   # 事件「领取成功」是否通知统一渠道
    "NOTIFY_FAILURE": "1",                   # 事件「领取失败」是否通知统一渠道
    "NOTIFY_LOGIN_LOST": "1",                # 事件「登录丢失」是否通知统一渠道
    "NOTIFY_UNREACHABLE": "1",               # 事件「无法访问」（Epic 接口 / Chrome CDP）是否通知统一渠道
    "NOTIFY_SPECIAL_LOGIN_LOST": "1",        # 「登录丢失」是否同时走特殊渠道（需配置 WEBHOOK_SPECIAL_URL）
    "NOTIFY_SPECIAL_UNREACHABLE": "1",       # 「无法访问」是否同时走特殊渠道（需配置 WEBHOOK_SPECIAL_URL）
    "HEARTBEAT_ENABLED": "1",                # 守护进程定时向统一渠道发心跳（需配置 WEBHOOK_URL）
    "HEARTBEAT_INTERVAL_MIN": "5",           # 心跳间隔（分钟）
    "DRY_RUN": "0",                          # 置 1 等价于 --dry-run
    "DAEMON_START_DELAY_SEC": "15",          # 守护进程启动后首次运行前等待秒数
    "WEB_TCP": "0",                          # 默认不监听任何 TCP 端口，仅通过飞牛统一网关 unix socket（app.sock）访问；置 1 才额外监听 TCP（仅供调试/自建反代）
    "WEB_HOST": "127.0.0.1",                 # 仅 WEB_TCP=1 时生效
    "WEB_PORT": "",                          # 仅 WEB_TCP=1 时生效，留空则用 TRIM_SERVICE_PORT 或 39393
    "WEB_SOCKETS": "",                       # fnOS 桌面网关 unix socket 路径（冒号分隔），留空自动用 app 目录与 var 目录
    "AGENT_API_HOST": "0.0.0.0",             # Agent 监控 API 监听地址（创建有效 Key 后才开始监听）
    "AGENT_API_PORT": "8640",                # Agent 监控 API 监听端口（避开 32768–60999 临时端口段）
}


def parse_env_file(path):
    values = {}
    try:
        with open(path, "r", encoding="utf-8") as fh:
            for raw in fh:
                line = raw.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, _, val = line.partition("=")
                key = key.strip()
                val = val.strip()
                if len(val) >= 2 and val[0] == val[-1] and val[0] in "\"'":
                    val = val[1:-1]
                if key:
                    values[key] = val
    except OSError:
        pass
    return values


class Config(dict):
    @classmethod
    def load(cls, data_dir):
        cfg = cls()
        cfg.data_dir = data_dir
        env_file = os.path.join(data_dir, "epic-claimer.env")
        cfg.env_file = env_file
        for key, val in DEFAULTS.items():
            cfg[key] = val
        for key, val in parse_env_file(env_file).items():
            cfg[key] = val
        for key in DEFAULTS:
            if os.environ.get(key) not in (None, ""):
                cfg[key] = os.environ[key]
        return cfg

    def int(self, key, fallback=0):
        try:
            return int(str(self.get(key, fallback)).strip())
        except (TypeError, ValueError):
            return fallback

    def bool(self, key):
        return str(self.get(key, "")).strip().lower() in ("1", "true", "yes", "on")

    def daily_check_time(self):
        """返回每天状态检查的 (hh, mm)；未配置或非法返回 None。"""
        s = str(self.get("DAILY_CHECK_TIME", DEFAULTS["DAILY_CHECK_TIME"]) or "").strip().replace("：", ":")
        if not s:
            return None
        try:
            hh, mm = s.split(":", 1)
            hh, mm = int(hh), int(mm)
            if 0 <= hh <= 23 and 0 <= mm <= 59:
                return (hh, mm)
        except ValueError:
            pass
        return None

    def run_times(self):
        out = []
        for part in str(self.get("RUN_TIMES", "")).replace("，", ",").split(","):
            part = part.strip()
            if not part:
                continue
            try:
                hh, mm = part.split(":", 1)
                hh, mm = int(hh), int(mm)
                if 0 <= hh <= 23 and 0 <= mm <= 59:
                    out.append((hh, mm))
            except ValueError:
                continue
        return sorted(set(out))


# ---------------------------------------------------------------------------
# 极简 WebSocket 客户端 + CDP（与 jlc-sign/sync_from_chromium.py 同源做法，
# 兼容飞牛 fygo-browser 网关只认 loopback Host 头、ws 地址需要改写的情况）
# ---------------------------------------------------------------------------
_CDP = {"base": "http://127.0.0.1:16002", "host": "127.0.0.1:16002"}


def configure_cdp(cfg):
    base = (cfg.get("CDP_BASE") or DEFAULTS["CDP_BASE"]).strip().rstrip("/")
    u = urlparse(base)
    port = u.port or (443 if u.scheme == "https" else 80)
    host_header = (cfg.get("CDP_HOST_HEADER") or f"127.0.0.1:{port}").strip()
    _CDP["base"] = base
    _CDP["host"] = host_header


def cdp_base():
    return _CDP["base"]


def cdp_host_header():
    return _CDP["host"]


def rewrite_ws_url(ws_url, base=None):
    ws_url = ws_url or ""
    base = base or cdp_base()
    bu = urlparse(base)
    p = urlparse(ws_url)
    scheme = "wss" if bu.scheme == "https" else "ws"
    return f"{scheme}://{bu.netloc}{p.path}" + (("?" + p.query) if p.query else "")


class WS:
    def __init__(self, url, timeout=20, host_header=None):
        u = urlparse(url)
        self.host = u.hostname
        self.port = u.port or (443 if u.scheme == "wss" else 80)
        self.path = u.path + (("?" + u.query) if u.query else "")
        self.sock = socket.create_connection((self.host, self.port), timeout=timeout)
        self.sock.settimeout(timeout)
        self.buf = b""
        key = base64.b64encode(os.urandom(16)).decode()
        host_line = host_header or f"{self.host}:{self.port}"
        req = (
            f"GET {self.path} HTTP/1.1\r\n"
            f"Host: {host_line}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n"
        )
        self.sock.sendall(req.encode())
        while b"\r\n\r\n" not in self.buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise ConnectionError("WebSocket handshake 失败")
            self.buf += chunk
        head, self.buf = self.buf.split(b"\r\n\r\n", 1)
        if b" 101 " not in head.split(b"\r\n")[0]:
            raise ConnectionError("WebSocket 握手被拒: %r" % head[:200])

    def _send_frame(self, opcode, payload=b""):
        mask = os.urandom(4)
        header = bytes([0x80 | opcode])
        n = len(payload)
        if n < 126:
            header += bytes([0x80 | n])
        elif n < 65536:
            header += bytes([0x80 | 126]) + struct.pack("!H", n)
        else:
            header += bytes([0x80 | 127]) + struct.pack("!Q", n)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        self.sock.sendall(header + mask + masked)

    def send(self, text):
        self._send_frame(0x1, text.encode("utf-8"))

    def _recv_exact(self, n):
        while len(self.buf) < n:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise ConnectionError("WebSocket 连接被关闭")
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def recv(self):
        data = b""
        while True:
            b1, b2 = self._recv_exact(2)
            fin = b1 & 0x80
            opcode = b1 & 0x0F
            masked = b2 & 0x80
            ln = b2 & 0x7F
            if ln == 126:
                ln = struct.unpack("!H", self._recv_exact(2))[0]
            elif ln == 127:
                ln = struct.unpack("!Q", self._recv_exact(8))[0]
            mask = self._recv_exact(4) if masked else None
            payload = self._recv_exact(ln) if ln else b""
            if mask:
                payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
            if opcode == 0x9:      # ping -> pong
                self._send_frame(0xA, payload)
                continue
            if opcode == 0x8:      # close
                raise ConnectionError("WebSocket 被对端关闭")
            if opcode == 0xA:      # pong
                continue
            data += payload
            if fin:
                return data.decode("utf-8", "replace")

    def close(self):
        try:
            self._send_frame(0x8, b"")
        except Exception:
            pass
        try:
            self.sock.close()
        except Exception:
            pass


class CDP:
    def __init__(self, ws_url, timeout=30):
        self.ws = WS(rewrite_ws_url(ws_url), host_header=cdp_host_header(), timeout=timeout)
        self.id = 0

    def call(self, method, params=None, timeout=30):
        self.id += 1
        mid = self.id
        self.ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
        deadline = time.time() + timeout
        while time.time() < deadline:
            msg = json.loads(self.ws.recv())
            if msg.get("id") == mid:
                if "error" in msg:
                    raise RuntimeError(f"CDP {method} 错误: {msg['error']}")
                return msg.get("result") or {}
            # 其他消息（事件 / 其他 id）忽略
        raise TimeoutError(f"CDP {method} 超时")

    def close(self):
        self.ws.close()


def cdp_http_json(path, method="GET", timeout=10):
    base = cdp_base()
    req = Request(base + path, headers={"Host": cdp_host_header()}, method=method)
    with _LOCAL_OPENER.open(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", "replace")
    return json.loads(raw)


def cdp_http_text(path, method="GET", timeout=10):
    """部分 CDP HTTP 端点返回纯文本（如 /json/close 返回 “Target is closing”）。"""
    base = cdp_base()
    req = Request(base + path, headers={"Host": cdp_host_header()}, method=method)
    with _LOCAL_OPENER.open(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", "replace")


def cdp_version(timeout=6):
    return cdp_http_json("/json/version", timeout=timeout)


def cdp_list_targets(timeout=10):
    return cdp_http_json("/json/list", timeout=timeout)


def is_cdp_error_page(targets):
    """fygo-browser 网关在浏览器未运行时可能返回某种错误 JSON/占位目标。"""
    return not isinstance(targets, list)


def cdp_new_tab(url="about:blank"):
    """新建标签页；Chrome 的 /json/new 要求 PUT。"""
    return cdp_http_json("/json/new?" + quote(url, safe=""), method="PUT", timeout=15)


def cdp_close_tab(tab_id, log=None):
    """只关闭本程序新建的临时标签；若它是最后一个 page 标签则保留（否则 Chromium 会退出）。"""
    if not tab_id:
        return
    try:
        targets = cdp_list_targets()
        others = [t for t in targets if t.get("type") == "page" and t.get("id") != tab_id]
        if not others:
            if log:
                log("临时标签是浏览器里最后一个标签，保留不关（避免 Chrome 退出）")
            return
        cdp_http_text(f"/json/close/{tab_id}", timeout=10)
    except Exception as exc:  # noqa: BLE001
        if log:
            log(f"关闭临时标签失败（忽略）: {exc}", "WARN")


# ---------------------------------------------------------------------------
# 页面操作封装
# ---------------------------------------------------------------------------
JS_SNAPSHOT = r"""
(function(){
  var b=document.body;
  var text=b?(b.innerText||''):'';
  var shadows=[];
  var all=b?b.querySelectorAll('*'):[];
  for(var i=0;i<all.length;i++){
    var el=all[i];
    if(el.shadowRoot){
      var st=(el.shadowRoot.textContent||'').replace(/\s+/g,' ').trim();
      if(st) shadows.push(st);
    }
  }
  // 可见 iframe 的 src / title（hCaptcha、Cloudflare 验证等跨域 iframe 的文本读不到）
  var iframes=[];
  var seenFrames=[];
  function collectFrames(root){
    if(!root) return;
    var list=root.querySelectorAll('*');
    for(var j=0;j<list.length;j++){
      var f=list[j];
      if(f.tagName==='IFRAME' && seenFrames.indexOf(f)<0){
        seenFrames.push(f);
        var r=f.getBoundingClientRect();
        var cs=getComputedStyle(f);
        if(r.width>40 && r.height>40 && cs.display!=='none' && cs.visibility!=='hidden' && parseFloat(cs.opacity||'1')>0.05){
          iframes.push({
            src:String(f.getAttribute('src')||'').slice(0,300),
            title:String(f.getAttribute('title')||f.getAttribute('aria-label')||'').slice(0,120),
            w:Math.round(r.width), h:Math.round(r.height)
          });
        }
      }
      if(f.shadowRoot) collectFrames(f.shadowRoot);
    }
  }
  collectFrames(document);
  if(shadows.length){ text=(text+'\n'+shadows.join('\n')).slice(0,8000); }
  else { text=text.slice(0,8000); }
  return JSON.stringify({href:location.href,title:document.title||'',readyState:document.readyState,text:text,iframes:iframes.slice(0,12)});
})()
"""

JS_FIND_CLICKABLE = r"""
(function(labels){
  function visible(el){
    var r=el.getBoundingClientRect();
    if(r.width<=2||r.height<=2) return false;
    var s=getComputedStyle(el);
    return s.visibility!=='hidden' && s.display!=='none' && parseFloat(s.opacity||'1')>0.05;
  }
  function allElements(root){
    var out=[];
    function walk(r){
      var list=r.querySelectorAll('*');
      for(var i=0;i<list.length;i++){
        var el=list[i];
        out.push(el);
        if(el.shadowRoot) walk(el.shadowRoot);
      }
    }
    walk(root);
    return out;
  }
  var sel='button, a, [role="button"], input[type="submit"], input[type="button"], [class*="payment-btn"], [class*="confirm-button"], [class*="order-btn"], [data-testid*="purchase"], [data-testid*="order"], [data-testid*="checkout"]';
  var all=allElements(document);
  var items=[];
  for(var i=0;i<all.length;i++){
    var el=all[i];
    var matches=false;
    try{ matches=el.matches(sel); }catch(e){ matches=false; }
    if(!matches) continue;
    if(!visible(el)) continue;
    var t=(el.innerText||el.value||el.getAttribute('aria-label')||'').replace(/\s+/g,' ').trim();
    if(!t||t.length>80) continue;
    var dis=!!el.disabled || el.getAttribute('aria-disabled')==='true';
    items.push({el:el,t:t,tl:t.toLowerCase(),disabled:dis});
  }
  function makeHit(it){
    it.el.scrollIntoView({block:'center',inline:'center'});
    var r=it.el.getBoundingClientRect();
    if(r.width<=2||r.height<=2) return null;
    return JSON.stringify({ok:true,text:it.t,x:r.left+r.width/2,y:r.top+r.height/2,disabled:it.disabled,tag:(it.el.tagName||'').toLowerCase()});
  }
  for(var li=0;li<labels.length;li++){
    var l=String(labels[li]).toLowerCase();
    var disabledHit=null;
    for(var j=0;j<items.length;j++){
      var it=items[j];
      var hit=(it.tl===l)||(it.tl.indexOf(l)===0)||(l.length>=5&&it.tl.indexOf(l)>=0);
      if(!hit) continue;
      if(it.disabled){ if(!disabledHit) disabledHit=it; continue; }
      var h=makeHit(it);
      if(h) return h;
    }
    if(disabledHit){ var hd=makeHit(disabledHit); if(hd) return hd; }
  }
  return JSON.stringify({ok:false});
})(__LABELS__)
"""

JS_FIND_CHECKBOX = r"""
(function(){
  function all(root){
    var out=[];
    function walk(r){
      var list=r.querySelectorAll('*');
      for(var i=0;i<list.length;i++){
        var el=list[i]; out.push(el);
        if(el.shadowRoot) walk(el.shadowRoot);
      }
    }
    walk(root);
    return out;
  }
  var list=[].slice.call(document.querySelectorAll('input[type="checkbox"], #agree'));
  var every=all(document);
  for(var k=0;k<every.length;k++){
    if(every[k].tagName==='INPUT' && every[k].type==='checkbox' && list.indexOf(every[k])<0) list.push(every[k]);
  }
  for(var i=0;i<list.length;i++){
    var el=list[i];
    if(el.checked) continue;
    var r=el.getBoundingClientRect();
    if(r.width<=2||r.height<=2) continue;
    var s=getComputedStyle(el);
    if(s.visibility==='hidden'||s.display==='none') continue;
    return JSON.stringify({ok:true,x:r.left+r.width/2,y:r.top+r.height/2});
  }
  return JSON.stringify({ok:false});
})()
"""

JS_DIAGNOSE = r"""
(function(){
  function visible(el){
    var r=el.getBoundingClientRect();
    if(r.width<=2||r.height<=2) return false;
    var s=getComputedStyle(el);
    return s.visibility!=='hidden' && s.display!=='none';
  }
  var controls=[], iframes=[], shadows=0;
  var sel='button, a, [role="button"], input, [class*="payment"], [class*="order"], [class*="confirm"], [class*="checkout"], [data-testid]';
  function walk(root){
    var list=root.querySelectorAll('*');
    for(var i=0;i<list.length;i++){
      var el=list[i];
      if(el.shadowRoot){ shadows++; walk(el.shadowRoot); }
      var r=el.getBoundingClientRect();
      if(el.tagName==='IFRAME' && visible(el)){
        iframes.push({src:(el.getAttribute('src')||'').slice(0,160),w:Math.round(r.width),h:Math.round(r.height)});
      }
      var m=false;
      try{ m=el.matches(sel); }catch(e){}
      if(!m || !visible(el)) continue;
      var t=(el.innerText||el.value||el.getAttribute('aria-label')||el.getAttribute('placeholder')||'').replace(/\s+/g,' ').trim();
      if(!t || t.length>80) continue;
      if(controls.length>=45) continue;
      controls.push({tag:el.tagName.toLowerCase(),text:t,disabled:!!el.disabled||el.getAttribute('aria-disabled')==='true',
        testid:(el.getAttribute('data-testid')||'').slice(0,40),cls:(typeof el.className==='string'?el.className:'').slice(0,60),
        x:Math.round(r.left+r.width/2),y:Math.round(r.top+r.height/2)});
    }
  }
  walk(document);
  return JSON.stringify({
    href:location.href,title:document.title||'',readyState:document.readyState,lang:document.documentElement.lang||'',
    bodyTextLen:document.body?(document.body.innerText||'').length:0,shadowHosts:shadows,
    controls:controls,iframes:iframes.slice(0,8)
  });
})()
"""

JS_ERROR_TEXT = r"""
(function(){
  var sels=['[class*="payment__error"]','[class*="payment-error"]','[class*="error-message"]','[role="alert"]','[class*="alert--error"]','[data-testid*="error"]'];
  var out=[];
  for(var i=0;i<sels.length;i++){
    var nodes=document.querySelectorAll(sels[i]);
    for(var j=0;j<nodes.length;j++){
      var t=(nodes[j].innerText||'').replace(/\s+/g,' ').trim();
      if(t && t.length<=300 && out.indexOf(t)<0) out.push(t);
    }
  }
  return out.slice(0,4).join(' | ');
})()
"""


class Page:
    def __init__(self, tab, log):
        self.tab = tab or {}
        self.tab_id = self.tab.get("id")
        self.log = log
        self.cdp = CDP(self.tab.get("webSocketDebuggerUrl"))

    def close(self):
        try:
            self.cdp.close()
        except Exception:
            pass

    def eval_js(self, expr, timeout=20, await_promise=False):
        r = self.cdp.call(
            "Runtime.evaluate",
            {"expression": expr, "returnByValue": True, "awaitPromise": await_promise},
            timeout=timeout,
        )
        if r.get("exceptionDetails"):
            raise RuntimeError(f"页面脚本异常: {truncate(json.dumps(r['exceptionDetails'], ensure_ascii=False), 300)}")
        return (r.get("result") or {}).get("value")

    def snapshot(self):
        raw = self.eval_js(JS_SNAPSHOT)
        try:
            return json.loads(raw or "{}")
        except ValueError:
            return {"href": "", "title": "", "readyState": "", "text": ""}

    def screenshot(self, path):
        """用 CDP Page.captureScreenshot 保存当前页面的 PNG 截图（失败截图用于后续优化）。返回保存路径或 None。"""
        try:
            r = self.cdp.call("Page.captureScreenshot", {"format": "png", "fromSurface": True}, timeout=20)
            data = (r or {}).get("data") or ""
            if not data:
                self.log("失败截图为空（页面可能没有可绘制内容）", "WARN")
                return None
            raw = base64.b64decode(data)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as fh:
                fh.write(raw)
            return path
        except Exception as exc:  # noqa: BLE001
            self.log(f"保存失败截图失败（忽略）: {exc}", "WARN")
            return None

    def goto(self, url, timeout=30):
        self.cdp.call("Page.enable", timeout=10)
        try:
            self.cdp.call("Page.navigate", {"url": url}, timeout=15)
        except Exception as exc:  # noqa: BLE001
            self.log(f"Page.navigate 异常（继续轮询）: {exc}", "WARN")
        deadline = time.time() + timeout
        started = time.time()
        snap = {}
        while time.time() < deadline:
            time.sleep(0.8)
            try:
                snap = self.snapshot()
            except Exception as exc:  # noqa: BLE001
                snap = {"href": "", "title": "", "readyState": "", "text": "", "error": str(exc)}
                continue
            if (
                snap.get("readyState") == "complete"
                and snap.get("href")
                and snap.get("href") != "about:blank"
                and time.time() - started >= 1.5
            ):
                return snap
        return snap

    def click_at(self, x, y):
        for ev in ("mouseMoved", "mousePressed", "mouseReleased"):
            params = {"type": ev, "x": float(x), "y": float(y), "button": "left", "clickCount": 1}
            self.cdp.call("Input.dispatchMouseEvent", params, timeout=15)
            time.sleep(0.06)

    def find_clickable(self, labels):
        expr = JS_FIND_CLICKABLE.replace("__LABELS__", json.dumps(labels, ensure_ascii=False))
        raw = self.eval_js(expr)
        try:
            return json.loads(raw or "{}")
        except ValueError:
            return {"ok": False}

    def find_unchecked_checkbox(self):
        try:
            return json.loads(self.eval_js(JS_FIND_CHECKBOX) or "{}")
        except Exception:  # noqa: BLE001
            return {"ok": False}

    def error_text(self):
        try:
            return (self.eval_js(JS_ERROR_TEXT) or "").strip()
        except Exception:  # noqa: BLE001
            return ""

    def diagnose(self):
        """收集页面诊断信息（可见控件、iframe、shadow DOM 数量等），写入失败快照便于定位页面改版。"""
        try:
            return json.loads(self.eval_js(JS_DIAGNOSE) or "{}")
        except Exception as exc:  # noqa: BLE001
            return {"error": str(exc)}


# ---------------------------------------------------------------------------
# Epic 免费游戏列表
# ---------------------------------------------------------------------------
def http_get_json(url, timeout=25, ua="Mozilla/5.0 (compatible; epic-claimer/%s)" % APP_VERSION):
    req = Request(url, headers={"User-Agent": ua, "Accept": "application/json"})
    with _HTTP_OPENER.open(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", "replace")
    return json.loads(raw)


def fetch_free_games(cfg, timeout=25):
    sep = "&" if "?" in FREE_GAMES_API else "?"
    url = (
        FREE_GAMES_API
        + sep
        + "locale=" + quote(str(cfg.get("LOCALE", "zh-CN")))
        + "&country=" + quote(str(cfg.get("COUNTRY", "CN")))
        + "&allowCountries=" + quote(str(cfg.get("COUNTRY", "CN")))
    )
    return http_get_json(url, timeout=timeout)


def _extract_window(groups):
    """从 promotionalOffers（二维分组）里提取所有 discountPercentage==0 的时间窗口。"""
    windows = []
    for group in groups or []:
        for p in (group or {}).get("promotionalOffers") or []:
            ds = p.get("discountSetting") or {}
            if ds.get("discountPercentage") != 0:
                continue
            s, e = parse_iso(p.get("startDate")), parse_iso(p.get("endDate"))
            if s and e:
                windows.append((s, e))
    return windows


def _pick_image(el):
    for img in el.get("keyImages") or []:
        if img.get("url"):
            return img["url"]
    return ""


def parse_free_games(payload, now=None):
    """解析 freeGamesPromotions 响应，返回 {"current": [...], "upcoming": [...]}。"""
    now = now or now_local()
    out = {"current": [], "upcoming": []}
    try:
        elements = payload["data"]["Catalog"]["searchStore"]["elements"]
    except (KeyError, TypeError):
        return out
    seen = set()
    for el in elements or []:
        if not isinstance(el, dict):
            continue
        offer_id = (el.get("id") or "").strip()
        namespace = (el.get("namespace") or "").strip()
        title = (el.get("title") or "").strip()
        if not offer_id or not namespace or offer_id in seen:
            continue
        price = ((el.get("price") or {}).get("totalPrice") or {})
        if price.get("discountPrice") not in (0, "0"):
            continue
        promos = el.get("promotions") or {}
        cur_win, up_win = None, None
        for s, e in _extract_window(promos.get("promotionalOffers")):
            if s <= now < e:
                cur_win = (s, e)
                break
        for s, e in _extract_window(promos.get("upcomingPromotionalOffers")):
            if s > now:
                up_win = (s, e)
                break
        # 某些条目把「即将开始」放在 promotionalOffers 且 startDate > now
        if cur_win is None and up_win is None:
            for s, e in _extract_window(promos.get("promotionalOffers")):
                if s > now:
                    up_win = (s, e)
                    break
        if cur_win is None and up_win is None:
            continue
        slug = el.get("productSlug") or el.get("urlSlug") or ""
        if isinstance(slug, list):
            slug = ""
        base = {
            "offer_id": offer_id,
            "namespace": namespace,
            "title": title or offer_id,
            "slug": slug,
            "description": el.get("description") or "",
            "image": _pick_image(el),
        }
        if cur_win is not None:
            item = dict(base)
            item["start"] = iso_local(cur_win[0].astimezone())
            item["end"] = iso_local(cur_win[1].astimezone())
            item["end_epoch"] = cur_win[1].timestamp()
            out["current"].append(item)
            seen.add(offer_id)
        elif up_win is not None and offer_id not in seen:
            item = dict(base)
            item["start"] = iso_local(up_win[0].astimezone())
            item["end"] = iso_local(up_win[1].astimezone())
            item["start_epoch"] = up_win[0].timestamp()
            item["end_epoch"] = up_win[1].timestamp()
            out["upcoming"].append(item)
    out["current"].sort(key=lambda g: (g.get("end_epoch", 0), g["title"]))
    out["upcoming"].sort(key=lambda g: (g.get("start_epoch", 0), g["title"]))
    return out


def purchase_url(game):
    return PURCHASE_URL_TEMPLATE.format(namespace=game["namespace"], offer_id=game["offer_id"])


# ---------------------------------------------------------------------------
# 页面状态判断
# ---------------------------------------------------------------------------
def page_flags(snap):
    text = (snap or {}).get("text") or ""
    href = (snap or {}).get("href") or ""
    low = text.lower()
    href_low = href.lower()
    frame_parts = []
    for f in (snap or {}).get("iframes") or []:
        if isinstance(f, dict):
            frame_parts.append(str(f.get("src") or "") + " " + str(f.get("title") or ""))
        elif isinstance(f, str):
            frame_parts.append(f)
    frame_low = " ".join(frame_parts).lower()
    return {
        "href": href,
        "text": text,
        "not_logged_in": any(m in href_low for m in LOGIN_MARKERS),
        "security_check": any(m in low or m in href_low for m in SECURITY_CHECK_MARKERS)
                          or any(m in frame_low for m in SECURITY_FRAME_MARKERS),
        "already_owned": any(m in low for m in ALREADY_OWNED_MARKERS),
        "unavailable": any(m in low for m in UNAVAILABLE_MARKERS),
        "captcha": any(m in low for m in CAPTCHA_MARKERS) or any(m in frame_low for m in CAPTCHA_FRAME_MARKERS),
        "captcha_frame": any(m in frame_low for m in CAPTCHA_FRAME_MARKERS),
        "success": any(m in low for m in SUCCESS_MARKERS) or any(m in href_low for m in SUCCESS_URL_MARKERS),
    }


def check_login(page, cfg, log):
    """打开 Epic 账号页判断登录态：已登录会停留在 /account/personal，未登录会跳到 /id/login。"""
    timeout = max(10, cfg.int("PAGE_TIMEOUT", 45))
    snap = page.goto(EPIC_ACCOUNT_URL, timeout=timeout)
    deadline = time.time() + timeout
    while True:
        flags = page_flags(snap)
        if flags["not_logged_in"]:
            return "not_logged_in", "未登录（跳转到 Epic 登录页）"
        if flags["security_check"]:
            return "security_check", "被 Epic / Cloudflare 安全验证拦截"
        if (
            snap.get("readyState") == "complete"
            and "/account" in flags["href"]
            and len(flags["text"]) > 30
            and not flags["not_logged_in"]
        ):
            return "logged_in", "已登录"
        if time.time() >= deadline:
            break
        time.sleep(1.2)
        try:
            snap = page.snapshot()
        except Exception:  # noqa: BLE001
            pass
    if "/id/login" in (snap.get("href") or ""):
        return "not_logged_in", "未登录（跳转到 Epic 登录页）"
    return "unknown", f"无法确认登录态（当前页面 {snap.get('href') or '未知'}）"


# ---------------------------------------------------------------------------
# 浏览器登录态探测 + Epic 账号库（订单历史）缓存核对
# ---------------------------------------------------------------------------
LOGIN_HINTS = {
    "logged_in": "Chrome 浏览器里的 Epic 已登录，可以核对账号库并领取免费游戏。",
    "not_logged_in": "需要先在飞牛「Chrome 浏览器」里登录 Epic 账号；登录验证过不去时，可从 Ego / Edge 导入 Cookie。",
    "security_check": "Epic / Cloudflare 弹出了安全验证。请在「Chrome 浏览器」窗口里手动完成验证，确认能看到账号页后再点「重新检测登录状态」。",
    "unreachable": "连不上飞牛「Chrome 浏览器」CDP。请确认应用中心里的 Chrome 浏览器正在运行，并保留至少一个未关闭的标签页。",
    "unknown": "无法确认 Epic 登录态（账号页打开超时或改版）。请先在「Chrome 浏览器」里打开 https://www.epicgames.com/account/personal 看是否正常，再点「重新检测登录状态」。",
}
LIBRARY_FILE_NAME = "library.json"
# 订单历史接口分页读取上限（每页约 10 单）；账号较老时 30 页远远不够，导致更早的领取记录查不到
LIBRARY_MAX_PAGES = 300
LIBRARY_SYNC_BUDGET_MS = 120000  # 单次同步最多在浏览器内读取 120 秒，避免卡住页面探测
LIBRARY_LOCK = threading.RLock()

# ---------------------------------------------------------------------------
# Epic 每周赠送历史 / 美区原价快照（由 scripts/build-giveaway-catalog.py 生成）
# ---------------------------------------------------------------------------
GIVEAWAY_CATALOG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "epic-giveaways.json")
GIVEAWAY_RUNTIME_FILE_NAME = "epic-giveaways.json"
# 运行时更新后的赠送目录放在数据目录，避免修改只读的应用包；不存在时自动回退到内置离线快照
_GIVEAWAY_CATALOG_RUNTIME = {"path": ""}
_GIVEAWAY_CATALOG_CACHE = {"path": "", "mtime": 0.0, "data": None}
# 赠送记录上游镜像（按顺序回退）：gh-proxy 优先，jsDelivr CDN 次之，最后直连 GitHub
GIVEAWAY_HISTORY_URLS = (
    "https://v4.gh-proxy.org/https://raw.githubusercontent.com/josephmate/EpicFreeGamesList/main/epic_free_games.json",
    "https://gh-proxy.com/https://raw.githubusercontent.com/josephmate/EpicFreeGamesList/main/epic_free_games.json",
    "https://cdn.jsdelivr.net/gh/josephmate/EpicFreeGamesList@main/epic_free_games.json",
    "https://raw.githubusercontent.com/josephmate/EpicFreeGamesList/main/epic_free_games.json",
)
GIVEAWAY_GRAPHQL_URL = "https://launcher.store.epicgames.com/graphql"
GIVEAWAY_SEARCH_QUERY = (
    "query searchStoreQuery($keywords:String!,$country:String!,$locale:String!){"
    " Catalog { searchStore(keywords:$keywords,country:$country,locale:$locale){"
    " elements { title id namespace price(country:$country){ totalPrice { originalPrice discountPrice currencyCode } } }"
    " } } }"
)
GIVEAWAY_MIN_UPSTREAM_GAMES = 20  # 上游有效 PC 记录少于此数视为同步异常，回退下一来源 / 本地目录
_GIVEAWAY_PRICE_CACHE = {}
_EDITION_SUFFIXES = (
    "standard edition", "complete edition", "deluxe edition", "definitive edition",
    "ultimate edition", "gold edition", "premium edition", "enhanced edition",
    "game of the year edition", "digital deluxe edition", "special edition",
    "next stop", "next level edition", "sunset edition", "starter edition",
    "the complete edition", "anniversary edition", "remastered",
)


def normalize_game_title(text):
    """标题归一化：去商标符号/变音符，小写，& → and，非字母数字 → 空格。"""
    s = str(text or "")
    for ch in ("\u2122", "\u00ae", "\u00a9"):
        s = s.replace(ch, "")
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    s = s.lower().replace("&", " and ")
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def base_game_title(text):
    """去掉常见版本后缀后的标题（用于「标准版 / 豪华版 / 终极版」等标题对齐）。"""
    n = normalize_game_title(text)
    changed = True
    while changed:
        changed = False
        for suf in _EDITION_SUFFIXES:
            if n.endswith(" " + suf) and len(n) > len(suf) + 3:
                n = n[: -(len(suf) + 1)].strip()
                changed = True
    return n


def _empty_catalog():
    return {
        "games": [], "by_offer": {}, "by_title": {}, "by_base": {},
        "count": 0, "priced_count": 0, "updated_at": "", "currency": "USD",
    }


def giveaway_runtime_path(data_dir):
    """运行时赠送目录路径（数据目录下的 epic-giveaways.json）。"""
    return os.path.join(data_dir, GIVEAWAY_RUNTIME_FILE_NAME) if data_dir else ""


def set_giveaway_catalog_runtime_path(data_dir):
    """让 get_giveaway_catalog() 优先读取数据目录里的运行时更新目录，不存在时回退内置快照。"""
    _GIVEAWAY_CATALOG_RUNTIME["path"] = giveaway_runtime_path(data_dir)


def current_giveaway_catalog_path():
    rp = _GIVEAWAY_CATALOG_RUNTIME.get("path")
    if rp and os.path.isfile(rp):
        return rp
    return GIVEAWAY_CATALOG_FILE


def get_giveaway_catalog(path=None):
    """加载并缓存赠送历史目录（按文件 mtime 失效）；文件缺失时返回空目录，不影响核心领取。"""
    path = path or current_giveaway_catalog_path()
    cache = _GIVEAWAY_CATALOG_CACHE
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        if cache.get("path") == path and cache.get("data") is not None:
            return cache["data"]
        return _empty_catalog()
    if cache.get("path") == path and cache.get("mtime") == mtime and cache.get("data") is not None:
        return cache["data"]
    catalog = _empty_catalog()
    try:
        with open(path, "r", encoding="utf-8") as fh:
            raw = json.load(fh)
        games = raw.get("games") if isinstance(raw, dict) else []
        if not isinstance(games, list):
            games = []
        out_games = []
        for g in games:
            if not isinstance(g, dict):
                continue
            entry = dict(g)
            entry["title"] = str(entry.get("title") or "").strip()
            entry["key"] = str(entry.get("key") or normalize_game_title(entry["title"]))
            entry["epic_ids"] = [str(x) for x in (entry.get("epic_ids") or []) if x]
            entry["price_id"] = str(entry.get("price_id") or "")
            try:
                entry["price"] = max(0, int(entry.get("price") or 0))
            except (TypeError, ValueError):
                entry["price"] = 0
            entry["currency"] = str(entry.get("currency") or "USD")
            out_games.append(entry)
            for oid in catalog_entry_ids(entry):
                catalog["by_offer"].setdefault(oid, entry)
            titles = [entry["title"]] + [str(t) for t in (entry.get("titles") or []) if t]
            for t in titles:
                tn = normalize_game_title(t)
                if tn:
                    catalog["by_title"].setdefault(tn, entry)
                    bn = base_game_title(t)
                    if bn and bn not in catalog["by_base"]:
                        catalog["by_base"][bn] = entry
        catalog["games"] = out_games
        catalog["count"] = len(out_games)
        catalog["priced_count"] = sum(1 for g in out_games if g.get("price"))
        catalog["updated_at"] = str(raw.get("updated_at") or "") if isinstance(raw, dict) else ""
        catalog["currency"] = str(raw.get("currency") or "USD") if isinstance(raw, dict) else "USD"
    except (OSError, ValueError):
        return _empty_catalog()
    _GIVEAWAY_CATALOG_CACHE.update({"path": path, "mtime": mtime, "data": catalog})
    return catalog


def catalog_entry_ids(entry):
    if not entry:
        return set()
    out = set(str(x) for x in (entry.get("epic_ids") or []) if x)
    if entry.get("price_id"):
        out.add(str(entry["price_id"]))
    return out


def catalog_lookup(catalog, offer_id="", title=""):
    """按 offerId → 归一化标题 → 去版本后缀标题的顺序，在赠送历史目录里找游戏。"""
    if not catalog:
        return None
    oid = str(offer_id or "").strip()
    if oid and oid in (catalog.get("by_offer") or {}):
        return catalog["by_offer"][oid]
    tn = normalize_game_title(title)
    if tn and tn in (catalog.get("by_title") or {}):
        return catalog["by_title"][tn]
    bn = base_game_title(title)
    if bn and bn in (catalog.get("by_base") or {}):
        return catalog["by_base"][bn]
    return None


def login_hint(state_name):
    return LOGIN_HINTS.get(state_name or "unknown", LOGIN_HINTS["unknown"])


def default_login_view(state_name="unknown", detail="", checked_at="", **extra):
    out = {
        "state": state_name,
        "detail": detail,
        "hint": login_hint(state_name),
        "url": "",
        "title": "",
        "checked_at": checked_at,
        "elapsed_s": 0,
        "browser": "",
    }
    out.update(extra)
    return out


def library_path(cfg):
    return os.path.join(cfg.data_dir, LIBRARY_FILE_NAME)


def empty_library():
    return {
        "version": 2,
        "synced_at": "",
        "synced_ts": 0,
        "last_attempt_at": "",
        "source": "epic_account_orders",
        "pages": 0,
        "count": 0,
        "truncated": False,
        "next_page_token": "",
        "offers": {},
        "namespaces": {},
        "titles": {},
        "base_titles": {},
        "last_error": "",
        "login_state": "",
    }


def load_library(cfg):
    data = empty_library()
    try:
        with open(library_path(cfg), "r", encoding="utf-8") as fh:
            raw = json.load(fh)
        if isinstance(raw, dict):
            data.update(raw)
            for key in ("offers", "namespaces", "titles", "base_titles"):
                if not isinstance(data.get(key), dict):
                    data[key] = {}
            try:
                data["version"] = int(data.get("version") or 1)
            except (TypeError, ValueError):
                data["version"] = 1
    except (OSError, ValueError):
        pass
    return data


def save_library(cfg, data):
    with LIBRARY_LOCK:
        try:
            os.makedirs(os.path.dirname(library_path(cfg)), exist_ok=True)
            tmp = library_path(cfg) + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(data, fh, ensure_ascii=False, indent=1)
            os.replace(tmp, library_path(cfg))
        except OSError:
            pass


def _item_obtained_ts(it):
    """订单条目的入库时间（秒）。兼容 obtained_ts / createdAtMillis / createdAt。"""
    for key in ("obtained_ts", "created_ts", "created_at_millis", "createdAtMillis"):
        try:
            val = float(it.get(key) or 0)
        except (TypeError, ValueError):
            val = 0.0
        if val > 0:
            return val / 1000.0 if val > 1e11 else val
    raw = it.get("obtained_at") or it.get("createdAt") or it.get("created_at") or ""
    if raw:
        try:
            return datetime.fromisoformat(str(raw).replace("Z", "+00:00")).timestamp()
        except ValueError:
            return 0.0
    return 0.0


def _library_rebuild_indexes(data):
    titles, base_titles = {}, {}
    for oid, meta in (data.get("offers") or {}).items():
        if not isinstance(meta, dict):
            continue
        title = str(meta.get("title") or "").strip()
        if not title:
            continue
        tn = normalize_game_title(title)
        if tn:
            titles.setdefault(tn, {"offer_id": oid, "title": title, "obtained_ts": meta.get("obtained_ts") or 0})
        bn = base_game_title(title)
        if bn:
            base_titles.setdefault(bn, {"offer_id": oid, "title": title, "obtained_ts": meta.get("obtained_ts") or 0})
    data["titles"] = titles
    data["base_titles"] = base_titles
    return data


def _library_add_offer(data, oid, ns, title, obtained_ts=0.0, source=""):
    """把一条订单写入 library 缓存（同一 offerId 多次入库保留最早时间）。"""
    oid = str(oid or "").strip()
    ns = str(ns or "").strip()
    title = str(title or "").strip()
    if not oid and not ns:
        return False
    old = (data.get("offers") or {}).get(oid) if oid else None
    old_ts = float(old.get("obtained_ts") or 0) if isinstance(old, dict) else 0.0
    ts = float(obtained_ts or 0)
    if old is not None:
        if not title:
            title = str(old.get("title") or "")
        if ts > 0 and (old_ts <= 0 or ts < old_ts):
            old_ts = ts
        else:
            ts = old_ts
    meta = {"namespace": ns, "title": title, "obtained_ts": ts}
    if ts > 0:
        meta["obtained_at"] = iso_local(datetime.fromtimestamp(ts))
    if source and old is None:
        meta["source"] = source
    if oid:
        data.setdefault("offers", {})[oid] = meta
    if ns:
        data.setdefault("namespaces", {})[ns] = {"offer_id": oid, "title": title}
    return True


def build_library_from_items(items, pages=0, now_ts=None, login_state="logged_in", truncated=False, next_page_token=""):
    now_ts = now_ts or time.time()
    data = empty_library()
    for it in items or []:
        if not isinstance(it, dict):
            continue
        oid = str(it.get("offer_id") or "").strip()
        ns = str(it.get("namespace") or "").strip()
        title = str(it.get("title") or "").strip()
        if not oid and not ns:
            continue
        _library_add_offer(data, oid, ns, title, _item_obtained_ts(it))
    _library_rebuild_indexes(data)
    data.update({
        "synced_at": iso_local(),
        "synced_ts": now_ts,
        "last_attempt_at": iso_local(),
        "source": "epic_account_orders",
        "pages": int(pages or 0),
        "count": len(data["offers"]),
        "truncated": bool(truncated),
        "next_page_token": truncate(str(next_page_token or ""), 512),
        "last_error": "",
        "login_state": login_state or "logged_in",
    })
    return data


def save_library_snapshot(cfg, items, pages=0, now_ts=None, login_state="logged_in", truncated=False, next_page_token=""):
    data = build_library_from_items(items, pages=pages, now_ts=now_ts, login_state=login_state,
                                    truncated=truncated, next_page_token=next_page_token)
    with LIBRARY_LOCK:
        save_library(cfg, data)
    return data


def record_library_error(cfg, message):
    with LIBRARY_LOCK:
        data = load_library(cfg)
        data["last_error"] = truncate(str(message or "读取 Epic 账号库失败"), 240)
        data["last_attempt_at"] = iso_local()
        save_library(cfg, data)
    return data


def mark_library_owned(cfg, game, title="", source="app_claim", now_ts=None):
    """领取成功后增量写入账号库缓存，避免为了确认刚领取的游戏再探测一次订单历史。"""
    oid = str((game or {}).get("offer_id") or "").strip()
    ns = str((game or {}).get("namespace") or "").strip()
    if not oid and not ns:
        return None
    title = title or (game or {}).get("title") or ""
    with LIBRARY_LOCK:
        data = load_library(cfg)
        changed = False
        if oid and oid not in data.get("offers", {}):
            _library_add_offer(data, oid, ns, title, float(now_ts or time.time()), source=source)
            changed = True
        if ns and ns not in data.get("namespaces", {}):
            data.setdefault("namespaces", {})[ns] = {"offer_id": oid, "title": title}
            changed = True
        if changed:
            _library_rebuild_indexes(data)
            data["count"] = max(int(data.get("count") or 0), len(data.get("offers") or {}))
            data["last_marked_at"] = iso_local()
            save_library(cfg, data)
    return data


def library_stale(cfg, library=None, now_ts=None):
    ttl_hours = max(0, cfg.int("LIBRARY_CACHE_HOURS", 6))
    if ttl_hours <= 0:
        return True
    library = library if library is not None else load_library(cfg)
    try:
        version = int(library.get("version") or 1)
    except (TypeError, ValueError):
        version = 1
    if version < 2:
        # v1 快照没有入库时间，升级后自动重新同步一次
        return True
    synced_ts = float(library.get("synced_ts") or 0)
    if synced_ts <= 0:
        return True
    return (now_ts or time.time()) - synced_ts >= ttl_hours * 3600


def library_has(library, game, catalog=None):
    """判断游戏是否已在 Epic 账号库：先精确匹配 offerId/namespace，再用赠送目录的别名 offerId 与标题兜底。"""
    if not library or not isinstance(game, dict):
        return False
    oid = str(game.get("offer_id") or "").strip()
    ns = str(game.get("namespace") or "").strip()
    offers = library.get("offers") or {}
    namespaces = library.get("namespaces") or {}
    if (oid and oid in offers) or (ns and ns in namespaces):
        return True
    catalog = catalog if catalog is not None else get_giveaway_catalog()
    entry = catalog_lookup(catalog, oid, game.get("title") or "")
    if entry and (catalog_entry_ids(entry) & set(offers)):
        # 免费活动的 offerId / namespace 与订单历史里记录的「游戏本体」offerId 往往不同（例如神秘游戏），
        # 通过赠送目录里同一游戏的本体 price_id / 历史活动 offerId 做别名匹配
        return True
    title = game.get("title") or (entry or {}).get("title") or ""
    tn = normalize_game_title(title)
    if not tn:
        return False
    titles = library.get("titles")
    if isinstance(titles, dict) and titles:
        if tn in titles:
            return True
        bn = base_game_title(title)
        if bn and bn != tn and bn in (library.get("base_titles") or {}):
            return True
        return False
    # 旧版 library 没有 titles 索引时扫描 offers（最多几百条）
    bn = base_game_title(title)
    for meta in offers.values():
        if not isinstance(meta, dict):
            continue
        lt = normalize_game_title(meta.get("title") or "")
        if not lt:
            continue
        if lt == tn:
            return True
        if bn and bn != tn and base_game_title(meta.get("title") or "") == bn:
            return True
    return False


def apply_library_to_state(state, library, games, now=None):
    """把「Epic 账号库里已拥有」的当前免费游戏写入 state.offers（already_owned），返回本次新标记的游戏列表。"""
    marked = []
    if not library or not games:
        return marked
    for g in games:
        if not isinstance(g, dict) or not g.get("offer_id"):
            continue
        if not library_has(library, g) or state.is_done(g):
            continue
        res = make_result(g, "already_owned", "已在 Epic 库中", "Epic 账号订单历史确认已拥有")
        state.record(g, res, now)
        marked.append(g)
    return marked


def _order_history_js(url):
    js = """
(async () => {
  const baseUrl = __ORDER_URL__;
  const maxPages = __MAX_PAGES__;
  const budgetMs = __BUDGET_MS__;
  const startedAt = Date.now();
  const out = { ok: false, items: [], pages: 0, error: '', login_required: false, status: 0, truncated: false, next_page_token: '' };
  const seen = {};
  let next = '';
  for (let page = 0; page < maxPages; page++) {
    const u = baseUrl + (baseUrl.indexOf('?') >= 0 ? '&' : '?') +
      'sortDir=DESC&sortBy=DATE&locale=en-US&nextPageToken=' + encodeURIComponent(next || '');
    let res;
    try {
      res = await fetch(u, { credentials: 'include', headers: { 'Accept': 'application/json' } });
    } catch (e) {
      out.error = '请求 Epic 订单历史失败：' + (e && e.message ? e.message : e);
      break;
    }
    out.status = res.status;
    const ct = (res.headers.get('content-type') || '').toLowerCase();
    if (res.status === 401 || res.status === 403) {
      out.login_required = true;
      out.error = 'HTTP ' + res.status + '（Epic 要求重新登录或拦截了请求）';
      break;
    }
    if (!res.ok || ct.indexOf('json') < 0) {
      out.error = 'HTTP ' + res.status + '（返回不是 JSON，可能被安全验证拦截）';
      break;
    }
    let data;
    try { data = await res.json(); } catch (e) { out.error = '解析 Epic 订单历史失败'; break; }
    if (data && (data.needLogin || (data.data && data.data.needLogin))) {
      out.login_required = true;
      out.error = 'Epic 要求重新登录';
      break;
    }
    const body = (data && data.data && !data.orders) ? data.data : data;
    const orders = (body && body.orders) || [];
    out.pages += 1;
    for (const o of orders) {
      if (!o) continue;
      const ost = String(o.orderStatus || '');
      if (ost && /refund|cancel|fail|revoke/i.test(ost)) continue;
      const its = o.items || [];
      let ts = Number(o.createdAtMillis || o.created_at_millis || 0) || 0;
      if (!ts && o.createdAt) {
        const parsed = Date.parse(String(o.createdAt));
        if (!isNaN(parsed)) ts = parsed;
      }
      if (ts > 1e11) ts = ts / 1000;
      for (const it of its) {
        if (!it) continue;
        const oid = String(it.offerId || it.offer_id || '').trim();
        const ns = String(it.namespace || '').trim();
        if (!oid && !ns) continue;
        const key = oid + '|' + ns;
        if (seen[key] != null) {
          const prev = out.items[seen[key]];
          if (ts > 0 && (!prev.obtained_ts || ts < prev.obtained_ts)) prev.obtained_ts = ts;
          continue;
        }
        seen[key] = out.items.length;
        out.items.push({ offer_id: oid, namespace: ns, title: String(it.description || it.title || ''), obtained_ts: ts });
      }
    }
    next = String((body && body.nextPageToken) || (data && data.nextPageToken) || '');
    if (!next) { out.ok = true; break; }
    if (out.pages >= maxPages || (Date.now() - startedAt) >= budgetMs) {
      out.ok = true;
      out.truncated = true;
      out.next_page_token = next.slice(0, 512);
      break;
    }
  }
  if (!out.ok && !out.error) out.error = '读取 Epic 订单历史失败';
  return JSON.stringify(out);
})()
"""
    return (js.replace("__ORDER_URL__", json.dumps(url, ensure_ascii=False))
            .replace("__MAX_PAGES__", str(LIBRARY_MAX_PAGES))
            .replace("__BUDGET_MS__", str(LIBRARY_SYNC_BUDGET_MS)))


def fetch_library_orders(page, cfg, log):
    """在当前已登录的 Epic 账号页里读取订单历史，只返回精简的 offerId / namespace / 标题。"""
    timeout = max(20, cfg.int("PAGE_TIMEOUT", 45))
    try:
        raw = page.eval_js(_order_history_js(EPIC_ORDER_HISTORY_URL), timeout=max(timeout, 150), await_promise=True)
        if isinstance(raw, str):
            data = json.loads(raw or "{}")
        elif isinstance(raw, dict):
            data = raw
        else:
            raise ValueError("订单历史脚本没有返回内容")
        if not isinstance(data, dict):
            raise ValueError("订单历史脚本返回格式异常")
        out = {
            "ok": bool(data.get("ok")),
            "items": data.get("items") if isinstance(data.get("items"), list) else [],
            "pages": int(data.get("pages") or 0),
            "status": int(data.get("status") or 0),
            "error": str(data.get("error") or ""),
            "login_required": bool(data.get("login_required")),
            "truncated": bool(data.get("truncated")),
            "next_page_token": str(data.get("next_page_token") or ""),
        }
        if not out["ok"] and not out["error"]:
            out["error"] = "读取 Epic 订单历史失败"
    except Exception as exc:  # noqa: BLE001
        out = {"ok": False, "items": [], "pages": 0, "status": 0, "error": f"读取 Epic 订单历史失败：{exc}", "login_required": False,
               "truncated": False, "next_page_token": ""}
    log(f"Epic 账号库订单历史读取{'成功' if out['ok'] else '失败'}：{len(out['items'])} 条 / {out['pages']} 页"
        + ("（达到分页或时间上限，可能仍有更早的订单未读完）" if out.get("truncated") else "")
        + ("" if out["ok"] else f"（{out['error']}）"), "INFO" if out["ok"] else "WARN")
    return out


def probe_browser(cfg, log, want_library=False, force_library=False):
    """先探测飞牛 Chrome 浏览器 CDP 与 Epic 登录态；已登录且需要时顺手读取 Epic 账号库（订单历史）。"""
    started = time.time()
    login = default_login_view("unknown", "尚未检测")
    result = {"login": login, "library": None, "browser": "", "library_attempted": False}
    try:
        ver = cdp_version()
        browser_name = ver.get("Browser") or "Chrome"
    except Exception as exc:  # noqa: BLE001
        login.update({
            "state": "unreachable",
            "detail": f"无法连接 Chrome 浏览器 CDP（{cdp_base()}）：{exc}",
            "hint": login_hint("unreachable"),
            "checked_at": iso_local(),
            "elapsed_s": round(time.time() - started, 1),
        })
        log(f"浏览器登录态探测：unreachable（{login['detail']}），耗时 {login['elapsed_s']}s", "WARN")
        return result
    result["browser"] = browser_name
    tab, page = None, None
    try:
        tab = cdp_new_tab("about:blank")
        page = Page(tab, log)
        state_name, detail = check_login(page, cfg, log)
        try:
            snap = page.snapshot()
        except Exception:  # noqa: BLE001
            snap = {}
        login.update({
            "state": state_name,
            "detail": detail,
            "hint": login_hint(state_name),
            "url": snap.get("href") or "",
            "title": snap.get("title") or "",
            "browser": browser_name,
            "checked_at": iso_local(),
        })
        if state_name == "logged_in" and want_library:
            if force_library or library_stale(cfg, load_library(cfg)):
                raw = fetch_library_orders(page, cfg, log)
                result["library"] = raw
                result["library_attempted"] = True
            else:
                result["library"] = {"ok": True, "skipped": True, "items": [], "pages": 0, "error": "", "login_required": False}
        log(f"浏览器登录态探测：{state_name}（{detail}），耗时 {round(time.time() - started, 1)}s",
            "INFO" if state_name == "logged_in" else "WARN")
    except Exception as exc:  # noqa: BLE001
        log(f"浏览器登录态探测异常：{exc}", "WARN")
        login.update({
            "state": "unreachable",
            "detail": f"打开 Epic 账号页失败：{exc}",
            "hint": login_hint("unreachable"),
            "browser": browser_name,
            "checked_at": iso_local(),
        })
    finally:
        if page is not None:
            try:
                page.close()
            except Exception:  # noqa: BLE001
                pass
        if tab:
            cdp_close_tab(tab.get("id"), log)
    login["elapsed_s"] = round(time.time() - started, 1)
    return result


# ---------------------------------------------------------------------------
# Epic 登录态导入（从 Ego / Chrome 等本机浏览器导出 Cookie → 注入飞牛 Chrome 浏览器）
# ---------------------------------------------------------------------------
EPIC_COOKIE_DOMAINS = ("epicgames.com", "epicgames.dev")
MAX_IMPORT_COOKIES = 500


def _cookie_domain_allowed(domain, domains=None):
    """只允许 Epic 相关域名，避免被当成通用 Cookie 注入器。"""
    d = str(domain or "").strip().lower().lstrip(".")
    if not d:
        return False
    for base in (domains or EPIC_COOKIE_DOMAINS):
        b = str(base or "").strip().lower().lstrip(".")
        if b and (d == b or d.endswith("." + b)):
            return True
    return False


def normalize_import_cookies(items, domains=None):
    """校验并整理浏览器导出的 Cookie；返回 (normalized, skipped)。

    兼容 Chromium 扩展 / cookie 导出插件常见字段：name, value, domain, path, secure,
    httpOnly, expires, sameSite。domain 以 '.' 开头表示域 Cookie，否则按 host-only 处理。
    """
    if not isinstance(items, list):
        raise ValueError("cookies 必须是数组")
    if len(items) > MAX_IMPORT_COOKIES:
        raise ValueError(f"Cookie 数量过多（最多 {MAX_IMPORT_COOKIES} 个）")
    out, skipped = [], 0
    for raw in items:
        if not isinstance(raw, dict):
            skipped += 1
            continue
        name = str(raw.get("name") or "").strip()
        value = raw.get("value")
        domain = str(raw.get("domain") or "").strip().lower()
        if not name or value is None or not _cookie_domain_allowed(domain, domains):
            skipped += 1
            continue
        value = str(value)
        if len(name) > 256 or len(value) > 16384:
            skipped += 1
            continue
        path = str(raw.get("path") or "/")
        if not path.startswith("/"):
            path = "/" + path
        norm = {
            "name": name,
            "value": value,
            "domain": domain,
            "path": path,
            "secure": bool(raw.get("secure", True)),
            "httpOnly": bool(raw.get("httpOnly", False)),
        }
        exp = raw.get("expires")
        try:
            exp = float(exp) if exp not in (None, "", 0, "0") else 0.0
        except (TypeError, ValueError):
            exp = 0.0
        if exp > 0:
            norm["expires"] = exp
        ss = str(raw.get("sameSite") or "").strip().lower()
        if ss in ("strict", "lax", "none"):
            norm["sameSite"] = {"strict": "Strict", "lax": "Lax", "none": "None"}[ss]
            if norm["sameSite"] == "None":
                norm["secure"] = True
        out.append(norm)
    return out, skipped


def _cookie_cdp_params(c):
    p = {
        "name": c["name"],
        "value": c["value"],
        "path": c["path"],
        "secure": bool(c.get("secure", True)),
        "httpOnly": bool(c.get("httpOnly", False)),
    }
    if c["domain"].startswith("."):
        p["domain"] = c["domain"]
    else:
        # host-only Cookie：用 url 指定 host，避免被扩成域 Cookie
        p["url"] = "https://" + c["domain"] + c["path"]
    if c.get("expires"):
        p["expires"] = float(c["expires"])
    if c.get("sameSite"):
        p["sameSite"] = c["sameSite"]
    return p


def import_cookies(cfg, log, cookies, verify=True, domains=None):
    """把导出的 Epic Cookie 注入飞牛「Chrome 浏览器」（经 CDP 写入浏览器本身，不落盘）。

    先清理浏览器里旧的 epicgames 域名 Cookie，再逐个写入导入的 Cookie；verify=True 时
    打开 Epic 账号页确认登录态。返回 {imported, cleared, failed, skipped, login_state?, detail?}。
    本函数只记录数量与登录态，绝不打印 Cookie 值。
    """
    norm, skipped = normalize_import_cookies(cookies, domains)
    if not norm:
        raise ValueError("没有可导入的 Epic Cookie（请确认已在 Ego / Chrome 登录 epicgames.com 后再导出）")
    configure_cdp(cfg)
    cdp_version()  # 提前探测 CDP，不可达时抛出明确异常
    log(f"开始导入 Epic 登录态：接收 {len(norm)} 个 Cookie（仅写入飞牛 Chrome 浏览器，不保存到磁盘）")
    tab = cdp_new_tab("about:blank")
    page = Page(tab, log)
    imported = failed = cleared = 0
    try:
        page.cdp.call("Network.enable", timeout=10)
        urls = [
            "https://www.epicgames.com/",
            "https://store.epicgames.com/",
            "https://launcher.epicgames.com/",
            "https://www.epicgames.com/id/login",
        ]
        try:
            existing = (page.cdp.call("Network.getCookies", {"urls": urls}, timeout=10) or {}).get("cookies") or []
        except Exception:  # noqa: BLE001
            existing = []
        for c in existing:
            if not _cookie_domain_allowed(c.get("domain"), domains):
                continue
            try:
                page.cdp.call("Network.deleteCookies", {
                    "name": c.get("name"),
                    "domain": c.get("domain"),
                    "path": c.get("path") or "/",
                }, timeout=10)
                cleared += 1
            except Exception:  # noqa: BLE001
                pass
        for c in norm:
            try:
                r = page.cdp.call("Network.setCookie", _cookie_cdp_params(c), timeout=10)
                if isinstance(r, dict) and r.get("success") is False:
                    failed += 1
                else:
                    imported += 1
            except Exception:  # noqa: BLE001
                failed += 1
        result = {"imported": imported, "cleared": cleared, "failed": failed, "skipped": skipped, "total": len(norm)}
        if imported == 0:
            raise RuntimeError("写入浏览器 Cookie 失败（CDP 拒绝或 Chrome 版本不兼容）")
        if verify:
            login_state, login_detail = check_login(page, cfg, log)
            result["login_state"] = login_state
            result["detail"] = login_detail
            log(f"登录态导入完成：写入 {imported} 个，清理旧 Cookie {cleared} 个，失败 {failed} 个，登录态 {login_state}（{login_detail}）")
        else:
            log(f"Cookie 写入完成：写入 {imported} 个，清理旧 Cookie {cleared} 个，失败 {failed} 个")
        return result
    finally:
        page.close()
        cdp_close_tab(tab.get("id"), log)


# ---------------------------------------------------------------------------
# 单个游戏领取
# ---------------------------------------------------------------------------
def make_result(game, status, reason_cn="", detail="", snippet=""):
    return {
        "offer_id": game.get("offer_id"),
        "namespace": game.get("namespace"),
        "title": game.get("title"),
        "status": status,          # claimed / already_owned / unavailable_region / failed / dry_run / skipped
        "reason": reason_cn,
        "detail": truncate(detail, 500),
        "snippet": truncate(snippet, 400),
        "promo_end": game.get("end") or "",
    }


def _wait_for_button(page, cfg, log, journal=None):
    """在结算页等待「下订单 / Place Order」等主按钮可点击；返回 (btn, snap, flags)。

    部分结算页会先显示未勾选的同意条款复选框，勾选后下单按钮才从 disabled 变为可用，
    因此每轮先勾选可见的未选复选框，再等待可用按钮（保留 disabled 按钮文案用于失败提示）。
    """
    timeout = max(10, cfg.int("PAGE_TIMEOUT", 45))
    deadline = time.time() + timeout
    snap = page.snapshot()
    checked = False
    disabled_seen = ""
    disabled_logged = False
    while True:
        flags = page_flags(snap)
        if flags["not_logged_in"] or flags["security_check"] or flags["already_owned"] or flags["unavailable"] or flags.get("captcha_frame"):
            return None, snap, flags
        if not checked:
            cb = page.find_unchecked_checkbox()
            if cb.get("ok"):
                if journal:
                    journal.click(page, "toggle_agree", "同意条款复选框", cb["x"], cb["y"])
                else:
                    page.click_at(cb["x"], cb["y"])
                checked = True
                log("  已勾选结算页同意条款复选框")
                time.sleep(0.5)
                try:
                    snap = page.snapshot()
                except Exception:  # noqa: BLE001
                    pass
                continue
        btn = page.find_clickable(ORDER_BUTTON_LABELS)
        if btn.get("ok") and not btn.get("disabled"):
            return btn, snap, flags
        if btn.get("ok"):
            disabled_seen = btn.get("text") or "下单按钮"
            if journal and not disabled_logged:
                disabled_logged = True
                journal.step("button_disabled", f"找到按钮「{disabled_seen}」但仍是 disabled，继续等待其可用（坐标 {round(btn.get('x') or 0)}, {round(btn.get('y') or 0)}）",
                             page=page, screenshot=True, snap=snap, click={"x": btn.get("x"), "y": btn.get("y"), "text": disabled_seen})
        if time.time() >= deadline:
            if disabled_seen:
                flags["disabled_button"] = disabled_seen
            return None, snap, flags
        time.sleep(1.2)
        try:
            snap = page.snapshot()
        except Exception:  # noqa: BLE001
            pass


def _wait_for_order_result(page, cfg, log, btn, journal=None):
    """点击下单后轮询订单结果。返回 (status, reason_cn, detail, snap)。"""
    timeout = max(15, cfg.int("CLAIM_TIMEOUT", 75))
    deadline = time.time() + timeout
    clicks = 0
    next_reclick = time.time() + 18
    polls = 0
    last_shot = 0.0
    last_sig = ""
    while True:
        time.sleep(1.5)
        try:
            snap = page.snapshot()
        except Exception as exc:  # noqa: BLE001
            snap = {"href": "", "text": "", "error": str(exc)}
        polls += 1
        if journal:
            sig = ((snap.get("href") or ""), (snap.get("text") or "")[:320])
            now = time.time()
            # 首次轮询、页面内容变化或每 6 秒记录一次（带截图），避免 75 秒轮询写爆磁盘
            if polls == 1 or sig != last_sig or now - last_shot >= 6:
                journal.step("order_poll", f"点击后等待订单结果（第 {polls} 次轮询，{round(now - deadline + timeout, 1)}s）：{truncate(snap.get('href') or '', 160)}",
                             page=page, screenshot=True, snap=snap, detail=(snap.get("text") or "")[:500])
                last_shot = now
                last_sig = sig
        flags = page_flags(snap)
        err = page.error_text()
        if flags["success"] and not err:
            return "claimed", "领取成功", "", snap
        if err and any(p in err.lower() for p in ERROR_PHRASES):
            return "failed", "Epic 订单页报错", err, snap
        if flags["not_logged_in"]:
            return "failed", "登录态失效（被跳转到登录页）", "", snap
        if flags["security_check"] or flags.get("captcha_frame"):
            return "failed", "下单后遇到安全验证 / 人机校验", "页面弹出 hCaptcha 等人机验证（已保存失败截图），请在飞牛「Chrome 浏览器」窗口里手动完成一次领取；本次不再重复点击", snap
        if flags["captcha"]:
            return "failed", "下单后出现验证码", "请在 Chrome 浏览器里手动完成这次领取（或稍后自动重试）", snap
        if flags["already_owned"]:
            return "already_owned", "已在库中", "", snap
        if time.time() >= deadline:
            return "failed", "等待订单结果超时", f"最后页面: {snap.get('href') or '未知'}", snap
        # 偶尔按钮被遮挡/首次点击未命中：隔一段时间再点一次（最多 2 次）
        if time.time() >= next_reclick and clicks < 2:
            coords = page.find_clickable(ORDER_BUTTON_LABELS)
            if coords.get("ok") and not err:
                attempt = clicks + 2
                if journal:
                    journal.click(page, "click_order_retry", coords.get("text") or btn.get("text") or "下单按钮",
                                  coords["x"], coords["y"],
                                  message=f"页面仍显示下单按钮，重新点击第 {attempt} 次（坐标 {round(coords['x'])}, {round(coords['y'])}）")
                else:
                    page.click_at(coords["x"], coords["y"])
                clicks += 1
                next_reclick = time.time() + 20
                last_shot = time.time()
                log(f"  页面仍显示下单按钮，已重新点击（第 {attempt} 次）")
            else:
                if journal:
                    journal.step("reclick_skipped", f"准备第 {clicks + 2} 次重点击，但页面上已找不到可点击的下单按钮（ok={coords.get('ok')}, disabled={coords.get('disabled')}, err={bool(err)}）",
                                 page=page, screenshot=True, snap=snap, level="warn")
                next_reclick = time.time() + 20


def claim_one(page, game, cfg, log, dry_run=False, debug_dir=None, journal=None):
    url = purchase_url(game)
    log(f"→ 处理《{game['title']}》（免费至 {game.get('end', '?')}）")
    if journal:
        journal.step("claim_start", f"处理《{game['title']}》（offer_id={game.get('offer_id')}）")
    page.goto("about:blank", timeout=10)
    page.goto(url, timeout=max(10, cfg.int("PAGE_TIMEOUT", 45)))
    if journal:
        journal.step("open_checkout", f"已打开结算页：{url}", page=page, screenshot=True)
    btn, snap, flags = _wait_for_button(page, cfg, log, journal=journal)
    if flags.get("not_logged_in"):
        if journal:
            journal.step("result", "结果：failed — 未登录 Epic 账号", page=page, screenshot=True, snap=snap, level="error", detail="结算页跳转到登录页；请先在 Chrome 浏览器登录 epicgames.com")
        res = make_result(game, "failed", "未登录 Epic 账号", "结算页跳转到登录页；请先在 Chrome 浏览器登录 epicgames.com", snap.get("text"))
        return _attach_debug(res, _dump_debug(debug_dir, game, snap, suffix="-login", page=page, log=log))
    if flags.get("security_check") or flags.get("captcha"):
        if journal:
            journal.step("result", "结果：failed — 被安全验证拦截（人机验证）", page=page, screenshot=True, snap=snap, level="error", detail="请在飞牛「Chrome 浏览器」里打开 store.epicgames.com 看是否出现 hCaptcha 人机验证并手动完成")
        res = make_result(game, "failed", "被安全验证拦截", "页面出现 hCaptcha 等人机验证，请在 Chrome 浏览器里手动完成一次领取", snap.get("text"))
        res["failure_kind"] = "verification_required"
        return _attach_debug(res, _dump_debug(debug_dir, game, snap, suffix="-security", page=page, log=log))
    if flags.get("already_owned"):
        if journal:
            journal.step("result", "结果：already_owned — 已在库中", page=page, snap=snap)
        return make_result(game, "already_owned", "已在库中", "", "")
    if flags.get("unavailable"):
        if journal:
            journal.step("result", "结果：unavailable_region — 当前账号所在地区不可领取", page=page, screenshot=True, snap=snap, level="warn")
        return make_result(game, "unavailable_region", "当前账号所在地区不可领取", "", snap.get("text"))
    if not btn:
        if flags.get("disabled_button"):
            res = make_result(game, "failed", "结算页下单按钮不可点击",
                              f"找到按钮「{flags['disabled_button']}」但一直处于 disabled 状态（可能页面仍在加载或账号不满足领取条件）：{snap.get('href') or '空页面'}",
                              snap.get("text"))
        else:
            res = make_result(game, "failed", "结算页未找到下单/获取按钮",
                              f"页面可能改版或被拦截（{snap.get('href') or '空页面'}）", snap.get("text"))
        if journal:
            journal.step("result", f"结果：failed — {res['reason']}", page=page, screenshot=True, snap=snap, level="error", detail=res["detail"])
        return _attach_debug(res, _dump_debug(debug_dir, game, snap, suffix="-fail", page=page, log=log))

    if journal:
        journal.step("button_ready", f"下单按钮可点击：「{btn.get('text')}」坐标 ({round(btn.get('x', 0))}, {round(btn.get('y', 0))})",
                     page=page, screenshot=True, snap=snap, click={"x": btn.get("x"), "y": btn.get("y"), "text": btn.get("text")})

    # 有同意条款勾选框时先勾选（没有就跳过）
    cb = page.find_unchecked_checkbox()
    if cb.get("ok"):
        if journal:
            journal.click(page, "toggle_agree", "同意条款复选框", cb["x"], cb["y"])
        else:
            page.click_at(cb["x"], cb["y"])
        time.sleep(0.4)

    if dry_run:
        if journal:
            journal.step("dry_run", f"dry-run：已定位下单按钮「{btn.get('text')}」，不实际点击", page=page, snap=snap)
        log(f"  [dry-run] 找到按钮「{btn.get('text')}」，不实际点击")
        return make_result(game, "dry_run", "dry-run：已定位下单按钮，未点击", f"按钮: {btn.get('text')}")

    log(f"  点击按钮「{btn.get('text')}」…")
    if journal:
        journal.click(page, "click_order", btn.get("text") or "下单按钮", btn["x"], btn["y"],
                      message=f"命中下单按钮「{btn.get('text')}」，点击坐标 ({round(btn['x'])}, {round(btn['y'])})")
    else:
        page.click_at(btn["x"], btn["y"])
    status, reason, detail, snap2 = _wait_for_order_result(page, cfg, log, btn, journal=journal)
    dbg = _dump_debug(debug_dir, game, snap2, suffix="-fail", page=page, log=log) if status == "failed" else None
    if journal:
        journal.step("result", f"结果：{status} {reason} {('— ' + detail) if detail else ''}", page=page, screenshot=True, snap=snap2,
                     level="error" if status == "failed" else "info",
                     detail=((snap2 or {}).get("text") or "")[:800] if status == "failed" else (detail or None))
    log(f"  结果: {status} {reason} {('— ' + detail) if detail else ''}")
    res = make_result(game, status, reason, detail, (snap2 or {}).get("text") if status == "failed" else "")
    if status == "failed":
        fl2 = page_flags(snap2 or {})
        if (reason in ("下单后遇到安全验证 / 人机校验", "下单后出现验证码", "被安全验证拦截")
                or fl2.get("security_check") or fl2.get("captcha")):
            res["failure_kind"] = "verification_required"
        elif reason == "登录态失效（被跳转到登录页）" or fl2.get("not_logged_in"):
            res["failure_kind"] = "login_lost"
    return _attach_debug(res, dbg) if status == "failed" else res


def _prune_debug(debug_dir, keep=80):
    """只保留 debug 目录里最新的 keep 个诊断文件（txt/png），避免长期运行占满磁盘。"""
    try:
        names = []
        for name in os.listdir(debug_dir):
            p = os.path.join(debug_dir, name)
            if os.path.isfile(p) and os.path.splitext(name)[1].lower() in (".txt", ".png", ".jpg", ".json"):
                try:
                    names.append((os.path.getmtime(p), p))
                except OSError:
                    pass
        names.sort(reverse=True)
        for _mt, p in names[keep:]:
            try:
                os.remove(p)
            except OSError:
                pass
    except OSError:
        pass


def _dump_debug(debug_dir, game, snap, suffix="", page=None, log=None):
    """保存失败现场：页面文本快照（.txt）+ 页面截图（.png，需要传入 page）。返回 {"text": 路径, "screenshot": 路径}。"""
    out = {"text": None, "screenshot": None}
    if not debug_dir:
        return out
    try:
        os.makedirs(debug_dir, exist_ok=True)
        base = f"{time.strftime('%Y%m%d-%H%M%S')}-{str(game.get('offer_id') or 'unknown')[:8]}{suffix}"
        path = os.path.join(debug_dir, base + ".txt")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(f"title: {game.get('title')}\n")
            fh.write(f"href: {snap.get('href')}\n")
            fh.write(f"readyState: {snap.get('readyState')}\n")
            fh.write(f"time: {time.strftime('%Y-%m-%d %H:%M:%S')}\n\n")
            fh.write((snap.get("text") or "")[:8000])
        out["text"] = path
        if page is not None:
            try:
                diag = page.diagnose()
                with open(path, "a", encoding="utf-8") as fh:
                    fh.write("\n\n--- diagnose ---\n")
                    fh.write(json.dumps(diag, ensure_ascii=False, indent=2)[:6000])
            except Exception:  # noqa: BLE001
                pass
            png = page.screenshot(os.path.join(debug_dir, base + ".png"))
            if png:
                out["screenshot"] = png
        if log:
            saved = [os.path.basename(p) for p in (out["text"], out["screenshot"]) if p]
            log(f"  已保存失败现场: {debug_dir}/{', '.join(saved)}")
        _prune_debug(debug_dir)
    except OSError:
        pass
    return out


def _attach_debug(res, dbg):
    """把失败现场路径附到结果上（只写入 state / 界面 / 通知，方便后续定位）。"""
    if not dbg:
        return res
    if dbg.get("text"):
        res["debug_text"] = dbg["text"]
    if dbg.get("screenshot"):
        res["debug_screenshot"] = dbg["screenshot"]
    return res


# ---------------------------------------------------------------------------
# 运行轨迹（每步操作 + 点击位置 + 截图，供界面与 Agent API 实时查看）
# ---------------------------------------------------------------------------
JOURNAL_KEEP_RUNS = 30
JOURNAL_MAX_SHOTS = 40


def _safe_run_id(run_id):
    return bool(re.fullmatch(r"[0-9A-Za-z_-]{4,64}", str(run_id or "")))


class Journal:
    """一次运行的步骤日志：写入 <data_dir>/journal/<run_id>/journal.json 与步骤截图 PNG。"""

    def __init__(self, root, log=None, trigger="", dry_run=False, check_only=False,
                 keep=JOURNAL_KEEP_RUNS, max_shots=JOURNAL_MAX_SHOTS):
        self.root = os.path.abspath(root)
        self.log = log
        self.keep = keep
        self.max_shots = max_shots
        self.shots = 0
        self.finished = False
        self.run_id = time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:4]
        self.dir = os.path.join(self.root, self.run_id)
        os.makedirs(self.dir, exist_ok=True)
        self.started_ts = time.time()
        self.data = {
            "id": self.run_id,
            "version": 1,
            "app_version": APP_VERSION,
            "started_at": iso_local(),
            "finished_at": None,
            "trigger": trigger or "",
            "dry_run": bool(dry_run),
            "check_only": bool(check_only),
            "status": "running",
            "steps": [],
            "screenshots": 0,
            "summary": {},
            "error": "",
        }
        self._save()
        self._prune()

    def _save(self):
        target = os.path.join(self.dir, "journal.json")
        tmp = target + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
                json.dump(self.data, fh, ensure_ascii=False, indent=2)
            os.replace(tmp, target)
        except OSError:
            pass

    def _prune(self):
        try:
            dirs = [d for d in os.listdir(self.root)
                    if os.path.isdir(os.path.join(self.root, d)) and _safe_run_id(d)]
            dirs.sort(reverse=True)
            for name in dirs[self.keep:]:
                shutil.rmtree(os.path.join(self.root, name), ignore_errors=True)
        except OSError:
            pass

    @staticmethod
    def _slug(text):
        s = re.sub(r"[^0-9A-Za-z_-]+", "-", str(text or "step")).strip("-").lower()
        return (s or "step")[:32]

    def step(self, action, message="", page=None, screenshot=False, click=None,
             level="info", snap=None, detail=None):
        """记录一步操作；page 不为空时附加当前 URL/标题，screenshot=True 时保存当前页面 PNG。"""
        n = len(self.data["steps"]) + 1
        entry = {
            "n": n,
            "time": iso_local(),
            "t": round(time.time() - self.started_ts, 2),
            "action": action,
            "message": truncate(str(message or ""), 600),
            "level": level,
        }
        if click:
            try:
                cx, cy = round(float(click.get("x", 0)), 1), round(float(click.get("y", 0)), 1)
            except (TypeError, ValueError):
                cx, cy = 0, 0
            entry["click"] = {"x": cx, "y": cy, "text": truncate(str(click.get("text") or ""), 80)}
        if page is not None:
            if snap is None:
                try:
                    snap = page.snapshot()
                except Exception as exc:  # noqa: BLE001
                    snap = {"href": "", "title": "", "text": "", "error": str(exc)}
            if detail is None:
                detail = None
        if snap:
            entry["url"] = truncate(snap.get("href") or "", 500)
            entry["title"] = truncate(snap.get("title") or "", 160)
            txt = snap.get("text") or ""
            entry["text_len"] = len(txt)
            if detail is None and (level in ("warn", "error") or action in ("result", "timeout", "error")):
                detail = txt[:800]
        if detail is not None:
            entry["detail"] = truncate(str(detail), 800)
        if screenshot and page is not None and self.shots < self.max_shots:
            fname = f"{n:02d}-{self._slug(action)}.png"
            try:
                saved = page.screenshot(os.path.join(self.dir, fname))
            except Exception:  # noqa: BLE001
                saved = None
            if saved:
                entry["screenshot"] = fname
                self.shots += 1
                self.data["screenshots"] = self.shots
        self.data["steps"].append(entry)
        self._save()
        if self.log:
            lv = "WARN" if level == "warn" else ("ERROR" if level == "error" else "INFO")
            try:
                self.log(f"[轨迹 {self.run_id}] {action}: {message}", lv)
            except Exception:  # noqa: BLE001
                pass
        return entry

    def click(self, page, action, target, x, y, message=None, after=True):
        """记录并执行一次坐标点击：先截点击前画面（带坐标/目标文案），点击后再截一张。"""
        msg = message or f"点击「{target}」"
        self.step(action, msg, page=page, screenshot=True, click={"x": x, "y": y, "text": target})
        page.click_at(x, y)
        time.sleep(0.35)
        if after:
            return self.step(action + "_after", f"点击「{target}」后页面", page=page, screenshot=True)
        return None

    def finish(self, status, summary=None, error=""):
        if self.finished:
            return
        self.finished = True
        now = time.time()
        self.data["finished_at"] = iso_local()
        self.data["status"] = status
        self.data["error"] = truncate(str(error or ""), 500)
        self.data["summary"] = summary or {}
        self.data["duration_s"] = round(now - self.started_ts, 1)
        self._save()


def journal_root(cfg):
    return os.path.join(cfg.data_dir, "journal")


def list_journal_runs(root, limit=30):
    """列出最近的运行轨迹摘要（新的在前）。"""
    out = []
    if not os.path.isdir(root):
        return out
    try:
        names = sorted((d for d in os.listdir(root)
                        if os.path.isdir(os.path.join(root, d)) and _safe_run_id(d)), reverse=True)
    except OSError:
        return out
    for name in names:
        p = os.path.join(root, name, "journal.json")
        if not os.path.isfile(p):
            continue
        try:
            with open(p, encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            continue
        steps = data.get("steps") or []
        out.append({
            "id": data.get("id") or name,
            "started_at": data.get("started_at") or "",
            "finished_at": data.get("finished_at") or "",
            "status": data.get("status") or "",
            "trigger": data.get("trigger") or "",
            "dry_run": bool(data.get("dry_run")),
            "step_count": len(steps),
            "screenshot_count": sum(1 for x in steps if x.get("screenshot")),
            "duration_s": data.get("duration_s"),
            "summary": data.get("summary") or {},
            "error": data.get("error") or "",
            "running": data.get("status") == "running",
        })
        if len(out) >= max(1, int(limit or 30)):
            break
    return out


def prune_journal_runs(root, keep=JOURNAL_KEEP_RUNS, max_age_days=JOURNAL_RETENTION_DAYS_DEFAULT, now_ts=None):
    """清理过旧的运行轨迹目录：超过 keep 次，或早于 max_age_days 天（0 表示不按天限制）。返回清理数量。"""
    if not os.path.isdir(root):
        return 0
    now_ts = time.time() if now_ts is None else float(now_ts)
    try:
        names = sorted((d for d in os.listdir(root)
                        if os.path.isdir(os.path.join(root, d)) and _safe_run_id(d)), reverse=True)
    except OSError:
        return 0
    keep = max(1, int(keep or JOURNAL_KEEP_RUNS))
    cutoff = now_ts - max(0, int(max_age_days or 0)) * 86400 if max_age_days else 0
    removed = 0
    for idx, name in enumerate(names):
        dpath = os.path.join(root, name)
        beyond_keep = idx >= keep
        aged = False
        running = False
        started_ts = 0.0
        jp = os.path.join(dpath, "journal.json")
        try:
            with open(jp, "r", encoding="utf-8") as fh:
                jd = json.load(fh)
            if jd.get("status") == "running":
                running = True
            raw = jd.get("started_at") or ""
            if raw:
                try:
                    started_ts = datetime.fromisoformat(str(raw).replace("Z", "+00:00")).timestamp()
                except ValueError:
                    started_ts = 0.0
        except (OSError, ValueError):
            jd = None
        if cutoff:
            if not started_ts:
                try:
                    started_ts = os.path.getmtime(jp) if os.path.isfile(jp) else os.path.getmtime(dpath)
                except OSError:
                    started_ts = 0.0
            aged = started_ts > 0 and started_ts < cutoff
        # 正在运行的轨迹始终保留，避免清理掉当前任务正在写入的步骤与截图
        if running or (not beyond_keep and not aged):
            continue
        shutil.rmtree(dpath, ignore_errors=True)
        removed += 1
    return removed


def load_journal(root, run_id):
    """读取某次运行的完整轨迹（含步骤与截图文件名）；不存在返回 None。"""
    if not _safe_run_id(run_id):
        return None
    p = os.path.join(root, run_id, "journal.json")
    if not os.path.isfile(p):
        return None
    try:
        with open(p, encoding="utf-8") as fh:
            data = json.load(fh)
        data["id"] = data.get("id") or run_id
        return data
    except (OSError, ValueError):
        return None


def journal_file_path(root, run_id, name):
    """安全解析轨迹目录里的文件路径，返回 (full_path, content_type) 或 None。"""
    if not _safe_run_id(run_id):
        return None
    base = os.path.basename(str(name or ""))
    if not base or base != str(name) or base in (".", ".."):
        return None
    ext = os.path.splitext(base)[1].lower()
    ctype = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
             ".json": "application/json; charset=utf-8", ".txt": "text/plain; charset=utf-8"}.get(ext)
    if not ctype:
        return None
    full = os.path.realpath(os.path.join(root, run_id, base))
    run_dir = os.path.realpath(os.path.join(root, run_id))
    if not full.startswith(run_dir + os.sep) or not os.path.isfile(full):
        return None
    return full, ctype


def _attach_journal_to_last_run(state, journal):
    if journal is None:
        return
    if isinstance(state.data.get("last_run"), dict):
        state.data["last_run"]["journal_id"] = journal.run_id


# ---------------------------------------------------------------------------
# 状态文件
# ---------------------------------------------------------------------------
class State:
    def __init__(self, path):
        self.path = path
        self.data = {
            "version": 1, "offers": {}, "history": [], "last_run": {}, "notify": {},
            "offers_seen": {}, "notifications": [], "manual": {},
            "next_run_ts": 0, "next_retry_ts": 0,
            "reminders": {}, "verification_blocks": {}, "daily_check": {},
        }

    @classmethod
    def load(cls, path):
        st = cls(path)
        try:
            with open(path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            if isinstance(data, dict):
                st.data.update(data)
                if not isinstance(st.data.get("offers"), dict):
                    st.data["offers"] = {}
                if not isinstance(st.data.get("notify"), dict):
                    st.data["notify"] = {}
                if not isinstance(st.data.get("history"), list):
                    st.data["history"] = []
                if not isinstance(st.data.get("offers_seen"), dict):
                    st.data["offers_seen"] = {}
                if not isinstance(st.data.get("notifications"), list):
                    st.data["notifications"] = []
                if not isinstance(st.data.get("manual"), dict):
                    st.data["manual"] = {}
                if not isinstance(st.data.get("reminders"), dict):
                    st.data["reminders"] = {}
                if not isinstance(st.data.get("verification_blocks"), dict):
                    st.data["verification_blocks"] = {}
                if not isinstance(st.data.get("daily_check"), dict):
                    st.data["daily_check"] = {}
        except (OSError, ValueError):
            pass
        return st

    def save(self):
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(self.data, fh, ensure_ascii=False, indent=1)
            os.replace(tmp, self.path)
        except OSError:
            pass

    def record(self, game, result, now=None):
        now = now or now_local()
        prev = self.data["offers"].get(game["offer_id"], {})
        entry = {
            "offer_id": game["offer_id"],
            "namespace": game["namespace"],
            "title": game["title"],
            "status": result["status"],
            "reason": result.get("reason", ""),
            "detail": result.get("detail", ""),
            "promo_end": game.get("end", prev.get("promo_end", "")),
            "updated_at": iso_local(now),
            "first_seen": prev.get("first_seen", iso_local(now)),
            "debug_text": result.get("debug_text") or "",
            "debug_screenshot": result.get("debug_screenshot") or "",
        }
        self.data["offers"][game["offer_id"]] = entry
        if result["status"] in ("claimed", "already_owned"):
            history = self.data["history"]
            if not any(h.get("offer_id") == game["offer_id"] and h.get("promo_end") == game.get("end") for h in history):
                history.append({
                    "offer_id": game["offer_id"], "title": game["title"], "status": result["status"],
                    "promo_end": game.get("end", ""), "time": iso_local(now),
                })
                del history[:-300]

    def is_done(self, game):
        entry = self.data["offers"].get(game["offer_id"]) or {}
        if entry.get("status") not in ("claimed", "already_owned", "unavailable_region"):
            return False
        # 同一场免费活动（结束时间一致）才认为已完成；新的轮次重新尝试
        prev_end = entry.get("promo_end") or ""
        cur_end = game.get("end", "")
        return (not prev_end) or (not cur_end) or prev_end == cur_end


def remember_offers(state, games, now=None, keep=400):
    """把本轮看到的「当前 / 即将免费」场次累计进 offers_seen，作为界面里的「历史免费游戏」数据源。"""
    now = now or now_local()
    catalog = state.data.setdefault("offers_seen", {})
    for g in list(games.get("current") or []) + list(games.get("upcoming") or []):
        key = f"{g.get('offer_id', '')}|{g.get('start', '')}"
        if not g.get("offer_id"):
            continue
        item = dict(catalog.get(key) or {})
        item.update({
            "offer_id": g.get("offer_id"),
            "namespace": g.get("namespace"),
            "title": g.get("title"),
            "slug": g.get("slug") or item.get("slug") or "",
            "image": g.get("image") or item.get("image") or "",
            "description": g.get("description") or item.get("description") or "",
            "start": g.get("start") or item.get("start") or "",
            "end": g.get("end") or item.get("end") or "",
            "start_epoch": g.get("start_epoch", item.get("start_epoch")),
            "end_epoch": g.get("end_epoch", item.get("end_epoch")),
            "first_seen": item.get("first_seen") or iso_local(now),
            "last_seen": iso_local(now),
        })
        catalog[key] = item
    if len(catalog) > keep:
        for key in sorted(catalog, key=lambda k: catalog[k].get("last_seen") or "")[:-keep]:
            catalog.pop(key, None)


def record_notification(state, payload, ok, note="", now=None, keep=60, channel="统一"):
    """把一次通知尝试记入 state.notifications，供界面「通知」页展示。"""
    now = now or now_local()
    item = {
        "time": iso_local(now),
        "event": payload.get("event") or "unknown",
        "level": payload.get("level") or "info",
        "channel": channel,
        "message": truncate(payload.get("message") or "", 400),
        "ok": bool(ok),
        "note": note,
        "kind": payload.get("kind") or "",
    }
    items = state.data.setdefault("notifications", [])
    items.append(item)
    del items[:-keep]


def update_env_file(path, updates):
    """按 key=value 更新 epic-claimer.env：保留注释与其他行；value 为 None 表示删除该键。"""
    lines = []
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as fh:
            lines = fh.read().splitlines()
    remaining = dict(updates)
    out = []
    for line in lines:
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            key = stripped.split("=", 1)[0].strip()
            if key in remaining:
                val = remaining.pop(key)
                if val is not None:
                    out.append(f"{key}={val}")
                continue
        out.append(line)
    for key, val in remaining.items():
        if val is not None:
            out.append(f"{key}={val}")
    tmp = path + ".tmp"
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(out).rstrip("\n") + "\n")
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, path)


class Runner:
    """守护进程与 Web 线程之间的轻量协调器（同一进程内共享）。"""

    def __init__(self, cfg, log):
        import threading
        self.cfg = cfg
        self.log = log
        self.wake = threading.Event()
        self.lock = threading.Lock()
        self.pending = None
        self.running = False
        self.started_at = time.time()

    def trigger_run(self, dry_run=False):
        with self.lock:
            if self.running or self.pending:
                return False
            self.pending = {"type": "run_now", "dry_run": bool(dry_run), "requested_at": time.time()}
        self.wake.set()
        return True

    def status(self):
        with self.lock:
            if self.running:
                return "running"
            if self.pending:
                return "queued"
            return "idle"


# ---------------------------------------------------------------------------
# Webhook Hub 通知（多事件 + 统一渠道 + 特殊渠道）
# ---------------------------------------------------------------------------
EVENT_LABELS = {
    "claim_success": "领取成功",
    "claim_failed": "领取失败",
    "login_lost": "登录丢失",
    "unreachable": "无法访问",
    "heartbeat": "心跳",
    "test": "测试",
}
# 统一渠道上可按事件单独开关（对应 epic-claimer.env 里的布尔键）
EVENT_SWITCH_KEYS = {
    "claim_success": "NOTIFY_SUCCESS",
    "claim_failed": "NOTIFY_FAILURE",
    "login_lost": "NOTIFY_LOGIN_LOST",
    "unreachable": "NOTIFY_UNREACHABLE",
}
# 特殊渠道上可按事件单独开关（需配置 WEBHOOK_SPECIAL_URL）
SPECIAL_EVENT_SWITCH_KEYS = {
    "login_lost": "NOTIFY_SPECIAL_LOGIN_LOST",
    "unreachable": "NOTIFY_SPECIAL_UNREACHABLE",
}


def event_label(event):
    return EVENT_LABELS.get(event or "", event or "未知")


def webhook_signature(failures):
    items = sorted({f"{f.get('offer_id', '')}:{f.get('reason', '')}" for f in failures})
    return "|".join(items)[:500]


def _base_payload(event, level, message, now=None, **extra):
    now = now or now_local()
    payload = {
        "source": APP_NAME,
        "app": f"{APP_NAME}/{APP_VERSION}",
        "event": event,
        "level": level,
        "message": truncate(message, 1500),
        "time": now.strftime("%Y-%m-%d %H:%M:%S"),
        "host": socket.gethostname(),
    }
    payload.update(extra)
    return payload


def build_failure_payload(failures, run_info, now=None):
    now = now or now_local()
    names = "；".join(f"{f.get('title', '?')}（{f.get('reason') or '未知原因'}）" for f in failures[:6])
    extra = f" 等 {len(failures)} 个" if len(failures) > 6 else ""
    message = f"Epic 免费游戏领取失败：{names}{extra}。时间 {now.strftime('%Y-%m-%d %H:%M:%S')}，详情见 NAS 日志 {run_info.get('log_hint', '')}"
    return _base_payload(
        "claim_failed", "error", message, now,
        failures=[
            {"offer_id": f.get("offer_id"), "title": f.get("title"), "reason": f.get("reason"), "detail": truncate(f.get("detail", ""), 200)}
            for f in failures[:20]
        ],
        total_failures=len(failures),
    )


def build_success_payload(results, now=None):
    now = now or now_local()
    claimed = [r.get("title") for r in results if r.get("status") == "claimed"]
    message = "Epic 免费游戏领取成功：" + "、".join(claimed) if claimed else "Epic 免费游戏检查完成：没有需要新领取的游戏"
    return _base_payload("claim_success", "info", message, now, claimed=claimed)


def build_login_lost_payload(login_state, detail, pending, run_info, now=None):
    """Epic 登录态丢失（未登录 / 被人机验证拦截）。"""
    now = now or now_local()
    if login_state == "security_check":
        reason = "Epic 安全验证拦截"
        hint = ("已中断自动领取，之后每天 18:00 检查一次是否领取；请在飞牛「Chrome 浏览器」里打开 https://store.epicgames.com "
                "手动完成验证并领取（有效期最后一天 18:00 起或仅一天有效期会每小时提醒一次，共三次）")
    else:
        reason = "未登录 Epic 账号"
        hint = "在飞牛「Chrome 浏览器」里打开 https://www.epicgames.com 重新登录一次 Epic 账号"
    titles = [g.get("title") or "?" for g in (pending or [])[:6]]
    message = (
        f"Epic 登录已丢失（{reason}）：{hint}。"
        + (f"待领取 {len(pending)} 个：{'、'.join(titles)}。" if pending else "")
        + f"时间 {now.strftime('%Y-%m-%d %H:%M:%S')}，详情见 NAS 日志 {run_info.get('log_hint', '')}"
    )
    return _base_payload(
        "login_lost", "error", message, now,
        login_state=login_state or "not_logged_in",
        reason=reason,
        hint=hint,
        detail=truncate(detail or "", 300),
        pending=titles,
    )


def build_unreachable_payload(kind, title, detail, pending, run_info, now=None):
    """无法访问：Epic 免费游戏接口请求失败 / Chrome 浏览器 CDP 不可达等。"""
    now = now or now_local()
    titles = [g.get("title") or "?" for g in (pending or [])[:6]]
    message = (
        f"Epic 免费游戏领取无法访问：{title}（{truncate(detail or '未知错误', 160)}）。"
        + (f"待领取 {len(pending)} 个：{'、'.join(titles)}。" if pending else "")
        + f"时间 {now.strftime('%Y-%m-%d %H:%M:%S')}，详情见 NAS 日志 {run_info.get('log_hint', '')}"
    )
    return _base_payload(
        "unreachable", "error", message, now,
        kind=kind or "unknown",
        title=title or "未知目标",
        detail=truncate(detail or "", 300),
        pending=titles,
    )


# ---------------------------------------------------------------------------
# Epic 历史赠送目录：定时增量更新（多镜像回退 + 原价补全 + 失败通知）
# ---------------------------------------------------------------------------
def _giveaway_http_json(url, data=None, headers=None, timeout=12):
    hdrs = {"User-Agent": f"{APP_NAME}/{APP_VERSION}", "Accept": "application/json"}
    if headers:
        hdrs.update(headers)
    req = Request(url, data=data, headers=hdrs)
    with _HTTP_OPENER.open(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))


def parse_giveaway_history(raw):
    """把上游 epic_free_games.json 归一化为按游戏合并的 PC 赠送记录（与打包脚本口径一致）。"""
    pc = [x for x in (raw or []) if isinstance(x, dict) and str(x.get("platform") or "") in ("", "pc") and x.get("gameTitle")]
    groups = {}
    for x in pc:
        key = normalize_game_title(x["gameTitle"])
        if not key:
            continue
        g = groups.setdefault(key, {"key": key, "titles": [], "dates": [], "links": [], "epic_ids": []})
        title = str(x["gameTitle"])
        if title not in g["titles"]:
            g["titles"].append(title)
        if x.get("freeDate"):
            g["dates"].append(str(x["freeDate"]))
        link = str(x.get("epicStoreLink") or "")
        if link and link not in g["links"]:
            g["links"].append(link)
        eid = str(x.get("epicId") or "")
        if eid and eid not in g["epic_ids"]:
            g["epic_ids"].append(eid)
    games = []
    for g in groups.values():
        dates = sorted(g["dates"])
        title = sorted(g["titles"], key=len)[0] if g["titles"] else g["key"]
        games.append({
            "key": g["key"],
            "title": title,
            "titles": list(g["titles"]),
            "latest_date": dates[-1] if dates else "",
            "first_date": dates[0] if dates else "",
            "dates": dates[-8:],
            "count": len(dates),
            "link": g["links"][0] if g["links"] else "",
            "epic_ids": g["epic_ids"][-4:],
        })
    games.sort(key=lambda x: (x.get("latest_date") or "", (x.get("title") or "").lower()), reverse=True)
    return games


def fetch_giveaway_history(cfg, log):
    """依次尝试 gh-proxy / jsDelivr / 直连 GitHub；全部失败返回 (None, '', errors)。"""
    timeout = max(4, cfg.int("GIVEAWAY_UPDATE_TIMEOUT", 12)) if cfg is not None else 12
    errors = []
    for url in GIVEAWAY_HISTORY_URLS:
        host = urlparse(url).netloc or url
        try:
            raw = _giveaway_http_json(url, timeout=timeout)
            games = parse_giveaway_history(raw)
            if len(games) < GIVEAWAY_MIN_UPSTREAM_GAMES:
                raise ValueError(f"有效 PC 记录过少（{len(games)} 条）")
            return games, url, errors
        except Exception as exc:  # noqa: BLE001
            msg = f"{host}: {truncate(str(exc), 100)}"
            errors.append(msg)
            log(f"赠送目录来源失败（{host}）：{truncate(str(exc), 120)}", "WARN")
    return None, "", errors


def merge_giveaway_games(existing_games, upstream_games):
    """上游赠送记录与本地目录合并：更新日期/链接，保留已有原价，返回 (games, 新增 key 列表)。"""
    merged = {}
    order = []
    for g in existing_games or []:
        if not isinstance(g, dict):
            continue
        key = str(g.get("key") or normalize_game_title(g.get("title") or ""))
        if not key:
            continue
        item = dict(g)
        item["key"] = key
        merged[key] = item
        order.append(key)
    added = []
    for g in upstream_games or []:
        key = g.get("key") or normalize_game_title(g.get("title") or "")
        if not key:
            continue
        old = merged.get(key)
        if old is not None:
            item = dict(old)
            item.update({k: v for k, v in g.items() if k != "key"})
            if not item.get("latest_date"):
                item["latest_date"] = old.get("latest_date") or ""
            if not item.get("first_date"):
                item["first_date"] = old.get("first_date") or ""
            if not item.get("link"):
                item["link"] = old.get("link") or ""
            titles = list(old.get("titles") or [])
            for t in g.get("titles") or []:
                if t and t not in titles:
                    titles.append(t)
            item["titles"] = titles
            dates = sorted(set(list(old.get("dates") or []) + list(g.get("dates") or [])))
            item["dates"] = dates[-8:]
            item["count"] = max(int(old.get("count") or 0), int(g.get("count") or 0), len(dates))
            eids = list(old.get("epic_ids") or [])
            for eid in g.get("epic_ids") or []:
                if eid not in eids:
                    eids.append(eid)
            item["epic_ids"] = eids[-4:]
            for fld in ("price", "currency", "price_id", "price_namespace"):
                if fld in old:
                    item[fld] = old[fld]
            merged[key] = item
        else:
            merged[key] = dict(g)
            order.append(key)
            added.append(key)
    games = [merged[k] for k in order if k in merged]
    games.sort(key=lambda x: (str(x.get("latest_date") or ""), str(x.get("title") or "").lower()), reverse=True)
    return games, added


def _giveaway_search_store(keywords, timeout=10):
    body = json.dumps({
        "query": GIVEAWAY_SEARCH_QUERY,
        "variables": {"keywords": keywords, "country": "US", "locale": "en-US"},
    }).encode()
    data = _giveaway_http_json(
        GIVEAWAY_GRAPHQL_URL, data=body, timeout=timeout,
        headers={"Content-Type": "application/json", "User-Agent": "EpicGamesLauncher/17.0.0"},
    )
    els = (((data or {}).get("data") or {}).get("Catalog") or {}).get("searchStore") or {}
    return els.get("elements") or []


def _giveaway_pick_price(title, elements):
    target = normalize_game_title(title)
    base = base_game_title(title)
    best = None
    for e in elements or []:
        if not isinstance(e, dict):
            continue
        p = ((e.get("price") or {}).get("totalPrice")) or {}
        try:
            orig = int(p.get("originalPrice") or 0)
        except (TypeError, ValueError):
            orig = 0
        if orig <= 0:
            continue
        en = normalize_game_title(e.get("title"))
        eb = base_game_title(e.get("title"))
        score = 0
        if en == target:
            score = 3
        elif base and en == base:
            score = 2
        elif base and eb == base:
            score = 2
        elif base and len(base) >= 4 and (en.startswith(base + " ") or base.startswith(en + " ")):
            score = 1
        if score and (best is None or (score, orig) > (best[0], best[1])):
            best = (score, orig, str(e.get("id") or ""), str(e.get("namespace") or ""), str(e.get("title") or ""))
    return best


def _resolve_giveaway_price(title, timeout=10):
    cache_key = normalize_game_title(title)
    if cache_key in _GIVEAWAY_PRICE_CACHE:
        return _GIVEAWAY_PRICE_CACHE[cache_key]
    hit = None
    for attempt in range(2):
        try:
            hit = _giveaway_pick_price(title, _giveaway_search_store(title, timeout=timeout))
            base = base_game_title(title)
            if not hit and base and base != cache_key:
                hit = _giveaway_pick_price(base, _giveaway_search_store(base, timeout=timeout))
            break
        except Exception:  # noqa: BLE001
            if attempt == 1:
                hit = None
            else:
                time.sleep(0.5)
    _GIVEAWAY_PRICE_CACHE[cache_key] = hit
    return hit


def giveaway_sync_view(cfg, state):
    """供 Web / 状态页展示的赠送目录同步信息。"""
    meta = (state.data.get("giveaway_catalog") or {}) if state is not None else {}
    hours = max(0, cfg.int("GIVEAWAY_UPDATE_HOURS", 24)) if cfg is not None else 24
    return {
        "enabled": hours > 0,
        "interval_hours": hours,
        "last_attempt_at": meta.get("last_attempt_at") or "",
        "last_success_at": meta.get("last_success_at") or "",
        "last_failure_at": meta.get("last_failure_at") or "",
        "last_error": meta.get("last_error") or "",
        "last_source": meta.get("last_source") or "",
        "last_trigger": meta.get("last_trigger") or "",
        "last_count": int(meta.get("last_count") or 0),
        "last_priced_count": int(meta.get("last_priced_count") or 0),
        "last_added": int(meta.get("last_added") or 0),
        "consecutive_failures": int(meta.get("consecutive_failures") or 0),
        "next_check_at": meta.get("next_check_at") or "",
        "next_check_ts": float(meta.get("next_check_ts") or 0),
        "runtime_file": bool(cfg is not None and os.path.isfile(giveaway_runtime_path(cfg.data_dir))),
    }


def refresh_giveaway_catalog(cfg, log=None, state=None, notify=True, force=False, trigger="scheduled", now_ts=None):
    """拉取最新 Epic 历史赠送记录并增量合并到数据目录；全部来源失败时保留本地目录并发「无法访问」通知。"""
    if log is None:
        def log(*_a, **_k):
            pass
    now_ts = time.time() if now_ts is None else float(now_ts)
    base_now = now_local()
    now = base_now if now_ts == base_now.timestamp() else datetime.fromtimestamp(now_ts, base_now.tzinfo)
    if state is None:
        state = State.load(os.path.join(cfg.data_dir, "state.json"))
    set_giveaway_catalog_runtime_path(cfg.data_dir)
    log("开始更新 Epic 历史赠送目录（" + ("手动触发" if trigger == "manual" else "定时任务") + "）…")
    upstream, source, errors = fetch_giveaway_history(cfg, log)
    meta = dict(state.data.get("giveaway_catalog") or {})
    meta["last_attempt_at"] = iso_local(now)
    meta["last_attempt_ts"] = now_ts
    meta["last_trigger"] = trigger
    if upstream is None:
        kept = get_giveaway_catalog()
        retry_min = max(5, cfg.int("GIVEAWAY_UPDATE_RETRY_MIN", 60))
        nxt = now + timedelta(seconds=retry_min * 60)
        meta["last_error"] = "；".join(errors)[:500] or "全部来源均失败"
        meta["last_failure_at"] = iso_local(now)
        meta["consecutive_failures"] = int(meta.get("consecutive_failures") or 0) + 1
        meta["next_check_ts"] = nxt.timestamp()
        meta["next_check_at"] = iso_local(nxt)
        state.data["giveaway_catalog"] = meta
        state.save()
        log(
            f"赠送目录更新失败：已尝试 {len(errors)} 个来源均失败（{meta['last_error'][:180]}）；"
            f"继续使用本地目录（{kept.get('count') or 0} 款，更新于 {kept.get('updated_at') or '未知'}），{retry_min} 分钟后重试",
            "WARN",
        )
        notified = False
        if notify:
            detail = f"已尝试 {len(errors)} 个来源均失败（{'；'.join(errors[:3])}）"
            payload = build_unreachable_payload(
                "giveaway_catalog", "Epic 历史赠送目录更新失败", detail, [],
                {"log_hint": os.path.join(cfg.data_dir, "logs")}, now=now,
            )
            payload.update({
                "kept_count": int(kept.get("count") or 0),
                "kept_updated_at": kept.get("updated_at") or "",
                "sources_tried": len(errors),
            })
            notified = deliver_notification(cfg, state, payload, log, cooldown_key="giveaway_catalog")
        state.save()
        return {
            "ok": False, "errors": errors, "kept_count": int(kept.get("count") or 0),
            "notified": notified, "sync": giveaway_sync_view(cfg, state),
        }
    current = get_giveaway_catalog()
    merged, added = merge_giveaway_games(current.get("games") or [], upstream)
    # 只为缺原价的游戏补查（新增游戏通常 1-4 款）；单次最多 20 款，失败不影响目录同步
    price_budget = max(1, cfg.int("GIVEAWAY_PRICE_LOOKUP_LIMIT", 20))
    price_timeout = max(4, min(10, cfg.int("GIVEAWAY_UPDATE_TIMEOUT", 12)))
    priced_new = 0
    for g in merged:
        if int(g.get("price") or 0):
            continue
        if price_budget <= 0:
            break
        price_budget -= 1
        title = g.get("title") or ""
        hit = _resolve_giveaway_price(title, timeout=price_timeout)
        if hit:
            _, orig, pid, ns, ptitle = hit
            g["price"] = orig
            g["currency"] = "USD"
            g["price_id"] = pid
            g["price_namespace"] = ns
            titles = list(g.get("titles") or [title])
            if ptitle and ptitle not in titles:
                titles.append(ptitle)
            g["titles"] = titles
            priced_new += 1
    priced_count = sum(1 for g in merged if int(g.get("price") or 0))
    out = {
        "version": 1,
        "updated_at": now.date().isoformat(),
        "fetched_at": iso_local(now),
        "currency": "USD",
        "currency_note": "Epic 美区原价，金额单位为美分",
        "source": "josephmate/EpicFreeGamesList（多镜像回退）+ Epic Games Launcher GraphQL",
        "count": len(merged),
        "priced_count": priced_count,
        "games": merged,
    }
    runtime_path = giveaway_runtime_path(cfg.data_dir)
    os.makedirs(os.path.dirname(runtime_path), exist_ok=True)
    tmp_path = runtime_path + ".tmp"
    try:
        with open(tmp_path, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(out, fh, ensure_ascii=False, separators=(",", ":"))
        os.replace(tmp_path, runtime_path)
    except OSError:
        try:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        except OSError:
            pass
        raise
    _GIVEAWAY_CATALOG_CACHE.update({"path": "", "mtime": 0.0, "data": None})
    hours = max(0, cfg.int("GIVEAWAY_UPDATE_HOURS", 24))
    meta.update({
        "last_success_at": iso_local(now),
        "last_success_ts": now_ts,
        "last_error": "",
        "consecutive_failures": 0,
        "last_source": source,
        "last_count": len(merged),
        "last_priced_count": priced_count,
        "last_added": len(added),
    })
    if hours > 0:
        nxt = now + timedelta(hours=hours)
        meta["next_check_ts"] = nxt.timestamp()
        meta["next_check_at"] = iso_local(nxt)
    else:
        meta["next_check_ts"] = 0
        meta["next_check_at"] = ""
    state.data["giveaway_catalog"] = meta
    (state.data.get("notify") or {}).pop("unreachable:giveaway_catalog", None)
    state.save()
    log(
        f"赠送目录已更新：{len(merged)} 款（带原价 {priced_count} 款，本次新增 {len(added)} 款，补全原价 {priced_new} 款）；"
        f"来源 {source}；下次检查 {meta.get('next_check_at') or '已关闭自动更新'}"
    )
    return {
        "ok": True, "count": len(merged), "priced_count": priced_count,
        "added": len(added), "priced_new": priced_new, "source": source,
        "sync": giveaway_sync_view(cfg, state),
    }


def maybe_update_giveaway_catalog(cfg, state, log, now_ts=None):
    """守护进程每轮调用：到点才真正拉取，未到点直接返回 None。"""
    hours = max(0, cfg.int("GIVEAWAY_UPDATE_HOURS", 24))
    if hours <= 0:
        return None
    meta = state.data.get("giveaway_catalog") or {}
    now_ts = time.time() if now_ts is None else float(now_ts)
    next_ts = float(meta.get("next_check_ts") or 0)
    if next_ts and next_ts > now_ts:
        return None
    return refresh_giveaway_catalog(cfg, log, state=state, notify=True, trigger="scheduled", now_ts=now_ts)


def build_heartbeat_payload(cfg, state, now=None, uptime_s=None):
    """心跳：daemon 周期性发送，Webhook Hub 用「最近 N 分钟没有心跳 → 通知」做失联监测。"""
    now = now or now_local()
    lr = state.data.get("last_run") or {} if state is not None else {}
    hb = state.data.get("heartbeat") or {} if state is not None else {}
    last_txt = ""
    if lr.get("time"):
        last_txt = f"，最近检查 {lr.get('time')}（{lr.get('status') or '未知状态'}）"
    message = f"Epic 领取器心跳：运行正常（{APP_NAME} {APP_VERSION}，主机 {socket.gethostname()}）{last_txt}"
    extra = {
        "version": APP_VERSION,
        "heartbeat": True,
        "interval_min": max(1, cfg.int("HEARTBEAT_INTERVAL_MIN", 5)) if cfg is not None else 5,
        "last_run_status": lr.get("status") or "",
        "last_run_time": lr.get("time") or "",
        "beat_count": int(hb.get("count") or 0) + 1,
    }
    if uptime_s is not None:
        extra["uptime_s"] = round(float(uptime_s), 1)
    return _base_payload("heartbeat", "info", message, now, **extra)


def build_test_payload(event="test", now=None):
    """界面/命令行测试消息；event 可指定为某个真实事件以验证 Webhook Hub 路由规则。"""
    now = now or now_local()
    if event in ("claim_success", "claim_failed", "login_lost", "unreachable", "heartbeat"):
        message = f"【测试】Epic 免费游戏{EVENT_LABELS.get(event, event)}通知（模拟消息，不是真实领取结果）"
        return _base_payload(event, "info", message, now, test=True)
    return _base_payload(
        "test", "info",
        "Epic 免费游戏领取器 Webhook 测试消息（不是真正的领取结果）",
        now, test=True,
    )


def post_webhook(cfg, payload, log, url=None, channel="统一"):
    url = (url if url is not None else cfg.get("WEBHOOK_URL") or "").strip()
    if not url:
        log("未配置 Webhook 接收 URL，跳过 Webhook Hub 通知", "WARN")
        return False
    if not url.lower().startswith(("http://", "https://")):
        log("Webhook 接收 URL 不是合法的 http(s) 地址，跳过通知", "WARN")
        return False
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = Request(
        url,
        data=data,
        method="POST",
        headers={
            "Content-Type": "application/json; charset=utf-8",
            "User-Agent": f"{APP_NAME}/{APP_VERSION}",
        },
    )
    timeout = max(3, cfg.int("WEBHOOK_TIMEOUT", 10))
    try:
        with _HTTP_OPENER.open(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", "replace")[:200]
            ok = 200 <= resp.status < 300
            log(f"Webhook Hub {channel}渠道通知{'成功' if ok else '失败'}（{event_label(payload.get('event'))}，HTTP {resp.status}，{mask_secret(url)}）")
            return ok
    except Exception as exc:  # noqa: BLE001
        log(f"Webhook Hub {channel}渠道通知失败（{event_label(payload.get('event'))}，{mask_secret(url)}）: {exc}", "WARN")
        return False


def _event_switch_on(cfg, key, default=True):
    """配置里没有该键时按默认开启处理（兼容直接用 Config() 构造的精简配置/旧 env 文件）。"""
    if not key:
        return False
    if key not in cfg:
        return default
    return cfg.bool(key)


def notify_targets(cfg, event, is_test=False):
    """按事件返回要发送的 [(渠道名, URL)]，考虑各事件独立开关与特殊渠道。"""
    targets = []
    unified = (cfg.get("WEBHOOK_URL") or "").strip()
    special = (cfg.get("WEBHOOK_SPECIAL_URL") or "").strip()
    key = EVENT_SWITCH_KEYS.get(event)
    skey = SPECIAL_EVENT_SWITCH_KEYS.get(event)
    if is_test:
        if unified:
            targets.append(("统一", unified))
        if special and skey is not None:
            targets.append(("特殊", special))
        return targets
    if unified and (event == "heartbeat" or key is None or _event_switch_on(cfg, key)):
        targets.append(("统一", unified))
    if special and skey is not None and _event_switch_on(cfg, skey):
        targets.append(("特殊", special))
    return targets


def deliver_notification(cfg, state, payload, log, force=False, note="已发送", cooldown_key=None, cooldown=True):
    """按事件路由把 payload 发到统一 / 特殊渠道，记录通知历史，返回整体是否至少一个成功。

    - 未开启的事件：只记本地日志（不发通知），返回 False。
    - 冷却：同一 cooldown_key（默认 event + 消息摘要）在 NOTIFY_COOLDOWN_HOURS 内不重复推送。
    """
    event = payload.get("event") or "unknown"
    is_test = bool(payload.get("test"))
    targets = notify_targets(cfg, event, is_test=is_test)
    if not is_test and event not in ("test", "heartbeat") and not (_event_switch_on(cfg, EVENT_SWITCH_KEYS.get(event, "")) or (
        (cfg.get("WEBHOOK_SPECIAL_URL") or "").strip() and SPECIAL_EVENT_SWITCH_KEYS.get(event) and _event_switch_on(cfg, SPECIAL_EVENT_SWITCH_KEYS[event])
    )):
        log(f"事件「{event_label(event)}」的通知开关均已关闭，仅写本地记录", "INFO")
        record_notification(state, payload, False, note="该事件通知开关已关闭，未发送")
        return False
    if not targets:
        unified_on = _event_switch_on(cfg, EVENT_SWITCH_KEYS.get(event, "")) if event in EVENT_SWITCH_KEYS else True
        if not (cfg.get("WEBHOOK_URL") or "").strip() and not (cfg.get("WEBHOOK_SPECIAL_URL") or "").strip():
            log("未配置 Webhook 接收 URL：通知只写本地日志（可在界面「设置」或 epic-claimer.env 配置）", "WARN")
            record_notification(state, payload, False, note="未配置 Webhook 接收 URL，未发送")
        elif event in ("heartbeat",) and not (cfg.get("WEBHOOK_URL") or "").strip():
            log("未配置 WEBHOOK_URL，跳过心跳发送", "WARN")
        elif not unified_on and event in EVENT_SWITCH_KEYS:
            log(f"事件「{event_label(event)}」的统一渠道开关已关闭，仅写本地记录")
            record_notification(state, payload, False, note="统一渠道该事件开关已关闭，未发送")
        else:
            log(f"事件「{event_label(event)}」没有可用的通知渠道，仅写本地记录", "WARN")
            record_notification(state, payload, False, note="没有可用的通知渠道，未发送")
        return False

    now_ts = time.time()
    if cooldown and not is_test and event != "heartbeat":
        sig = (cooldown_key or event + ":" + str(payload.get("message") or "")[:120])[:200]
        s = f"{event}:{sig}"
        cooldown_sec = max(0, cfg.int("NOTIFY_COOLDOWN_HOURS", 12)) * 3600
        last = float((state.data.get("notify") or {}).get(s) or 0)
        if not force and cooldown_sec and now_ts - last < cooldown_sec:
            log(f"事件「{event_label(event)}」{int((now_ts - last) // 60)} 分钟前已通知过，冷却期内不再重复推送")
            record_notification(state, payload, False, note="仍在通知冷却期内，未重复推送")
            return False
        ck = s
    else:
        ck = None

    any_ok = False
    for channel, url in targets:
        ok = post_webhook(cfg, payload, log, url=url, channel=channel)
        record_notification(state, payload, ok, note=(f"{note}（{channel}渠道）" if ok else f"发送失败（{channel}渠道）"), channel=channel)
        any_ok = any_ok or ok
    if any_ok and ck:
        bucket = state.data.setdefault("notify", {})
        bucket[ck] = now_ts
        if len(bucket) > 100:
            for k in sorted(bucket, key=lambda k: bucket[k])[:-100]:
                bucket.pop(k, None)
    return any_ok


def notify_failures(cfg, state, failures, run_info, log, force=False):
    """领取失败事件（兼容旧调用）。"""
    if not failures:
        return False
    payload = build_failure_payload(failures, run_info)
    return deliver_notification(cfg, state, payload, log, force=force, cooldown_key=webhook_signature(failures))


def clear_alert_cooldowns(state):
    """领取恢复正常后清掉登录丢失 / 无法访问的冷却，下一次异常能立刻告警。"""
    bucket = state.data.get("notify") or {}
    for k in list(bucket):
        if k.startswith(("login_lost:", "unreachable:")):
            bucket.pop(k, None)


def maybe_send_heartbeat(cfg, state, log, runner=None, force=False):
    """按 HEARTBEAT_INTERVAL_MIN 发心跳到统一渠道；返回是否发送成功。"""
    if not force:
        if not _event_switch_on(cfg, "HEARTBEAT_ENABLED"):
            return False
        if not (cfg.get("WEBHOOK_URL") or "").strip():
            return False
    interval = max(1, cfg.int("HEARTBEAT_INTERVAL_MIN", 5)) * 60
    hb = state.data.setdefault("heartbeat", {})
    now_ts = time.time()
    last = float(hb.get("last_sent_ts") or 0)
    if not force and last and now_ts - last < interval - 5:
        return False
    uptime = (now_ts - runner.started_at) if runner is not None else None
    payload = build_heartbeat_payload(cfg, state, uptime_s=uptime)
    targets = notify_targets(cfg, "heartbeat")
    any_ok = False
    for channel, url in targets:
        ok = post_webhook(cfg, payload, log, url=url, channel=channel)
        any_ok = any_ok or ok
    hb["last_attempt_ts"] = now_ts
    hb["last_attempt"] = iso_local()
    hb["last_sent_ts"] = now_ts if any_ok else last
    if any_ok:
        hb["last_ok"] = iso_local()
        hb["last_error"] = ""
        hb["count"] = int(hb.get("count") or 0) + 1
    else:
        hb["last_error"] = "发送失败（Webhook Hub 不可达或返回错误）"
    hb["interval_min"] = max(1, cfg.int("HEARTBEAT_INTERVAL_MIN", 5))
    state.save()
    return any_ok


# ---------------------------------------------------------------------------
# 安全验证阻断、每日状态检查与未领取到期提醒
# ---------------------------------------------------------------------------
def game_promo_end_ts(game):
    """返回限免结束时间戳（秒）；无法解析返回 0。"""
    try:
        ts = float(game.get("end_epoch") or 0)
        if ts > 0:
            return ts
    except (TypeError, ValueError):
        pass
    dt = parse_iso(game.get("end"))
    return dt.timestamp() if dt else 0.0


def game_is_one_day(game):
    """限免有效期只有一天（≤ 24 小时）的场次。"""
    s = parse_iso(game.get("start"))
    e = parse_iso(game.get("end"))
    if s and e:
        return (e - s).total_seconds() <= 24 * 3600 + 300
    end_ts = game_promo_end_ts(game)
    return bool(end_ts and 0 < end_ts - time.time() <= 24 * 3600 + 300)


def game_is_last_day(game, now_ts=None):
    """按本地日期判断今天是否为该限免的最后一天。"""
    end_ts = game_promo_end_ts(game)
    if not end_ts:
        return False
    now_ts = time.time() if now_ts is None else now_ts
    end_dt = datetime.fromtimestamp(end_ts).astimezone()
    now_dt = datetime.fromtimestamp(now_ts).astimezone()
    return end_dt.date() == now_dt.date()


def _reminder_key(offer_id, end):
    return f"{offer_id or ''}|{end or ''}"


def mark_verification_blocked(state, item, now=None):
    """记录某场限免领取时遇到安全验证，后续自动计划不再重复撞验证（手动「立即领取」仍可重试）。"""
    now = now or now_local()
    offer_id = (item or {}).get("offer_id") or ""
    end = (item or {}).get("promo_end") or (item or {}).get("end") or ""
    if not offer_id:
        return None
    key = _reminder_key(offer_id, end)
    block = {
        "offer_id": offer_id,
        "title": (item or {}).get("title") or "",
        "end": end,
        "end_epoch": game_promo_end_ts(item),
        "since": iso_local(now),
        "since_ts": now.timestamp(),
        "reason": (item or {}).get("reason") or "需要安全验证",
    }
    state.data.setdefault("verification_blocks", {})[key] = block
    return block


def is_verification_blocked(state, game, now_ts=None):
    blocks = state.data.get("verification_blocks") or {}
    key = _reminder_key((game or {}).get("offer_id"), (game or {}).get("end"))
    block = blocks.get(key)
    if not isinstance(block, dict):
        return False
    end_ts = game_promo_end_ts(game)
    now_ts = time.time() if now_ts is None else now_ts
    if end_ts and now_ts >= end_ts:
        blocks.pop(key, None)
        return False
    return True


def clear_verification_block(state, offer_id, end=None):
    blocks = state.data.get("verification_blocks") or {}
    for key, block in list(blocks.items()):
        if block.get("offer_id") != offer_id:
            continue
        if end is not None and end != "" and block.get("end") and block.get("end") != end:
            continue
        blocks.pop(key, None)


def prune_verification_blocks(state, now_ts=None):
    blocks = state.data.get("verification_blocks") or {}
    now_ts = time.time() if now_ts is None else now_ts
    for key, block in list(blocks.items()):
        end_ts = float(block.get("end_epoch") or 0)
        if end_ts and now_ts >= end_ts:
            blocks.pop(key, None)


def cancel_reminder(state, offer_id, end=None):
    reminders = state.data.get("reminders") or {}
    for rem in reminders.values():
        if rem.get("offer_id") != offer_id:
            continue
        if end is not None and end != "" and rem.get("end") and rem.get("end") != end:
            continue
        if rem.get("status") == "active":
            rem["status"] = "cancelled"
            rem["next_ts"] = 0


def ensure_reminder(cfg, state, game, now_ts, kind, log=None):
    """为未领取的限免安排提醒：立即发送第 1 次，之后按 REMINDER_INTERVAL_MIN 重复到 REMINDER_COUNT 次。"""
    if not cfg.bool("REMINDER_ENABLED"):
        return None
    key = _reminder_key(game.get("offer_id"), game.get("end"))
    reminders = state.data.setdefault("reminders", {})
    old = reminders.get(key)
    if isinstance(old, dict) and old.get("status") in ("active", "done"):
        return old
    end_ts = game_promo_end_ts(game)
    if end_ts and now_ts >= end_ts:
        return None
    total = max(1, cfg.int("REMINDER_COUNT", 3))
    interval = max(1, cfg.int("REMINDER_INTERVAL_MIN", 60))
    rem = {
        "key": key,
        "offer_id": game.get("offer_id") or "",
        "title": game.get("title") or "?",
        "start": game.get("start") or "",
        "end": game.get("end") or "",
        "end_epoch": end_ts,
        "one_day": bool(game_is_one_day(game)),
        "kind": kind,
        "status": "active",
        "count": 0,
        "created_ts": now_ts,
        "created_at": iso_local(datetime.fromtimestamp(now_ts).astimezone()),
        "next_ts": now_ts,
        "next_at": iso_local(datetime.fromtimestamp(now_ts).astimezone()),
        "last_sent_ts": 0,
        "last_sent_at": "",
    }
    reminders[key] = rem
    if log:
        reason = "仅一天有效期，检测后立即提醒" if kind == "one_day" else "今天是有效期最后一天"
        log(f"已安排未领取提醒：《{rem['title']}》（{reason}，免费至 {rem['end'] or '未知'}）；立即发送第 1 次，之后每 {interval} 分钟一次，共 {total} 次")
    return rem


def handle_reminders_for_games(cfg, state, games, now_ts, log=None, include_last_day=False):
    """同步当前免费游戏：已领取则取消提醒/解除验证阻断；未领取的仅一天场次/最后一天场次安排提醒。"""
    for g in games or []:
        if state.is_done(g):
            cancel_reminder(state, g.get("offer_id"), g.get("end"))
            clear_verification_block(state, g.get("offer_id"), g.get("end"))
            continue
        if not cfg.bool("REMINDER_ENABLED"):
            continue
        if game_is_one_day(g):
            ensure_reminder(cfg, state, g, now_ts, "one_day", log)
        elif include_last_day and game_is_last_day(g, now_ts):
            ensure_reminder(cfg, state, g, now_ts, "last_day", log)


def sync_reminders_after_run(cfg, state, log):
    """每次领取运行结束后：为仅一天有效期的未领取游戏立即安排提醒；已领取的取消。"""
    current = (state.data.get("last_offers") or {}).get("current") or []
    if not current:
        return
    handle_reminders_for_games(cfg, state, current, time.time(), log, include_last_day=False)
    prune_reminders(state)
    state.save()


def prune_reminders(state, now_ts=None, keep=80):
    reminders = state.data.get("reminders") or {}
    now_ts = time.time() if now_ts is None else now_ts
    for key, rem in list(reminders.items()):
        end_epoch = float(rem.get("end_epoch") or 0)
        created = float(rem.get("created_ts") or 0)
        if (end_epoch and end_epoch < now_ts - 7 * 86400) or (created and created < now_ts - 30 * 86400):
            reminders.pop(key, None)
    if len(reminders) > keep:
        for key in sorted(reminders, key=lambda k: reminders[k].get("created_ts") or 0)[:-keep]:
            reminders.pop(key, None)


def build_reminder_payload(rem, count, total, now=None):
    """未领取到期提醒：复用 claim_failed 事件以命中 Webhook Hub 现有「领取结果通知」路由，kind 区分提醒。"""
    now = now or now_local()
    title = rem.get("title") or "?"
    expires = rem.get("end") or "未知"
    kind_text = "仅限今日" if rem.get("one_day") else "今天是最后一天"
    message = (
        f"Epic 领取提醒（第 {count}/{total} 次）：《{title}》尚未领取（{kind_text}，免费有效期至 {expires}）。"
        "请打开飞牛「Chrome 浏览器」访问 https://store.epicgames.com 手动完成验证并领取；领取成功后将停止提醒。"
        f"时间 {now.strftime('%Y-%m-%d %H:%M:%S')}"
    )
    return _base_payload(
        "claim_failed", "warn", message, now,
        kind="expiry_reminder",
        offer_id=rem.get("offer_id") or "",
        title=title,
        expires_at=expires,
        reminder_count=int(count),
        reminder_total=int(total),
        one_day=bool(rem.get("one_day")),
    )


def process_due_reminders(cfg, state, log, now_ts=None):
    """发送到期的未领取提醒；返回本次发送条数。"""
    if not cfg.bool("REMINDER_ENABLED"):
        return 0
    now_ts = time.time() if now_ts is None else now_ts
    total = max(1, cfg.int("REMINDER_COUNT", 3))
    interval_sec = max(1, cfg.int("REMINDER_INTERVAL_MIN", 60)) * 60
    reminders = state.data.get("reminders") or {}
    sent = 0
    changed = False
    for key, rem in list(reminders.items()):
        if rem.get("status") != "active":
            continue
        end_epoch = float(rem.get("end_epoch") or 0)
        if end_epoch and now_ts >= end_epoch:
            rem["status"] = "expired"
            rem["next_ts"] = 0
            changed = True
            log(f"领取提醒结束：《{rem.get('title') or '?'}》限免已过期，停止后续提醒")
            continue
        if state.is_done({"offer_id": rem.get("offer_id"), "end": rem.get("end")}):
            rem["status"] = "cancelled"
            rem["next_ts"] = 0
            changed = True
            log(f"领取提醒取消：《{rem.get('title') or '?'}》已领取/已在库")
            continue
        next_ts = float(rem.get("next_ts") or 0)
        if next_ts and now_ts < next_ts:
            continue
        count = int(rem.get("count") or 0) + 1
        payload = build_reminder_payload(rem, count, total, datetime.fromtimestamp(now_ts).astimezone())
        ok = deliver_notification(cfg, state, payload, log, cooldown=False,
                                  note=f"领取提醒第 {count}/{total} 次")
        rem["count"] = count
        rem["last_sent_ts"] = now_ts
        rem["last_sent_at"] = iso_local(datetime.fromtimestamp(now_ts).astimezone())
        rem["last_ok"] = bool(ok)
        if count >= total:
            rem["status"] = "done"
            rem["next_ts"] = 0
            rem["next_at"] = ""
        else:
            rem["next_ts"] = now_ts + interval_sec
            rem["next_at"] = iso_local(datetime.fromtimestamp(rem["next_ts"]).astimezone())
        log(f"领取提醒第 {count}/{total} 次{'已发送' if ok else '未发送（通知渠道不可用或开关关闭）'}：《{rem.get('title') or '?'}》")
        sent += 1
        changed = True
    prune_reminders(state, now_ts)
    if changed:
        state.save()
    return sent


def daily_status_check(cfg, state, log, now=None):
    """每天下午（默认 18:00）检查当前免费游戏是否已领取，并安排最后一天/仅一天场次的提醒。"""
    now = now or now_local()
    now_ts = now.timestamp()
    started = time.time()
    hhmm = cfg.daily_check_time()
    label = f"{hhmm[0]:02d}:{hhmm[1]:02d}" if hhmm else "每日"
    log(f"===== 开始每日 {label} 领取状态检查 =====")
    try:
        payload = fetch_free_games(cfg)
    except Exception as exc:  # noqa: BLE001
        log(f"每日状态检查：获取 Epic 免费游戏列表失败: {exc}", "ERROR")
        state.data["daily_check"] = {"time": iso_local(now), "ok": False, "error": str(exc)}
        state.save()
        return {"ok": False, "error": str(exc)}
    games = parse_free_games(payload, now)
    remember_offers(state, games, now)
    current, upcoming = games["current"], games["upcoming"]
    state.data["last_offers"] = {"time": iso_local(now), "current": current, "upcoming": upcoming}
    library = load_library(cfg)
    login_state = (state.data.get("login") or {}).get("state") or ""
    library_synced = False
    try:
        probe = probe_browser(cfg, log, want_library=True, force_library=True)
        login = probe.get("login") or {}
        if login.get("state"):
            login_state = login.get("state") or login_state
            state.data["login"] = login
        raw = probe.get("library") or {}
        if raw.get("ok") and not raw.get("skipped"):
            library = save_library_snapshot(
                cfg, raw.get("items") or [], pages=raw.get("pages") or 0, now_ts=now_ts,
                login_state=login_state, truncated=bool(raw.get("truncated")),
                next_page_token=raw.get("next_page_token") or "",
            )
            library_synced = True
        elif raw and raw.get("ok") is False and not raw.get("skipped"):
            record_library_error(cfg, raw.get("error") or "读取 Epic 订单历史失败")
    except Exception as exc:  # noqa: BLE001
        log(f"每日状态检查：探测 Epic 登录态/账号库失败（继续用本地记录核对）: {exc}", "WARN")
    marked = apply_library_to_state(state, library, current, now)
    checked = []
    for g in current:
        done = state.is_done(g)
        checked.append({
            "offer_id": g.get("offer_id"),
            "title": g.get("title"),
            "status": "done" if done else "unclaimed",
            "end": g.get("end") or "",
            "one_day": bool(game_is_one_day(g)),
            "last_day": bool(game_is_last_day(g, now_ts)),
        })
        if done:
            cancel_reminder(state, g.get("offer_id"), g.get("end"))
            clear_verification_block(state, g.get("offer_id"), g.get("end"))
    handle_reminders_for_games(cfg, state, current, now_ts, log, include_last_day=True)
    reminders_sent = process_due_reminders(cfg, state, log, now_ts)
    state.data["daily_check"] = {
        "time": iso_local(now),
        "ok": True,
        "login_state": login_state,
        "library_synced": library_synced,
        "marked": [g.get("title") for g in marked],
        "current": checked,
        "reminders_sent": reminders_sent,
        "duration_s": round(time.time() - started, 1),
    }
    state.save()
    done_n = sum(1 for c in checked if c["status"] == "done")
    log(
        f"每日状态检查完成：当前免费 {len(current)} 个，已领取 {done_n} 个，未领取 {len(current) - done_n} 个"
        + (f"，已在库核对 {len(marked)} 个" if marked else "")
        + (f"，本次发出提醒 {reminders_sent} 条" if reminders_sent else "")
    )
    return {"ok": True, "current": checked, "reminders_sent": reminders_sent}


def maybe_run_daily_check(cfg, state, log, now=None):
    """到每日状态检查时间就运行一次 daily_status_check；返回是否执行。"""
    hhmm = cfg.daily_check_time()
    if not hhmm:
        return False
    now = now or now_local()
    now_ts = now.timestamp()
    sig = f"{hhmm[0]:02d}:{hhmm[1]:02d}"
    changed = False
    if state.data.get("daily_check_sig") != sig or not state.data.get("next_daily_check_ts"):
        state.data["daily_check_sig"] = sig
        today_dt = now.replace(hour=hhmm[0], minute=hhmm[1], second=0, microsecond=0)
        state.data["next_daily_check_ts"] = today_dt.timestamp() if today_dt <= now else compute_next_scheduled(now, [hhmm])
        state.data["next_daily_check_at"] = iso_local(datetime.fromtimestamp(state.data["next_daily_check_ts"]).astimezone())
        changed = True
    next_ts = float(state.data.get("next_daily_check_ts") or 0)
    if not next_ts or now_ts < next_ts:
        if changed:
            state.save()
        return False
    next_ts2 = compute_next_scheduled(now, [hhmm])
    state.data["next_daily_check_ts"] = next_ts2
    state.data["next_daily_check_at"] = iso_local(datetime.fromtimestamp(next_ts2).astimezone()) if next_ts2 else ""
    state.save()
    daily_status_check(cfg, state, log, now)
    return True


# ---------------------------------------------------------------------------
# 单次运行
# ---------------------------------------------------------------------------
def run_once(cfg, state, log, dry_run=False, check_only=False, trigger=""):
    """单次运行入口：创建运行轨迹（Journal），异常时也能在 finally 中收尾。"""
    journal = None
    try:
        journal = Journal(journal_root(cfg), log=log, trigger=trigger or ("cli" if not check_only else "check"),
                          dry_run=dry_run, check_only=check_only)
    except Exception as exc:  # noqa: BLE001
        log(f"初始化运行轨迹失败（继续执行）: {exc}", "WARN")
        journal = None
    try:
        rc = _run_once_inner(cfg, state, log, dry_run=dry_run, check_only=check_only, journal=journal, trigger=trigger)
        try:
            if not check_only and not dry_run and (state.data.get("last_run") or {}).get("status") != "api_error":
                sync_reminders_after_run(cfg, state, log)
        except Exception as exc:  # noqa: BLE001
            log(f"同步未领取提醒失败（忽略并继续）: {exc}", "WARN")
        return rc
    finally:
        if journal is not None:
            if not journal.finished:
                journal.finish("error", error="运行提前结束（未正常收尾）")
            lr = state.data.get("last_run")
            if isinstance(lr, dict) and lr.get("journal_id") != journal.run_id:
                lr["journal_id"] = journal.run_id
                try:
                    state.save()
                except Exception:  # noqa: BLE001
                    pass


def _run_once_inner(cfg, state, log, dry_run=False, check_only=False, journal=None, trigger=""):
    started = time.time()
    now = now_local()
    log_hint = os.path.join(cfg.data_dir, "logs")
    log(f"===== 开始检查 Epic 免费游戏（{now.strftime('%Y-%m-%d %H:%M:%S')}）{' [dry-run]' if dry_run else ''} =====")
    if journal:
        journal.step("run_start", f"开始检查 Epic 免费游戏（{now.strftime('%Y-%m-%d %H:%M:%S')}）{' [dry-run]' if dry_run else ''}{' [check]' if check_only else ''}")

    log_hint = os.path.join(cfg.data_dir, "logs")
    try:
        payload = fetch_free_games(cfg)
    except Exception as exc:  # noqa: BLE001
        log(f"获取 Epic 免费游戏列表失败: {exc}", "ERROR")
        if journal:
            journal.step("free_games_error", f"获取 Epic 免费游戏列表失败: {exc}", level="error")
        alert = build_unreachable_payload("epic_api", "Epic 免费游戏列表接口", str(exc), [], {"log_hint": log_hint})
        deliver_notification(cfg, state, alert, log, cooldown_key="epic_api")
        state.data["last_run"] = {"time": iso_local(now), "status": "api_error", "error": str(exc), "duration_s": round(time.time() - started, 1)}
        state.data["next_retry_ts"] = time.time() + max(5, cfg.int("RETRY_COOLDOWN_MIN", 180)) * 60
        state.save()
        if journal:
            journal.finish("api_error", error=str(exc))
        return 1

    games = parse_free_games(payload, now)
    remember_offers(state, games, now)
    current, upcoming = games["current"], games["upcoming"]
    log(f"当前免费 {len(current)} 个" + (": " + "、".join(g["title"] for g in current) if current else "（暂无）"))
    if upcoming:
        log("即将免费: " + "、".join(f"{g['title']}（{g['start']} 起）" for g in upcoming[:5]))
    if journal:
        journal.step("free_games", f"当前免费 {len(current)} 个" + (": " + "、".join(g["title"] for g in current) if current else "（暂无）")
                     + (f"；即将免费: " + "、".join(g["title"] for g in upcoming[:5]) if upcoming else ""))

    state.data["last_offers"] = {"time": iso_local(now), "current": current, "upcoming": upcoming}

    if not current:
        log("当前没有可领取的免费游戏，本次结束")
        state.data["last_run"] = {"time": iso_local(now), "status": "no_free_games", "duration_s": round(time.time() - started, 1)}
        state.data["next_retry_ts"] = 0
        state.save()
        if journal:
            journal.finish("no_free_games", summary={"current": 0})
        return 0

    library = load_library(cfg)
    cache_marked = []
    if not check_only:
        cache_marked = apply_library_to_state(state, library, current, now)
        if cache_marked:
            log("Epic 账号库已拥有（跳过）: " + "、".join(g["title"] for g in cache_marked))
            if journal:
                journal.step("library_match", "Epic 账号库已拥有（跳过）: " + "、".join(g["title"] for g in cache_marked))

    pending = [g for g in current if not state.is_done(g)]
    done_already = [g for g in current if state.is_done(g)]
    if done_already:
        log("已完成（跳过）: " + "、".join(g["title"] for g in done_already))
        if journal:
            journal.step("skip_done", "已完成（跳过）: " + "、".join(g["title"] for g in done_already))

    results = [] if check_only else [make_result(g, "already_owned", "已在 Epic 库中", "Epic 账号订单历史确认已拥有") for g in cache_marked]
    failures = []
    blocked_games = []
    aborted_verification = False
    if not check_only and trigger not in ("run_now", "cli"):
        prune_verification_blocks(state)
        blocked_games = [g for g in pending if is_verification_blocked(state, g)]
        if blocked_games:
            log("上次遇到安全验证，已暂停自动领取: " + "、".join(g["title"] for g in blocked_games)
                + "（每天 18:00 检查是否已领取；可手动「立即领取」重试或在飞牛 Chrome 手动领取）")
            if journal:
                journal.step("verification_blocked", "上次遇到安全验证，已暂停自动领取: " + "、".join(g["title"] for g in blocked_games), level="warn")
            pending = [g for g in pending if not is_verification_blocked(state, g)]

    if not pending:
        if blocked_games:
            state.data["last_run"] = {
                "time": iso_local(now), "status": "verification_blocked", "results": results,
                "blocked": [g.get("title") for g in blocked_games],
                "duration_s": round(time.time() - started, 1),
            }
            state.data["next_retry_ts"] = 0
            state.save()
            if journal:
                journal.finish("verification_blocked", summary={"current": len(current), "blocked": len(blocked_games)})
            return 0
        log("当前免费游戏均已完成，本次无需打开浏览器")
        state.data["last_run"] = {"time": iso_local(now), "status": "all_done", "results": results, "duration_s": round(time.time() - started, 1)}
        state.data["next_retry_ts"] = 0
        state.save()
        if journal:
            journal.finish("all_done", summary={"current": len(current), "pending": 0, "library_owned": len(cache_marked)})
        return 0

    # ---- CDP / 浏览器 ----
    try:
        ver = cdp_version()
        browser_name = ver.get("Browser") or "未知"
        log(f"CDP 已连通: {cdp_base()}（{browser_name}）")
        if journal:
            journal.step("cdp_connected", f"CDP 已连通: {cdp_base()}（{browser_name}）")
    except Exception as exc:  # noqa: BLE001
        log(f"无法连接 Chrome 浏览器 CDP（{cdp_base()}）: {exc}", "ERROR")
        if journal:
            journal.step("cdp_error", f"无法连接 Chrome 浏览器 CDP（{cdp_base()}）: {exc}", level="error")
        failures = [dict(make_result(g, "failed", "Chrome 浏览器 CDP 不可达", f"请确认飞牛「Chrome 浏览器」应用已安装并在运行（{exc}）")) for g in pending]
        if check_only:
            log("检查结果：CDP 不可达（--check 只做诊断，不记录状态、不发通知）")
            if journal:
                journal.finish("browser_unreachable", error=str(exc))
            return 1
        for g, f in zip(pending, failures):
            state.record(g, f, now)
        alert = build_unreachable_payload(
            "chrome_cdp", "飞牛「Chrome 浏览器」CDP", f"{cdp_base()}：{exc}", pending, {"log_hint": log_hint}
        )
        _finish_run(cfg, state, log, started, results, failures, "browser_unreachable", alert=alert)
        if journal:
            journal.finish("browser_unreachable", summary={"failures": len(failures)}, error=str(exc))
        return 1

    debug_dir = os.path.join(cfg.data_dir, "debug")
    tab = None
    page = None
    try:
        tab = cdp_new_tab("about:blank")
        page = Page(tab, log)
        if journal:
            journal.step("browser_tab", f"已通过 CDP 创建新标签页（about:blank）并连接")
        login_state, login_detail = check_login(page, cfg, log)
        log(f"Epic 登录态: {login_state}（{login_detail}）")
        state.data["login"] = default_login_view(login_state, login_detail, checked_at=iso_local(), browser=browser_name)
        if journal:
            journal.step("login_check", f"Epic 登录态: {login_state}（{login_detail}）", page=page,
                         screenshot=True, level="warn" if login_state != "logged_in" else "info")
        if login_state != "logged_in":
            reason_map = {
                "not_logged_in": ("未登录 Epic 账号", "请在飞牛「Chrome 浏览器」里打开 https://www.epicgames.com 登录一次 Epic 账号"),
                "security_check": ("被安全验证拦截", "Chrome 浏览器打开 store.epicgames.com 出现人机验证时需要手动通过一次"),
            }
            reason, hint = reason_map.get(login_state, ("无法确认 Epic 登录态", login_detail))
            if check_only:
                log(f"检查结果：CDP 可用，但 Epic 登录态异常 —— {reason}（{login_detail}）；--check 只做诊断，不记录状态、不发通知")
                _dump_debug(debug_dir, {"offer_id": login_state, "title": "登录态异常：" + reason},
                            page.snapshot() if page else {}, suffix="-login", page=page, log=log)
                if journal:
                    journal.finish("login_" + login_state, error=reason)
                return 1
            # 登录丢失 / 安全验证时保存现场截图与页面文本，方便后续优化
            try:
                dbg = _dump_debug(debug_dir, {"offer_id": login_state, "title": "登录态异常：" + reason},
                                  page.snapshot() if page else {}, suffix="-login", page=page, log=log)
            except Exception:  # noqa: BLE001
                dbg = {}
            failures = []
            for g in pending:
                f = dict(make_result(g, "failed", reason, hint))
                if login_state == "security_check":
                    f["failure_kind"] = "verification_required"
                if dbg.get("screenshot"):
                    f["debug_screenshot"] = dbg["screenshot"]
                if dbg.get("text"):
                    f["debug_text"] = dbg["text"]
                failures.append(f)
            for g, f in zip(pending, failures):
                state.record(g, f, now)
            alert = build_login_lost_payload(login_state, login_detail, pending, {"log_hint": log_hint})
            _finish_run(cfg, state, log, started, results, failures, login_state, alert=alert)
            if journal:
                journal.finish(login_state, summary={"failures": len(failures)}, error=reason)
            return 1

        # 登录正常后再核对 Epic 账号库（订单历史）；缓存未过期则直接复用，避免重复探测
        if not check_only and library_stale(cfg, library):
            if journal:
                journal.step("library_sync_start", "登录正常，正在核对 Epic 账号库（订单历史）…")
            raw = fetch_library_orders(page, cfg, log)
            if raw.get("ok"):
                library = save_library_snapshot(
                    cfg, raw.get("items") or [], pages=raw.get("pages") or 0, login_state=login_state,
                    truncated=bool(raw.get("truncated")), next_page_token=raw.get("next_page_token") or "",
                )
                marked_now = apply_library_to_state(state, library, current, now)
                if marked_now:
                    log("Epic 账号库确认已在库（跳过领取）: " + "、".join(g["title"] for g in marked_now))
                    if journal:
                        journal.step("library_match", "Epic 账号库确认已在库（跳过领取）: " + "、".join(g["title"] for g in marked_now))
                    results.extend(
                        make_result(g, "already_owned", "已在 Epic 库中", "Epic 账号订单历史确认已拥有")
                        for g in marked_now
                    )
                sync_msg = (
                    f"Epic 账号库已同步：订单历史 {raw.get('pages') or 0} 页 / {len(raw.get('items') or [])} 条，"
                    f"共 {library.get('count') or 0} 个条目；当前免费命中 {len(marked_now)} 个已在库"
                )
                if library.get("truncated"):
                    sync_msg += "（达到分页或时间上限，可能仍有更早的订单未读完）"
                log(sync_msg)
                if journal:
                    journal.step("library_sync", sync_msg)
                pending = [g for g in current if not state.is_done(g) and not (trigger not in ("run_now", "cli") and is_verification_blocked(state, g))]
                done_already = [g for g in current if state.is_done(g)]
                blocked_games = [g for g in current if not state.is_done(g) and trigger not in ("run_now", "cli") and is_verification_blocked(state, g)]
                state.save()
                if not pending:
                    if blocked_games:
                        log("上次遇到安全验证，已暂停自动领取: " + "、".join(g["title"] for g in blocked_games))
                        state.data["last_run"] = {
                            "time": iso_local(now), "status": "verification_blocked",
                            "results": [{k: r.get(k) for k in ("offer_id", "title", "status", "reason", "detail")} for r in results],
                            "blocked": [g.get("title") for g in blocked_games],
                            "duration_s": round(time.time() - started, 1),
                        }
                        state.data["next_retry_ts"] = 0
                        state.save()
                        if journal:
                            journal.finish("verification_blocked", summary={"current": len(current), "blocked": len(blocked_games)})
                        return 0
                    log("Epic 账号库确认当前免费游戏均已在库，本次无需领取")
                    state.data["last_run"] = {
                        "time": iso_local(now), "status": "all_done",
                        "results": [{k: r.get(k) for k in ("offer_id", "title", "status", "reason", "detail")} for r in results],
                        "duration_s": round(time.time() - started, 1),
                    }
                    state.data["next_retry_ts"] = 0
                    state.save()
                    if journal:
                        journal.finish("all_done", summary={
                            "current": len(current), "pending": 0, "library_owned": len(marked_now),
                        })
                    return 0
            else:
                err = raw.get("error") or "读取 Epic 订单历史失败"
                record_library_error(cfg, err)
                log(f"Epic 账号库同步失败（继续按原流程领取）: {err}", "WARN")
                if journal:
                    journal.step("library_error", f"Epic 账号库同步失败（继续按原流程领取）: {err}", level="warn")

        if check_only:
            log("检查完成：CDP 可用、Epic 已登录、" + str(len(pending)) + " 个免费游戏待领取（--check 不实际领取）")
            state.data["last_run"] = {"time": iso_local(now), "status": "check_ok", "pending": len(pending), "duration_s": round(time.time() - started, 1)}
            state.save()
            if journal:
                journal.finish("check_ok", summary={"pending": len(pending), "current": len(current)})
            return 0

        limit = max(0, cfg.int("MAX_CLAIMS_PER_RUN", 0))
        todo = pending[:limit] if limit else pending
        for g in todo:
            try:
                res = claim_one(page, g, cfg, log, dry_run=dry_run, debug_dir=debug_dir, journal=journal)
            except Exception as exc:  # noqa: BLE001
                log(f"领取《{g['title']}》异常: {exc}", "ERROR")
                if journal:
                    journal.step("claim_error", f"领取《{g['title']}》异常: {exc}", page=page, screenshot=True, level="error")
                res = make_result(g, "failed", "脚本异常", str(exc))
            results.append(res)
            state.record(g, res, now)
            if res.get("status") in ("claimed", "already_owned"):
                mark_library_owned(
                    cfg, g, title=g.get("title") or "",
                    source="app_claim" if res.get("status") == "claimed" else "checkout_already_owned",
                )
            if res.get("status") in ("claimed", "already_owned", "unavailable_region"):
                clear_verification_block(state, g.get("offer_id"), g.get("end"))
                cancel_reminder(state, g.get("offer_id"), g.get("end"))
            if res["status"] == "failed":
                failures.append(res)
                if res.get("failure_kind") == "verification_required":
                    aborted_verification = True
                    # 安全验证是会话级阻断：本轮所有待领取游戏一并暂停自动尝试，之后每天 18:00 检查是否领取
                    for pg in pending:
                        mark_verification_blocked(state, {
                            "offer_id": pg.get("offer_id"), "title": pg.get("title"),
                            "promo_end": pg.get("end"), "end_epoch": game_promo_end_ts(pg),
                            "reason": "遇到安全验证，已中断本次领取",
                        })
                    log("遇到安全验证，已中断本次领取（不再继续尝试其余游戏；之后每天 18:00 检查是否领取，有效期最后一天 18:00 起提醒）", "WARN")
                    if journal:
                        journal.step("verification_abort", "遇到安全验证，已中断本次领取；等待每天 18:00 状态检查与到期提醒", page=page, screenshot=True, level="warn")
                    state.save()
                    break
            state.save()
    except Exception as exc:  # noqa: BLE001
        log(f"领取流程异常: {exc}\n{traceback.format_exc()}", "ERROR")
        if journal:
            journal.step("flow_error", f"领取流程异常: {exc}", page=page, screenshot=True, level="error")
        try:
            if page is not None:
                _dump_debug(debug_dir, {"offer_id": "exception", "title": "领取流程异常"}, page.snapshot(),
                            suffix="-exception", page=page, log=log)
        except Exception:  # noqa: BLE001
            pass
        attempted = {r["offer_id"] for r in results}
        for g in pending:
            if g["offer_id"] not in attempted:
                r = make_result(g, "failed", "领取流程异常", str(exc))
                results.append(r)
                state.record(g, r, now)
                failures.append(r)
    finally:
        if page:
            page.close()
        cdp_close_tab(tab.get("id") if tab else None, log)

    _finish_run(cfg, state, log, started, results, failures, "verification_required" if aborted_verification else "ok")
    if journal:
        journal.finish("failed" if failures else "ok", summary={
            "current": len(current),
            "results": [{k: r.get(k) for k in ("offer_id", "title", "status", "reason")} for r in results],
            "failures": len(failures),
        })
    return 1 if failures else 0


def _finish_run(cfg, state, log, started, results, failures, status, alert=None):
    now_ts = time.time()
    verify_failures = [r for r in failures if r.get("failure_kind") == "verification_required"]
    login_failures = [r for r in failures if r.get("failure_kind") == "login_lost"]
    other_failures = [r for r in failures if r.get("failure_kind") not in ("verification_required", "login_lost")]
    for r in verify_failures:
        mark_verification_blocked(state, r)
    for r in results:
        if r.get("status") in ("claimed", "already_owned", "unavailable_region"):
            cancel_reminder(state, r.get("offer_id"), r.get("promo_end"))
            clear_verification_block(state, r.get("offer_id"), r.get("promo_end"))
    pending_retry = [r for r in results if r["status"] not in ("claimed", "already_owned", "unavailable_region", "dry_run")]
    state.data["last_run"] = {
        "time": iso_local(),
        "status": status,
        "results": [{k: r.get(k) for k in ("offer_id", "title", "status", "reason", "detail")} for r in results],
        "failures": len(failures),
        "verification_blocked": [r.get("title") for r in verify_failures],
        "duration_s": round(now_ts - started, 1),
    }
    if verify_failures:
        # 遇到安全验证：中断自动重试，之后每天 DAILY_CHECK_TIME 检查是否领取；最后一天/仅一天场次发送提醒
        state.data["next_retry_ts"] = 0
        log("遇到安全验证：已中断自动领取与失败重试；之后每天 " + (cfg.get("DAILY_CHECK_TIME") or "18:00")
            + " 检查一次是否领取，有效期最后一天/仅一天场次会提醒")
    else:
        state.data["next_retry_ts"] = (now_ts + max(5, cfg.int("RETRY_COOLDOWN_MIN", 180)) * 60) if (pending_retry or failures) else 0
    log_hint = os.path.join(cfg.data_dir, "logs")
    if alert is not None:
        # 登录丢失 / 无法访问：按事件分类发往统一渠道与（可选）特殊渠道
        key = alert.get("kind") or alert.get("login_state") or status
        deliver_notification(cfg, state, alert, log, cooldown_key=str(key))
    else:
        # 领取阶段遇到人机验证 / 登录跳转：走「登录丢失」事件，同时命中统一渠道与特殊渠道（Webhook Hub 现有告警路由）
        if other_failures:
            notify_failures(cfg, state, other_failures, {"log_hint": log_hint}, log)
        if verify_failures:
            pending_list = [{"offer_id": r.get("offer_id"), "title": r.get("title")} for r in verify_failures]
            detail = "；".join(
                f"{r.get('title')}：{r.get('reason')}" + (f"（{r.get('detail')}）" if r.get("detail") else "")
                for r in verify_failures
            )
            alert2 = build_login_lost_payload("security_check", detail, pending_list, {"log_hint": log_hint})
            deliver_notification(cfg, state, alert2, log, cooldown_key="verification_required")
        if login_failures:
            pending_list = [{"offer_id": r.get("offer_id"), "title": r.get("title")} for r in login_failures]
            detail = "；".join(
                f"{r.get('title')}：{r.get('reason')}" + (f"（{r.get('detail')}）" if r.get("detail") else "")
                for r in login_failures
            )
            alert3 = build_login_lost_payload("not_logged_in", detail, pending_list, {"log_hint": log_hint})
            deliver_notification(cfg, state, alert3, log, cooldown_key="claim_login_lost")
        if not failures:
            clear_alert_cooldowns(state)
        if any(r["status"] == "claimed" for r in results):
            payload = build_success_payload(results)
            deliver_notification(cfg, state, payload, log, cooldown_key=webhook_signature([{
                "offer_id": r.get("offer_id"), "reason": "claimed", "title": r.get("title")
            } for r in results if r.get("status") == "claimed"]))
    claimed = [r["title"] for r in results if r["status"] == "claimed"]
    owned = [r["title"] for r in results if r["status"] == "already_owned"]
    log(
        "本次完成: "
        + (f"新领取 {len(claimed)} 个（{'、'.join(claimed)}）" if claimed else "新领取 0 个")
        + (f"，已在库 {len(owned)} 个" if owned else "")
        + (f"，失败 {len(failures)} 个" if failures else "")
        + f"，耗时 {round(now_ts - started, 1)}s"
    )
    state.save()


# ---------------------------------------------------------------------------
# 守护进程
# ---------------------------------------------------------------------------
def compute_next_scheduled(now, run_times):
    """返回下一次计划运行时间戳；没有配置 RUN_TIMES 时返回 0（仅靠启动运行 + 失败重试）。"""
    candidates = []
    for hh, mm in run_times:
        for add_days in (0, 1):
            dt = (now + timedelta(days=add_days)).replace(hour=hh, minute=mm, second=0, microsecond=0)
            if dt > now:
                candidates.append(dt)
    return min(candidates).timestamp() if candidates else 0


def daemon_loop(cfg, log, runner=None):
    runner = runner or Runner(cfg, log)
    log(f"守护进程启动（{APP_NAME} {APP_VERSION}），CDP={cdp_base()}，数据目录={cfg.data_dir}")
    set_giveaway_catalog_runtime_path(cfg.data_dir)
    try:
        maintain_logs(cfg, log)
    except Exception as exc:  # noqa: BLE001
        log(f"日志维护（切割/清理）失败（忽略并继续）: {exc}", "WARN")
    last_log_maint = time.time()
    state_path = os.path.join(cfg.data_dir, "state.json")
    state = State.load(state_path)
    run_times = cfg.run_times()
    log("每日计划时间: " + (", ".join(f"{h:02d}:{m:02d}" for h, m in run_times) if run_times else "（未配置）"))
    hhmm = cfg.daily_check_time()
    log(
        "每日领取状态检查: "
        + (f"{hhmm[0]:02d}:{hhmm[1]:02d}" if hhmm else "已关闭")
        + "；未领取提醒: "
        + (f"开启（每 {max(1, cfg.int('REMINDER_INTERVAL_MIN', 60))} 分钟一次，共 {max(1, cfg.int('REMINDER_COUNT', 3))} 次）"
           if cfg.bool("REMINDER_ENABLED") else "关闭")
    )

    # 首次启动（从未运行过）→ 延迟一小会儿后立即试跑一次，方便安装后马上看到结果/告警
    if not state.data.get("last_run"):
        delay = max(1, cfg.int("DAEMON_START_DELAY_SEC", 15))
        state.data["next_run_ts"] = time.time() + delay
        state.save()

    # 启动内嵌 Web 管理界面（失败不影响领取守护）
    try:
        import epic_claimer_web
        epic_claimer_web.start_servers(sys.modules[__name__], cfg, log, runner, tcp=cfg.bool("WEB_TCP"))
    except Exception as exc:  # noqa: BLE001
        log(f"启动 Web 管理界面失败（继续运行领取守护）: {exc}", "WARN")

    while True:
        try:
            runner.wake.wait(timeout=5)
            runner.wake.clear()
            state = State.load(state_path)
            now_ts = time.time()
            # 日志定时切割与轨迹清理：每分钟检查一次（达到 LOG_ROTATE_HOURS 就归档并保留 LOG_KEEP_FILES 份）
            if now_ts - last_log_maint >= 60:
                last_log_maint = now_ts
                try:
                    maintain_logs(cfg, log)
                except Exception as exc:  # noqa: BLE001
                    log(f"日志维护（切割/清理）失败（忽略并继续）: {exc}", "WARN")
            # 心跳：按 HEARTBEAT_INTERVAL_MIN 定时发往统一渠道（Webhook Hub 用「超时没心跳」判断失联）
            try:
                maybe_send_heartbeat(cfg, state, log, runner)
            except Exception as exc:  # noqa: BLE001
                log(f"发送心跳异常（忽略并继续）: {exc}", "WARN")
            # 每日状态检查（默认 18:00：检查是否已领取 + 最后一天/仅一天场次提醒）
            try:
                maybe_run_daily_check(cfg, state, log)
                state = State.load(state_path)
            except Exception as exc:  # noqa: BLE001
                log(f"每日领取状态检查异常（忽略并继续）: {exc}", "WARN")
            # 未领取到期提醒：到期后按 REMINDER_INTERVAL_MIN 逐次发送（默认最多 3 次）
            try:
                state = State.load(state_path)
                process_due_reminders(cfg, state, log)
                state = State.load(state_path)
            except Exception as exc:  # noqa: BLE001
                log(f"发送领取提醒异常（忽略并继续）: {exc}", "WARN")
            # Epic 历史赠送目录定时更新（多镜像回退；全部失败时保留本地目录并发无法访问通知）
            try:
                maybe_update_giveaway_catalog(cfg, state, log)
            except Exception as exc:  # noqa: BLE001
                log(f"赠送目录更新异常（忽略并继续）: {exc}", "WARN")
            run_times = cfg.run_times()
            # 计划时间被界面修改过：按新时间重算下一次计划运行
            rt_sig = ",".join(f"{h:02d}:{m:02d}" for h, m in run_times)
            if state.data.get("run_times_sig") != rt_sig:
                state.data["run_times_sig"] = rt_sig
                state.data["next_run_ts"] = compute_next_scheduled(now_local(), run_times)
                state.save()
            trigger = None
            with runner.lock:
                if runner.pending:
                    trigger = runner.pending
                    runner.pending = None
            if trigger is None:
                next_run = float(state.data.get("next_run_ts") or 0)
                if next_run and next_run <= now_ts:
                    trigger = {"type": "scheduled", "dry_run": False, "requested_at": now_ts}
                else:
                    next_retry = float(state.data.get("next_retry_ts") or 0)
                    if next_retry and next_retry <= now_ts:
                        log("到达失败重试时间，重新尝试领取")
                        trigger = {"type": "retry", "dry_run": False, "requested_at": now_ts}
            if trigger:
                reason_cn = {"run_now": "手动触发", "scheduled": "定时任务", "retry": "失败重试"}.get(trigger.get("type"), str(trigger.get("type")))
                log(f"触发领取（{reason_cn}）")
                runner.running = True
                try:
                    rc = run_once(cfg, state, log, dry_run=trigger.get("dry_run") or cfg.bool("DRY_RUN"), trigger=trigger.get("type") or "auto")
                finally:
                    runner.running = False
                state = State.load(state_path)
                try:
                    process_due_reminders(cfg, state, log)
                    state = State.load(state_path)
                except Exception as exc:  # noqa: BLE001
                    log(f"领取后发送提醒异常（忽略并继续）: {exc}", "WARN")
                if isinstance(state.data.get("last_run"), dict):
                    state.data["last_run"]["trigger"] = trigger.get("type")
                    state.data["last_run"]["trigger_text"] = reason_cn
                if trigger.get("type") == "scheduled":
                    state.data["next_run_ts"] = compute_next_scheduled(now_local(), run_times)
                else:
                    nxt = float(state.data.get("next_run_ts") or 0)
                    if not nxt or nxt < time.time():
                        state.data["next_run_ts"] = compute_next_scheduled(now_local(), run_times)
                if trigger.get("type") == "run_now":
                    state.data["manual"] = {
                        "time": iso_local(), "ok": rc == 0,
                        "status": "成功" if rc == 0 else "有失败项", "dry_run": bool(trigger.get("dry_run")),
                    }
                state.save()
        except KeyboardInterrupt:
            log("收到中断信号，守护进程退出")
            return 0
        except Exception as exc:  # noqa: BLE001
            log(f"守护进程循环异常（忽略并继续）: {exc}\n{traceback.format_exc()}", "ERROR")
            time.sleep(3)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def default_data_dir():
    env = os.environ.get("EPIC_CLAIMER_DATA_DIR")
    if env:
        return env
    pkgvar = os.environ.get("TRIM_PKGVAR")
    if pkgvar:
        return pkgvar
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")


def print_status(cfg, state, log):
    print(f"{APP_NAME} {APP_VERSION}")
    print(f"数据目录: {cfg.data_dir}")
    print(f"配置文件: {cfg.env_file}（{'存在' if os.path.exists(cfg.env_file) else '未创建，使用默认值'}）")
    print(f"CDP: {cdp_base()}  统一 Webhook: {mask_secret(cfg.get('WEBHOOK_URL'))}  特殊 Webhook: {mask_secret(cfg.get('WEBHOOK_SPECIAL_URL'))}")
    hb = state.data.get("heartbeat") or {}
    print(f"心跳: {'开启' if cfg.bool('HEARTBEAT_ENABLED') else '关闭'}（每 {max(1, cfg.int('HEARTBEAT_INTERVAL_MIN', 5))} 分钟）  上次成功: {hb.get('last_ok') or '从未'}")
    print(f"每日计划: {cfg.get('RUN_TIMES')}  重试冷却: {cfg.get('RETRY_COOLDOWN_MIN')} 分钟")
    lr = state.data.get("last_run") or {}
    print(f"上次运行: {lr.get('time', '从未')}  状态: {lr.get('status', '-')}")
    for r in lr.get("results") or []:
        print(f"  - {r.get('title')}: {r.get('status')} {r.get('reason') or ''}")
    nxt = compute_next_scheduled(now_local(), cfg.run_times())
    if nxt:
        print("下次计划运行: " + datetime.fromtimestamp(nxt).astimezone().strftime("%Y-%m-%d %H:%M:%S"))
    retry = float(state.data.get("next_retry_ts") or 0)
    if retry and retry > time.time():
        print("失败重试时间: " + datetime.fromtimestamp(retry).astimezone().strftime("%Y-%m-%d %H:%M:%S"))
    history = state.data.get("history") or []
    if history:
        print(f"领取历史（最近 {min(10, len(history))} 条）:")
        for h in history[-10:]:
            print(f"  - {h.get('time')} {h.get('title')} [{h.get('status')}]")


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Epic 免费游戏自动领取（fnOS 原生，CDP 复用飞牛 Chrome 浏览器）",
        epilog="免责声明：本工具为非 Epic 官方第三方项目，与 Epic Games 无任何隶属、合作或背书关系；"
               "自动访问与领取可能违反 Epic 服务条款并导致账号被限制、暂停或封禁等风险，"
               "仅供个人学习与技术研究，不破解或绕过验证码；请自行评估并优先使用官方客户端/商店手动领取。"
               "完整声明见仓库 DISCLAIMER.md。")
    ap.add_argument("--check", action="store_true", help="只检查免费列表 / CDP / 登录态，不领取")
    ap.add_argument("--once", action="store_true", help="领取一次后退出")
    ap.add_argument("--daemon", action="store_true", help="常驻守护：按 RUN_TIMES 计划与失败重试冷却自动运行")
    ap.add_argument("--dry-run", action="store_true", help="只走到下单按钮，不真正点击下单")
    ap.add_argument("--status", action="store_true", help="显示配置与本地状态摘要")
    ap.add_argument("--test-webhook", nargs="?", const="test", default=None, metavar="EVENT",
                    help="向 Webhook 发一条测试消息；可指定事件 claim_success / claim_failed / login_lost / unreachable / heartbeat / test")
    ap.add_argument("--heartbeat", action="store_true", help="立即向统一渠道发送一次心跳")
    ap.add_argument("--web", action="store_true", help="只启动 Web 管理界面（不运行领取守护，用于本地预览/调试）")
    ap.add_argument("--web-host", default="", help="--web 模式监听地址（默认 127.0.0.1）")
    ap.add_argument("--web-port", default="", help="--web 模式监听端口（默认 39393）")
    ap.add_argument("--version", action="store_true")
    args = ap.parse_args(argv)

    if args.version:
        print(f"{APP_NAME} {APP_VERSION}")
        return 0

    data_dir = default_data_dir()
    os.makedirs(data_dir, exist_ok=True)
    cfg = Config.load(data_dir)
    configure_cdp(cfg)
    log = Logger(log_path=os.path.join(data_dir, "logs", "claimer.log"), echo=not args.daemon,
                 keep_files=cfg.int("LOG_KEEP_FILES", LOG_KEEP_FILES_DEFAULT))
    state_path = os.path.join(data_dir, "state.json")

    if args.status:
        print_status(cfg, State.load(state_path), log)
        return 0

    if args.test_webhook:
        payload = build_test_payload(args.test_webhook)
        state = State.load(state_path)
        ok = deliver_notification(
            cfg, state, payload, log, force=True,
            note="已发送（--test-webhook）" if True else "发送失败（--test-webhook）",
        )
        state.save()
        return 0 if ok else 1

    if args.heartbeat:
        state = State.load(state_path)
        ok = maybe_send_heartbeat(cfg, state, log, None, force=True)
        return 0 if ok else 1

    if args.daemon:
        cfg["RUN_TIMES"] = cfg.get("RUN_TIMES", DEFAULTS["RUN_TIMES"])
        return daemon_loop(cfg, log, Runner(cfg, log))

    if args.web:
        import epic_claimer_web
        srv = epic_claimer_web.start_servers(
            sys.modules[__name__], cfg, log, None,
            host=args.web_host or "127.0.0.1", port=int(args.web_port or 39393), bind_sockets=False,
        )
        log(f"Web 管理界面已启动: http://{args.web_host or '127.0.0.1'}:{int(args.web_port or 39393)}/ （仅界面，不运行领取守护）")
        try:
            while True:
                time.sleep(3600)
        except KeyboardInterrupt:
            log("收到中断信号，Web 管理界面退出")
        finally:
            try:
                srv.shutdown_all()
            except Exception:  # noqa: BLE001
                pass
        return 0

    if args.check or args.once:
        state = State.load(state_path)
        dry = args.dry_run or cfg.bool("DRY_RUN")
        rc = run_once(cfg, state, log, dry_run=dry, check_only=args.check, trigger="check" if args.check else "cli")
        if args.once and not args.check:
            state = State.load(state_path)
            state.data["next_run_ts"] = compute_next_scheduled(now_local(), cfg.run_times())
            state.save()
        return rc

    ap.print_help()
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except Exception as _exc:  # noqa: BLE001
        sys.stderr.write("fatal: " + traceback.format_exc())
        sys.exit(1)