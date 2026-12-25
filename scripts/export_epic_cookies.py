#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
从本机 Chromium 系浏览器（Ego / Edge / Chrome 等）导出 Epic Games 登录 Cookie，
生成可导入到飞牛 epic-claimer 的 epic-cookies.json（在管理界面「设置 → Epic 登录态导入」选择该文件）。

用法（Windows）：
    python scripts/export_epic_cookies.py --browser ego --output epic-cookies.json
    python scripts/export_epic_cookies.py --browser auto --output epic-cookies.json
    python scripts/export_epic_cookies.py --profile-dir "C:\\path\\to\\User Data" --output epic-cookies.json
    # 新版 Chrome / Edge 用 App-Bound（v20）加密，数据库解密不了时走 CDP 实时读取：
    python scripts/export_epic_cookies.py --browser edge --cdp --output epic-cookies.json
    python scripts/export_epic_cookies.py --browser edge --cdp --fresh-profile --output epic-cookies.json

说明：
- 只导出域名属于 epicgames.com / epicgames.dev 的 Cookie。
- 依赖：Windows 自带 DPAPI（ctypes）；解密 v10/v11 Cookie 需要 pycryptodome（pip install pycryptodome）。
- 数据库模式导出前请关闭对应的浏览器窗口（释放 Cookies 数据库）；新版 Edge/Chrome 的 App-Bound（v20）加密数据库无法解密，
  且默认配置目录不允许开启调试端口，请用 --cdp --fresh-profile：打开独立临时窗口登录 Epic，脚本通过调试端口实时读取 Cookie
  （最多等 --login-timeout 秒），不影响正在运行的浏览器。
- 导出文件包含登录凭据，导入后请删除，不要提交到 git。
- 脚本不会把 Cookie 值打印到终端。
"""

import argparse
import base64
import ctypes
import json
import os
import shutil
import socket
import sqlite3
import struct
import subprocess
import sys
import tempfile
import time
import urllib.request
from ctypes import wintypes
from datetime import datetime, timezone

try:
    from Crypto.Cipher import AES
except ImportError:  # pragma: no cover
    AES = None

EPIC_SUFFIXES = ("epicgames.com", "epicgames.dev")
CHROMIUM_EPOCH_OFFSET = 11644473600  # 1601-01-01 → 1970-01-01 秒数
CRITICAL_NAMES = ("EPIC_BEARER_TOKEN", "EPIC_SESSION", "EPIC_REFRESH_TOKEN")


def is_windows():
    return os.name == "nt"


def dpapi_unprotect(data):
    """调用 Windows DPAPI 解密当前用户加密的字节。"""
    if not is_windows():
        raise RuntimeError("此脚本仅支持 Windows（依赖 DPAPI 解密浏览器 Cookie）")

    class DATA_BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    buf = ctypes.create_string_buffer(data, len(data))
    in_blob = DATA_BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    out_blob = DATA_BLOB()
    ok = ctypes.windll.crypt32.CryptUnprotectData(
        ctypes.byref(in_blob), None, None, None, None, 0, ctypes.byref(out_blob)
    )
    if not ok:
        raise OSError("DPAPI 解密失败（请确认脚本以当前 Windows 用户身份运行）")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(out_blob.pbData)


def load_master_key(user_data_root):
    """从 User Data/Local State 读取 os_crypt.encrypted_key 并解出 32 字节 AES 密钥。"""
    if AES is None:
        raise RuntimeError("缺少 pycryptodome：请先运行  python -m pip install pycryptodome")
    ls_path = os.path.join(user_data_root, "Local State")
    if not os.path.isfile(ls_path):
        return b""
    try:
        with open(ls_path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        enc = (data.get("os_crypt") or {}).get("encrypted_key") or ""
        if not enc:
            return b""
        raw = base64.b64decode(enc)
        if raw.startswith(b"DPAPI"):
            raw = raw[5:]
        return dpapi_unprotect(raw)
    except Exception as exc:  # noqa: BLE001
        print(f"[warn] 读取 Local State 密钥失败：{exc}", file=sys.stderr)
        return b""


def decrypt_cookie_value(enc, key):
    """解密单个 encrypted_value（Chromium Windows）：v10/v11 = AES-256-GCM（回退 CBC）。"""
    if AES is None:
        raise RuntimeError("缺少 pycryptodome：请先运行  python -m pip install pycryptodome")
    if not enc:
        return ""
    prefix = enc[:3]
    if prefix in (b"v10", b"v11"):
        if not key:
            raise RuntimeError("Local State 中没有可用的解密密钥")
        payload = enc[3:]
        if len(payload) < 12 + 16:
            return ""
        nonce, ct = payload[:12], payload[12:]
        try:
            return AES.new(key, AES.MODE_GCM, nonce=nonce).decrypt_and_verify(ct[:-16], ct[-16:]).decode("utf-8", "replace")
        except Exception:  # noqa: BLE001
            # 极老版本可能用 AES-CBC + 16 个空格 IV
            try:
                decoder = AES.new(key, AES.MODE_CBC, b" " * 16)
                plain = decoder.decrypt(payload)
                pad = plain[-1] if plain else 0
                if 1 <= pad <= 16:
                    plain = plain[:-pad]
                return plain.decode("utf-8", "replace")
            except Exception:
                return ""
    if prefix in (b"v20", b"v24"):
        raise RuntimeError("该浏览器使用 App-Bound Cookie 加密（v20），脚本暂不支持；请改用 Ego 登录后导出")
    # 极老版本没前缀：直接按 GCM 尝试
    try:
        if key and len(enc) > 28:
            return AES.new(key, AES.MODE_GCM, nonce=enc[:12]).decrypt_and_verify(enc[12:-16], enc[-16:]).decode("utf-8", "replace")
    except Exception:  # noqa: BLE001
        pass
    return ""


def copy_cookies_db(src):
    """复制被浏览器占用的 SQLite Cookie 数据库（含 -wal/-shm）到临时目录。"""
    tmpdir = tempfile.mkdtemp(prefix="epic-cookies-")
    dst = os.path.join(tmpdir, "Cookies")
    try:
        shutil.copyfile(src, dst)
    except PermissionError:
        shutil.rmtree(tmpdir, ignore_errors=True)
        raise RuntimeError(f"Cookies 数据库被浏览器占用：{src}\n请先完全关闭对应的浏览器窗口（包括后台托盘）后再运行导出")
    for suffix in ("-wal", "-shm"):
        if os.path.exists(src + suffix):
            try:
                shutil.copyfile(src + suffix, dst + suffix)
            except OSError:
                pass
    return tmpdir, dst


def host_matches_epic(host_key):
    h = (host_key or "").strip().lower().lstrip(".")
    return any(h == s or h.endswith("." + s) for s in EPIC_SUFFIXES)


def same_site_text(val):
    # Chromium: -1 unspecified, 0 None, 1 Lax, 2 Strict
    return {-1: "", 0: "None", 1: "Lax", 2: "Strict"}.get(int(val), "") if val is not None else ""


def read_epic_cookies(cookies_path, user_data_root):
    """读取某个配置文件里的 Epic Cookie；返回 (cookies, stats)。"""
    tmpdir, db = copy_cookies_db(cookies_path)
    try:
        con = sqlite3.connect(db)
        try:
            cols = [r[1] for r in con.execute("PRAGMA table_info(cookies)").fetchall()]
            if not cols:
                raise RuntimeError("Cookies 数据库格式无法识别")
            has_samesite = "samesite" in cols
            has_has_expires = "has_expires" in cols
            sql = "SELECT host_key, name, value, encrypted_value, path, expires_utc, is_secure, is_httponly"
            if has_samesite:
                sql += ", samesite"
            if has_has_expires:
                sql += ", has_expires"
            rows = con.execute(sql + " FROM cookies").fetchall()
        finally:
            con.close()
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)

    key = None
    cookies, skipped_expired, failed = [], 0, 0
    now = time.time()
    for row in rows:
        host, name, value, enc, path, expires_utc, is_secure, is_httponly = row[:8]
        samesite = row[8] if has_samesite else None
        has_expires = row[9] if has_has_expires else 1
        if not host_matches_epic(host):
            continue
        expires = 0
        try:
            eu = int(expires_utc or 0)
        except (TypeError, ValueError):
            eu = 0
        if eu > 0:
            unix = eu / 1_000_000 - CHROMIUM_EPOCH_OFFSET
            if unix < now - 60:
                skipped_expired += 1
                continue
            expires = int(unix)
        if not value and enc:
            if key is None:
                key = load_master_key(user_data_root) or b""
            try:
                value = decrypt_cookie_value(enc, key)
            except RuntimeError as exc:
                raise RuntimeError(f"{exc}（配置文件：{cookies_path}）")
            except Exception:  # noqa: BLE001
                failed += 1
                continue
        if not value:
            continue
        item = {
            "name": name,
            "value": value,
            "domain": host,
            "path": path or "/",
            "secure": bool(is_secure),
            "httpOnly": bool(is_httponly),
        }
        if expires:
            item["expires"] = expires
        ss = same_site_text(samesite)
        if ss:
            item["sameSite"] = ss
            if ss == "None":
                item["secure"] = True
        cookies.append(item)
    return cookies, {"expired": skipped_expired, "failed": failed}


def profile_candidates(root, label):
    """列出某个 User Data 根目录下所有带 Cookies 的 Profile。"""
    out = []
    if not os.path.isdir(root):
        return out
    # Default / Profile N / 任意子目录下的 Network/Cookies 或 Cookies
    for name in sorted(os.listdir(root)):
        pdir = os.path.join(root, name)
        if not os.path.isdir(pdir):
            continue
        for rel in (os.path.join("Network", "Cookies"), "Cookies"):
            ck = os.path.join(pdir, rel)
            if os.path.isfile(ck):
                out.append({"browser": label, "profile": name, "user_data": root, "cookies_path": ck})
                break
    # Ego Auth 等非标准目录（例如 Citro Labs\ego\User Data\Ego Auth\Network\Cookies）
    auth_ck = os.path.join(root, "Ego Auth", "Network", "Cookies")
    if os.path.isfile(auth_ck):
        out.append({"browser": label, "profile": "Ego Auth", "user_data": root, "cookies_path": auth_ck})
    return out


def browser_roots(kind):
    local = os.environ.get("LOCALAPPDATA", "")
    roaming = os.environ.get("APPDATA", "")
    roots = []
    if kind in ("auto", "ego", "ego-lite"):
        roots.append(("ego", os.path.join(local, "Citro Labs", "ego", "User Data")))
        roots.append(("ego-lite", os.path.join(local, "Citro Labs", "ego lite", "User Data")))
        roots.append(("ego", os.path.join(roaming, "ego", "User Data")))
    if kind in ("auto", "edge"):
        roots.append(("edge", os.path.join(local, "Microsoft", "Edge", "User Data")))
    if kind in ("auto", "chrome"):
        roots.append(("chrome", os.path.join(local, "Google", "Chrome", "User Data")))
    if kind in ("auto", "chromium"):
        roots.append(("chromium", os.path.join(local, "Chromium", "User Data")))
    if kind in ("auto", "brave"):
        roots.append(("brave", os.path.join(local, "BraveSoftware", "Brave-Browser", "User Data")))
    seen, uniq = set(), []
    for label, path in roots:
        key = os.path.normcase(os.path.abspath(path))
        if key in seen:
            continue
        seen.add(key)
        uniq.append((label, path))
    return uniq


def collect_candidates(args):
    if args.profile_dir:
        p = os.path.abspath(args.profile_dir)
        if os.path.isfile(p):
            user_data = os.path.dirname(os.path.dirname(os.path.dirname(p))) if os.path.basename(p).lower() == "cookies" else os.path.dirname(p)
            return [{"browser": "custom", "profile": os.path.basename(os.path.dirname(p)) or "custom", "user_data": user_data, "cookies_path": p}]
        cands = profile_candidates(p, "custom")
        if not cands:
            raise RuntimeError(f"在 --profile-dir 下没找到 Cookies 数据库：{p}")
        return cands
    out = []
    for label, root in browser_roots(args.browser):
        out.extend(profile_candidates(root, label))
    return out



def cdp_cookies_to_items(raw_cookies, now=None):
    """把 CDP Storage.getCookies 返回的 Cookie 转为导入格式（只保留 epicgames 域名、跳过过期）。"""
    now = time.time() if now is None else now
    cookies, skipped_expired = [], 0
    for c in raw_cookies:
        domain = (c.get("domain") or "").strip()
        if not host_matches_epic(domain):
            continue
        value = c.get("value") or ""
        if not value:
            continue
        expires = c.get("expires", -1)
        try:
            expires_f = float(expires)
        except (TypeError, ValueError):
            expires_f = -1
        item_expires = 0
        if expires_f > 0:
            if expires_f < now - 60:
                skipped_expired += 1
                continue
            item_expires = int(expires_f)
        item = {
            "name": c.get("name") or "",
            "value": value,
            "domain": domain,
            "path": c.get("path") or "/",
            "secure": bool(c.get("secure")),
            "httpOnly": bool(c.get("httpOnly")),
        }
        if item_expires:
            item["expires"] = item_expires
        ss = c.get("sameSite") or ""
        if ss in ("None", "Lax", "Strict"):
            item["sameSite"] = ss
            if ss == "None":
                item["secure"] = True
        cookies.append(item)
    return cookies, {"expired": skipped_expired, "failed": 0}


class CdpWebSocket:
    """极简 CDP WebSocket 客户端（纯 Python，仅连本机 ws://127.0.0.1）。"""

    def __init__(self, url, timeout=15):
        if not url.startswith("ws://"):
            raise RuntimeError(f"不支持的 CDP WebSocket 地址：{url}")
        hostport, path = url[5:].split("/", 1)
        path = "/" + path
        host, port = hostport.rsplit(":", 1)
        self.sock = socket.create_connection((host, int(port)), timeout=timeout)
        self.sock.settimeout(timeout)
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        req = (
            f"GET {path} HTTP/1.1\r\nHost: {hostport}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n"
        )
        self.sock.sendall(req.encode("ascii"))
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise RuntimeError("CDP WebSocket 握手失败：连接被关闭")
            buf += chunk
        head, self.buf = buf.split(b"\r\n\r\n", 1)
        if b" 101 " not in head.split(b"\r\n", 1)[0]:
            raise RuntimeError("CDP WebSocket 握手被拒绝：" + head[:120].decode("latin1", "replace"))
        self.msg_id = 0

    def _recv_exact(self, n):
        while len(self.buf) < n:
            chunk = self.sock.recv(max(4096, n - len(self.buf)))
            if not chunk:
                raise RuntimeError("CDP 连接已关闭")
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def _send_frame(self, opcode, payload=b""):
        header = bytearray([0x80 | opcode])
        mask = os.urandom(4)
        n = len(payload)
        if n < 126:
            header.append(0x80 | n)
        elif n < 65536:
            header.append(0x80 | 126)
            header += struct.pack("!H", n)
        else:
            header.append(0x80 | 127)
            header += struct.pack("!Q", n)
        header += mask
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        self.sock.sendall(bytes(header) + masked)

    def _recv_message(self):
        data = b""
        while True:
            b0, b1 = self._recv_exact(2)
            fin = bool(b0 & 0x80)
            opcode = b0 & 0x0F
            masked = bool(b1 & 0x80)
            n = b1 & 0x7F
            if n == 126:
                n = struct.unpack("!H", self._recv_exact(2))[0]
            elif n == 127:
                n = struct.unpack("!Q", self._recv_exact(8))[0]
            mask = self._recv_exact(4) if masked else None
            payload = self._recv_exact(n)
            if mask:
                payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
            if opcode == 0x9:  # ping -> pong
                self._send_frame(0xA, payload)
                continue
            if opcode == 0x8:
                raise RuntimeError("CDP 连接已关闭")
            if opcode == 0xA:
                continue
            data += payload
            if fin:
                return data

    def call(self, method, params=None):
        self.msg_id += 1
        mid = self.msg_id
        msg = {"id": mid, "method": method}
        if params:
            msg["params"] = params
        self._send_frame(0x1, json.dumps(msg).encode("utf-8"))
        while True:
            reply = json.loads(self._recv_message().decode("utf-8"))
            if reply.get("id") == mid:
                if "error" in reply:
                    raise RuntimeError(f"CDP {method} 失败：{reply['error']}")
                return reply.get("result") or {}

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass


def find_browser_exe(kind):
    """定位 Edge / Chrome 可执行文件。"""
    pf = os.environ.get("ProgramFiles", r"C:\Program Files")
    pf86 = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
    local = os.environ.get("LOCALAPPDATA", "")
    table = {
        "edge": [
            os.path.join(pf86, "Microsoft", "Edge", "Application", "msedge.exe"),
            os.path.join(pf, "Microsoft", "Edge", "Application", "msedge.exe"),
            os.path.join(local, "Microsoft", "Edge", "Application", "msedge.exe"),
        ],
        "chrome": [
            os.path.join(pf, "Google", "Chrome", "Application", "chrome.exe"),
            os.path.join(pf86, "Google", "Chrome", "Application", "chrome.exe"),
            os.path.join(local, "Google", "Chrome", "Application", "chrome.exe"),
        ],
    }
    for p in table.get(kind, []):
        if os.path.isfile(p):
            return p
    return ""


def cdp_debug_port_open(port):
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=1.5) as resp:
            return json.load(resp)
    except Exception:  # noqa: BLE001
        return None


def cdp_get_all_cookies(port):
    """连接浏览器级 CDP WebSocket，返回 (Storage.getCookies 的 cookies, ws)。"""
    info = cdp_debug_port_open(port)
    if not info:
        raise RuntimeError(f"CDP 调试端口 {port} 不可用")
    ws_url = info.get("webSocketDebuggerUrl")
    if not ws_url:
        raise RuntimeError("浏览器没有返回 browser WebSocket 调试地址")
    ws = CdpWebSocket(ws_url)
    try:
        res = ws.call("Storage.getCookies")
    except Exception:
        ws.close()
        raise
    return res.get("cookies") or [], ws


def cdp_export(args):
    """CDP 模式：从 Edge/Chrome 调试端口实时读取 Epic Cookie，绕过 App-Bound（v20）加密。"""
    kind = args.browser
    if kind == "auto":
        kind = "edge" if find_browser_exe("edge") else "chrome"
    if kind not in ("edge", "chrome"):
        raise RuntimeError("--cdp 目前只支持 edge / chrome（或 auto）")
    exe = find_browser_exe(kind)
    if not exe:
        raise RuntimeError(f"没有找到 {kind} 的可执行文件，请确认已安装")

    tmp_profile = ""
    proc = None
    ws = None
    try:
        if args.fresh_profile:
            tmp_profile = tempfile.mkdtemp(prefix=f"epic-export-{kind}-")
            user_data = tmp_profile
            url = "https://www.epicgames.com/id/login"
        else:
            # 复用已登录配置：要求浏览器当前没有运行
            user_data = os.path.abspath(args.profile_dir) if args.profile_dir else (
                os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "Edge", "User Data")
                if kind == "edge" else
                os.path.join(os.environ.get("LOCALAPPDATA", ""), "Google", "Chrome", "User Data")
            )
            if not os.path.isdir(user_data):
                raise RuntimeError(f"没有找到 {kind} 的 User Data 目录：{user_data}")
            url = "about:blank"
        cmd = [
            exe,
            f"--remote-debugging-port={args.cdp_port}",
            f"--user-data-dir={user_data}",
            "--no-first-run",
            "--no-default-browser-check",
            "--remote-allow-origins=*",
        ]
        if not args.fresh_profile:
            cmd.append("--profile-directory=Default")
        cmd.append(url)
        proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        info = None
        deadline = time.time() + (8 if not args.fresh_profile else 25)
        while time.time() < deadline:
            info = cdp_debug_port_open(args.cdp_port)
            if info:
                break
            if proc.poll() is not None:
                break
            time.sleep(0.4)
        if not info:
            if args.fresh_profile:
                raise RuntimeError("启动独立浏览器窗口失败：调试端口没有就绪")
            raise RuntimeError(
                f"{kind} 正在运行，或新版 {kind} 不允许对默认配置目录开启调试端口（会忽略 --remote-debugging-port）。\n"
                f"请使用 --fresh-profile：脚本会打开一个独立的 {kind} 临时窗口（不影响你现在的浏览器），\n"
                f"你在该窗口里登录 Epic 后会自动检测、导出并关闭窗口：\n"
                f"  python scripts/export_epic_cookies.py --browser {kind} --cdp --fresh-profile --output epic-cookies.json"
            )

        if args.fresh_profile:
            print(f"已打开独立的 {kind} 临时窗口（不影响你现有的浏览器），请在窗口里登录 Epic 账号。")
            print(f"等待登录成功，最多 {args.login_timeout} 秒…（登录完成后脚本会自动检测并导出）")
            start = time.time()
            last_count = -1
            while time.time() - start < args.login_timeout:
                raw, ws = cdp_get_all_cookies(args.cdp_port)
                items, stats = cdp_cookies_to_items(raw)
                has_critical = any(c["name"] in CRITICAL_NAMES and c["value"] for c in items)
                if len(items) != last_count:
                    last_count = len(items)
                    print(f"  已检测到 {len(items)} 个 Epic Cookie（等待登录完成…）")
                if has_critical:
                    return items, stats, f"{kind}/fresh-profile"
                ws.close()
                ws = None
                time.sleep(2)
            raise RuntimeError(f"等待 {args.login_timeout} 秒仍未检测到已登录的 Epic Cookie，请确认已在打开的窗口里登录成功")

        raw, ws = cdp_get_all_cookies(args.cdp_port)
        items, stats = cdp_cookies_to_items(raw)
        return items, stats, f"{kind}/Default(CDP)"
    finally:
        if ws is not None:
            try:
                ws.call("Browser.close")
            except Exception:  # noqa: BLE001
                pass
            ws.close()
        if proc is not None:
            try:
                proc.wait(timeout=8)
            except Exception:  # noqa: BLE001
                try:
                    proc.terminate()
                except Exception:  # noqa: BLE001
                    pass
        if tmp_profile:
            for _ in range(10):
                shutil.rmtree(tmp_profile, ignore_errors=True)
                if not os.path.exists(tmp_profile):
                    break
                time.sleep(0.5)

def write_output(output_path, cookies, stats, source):
    payload = {
        "version": 1,
        "source": source,
        "exported_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "cookies": cookies,
    }
    out_path = os.path.abspath(output_path)
    out_dir = os.path.dirname(out_path) or "."
    os.makedirs(out_dir, exist_ok=True)
    with open(out_path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)
    key_names = [c["name"] for c in cookies]
    present = [n for n in CRITICAL_NAMES if n in key_names]
    print(f"已导出 {len(cookies)} 个 Epic Cookie（来源 {source}，过期跳过 {stats['expired']}，解密失败 {stats['failed']}）")
    print(f"关键登录 Cookie：{', '.join(present) if present else '未发现 EPIC_BEARER_TOKEN / EPIC_SESSION（可能登录未完成）'}")
    print(f"输出文件：{out_path}")
    print("注意：该文件包含 Epic 登录凭据，导入飞牛 epic-claimer 后请删除，不要发给他人或提交到 git。")
    return 0


def main():
    ap = argparse.ArgumentParser(description="导出 Ego / Edge / Chrome 中的 Epic Games 登录 Cookie（用于导入飞牛 epic-claimer）")
    ap.add_argument("--browser", choices=["auto", "ego", "ego-lite", "edge", "chrome", "chromium", "brave"], default="auto",
                    help="从哪个浏览器导出，默认 auto（自动找含 Epic 登录 Cookie 的最新配置）")
    ap.add_argument("--profile-dir", default="", help="手动指定浏览器 User Data 目录（或直接指定 Cookies 文件路径）")
    ap.add_argument("--output", default="epic-cookies.json", help="输出文件路径，默认 epic-cookies.json")
    ap.add_argument("--list", action="store_true", help="只列出找到的浏览器配置与 Epic Cookie 数量，不导出")
    ap.add_argument("--cdp", action="store_true", help="走 CDP 调试端口实时读取 Cookie（支持 Edge/Chrome 新版 App-Bound v20 加密，不解密数据库）")
    ap.add_argument("--fresh-profile", action="store_true", help="配合 --cdp：打开独立临时浏览器窗口重新登录 Epic（不影响正在运行的浏览器）")
    ap.add_argument("--cdp-port", type=int, default=9333, help="--cdp 使用的本机调试端口，默认 9333")
    ap.add_argument("--login-timeout", type=int, default=300, help="--cdp --fresh-profile 等待登录的秒数，默认 300")
    args = ap.parse_args()

    if args.cdp:
        cookies, stats, source = cdp_export(args)
        if not cookies:
            print("未找到有效 Epic Cookie：请确认该浏览器配置已登录 Epic（https://store.epicgames.com）。", file=sys.stderr)
            return 1
        return write_output(args.output, cookies, stats, source)

    cands = collect_candidates(args)
    if not cands:
        print("没有找到任何浏览器 Cookie 数据库（Ego / Edge / Chrome）。", file=sys.stderr)
        print("请确认已安装并登录过浏览器，或用 --profile-dir 指定 User Data 目录。", file=sys.stderr)
        return 2

    evaluated = []
    for c in cands:
        try:
            cookies, stats = read_epic_cookies(c["cookies_path"], c["user_data"])
            evaluated.append((c, cookies, stats, os.path.getmtime(c["cookies_path"])))
        except Exception as exc:  # noqa: BLE001
            print(f"[skip] {c['browser']}/{c['profile']}: {exc}", file=sys.stderr)

    if args.list:
        for c, cookies, stats, mt in evaluated:
            print(f"{c['browser']}/{c['profile']}: {len(cookies)} 个 Epic Cookie（过期跳过 {stats['expired']}，解密失败 {stats['failed']}）")
        return 0

    if not evaluated:
        print("没有可读取的浏览器 Cookie 数据库。", file=sys.stderr)
        return 2

    with_cookies = [e for e in evaluated if e[1]]
    if with_cookies:
        # 优先选含关键登录 Cookie 且最新的配置
        with_cookies.sort(key=lambda e: (any(x["name"] in CRITICAL_NAMES for x in e[1]), e[3]), reverse=True)
        chosen, cookies, stats, _mt = with_cookies[0]
    else:
        chosen, cookies, stats, _mt = max(evaluated, key=lambda e: e[3])
        print("[warn] 所有浏览器配置里都没有找到 Epic Cookie（可能还没登录成功）。", file=sys.stderr)

    if not cookies:
        print("未找到有效 Epic Cookie：请先在 Ego / Chrome 中打开 https://store.epicgames.com 并登录成功。", file=sys.stderr)
        return 1

    return write_output(args.output, cookies, stats, f"{chosen['browser']}/{chosen['profile']}")


if __name__ == "__main__":
    try:
        sys.exit(main())
    except RuntimeError as exc:
        print(f"[error] {exc}", file=sys.stderr)
        sys.exit(1)