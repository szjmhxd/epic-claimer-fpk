#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
epic-claimer Agent 监控 API（独立 TCP 监听 + 带有效期的高权限临时 Key）。

设计（参考 fnos-gateway-app-agent-api-access experience / Webhook Hub 接入密钥）：
- Key 由管理界面「设置 → Agent API 高权限密钥」生成，明文 epk_xxx 只返回一次，
  服务端只保存 SHA-256 摘要；有效期 1–1440 分钟（默认 60），可随时吊销。
- 仅当存在有效 Key 时才开始监听独立 TCP 端口（默认 0.0.0.0:8640，可用 AGENT_API_HOST /
  AGENT_API_PORT 覆盖），不影响页面走飞牛统一网关 unix socket、不占用页面端口。
- 所有 /api/agent/*（除 /health）必须携带 Authorization: Bearer <key> 或 X-API-Key。
- 权限：read（状态/概览/日志/调试文件/运行轨迹/截图）、run（触发立即领取、测试通知、心跳）。
- 不提供「通过 Agent API 管理 Key」的接口，避免临时 Key 自我提权。
"""

import atexit
import hashlib
import hmac
import json
import os
import secrets
import threading
import time
import traceback
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, urlparse

DEFAULT_AGENT_HOST = "0.0.0.0"
DEFAULT_AGENT_PORT = 8640
DEFAULT_TTL_MINUTES = 60
MIN_TTL_MINUTES = 1
MAX_TTL_MINUTES = 1440
MAX_KEYS = 50
KEY_PREFIX = "epk_"
SCOPES = ("read", "run")
SCOPE_LABELS = {"read": "读取监控", "run": "触发操作"}
MAX_AGENT_BODY = 64 * 1024


def _now_iso(ts=None):
    return datetime.fromtimestamp(ts if ts is not None else time.time()).astimezone().isoformat(timespec="seconds")


def _hash_key(token):
    return hashlib.sha256(str(token).encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# Key 存储
# ---------------------------------------------------------------------------
class AgentKeyStore:
    """持久化在 <data_dir>/agent_keys.json（只存摘要与元数据，不存明文 Key）。"""

    def __init__(self, data_dir, log=None):
        self.path = os.path.join(data_dir, "agent_keys.json")
        self.log = log
        self.lock = threading.RLock()
        self.data = {"version": 1, "keys": []}
        self._load()

    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as fh:
                raw = json.load(fh)
            if isinstance(raw, dict) and isinstance(raw.get("keys"), list):
                self.data = {"version": 1, "keys": raw["keys"]}
        except FileNotFoundError:
            pass
        except (OSError, ValueError) as exc:
            if self.log:
                self.log(f"读取 Agent Key 存储失败（按空列表处理）：{exc}", "WARN")

    def _save(self):
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(self.data, fh, ensure_ascii=False, indent=2)
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, self.path)

    @staticmethod
    def _public(rec, now=None):
        now = now if now is not None else time.time()
        expires_ts = float(rec.get("expires_ts") or 0)
        revoked = bool(rec.get("revoked"))
        expired = expires_ts <= now
        status = "revoked" if revoked else ("expired" if expired else "active")
        return {
            "id": rec.get("id") or "",
            "name": rec.get("name") or "",
            "prefix": rec.get("prefix") or "",
            "scopes": list(rec.get("scopes") or []),
            "scope_labels": [SCOPE_LABELS.get(s, s) for s in (rec.get("scopes") or [])],
            "created_at": rec.get("created_at") or "",
            "created_ts": rec.get("created_ts") or 0,
            "expires_at": rec.get("expires_at") or "",
            "expires_ts": expires_ts,
            "ttl_minutes": rec.get("ttl_minutes") or 0,
            "remaining_sec": max(0, int(expires_ts - now)) if status == "active" else 0,
            "revoked": revoked,
            "revoked_at": rec.get("revoked_at") or "",
            "last_used_at": rec.get("last_used_at") or "",
            "last_used_ts": rec.get("last_used_ts") or 0,
            "status": status,
            "active": status == "active",
        }

    def list_keys(self):
        with self.lock:
            now = time.time()
            items = [self._public(k, now) for k in self.data.get("keys") or []]
        items.sort(key=lambda x: x.get("created_ts") or 0, reverse=True)
        return items

    def active_count(self):
        now = time.time()
        with self.lock:
            return sum(1 for k in self.data.get("keys") or []
                       if not k.get("revoked") and float(k.get("expires_ts") or 0) > now)

    def create(self, name="", ttl_minutes=DEFAULT_TTL_MINUTES, scopes=None):
        name = str(name or "").strip()
        if not name:
            raise ValueError("请填写用途 / 领取人名称，方便在日志中识别")
        if len(name) > 60:
            raise ValueError("用途 / 领取人名称过长（最多 60 个字符）")
        try:
            ttl = int(str(ttl_minutes).strip())
        except (TypeError, ValueError):
            raise ValueError(f"有效期应为 {MIN_TTL_MINUTES}–{MAX_TTL_MINUTES} 分钟的整数")
        if not (MIN_TTL_MINUTES <= ttl <= MAX_TTL_MINUTES):
            raise ValueError(f"有效期应为 {MIN_TTL_MINUTES}–{MAX_TTL_MINUTES} 分钟（最长 24 小时）")
        scopes = list(scopes) if scopes else list(SCOPES)
        scopes = [s for s in SCOPES if s in scopes]
        if not scopes:
            raise ValueError("至少选择一个权限范围")
        # 清理太旧的已吊销 / 已过期记录，避免列表无限增长
        with self.lock:
            now = time.time()
            keys = [k for k in (self.data.get("keys") or [])
                    if not k.get("revoked") and float(k.get("expires_ts") or 0) > now - 7 * 86400]
            if len(keys) >= MAX_KEYS:
                raise ValueError(f"Key 数量已达上限（{MAX_KEYS} 个有效/最近记录），请先吊销不用的 Key")
            token = KEY_PREFIX + secrets.token_urlsafe(32)
            expires_ts = now + ttl * 60
            rec = {
                "id": secrets.token_hex(4),
                "name": name,
                "prefix": token[:12] + "…",
                "hash": _hash_key(token),
                "scopes": scopes,
                "created_at": _now_iso(now),
                "created_ts": now,
                "expires_at": _now_iso(expires_ts),
                "expires_ts": expires_ts,
                "ttl_minutes": ttl,
                "revoked": False,
                "revoked_at": "",
                "last_used_at": "",
                "last_used_ts": 0,
            }
            keys.append(rec)
            self.data = {"version": 1, "keys": keys}
            self._save()
            return self._public(rec, now), token

    def revoke(self, key_id):
        key_id = str(key_id or "").strip()
        if not key_id:
            return False
        with self.lock:
            now = time.time()
            for rec in self.data.get("keys") or []:
                if rec.get("id") == key_id and not rec.get("revoked"):
                    rec["revoked"] = True
                    rec["revoked_at"] = _now_iso(now)
                    rec["last_used_at"] = rec.get("last_used_at") or ""
                    self._save()
                    return True
        return False

    def verify(self, token, scope=None):
        """校验 Key。返回 (public_record, None) 或 (None, (error_code, message))。"""
        token = str(token or "").strip()
        if not token.startswith(KEY_PREFIX) or len(token) < 16:
            return None, ("invalid_key", "API Key 格式不正确（应以 epk_ 开头）")
        digest = _hash_key(token)
        now = time.time()
        with self.lock:
            match = None
            for rec in self.data.get("keys") or []:
                stored = str(rec.get("hash") or "")
                if stored and hmac.compare_digest(stored, digest):
                    match = rec
                    break
            if match is None:
                return None, ("invalid_key", "API Key 不存在或已失效")
            if match.get("revoked"):
                return None, ("key_revoked", "API Key 已被吊销")
            expires_ts = float(match.get("expires_ts") or 0)
            if expires_ts <= now:
                return None, ("key_expired", "API Key 已过期，请在应用「设置 → Agent API」重新生成")
            if scope and scope not in (match.get("scopes") or []):
                return None, ("insufficient_scope", f"该 API Key 没有 {scope} 权限")
            # 记录最近使用时间（每 20 秒最多落盘一次，避免高频轮询写盘）
            if now - float(match.get("last_used_ts") or 0) >= 20:
                match["last_used_ts"] = now
                match["last_used_at"] = _now_iso(now)
                try:
                    self._save()
                except OSError:
                    pass
            return self._public(match, now), None


# ---------------------------------------------------------------------------
# 独立 TCP HTTP 服务
# ---------------------------------------------------------------------------
class _AgentHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def handle_error(self, request, client_address):
        pass


def _env(cfg, key):
    val = ""
    try:
        val = cfg.get(key) or ""
    except Exception:  # noqa: BLE001
        val = ""
    if not val:
        val = os.environ.get(key) or ""
    return str(val).strip()


class AgentApiServer:
    """独立监听 Agent 监控 API；仅在存在有效 Key 时启动，应用退出时随 WebServers 关闭。"""

    def __init__(self, epic, cfg, log, runner, ctx, store):
        self.epic = epic
        self.cfg = cfg
        self.log = log
        self.runner = runner
        self.ctx = ctx
        self.store = store
        self._lock = threading.Lock()
        self.httpd = None
        self.thread = None
        self.host = None
        self.port = None
        self.error = ""
        self.started_at = ""

    def config(self):
        host = _env(self.cfg, "AGENT_API_HOST") or DEFAULT_AGENT_HOST
        raw_port = _env(self.cfg, "AGENT_API_PORT")
        try:
            port = int(raw_port) if raw_port else DEFAULT_AGENT_PORT
        except ValueError:
            port = DEFAULT_AGENT_PORT
        if not (1 <= port <= 65535):
            port = DEFAULT_AGENT_PORT
        return host, port

    def status(self):
        host, port = self.config()
        with self._lock:
            return {
                "running": self.httpd is not None,
                "host": self.host or host,
                "port": self.port or port,
                "error": self.error,
                "started_at": self.started_at,
                "active_keys": self.store.active_count(),
                "prefix": "/api/agent",
                "auth_header": "Authorization: Bearer <epk_...> 或 X-API-Key: <epk_...>",
                "endpoints": [
                    "GET /api/agent/health",
                    "GET /api/agent/me",
                    "GET /api/agent/status",
                    "GET /api/agent/overview",
                    "GET /api/agent/journal/runs?limit=10",
                    "GET /api/agent/journal/latest",
                    "GET /api/agent/journal/run?id=<run_id>",
                    "GET /api/agent/journal/file?run=<run_id>&name=<png>",
                    "GET /api/agent/logs?lines=200",
                    "GET /api/agent/debug/files",
                    "GET /api/agent/debug/file?name=<file>",
                    "GET /api/agent/config",
                    "GET /api/agent/notifications",
                    "POST /api/agent/actions/run-now  {\"dry_run\": false}",
                    "POST /api/agent/actions/test-webhook  {\"event\": \"test\"}",
                    "POST /api/agent/actions/heartbeat",
                ],
            }

    def ensure_started(self):
        """幂等启动；成功返回 True，失败记录 error 并返回 False（不影响 Web 与领取守护）。"""
        with self._lock:
            if self.httpd is not None:
                return True
            host, port = self.config()
            try:
                handler = make_agent_handler(self)
                httpd = _AgentHTTPServer((host, port), handler)
            except OSError as exc:
                self.error = f"无法监听 {host}:{port}：{exc}（可在 epic-claimer.env 修改 AGENT_API_PORT）"
                self.log(f"Agent 监控 API 启动失败：{self.error}", "WARN")
                return False
            except Exception as exc:  # noqa: BLE001
                self.error = f"启动失败：{exc}"
                self.log(f"Agent 监控 API 启动失败：{exc}", "WARN")
                return False
            self.httpd = httpd
            self.host = host
            self.port = port
            self.started_at = _now_iso()
            self.error = ""
            th = threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.3},
                                  name="epic-claimer-agent-api", daemon=True)
            th.start()
            self.thread = th
            self.log(f"Agent 监控 API 已监听 http://{host}:{port}/api/agent/*（需高权限 Key，有效期由 Key 控制）")
            return True

    def stop(self):
        with self._lock:
            httpd = self.httpd
            self.httpd = None
        if httpd is not None:
            try:
                httpd.shutdown()
                httpd.server_close()
            except Exception:  # noqa: BLE001
                pass


def _latest_journal(epic, cfg, limit=1):
    runs = epic.list_journal_runs(epic.journal_root(cfg), limit=limit)
    return runs


def _decorate_journal(run):
    """给轨迹步骤补上截图访问地址（Agent API 路径），便于直接下载/查看。"""
    if not isinstance(run, dict):
        return run
    rid = run.get("id") or ""
    for st in run.get("steps") or []:
        if st.get("screenshot"):
            st["screenshot_url"] = f"/api/agent/journal/file?run={quote(rid)}&name={quote(st['screenshot'])}"
    return run


def make_agent_handler(server):
    ctx = server.ctx
    epic = server.epic
    cfg = server.cfg
    log = server.log
    store = server.store
    runner = server.runner

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = "EpicClaimerAgentAPI/1.0"

        def address_string(self):
            try:
                return self.client_address[0] or "?"
            except Exception:  # noqa: BLE001
                return "?"

        def log_message(self, fmt, *args):
            pass

        # ---- 响应/请求工具 ----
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

        def _json(self, code, payload, extra=None):
            self._send(code, payload, "application/json; charset=utf-8", extra=extra)

        def _read_body(self):
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = 0
            if length <= 0:
                return {}
            if length > MAX_AGENT_BODY:
                raise ValueError("请求体过大")
            raw = self.rfile.read(length).decode("utf-8", "replace")
            if not raw.strip():
                return {}
            data = json.loads(raw)
            if not isinstance(data, dict):
                raise ValueError("请求体应为 JSON 对象")
            return data

        def _token(self):
            auth = (self.headers.get("Authorization") or "").strip()
            if auth.lower().startswith("bearer "):
                return auth[7:].strip()
            return (self.headers.get("X-API-Key") or "").strip()

        def _auth(self, scope=None):
            token = self._token()
            if not token:
                self._json(401, {
                    "ok": False, "error": "missing_key",
                    "message": "缺少 API Key：请带 Authorization: Bearer epk_... 或 X-API-Key: epk_...",
                }, extra={"WWW-Authenticate": "Bearer"})
                return None
            rec, err = store.verify(token, scope=scope)
            if err:
                code_name, msg = err
                status = 403 if code_name == "insufficient_scope" else 401
                self._json(status, {"ok": False, "error": code_name, "message": msg},
                           extra={"WWW-Authenticate": "Bearer"} if status == 401 else None)
                return None
            return rec

        def _serve_file(self, full, ctype, download_name=None, inline=True, head_only=False):
            try:
                with open(full, "rb") as fh:
                    data = fh.read()
            except OSError:
                return self._json(404, {"ok": False, "error": "not_found", "message": "文件不存在"})
            extra = {"Cache-Control": "no-store"}
            if download_name:
                disp = "inline" if inline else "attachment"
                extra["Content-Disposition"] = f"{disp}; filename*=UTF-8''{quote(download_name)}"
            return self._send(200, data, ctype, extra=extra, head_only=head_only)

        # ---- 路由 ----
        def _route(self, method, head_only=False):
            parsed = urlparse(self.path)
            path = parsed.path
            if path == "/health" or path == "/api/agent/health":
                return self._json(200, {
                    "ok": True, "app": epic.APP_NAME, "version": epic.APP_VERSION,
                    "time": epic.iso_local(), "auth_required": True,
                })
            if not (path == "/api/agent" or path.startswith("/api/agent/")):
                return self._json(404, {"ok": False, "error": "not_found", "message": "未知路径，请使用 /api/agent/*"})
            qs = parse_qs(parsed.query)
            try:
                if method == "GET":
                    scope = "read"
                    rec = self._auth(scope)
                    if rec is None:
                        return None
                    if path == "/api/agent" or path == "/api/agent/me":
                        return self._json(200, {
                            "ok": True,
                            "key": rec,
                            "app": {"name": epic.APP_NAME, "version": epic.APP_VERSION},
                            "now": epic.iso_local(),
                            "now_epoch": time.time(),
                            "server": server.status(),
                        })
                    if path == "/api/agent/status":
                        state = ctx.load_state()
                        run_state = runner.status() if runner else "idle"
                        runs = _latest_journal(epic, cfg, 1)
                        latest = runs[0] if runs else None
                        return self._json(200, {
                            "ok": True,
                            "now": epic.iso_local(),
                            "now_epoch": time.time(),
                            "daemon": {"active": runner is not None, "run_state": run_state},
                            "running": run_state != "idle",
                            "login": ctx.login_view(state),
                            "library": ctx.library_view(state),
                            "latest_journal": latest,
                            "last_run": ctx.lean_last_run(state),
                            "schedule": ctx.schedule_view(state),
                        })
                    if path == "/api/agent/library":
                        state = ctx.load_state()
                        return self._json(200, {
                            "ok": True,
                            "login": ctx.login_view(state),
                            "library": ctx.library_view(state),
                        })
                    if path == "/api/agent/overview":
                        data = ctx.api_overview()
                        runs = _latest_journal(epic, cfg, 1)
                        data["latest_journal"] = runs[0] if runs else None
                        data["journal_dir"] = epic.journal_root(cfg)
                        return self._json(200, data)
                    if path == "/api/agent/history/claimed":
                        return self._json(200, ctx.api_history_claimed())
                    if path == "/api/agent/history/giveaways":
                        return self._json(200, ctx.api_history_giveaways())
                    if path == "/api/agent/journal/runs":
                        try:
                            limit = int((qs.get("limit") or ["10"])[0] or 10)
                        except ValueError:
                            limit = 10
                        runs = epic.list_journal_runs(epic.journal_root(cfg), limit=max(1, min(50, limit)))
                        return self._json(200, {"ok": True, "total": len(runs), "runs": runs})
                    if path in ("/api/agent/journal/latest", "/api/agent/journal/run"):
                        rid = (qs.get("id") or [""])[0]
                        if not rid:
                            runs = _latest_journal(epic, cfg, 1)
                            rid = runs[0]["id"] if runs else ""
                        if not rid:
                            return self._json(200, {"ok": True, "run": None, "message": "还没有运行轨迹"})
                        data = epic.load_journal(epic.journal_root(cfg), rid)
                        if not data:
                            return self._json(404, {"ok": False, "error": "not_found", "message": "运行轨迹不存在"})
                        _decorate_journal(data)
                        return self._json(200, {"ok": True, "run": data})
                    if path == "/api/agent/journal/file":
                        rid = (qs.get("run") or [""])[0]
                        name = (qs.get("name") or [""])[0]
                        found = epic.journal_file_path(epic.journal_root(cfg), rid, name)
                        if not found:
                            return self._json(404, {"ok": False, "error": "not_found", "message": "轨迹文件不存在"})
                        full, ctype = found
                        want_download = (qs.get("download") or [""])[0] in ("1", "true", "yes")
                        inline = ctype.startswith("image/") and not want_download
                        return self._serve_file(full, ctype, download_name=None if inline else name,
                                                inline=inline, head_only=head_only)
                    if path == "/api/agent/logs":
                        try:
                            lines = int((qs.get("lines") or ["200"])[0] or 200)
                        except ValueError:
                            lines = 200
                        data = ctx.api_logs(lines=max(1, min(300, lines)))
                        data["journal_dir"] = epic.journal_root(cfg)
                        return self._json(200, data)
                    if path == "/api/agent/debug/files":
                        data = ctx.api_debug_files()
                        for f in data.get("files") or []:
                            f["url"] = f"/api/agent/debug/file?name={quote(f.get('name') or '')}"
                        return self._json(200, data)
                    if path == "/api/agent/debug/file":
                        found = ctx.debug_file((qs.get("name") or [""])[0])
                        if not found:
                            return self._json(404, {"ok": False, "error": "not_found", "message": "诊断文件不存在"})
                        full, ctype, name = found
                        want_download = (qs.get("download") or [""])[0] in ("1", "true", "yes")
                        inline = ctype.startswith("image/") and not want_download
                        return self._serve_file(full, ctype, download_name=None if inline else name,
                                                inline=inline, head_only=head_only)
                    if path == "/api/agent/config":
                        view = ctx.config_view()
                        view["ok"] = True
                        return self._json(200, view)
                    if path == "/api/agent/notifications":
                        return self._json(200, ctx.api_notifications())
                    return self._json(404, {"ok": False, "error": "not_found", "path": path, "message": "未知 Agent API 路径"})
                if method == "POST":
                    body = self._read_body()
                    rec = self._auth("run")
                    if rec is None:
                        return None
                    if path == "/api/agent/actions/run-now":
                        code, payload = ctx.api_action_run_now(body)
                        log(f"Agent API 触发立即领取（key={rec['name']}）：{payload.get('message') or ''}", "INFO")
                        return self._json(code, payload)
                    if path == "/api/agent/actions/test-webhook":
                        code, payload = ctx.api_action_test_webhook(body)
                        log(f"Agent API 发送测试通知（key={rec['name']}）：{payload.get('message') or ''}", "INFO")
                        return self._json(code, payload)
                    if path == "/api/agent/actions/heartbeat":
                        code, payload = ctx.api_action_heartbeat()
                        log(f"Agent API 发送心跳（key={rec['name']}）：{payload.get('message') or ''}", "INFO")
                        return self._json(code, payload)
                    if path == "/api/agent/actions/login-check":
                        code, payload = ctx.api_login_check(body)
                        log(f"Agent API 探测浏览器登录态（key={rec['name']}）：{payload.get('login', {}).get('state')}", "INFO")
                        return self._json(code, payload)
                    if path == "/api/agent/library/sync":
                        code, payload = ctx.api_library_sync(body)
                        log(f"Agent API 同步 Epic 账号库（key={rec['name']}）：synced={payload.get('library_synced')}", "INFO")
                        return self._json(code, payload)
                    return self._json(404, {"ok": False, "error": "not_found", "path": path, "message": "未知 Agent API 路径"})
                return self._json(405, {"ok": False, "error": "method_not_allowed"})
            except ValueError as exc:
                return self._json(400, {"ok": False, "error": "bad_request", "message": str(exc)})
            except Exception as exc:  # noqa: BLE001
                try:
                    log(f"Agent API 异常 {method} {path}: {exc}\n{traceback.format_exc()}", "ERROR")
                except Exception:  # noqa: BLE001
                    pass
                return self._json(500, {"ok": False, "error": "internal_error", "message": "服务内部错误"})

        def do_GET(self):
            self._route("GET")

        def do_HEAD(self):
            self._route("GET", head_only=True)

        def do_POST(self):
            self._route("POST")

    return Handler


def start_agent_api(epic, cfg, log, runner, ctx):
    """创建 Key 存储与 AgentApiServer 并挂到 WebContext；仅当已有有效 Key 时立即开始监听。"""
    store = AgentKeyStore(cfg.data_dir, log=log)
    server = AgentApiServer(epic, cfg, log, runner, ctx, store)
    ctx.agent_store = store
    ctx.agent_server = server
    if store.active_count() > 0:
        server.ensure_started()
    else:
        log("Agent 监控 API 尚未开启监听（在「设置 → Agent API 高权限密钥」生成首个 Key 后自动开启）")
    return store, server