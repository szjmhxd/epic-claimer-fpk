#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""CDP 领取流程集成测试：本机 Chrome（headless）+ 本地 mock「Epic 商店」+ mock Webhook Hub。

覆盖：
  1. 正常领取：进入结算页 → 勾选同意 → 点击「下订单」→ 出现「感谢您的购买」→ 记录 claimed
  2. 已完成后再次运行：不再打开浏览器
  3. 未登录：账号页跳转 /id/login → 失败原因「未登录 Epic 账号」+ Webhook 通知
  4. 页面改版找不到按钮：失败 + 调试快照落盘 + Webhook 通知
  5. --dry-run：定位到按钮但不点击（状态 dry_run）

找不到 Chrome 时自动跳过（可用环境变量 CHROME_PATH 指定）。
"""
import http.server
import importlib.util
import json
import os
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse, parse_qs
from urllib.request import Request, urlopen

HERE = os.path.dirname(os.path.abspath(__file__))
APP_PATH = os.path.join(HERE, "..", "vendor", "app", "epic-claimer.py")

spec = importlib.util.spec_from_file_location("epic_claimer_it", APP_PATH)
epic = importlib.util.module_from_spec(spec)
spec.loader.exec_module(epic)


def find_chrome():
    env = os.environ.get("CHROME_PATH")
    candidates = [env] if env else []
    candidates += [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        "/usr/bin/google-chrome", "/usr/bin/chromium", "/usr/bin/chromium-browser",
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    ]
    for c in candidates:
        if c and os.path.exists(c):
            return c
    return None


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class MockSite:
    """本地 mock Epic 站点 + Webhook Hub 接收端。"""

    def __init__(self):
        self.login_ok = True
        self.mode = "happy"          # happy / no_button / captcha
        self.orders = []
        self.order_pages = {}
        self.purchase_hits = 0
        self.webhook_payloads = []
        # 固定免费窗口（服务启动时刻 ±），保证同一场活动多次请求的 endDate 一致
        base_now = datetime.now(timezone.utc)
        self.promo_start = (base_now - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        self.promo_end = (base_now + timedelta(hours=20)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        site = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _send(self, code, body, ctype="text/html; charset=utf-8", headers=None):
                data = body.encode("utf-8") if isinstance(body, str) else body
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                for k, v in (headers or {}).items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                u = urlparse(self.path)
                if u.path == "/freeGamesPromotions":
                    payload = {
                        "data": {"Catalog": {"searchStore": {"elements": [{
                            "title": "Mock Free Game",
                            "id": "offer-mock-1",
                            "namespace": "ns-mock-1",
                            "productSlug": "mock-free-game",
                            "price": {"totalPrice": {"discountPrice": 0, "originalPrice": 0}},
                            "promotions": {"promotionalOffers": [{"promotionalOffers": [{
                                "startDate": site.promo_start,
                                "endDate": site.promo_end,
                                "discountSetting": {"discountType": "PERCENTAGE", "discountPercentage": 0},
                            }]}], "upcomingPromotionalOffers": []},
                        }]}}},
                    }
                    return self._send(200, json.dumps(payload), "application/json")
                if u.path == "/account/personal":
                    if not site.login_ok:
                        return self._send(302, "", headers={"Location": "/id/login?redirectUrl=%2Faccount"})
                    return self._send(200, "<html><body><h1>Epic 账号设置</h1><p>已登录的模拟账号，这里是一段足够长的账号页面文本用于判定登录态。</p></body></html>")
                if u.path == "/id/login":
                    return self._send(200, "<html><body><h1>登录 Epic Games</h1><form>请登录您的账号</form></body></html>")
                if u.path == "/account/v2/payment/ajaxGetOrderHistory":
                    qs = parse_qs(u.query)
                    tok = (qs.get("nextPageToken") or [""])[0]
                    if site.order_pages:
                        pg = site.order_pages.get(tok) or {}
                        return self._send(200, json.dumps({"orders": pg.get("orders", []), "nextPageToken": pg.get("nextPageToken", "")}), "application/json")
                    return self._send(200, json.dumps({"orders": site.orders, "nextPageToken": ""}), "application/json")
                if u.path == "/captcha-frame":
                    return self._send(200, "<html><body>hCaptcha challenge</body></html>")
                if u.path == "/purchase":
                    site.purchase_hits += 1
                    qs = parse_qs(u.query)
                    if "offers" not in qs:
                        return self._send(400, "missing offers")
                    if site.mode == "no_button":
                        return self._send(200, "<html><body><h1>模拟结算页</h1><p>页面刚刚改版了，这里没有下单按钮，请稍后再试。</p></body></html>")
                    if site.mode == "checkbox_gated":
                        return self._send(200, (
                            "<html><body><h1>模拟结算页</h1><p>请先同意条款再下单。</p>"
                            "<label><input type='checkbox' id='agree'> 我已阅读并同意条款</label><br>"
                            "<button id='order' disabled>下订单</button>"
                            "<script>"
                            "var agree=document.getElementById('agree');"
                            "var order=document.getElementById('order');"
                            "agree.addEventListener('change',function(){order.disabled=!agree.checked;});"
                            "order.addEventListener('click',function(){setTimeout(function(){document.body.innerHTML='<h1>感谢您的购买！订单已确认</h1>';},300);});"
                            "</script></body></html>"
                        ))
                    if site.mode == "captcha":
                        return self._send(200, (
                            "<html><body><h1>模拟结算页</h1>"
                            "<p>这是免费内容。添加到库即可开始体验。</p>"
                            "<button id='order' data-testid='purchase-cta-button'>添加到库</button>"
                            "<script>document.getElementById('order').addEventListener('click', function(){"
                            "var f=document.createElement('iframe');"
                            "f.title='Widget containing checkbox for hCaptcha security challenge';"
                            "f.src='/captcha-frame';"
                            "f.style='position:fixed;left:100px;top:50px;width:520px;height:560px;border:0;';"
                            "document.body.appendChild(f);"
                            "});</script></body></html>"
                        ))
                    if site.mode == "shadow_button":
                        return self._send(200, (
                            "<html><body><h1>模拟结算页</h1><p>按钮在 Shadow DOM 里。</p>"
                            "<div id='host'></div>"
                            "<script>"
                            "var root=document.getElementById('host').attachShadow({mode:'open'});"
                            "root.innerHTML='<button id=\\'order\\' data-testid=\\'purchase-cta-button\\'>下订单</button>';"
                            "root.getElementById('order').addEventListener('click',function(){setTimeout(function(){document.body.innerHTML='<h1>感谢您的购买！订单已确认</h1>';},300);});"
                            "</script></body></html>"
                        ))
                    return self._send(200, (
                        "<html><body><h1>模拟结算页</h1>"
                        "<p>请确认您的零元订单。</p>"
                        "<label><input type='checkbox' id='agree'> 我已阅读并同意条款</label><br>"
                        "<button id='order' data-testid='purchase-cta-button'>下订单</button>"
                        "<script>document.getElementById('order').addEventListener('click', function(){"
                        "setTimeout(function(){document.body.innerHTML='<h1>感谢您的购买！订单已确认</h1>';}, 300);"
                        "});</script></body></html>"
                    ))
                return self._send(404, "not found")

            def do_POST(self):
                u = urlparse(self.path)
                n = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(n).decode("utf-8", "replace")
                if u.path == "/hook/epic-claimer/mocktoken":
                    try:
                        site.webhook_payloads.append(json.loads(body))
                    except ValueError:
                        site.webhook_payloads.append({"raw": body})
                    return self._send(200, '{"ok": true}', "application/json")
                return self._send(404, "not found")

        class QuietServer(http.server.ThreadingHTTPServer):
            def handle_error(self, request, client_address):
                pass  # Chrome 关闭 keep-alive 连接时的 ConnectionResetError 噪音忽略

        self.server = QuietServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def start(self):
        self.thread.start()
        return self

    def stop(self):
        self.server.shutdown()
        self.server.server_close()


class ChromeCDP:
    def __init__(self, chrome_path):
        self.chrome_path = chrome_path
        self.port = free_port()
        self.profile = tempfile.mkdtemp(prefix="epic-claimer-chrome-")
        self.proc = None

    def start(self):
        self.proc = subprocess.Popen([
            self.chrome_path, "--headless=new", f"--remote-debugging-port={self.port}",
            f"--user-data-dir={self.profile}", "--no-first-run", "--no-default-browser-check",
            "--disable-gpu", "--disable-extensions", "about:blank",
        ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        deadline = time.time() + 20
        while time.time() < deadline:
            try:
                req = Request(f"http://127.0.0.1:{self.port}/json/version",
                              headers={"Host": f"127.0.0.1:{self.port}"})
                with urlopen(req, timeout=2) as resp:
                    if resp.status == 200:
                        return True
            except Exception:
                time.sleep(0.4)
        raise RuntimeError("Chrome 调试端口未就绪")

    def stop(self):
        if self.proc:
            try:
                self.proc.terminate()
                self.proc.wait(timeout=8)
            except Exception:
                try:
                    self.proc.kill()
                except Exception:
                    pass
        shutil.rmtree(self.profile, ignore_errors=True)


CHROME = find_chrome()


@unittest.skipUnless(CHROME, "未找到 Chrome，跳过 CDP 集成测试（可设 CHROME_PATH）")
class CdpIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.site = MockSite().start()
        cls.chrome = ChromeCDP(CHROME)
        cls.chrome.start()
        base = f"http://127.0.0.1:{cls.site.port}"
        cls._orig = (epic.FREE_GAMES_API, epic.EPIC_ACCOUNT_URL, epic.EPIC_ORDER_HISTORY_URL, epic.PURCHASE_URL_TEMPLATE)
        epic.FREE_GAMES_API = base + "/freeGamesPromotions"
        epic.EPIC_ACCOUNT_URL = base + "/account/personal"
        epic.EPIC_ORDER_HISTORY_URL = base + "/account/v2/payment/ajaxGetOrderHistory"
        epic.PURCHASE_URL_TEMPLATE = base + "/purchase?offers=1-{namespace}-{offer_id}"

    @classmethod
    def tearDownClass(cls):
        (epic.FREE_GAMES_API, epic.EPIC_ACCOUNT_URL, epic.EPIC_ORDER_HISTORY_URL,
         epic.PURCHASE_URL_TEMPLATE) = cls._orig
        cls.chrome.stop()
        cls.site.stop()

    def setUp(self):
        self.site.login_ok = True
        self.site.mode = "happy"
        self.site.orders = []
        self.site.order_pages = {}
        self.site.purchase_hits = 0
        self.site.webhook_payloads.clear()
        self.tmp = tempfile.mkdtemp(prefix="epic-claimer-it-")
        cfg = epic.Config.load(self.tmp)
        cfg["CDP_BASE"] = f"http://127.0.0.1:{self.chrome.port}"
        cfg["WEBHOOK_URL"] = f"http://127.0.0.1:{self.site.port}/hook/epic-claimer/mocktoken"
        cfg["PAGE_TIMEOUT"] = "8"
        cfg["CLAIM_TIMEOUT"] = "14"
        cfg["NOTIFY_COOLDOWN_HOURS"] = "12"
        epic.configure_cdp(cfg)
        self.cfg = cfg
        self.log = epic.Logger(None, echo=False)
        self.state_path = os.path.join(self.tmp, "state.json")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(self, **kw):
        state = epic.State.load(self.state_path)
        rc = epic.run_once(self.cfg, state, self.log, **kw)
        return rc, epic.State.load(self.state_path)

    def test_1_happy_path_claims_and_second_run_skips(self):
        rc, st = self._run()
        entry = st.data["offers"]["offer-mock-1"]
        self.assertEqual(rc, 0, entry)
        self.assertEqual(entry["status"], "claimed", entry)
        self.assertEqual(entry["title"], "Mock Free Game")
        self.assertEqual(len(st.data["history"]), 1)
        # 默认开启领取成功通知：应发出一条 claim_success
        self.assertEqual(len(self.site.webhook_payloads), 1)
        self.assertEqual(self.site.webhook_payloads[0]["event"], "claim_success")
        self.assertIn("领取成功", self.site.webhook_payloads[0]["message"])
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "debug")), "成功路径不应保存失败截图")
        # 第二次运行：已完成 → 不再打开浏览器，也不发通知
        rc2, st2 = self._run()
        self.assertEqual(rc2, 0)
        self.assertEqual(st2.data["last_run"]["status"], "all_done")
        self.assertEqual(len(st2.data["history"]), 1)
        self.assertEqual(len(self.site.webhook_payloads), 1)

    def test_2_not_logged_in_notifies_webhook(self):
        self.site.login_ok = False
        rc, st = self._run()
        entry = st.data["offers"]["offer-mock-1"]
        self.assertEqual(rc, 1)
        self.assertEqual(entry["status"], "failed")
        self.assertIn("未登录", entry["reason"])
        self.assertEqual(len(self.site.webhook_payloads), 1)
        p = self.site.webhook_payloads[0]
        self.assertEqual(p["event"], "login_lost")
        self.assertIn("登录", p["message"])
        self.assertEqual(p["pending"][0], "Mock Free Game")
        # 登录丢失也要保存现场截图与页面文本（便于后续优化）
        debug_files = os.listdir(os.path.join(self.tmp, "debug"))
        self.assertTrue(any(f.endswith("-login.txt") for f in debug_files), debug_files)
        self.assertTrue(any(f.endswith("-login.png") and os.path.getsize(os.path.join(self.tmp, "debug", f)) > 1000
                            for f in debug_files), debug_files)
        self.assertTrue(str(entry.get("debug_screenshot", "")).endswith("-login.png"))

    def test_3_missing_button_fails_dumps_debug_and_notifies(self):
        self.site.mode = "no_button"
        rc, st = self._run()
        entry = st.data["offers"]["offer-mock-1"]
        self.assertEqual(rc, 1)
        self.assertEqual(entry["status"], "failed")
        self.assertIn("未找到下单", entry["reason"])
        debug_files = os.listdir(os.path.join(self.tmp, "debug"))
        self.assertTrue(any(f.endswith("-fail.txt") for f in debug_files), debug_files)
        self.assertTrue(any(f.endswith("-fail.png") and os.path.getsize(os.path.join(self.tmp, "debug", f)) > 1000
                            for f in debug_files), debug_files)
        self.assertTrue(str(entry.get("debug_screenshot", "")).endswith("-fail.png"))
        txt_name = [f for f in debug_files if f.endswith("-fail.txt")][0]
        with open(os.path.join(self.tmp, "debug", txt_name), encoding="utf-8") as fh:
            txt = fh.read()
        self.assertIn("--- diagnose ---", txt)
        self.assertIn("iframe", txt.lower())
        self.assertEqual(len(self.site.webhook_payloads), 1)
        self.assertIn("未找到下单", self.site.webhook_payloads[0]["failures"][0]["reason"])
        # 冷却期内再次失败不重复通知
        rc2, _ = self._run()
        self.assertEqual(rc2, 1)
        # 由于本地记录了失败，pending 仍包含该游戏 → 会重试；但通知被冷却去重
        self.assertEqual(len(self.site.webhook_payloads), 1)

    def test_4_dry_run_does_not_click(self):
        rc, st = self._run(dry_run=True)
        entry = st.data["offers"]["offer-mock-1"]
        self.assertEqual(entry["status"], "dry_run", entry)
        self.assertEqual(self.site.webhook_payloads, [])

    def test_5_check_only(self):
        state = epic.State.load(self.state_path)
        rc = epic.run_once(self.cfg, state, self.log, check_only=True)
        self.assertEqual(rc, 0)
        st = epic.State.load(self.state_path)
        self.assertEqual(st.data["last_run"]["status"], "check_ok")
        self.assertEqual(st.data["last_run"]["pending"], 1)

    def test_7_checkbox_gated_button_is_enabled_then_claimed(self):
        self.site.mode = "checkbox_gated"
        rc, st = self._run()
        entry = st.data["offers"]["offer-mock-1"]
        self.assertEqual(rc, 0, entry)
        self.assertEqual(entry["status"], "claimed", entry)
        self.assertEqual(len(self.site.webhook_payloads), 1)
        self.assertEqual(self.site.webhook_payloads[0]["event"], "claim_success")

    def test_8_shadow_dom_button_is_clicked(self):
        self.site.mode = "shadow_button"
        rc, st = self._run()
        entry = st.data["offers"]["offer-mock-1"]
        self.assertEqual(rc, 0, entry)
        self.assertEqual(entry["status"], "claimed", entry)
        self.assertEqual(len(self.site.webhook_payloads), 1)

    def test_9_order_history_library_skips_checkout(self):
        # Epic 账号订单历史里已有当前免费游戏 → 不再打开结算页，直接记 already_owned / 已在库
        self.site.orders = [{
            "orderId": "mock-order-1",
            "orderType": "PURCHASE",
            "items": [{"offerId": "offer-mock-1", "namespace": "ns-mock-1", "description": "Mock Free Game"}],
        }]
        rc, st = self._run()
        entry = st.data["offers"]["offer-mock-1"]
        self.assertEqual(rc, 0, entry)
        self.assertEqual(entry["status"], "already_owned", entry)
        self.assertIn("订单历史", entry["detail"])
        self.assertEqual(self.site.purchase_hits, 0, "已在库的游戏不应再打开结算页")
        self.assertEqual(self.site.webhook_payloads, [])
        lib = epic.load_library(self.cfg)
        self.assertIn("offer-mock-1", lib["offers"])
        self.assertGreater(int(lib.get("synced_ts") or 0), 0)
        # 第二轮：本地已完成 + 账号库缓存命中 → 不再打开浏览器
        rc2, st2 = self._run()
        self.assertEqual(rc2, 0)
        self.assertEqual(st2.data["last_run"]["status"], "all_done")

    def test_10_order_history_reads_multiple_pages(self):
        # 订单历史第一页没有当前免费游戏，第二页才有 → 必须翻页才能核对到「已在库」
        self.site.order_pages = {
            "": {"orders": [{"orderId": "o1", "items": [{"offerId": "old-1", "namespace": "ns-old-1", "description": "Old Game"}]}],
                 "nextPageToken": "page-2"},
            "page-2": {"orders": [{"orderId": "o2", "items": [{"offerId": "offer-mock-1", "namespace": "ns-mock-1", "description": "Mock Free Game"}]}],
                       "nextPageToken": ""},
        }
        rc, st = self._run()
        entry = st.data["offers"]["offer-mock-1"]
        self.assertEqual(rc, 0, entry)
        self.assertEqual(entry["status"], "already_owned", entry)
        self.assertEqual(self.site.purchase_hits, 0)
        lib = epic.load_library(self.cfg)
        self.assertEqual(lib["pages"], 2)
        self.assertIn("old-1", lib["offers"])
        self.assertIn("offer-mock-1", lib["offers"])
        self.assertFalse(lib.get("truncated"))

    def test_11_hcaptcha_iframe_detected_as_security_check(self):
        # 点击下单后弹出 hCaptcha 跨域 iframe：应立刻识别为安全验证并停止重复点击，而不是等 75 秒报超时
        self.site.mode = "captcha"
        started = time.time()
        rc, st = self._run()
        elapsed = time.time() - started
        entry = st.data["offers"]["offer-mock-1"]
        self.assertEqual(rc, 1, entry)
        self.assertEqual(entry["status"], "failed")
        self.assertIn("安全验证", entry["reason"], entry)
        self.assertIn("hCaptcha", entry["detail"])
        self.assertLess(elapsed, 35, f"识别到人机验证后应立即结束，不应等 CLAIM_TIMEOUT（实际 {elapsed:.1f}s）")
        self.assertEqual(self.site.purchase_hits, 1)
        # 安全验证拦截要作为 login_lost 告警发出（命中 Webhook Hub 现有「登录丢失与无法访问提醒」路由）
        self.assertEqual([p.get("event") for p in self.site.webhook_payloads], ["login_lost"])
        self.assertEqual(self.site.webhook_payloads[0].get("login_state"), "security_check")
        self.assertIn("安全验证", self.site.webhook_payloads[0].get("message", ""))

    def test_6_import_cookies_injects_into_chrome(self):
        # 真实 Chrome：import_cookies 把导出的 Epic Cookie 写入浏览器 Cookie 存储（verify=False 不访问外网）
        cookies = [
            {"name": "EPIC_BEARER_TOKEN", "value": "integration-test-token", "domain": ".epicgames.com", "path": "/", "secure": True, "httpOnly": True, "sameSite": "Lax", "expires": int(time.time()) + 3600},
            {"name": "epic_test_host_only", "value": "hv", "domain": "store.epicgames.com", "path": "/zh-CN", "secure": True, "httpOnly": False},
            {"name": "ignored", "value": "x", "domain": "example.com", "path": "/"},
        ]
        res = epic.import_cookies(self.cfg, self.log, cookies, verify=False)
        self.assertEqual(res["imported"], 2, res)
        self.assertEqual(res["skipped"], 1, res)
        self.assertEqual(res["failed"], 0, res)
        # 用 CDP 读回验证
        tab = epic.cdp_new_tab("about:blank")
        page = epic.Page(tab, self.log)
        try:
            page.cdp.call("Network.enable", timeout=10)
            got = page.cdp.call("Network.getCookies", {"urls": ["https://www.epicgames.com/", "https://store.epicgames.com/zh-CN"]}, timeout=10).get("cookies") or []
            by_name = {c["name"]: c for c in got}
            self.assertEqual(by_name["EPIC_BEARER_TOKEN"]["value"], "integration-test-token")
            self.assertEqual(by_name["EPIC_BEARER_TOKEN"]["domain"], ".epicgames.com")
            self.assertTrue(by_name["EPIC_BEARER_TOKEN"]["httpOnly"])
            self.assertEqual(by_name["EPIC_BEARER_TOKEN"]["sameSite"], "Lax")
            self.assertEqual(by_name["epic_test_host_only"]["value"], "hv")
            self.assertNotIn("ignored", by_name)
            # 清理，避免残留到其他用例（测试配置使用全新临时 Chrome 配置，但保持干净）
            for c in got:
                if c["name"] in ("EPIC_BEARER_TOKEN", "epic_test_host_only"):
                    page.cdp.call("Network.deleteCookies", {"name": c["name"], "domain": c["domain"], "path": c.get("path") or "/"}, timeout=10)
        finally:
            page.close()
            epic.cdp_close_tab(tab.get("id"), self.log)


if __name__ == "__main__":
    unittest.main(verbosity=2)