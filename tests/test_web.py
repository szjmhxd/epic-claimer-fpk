#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""内嵌 Web 管理界面（epic_claimer_web.py）接口与静态资源测试（标准库 unittest，不依赖网络/浏览器）。"""
import importlib.util
import json
import os
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
APP_DIR = os.path.abspath(os.path.join(HERE, "..", "vendor", "app"))
APP_PATH = os.path.join(APP_DIR, "epic-claimer.py")
if APP_DIR not in sys.path:
    sys.path.insert(0, APP_DIR)

spec = importlib.util.spec_from_file_location("epic_claimer", APP_PATH)
epic = importlib.util.module_from_spec(spec)
spec.loader.exec_module(epic)

import epic_claimer_web  # noqa: E402

TZ = timezone(timedelta(hours=8))


def iso_utc(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def build_payload(now):
    def offer(title, offer_id, slug, img, start, end, upcoming=False):
        window = {"startDate": iso_utc(start), "endDate": iso_utc(end), "discountSetting": {"discountType": "PERCENTAGE", "discountPercentage": 0}}
        return {
            "title": title, "id": offer_id, "namespace": "ns-1", "productSlug": slug, "description": "desc " + title,
            "keyImages": [{"url": img, "type": "OfferImageWide"}],
            "price": {"totalPrice": {"discountPrice": 0, "originalPrice": 0}},
            "promotions": {
                "promotionalOffers": [] if upcoming else [{"promotionalOffers": [window]}],
                "upcomingPromotionalOffers": [{"promotionalOffers": [window]}] if upcoming else [],
            },
        }

    items = [
        offer("Current Free Game", "offer-current-1", "current-free-game", "https://example.com/1.jpg", now - timedelta(hours=2), now + timedelta(hours=20)),
        offer("Second Free Game", "offer-second-2", "second-free-game", "https://example.com/2.jpg", now - timedelta(hours=2), now + timedelta(hours=20)),
        offer("Upcoming Free Game", "offer-upcoming-1", "upcoming-free-game", "https://example.com/3.jpg", now + timedelta(days=1), now + timedelta(days=3), upcoming=True),
    ]
    return {"data": {"Catalog": {"searchStore": {"elements": items}}}}


class BaseWebTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.data_dir = cls.tmp.name
        env_file = os.path.join(cls.data_dir, "epic-claimer.env")
        with open(env_file, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(
                "# 测试配置\n"
                "RUN_TIMES=09:20,21:20\n"
                "RETRY_COOLDOWN_MIN=180\n"
                "NOTIFY_COOLDOWN_HOURS=12\n"
                "NOTIFY_SUCCESS=0\n"
                "DRY_RUN=0\n"
                "WEBHOOK_URL=http://example.com/hook/epic-claimer/secret-token\n"
            )
        os.makedirs(os.path.join(cls.data_dir, "logs"), exist_ok=True)
        cls.log = epic.Logger(None, echo=False)
        cls.cfg = epic.Config.load(cls.data_dir)
        now = epic.now_local()
        cls.now = now
        payload = build_payload(now)
        cls.payload = payload
        games = epic.parse_free_games(payload, now)
        current = games["current"]
        cur_game = next(g for g in current if g["offer_id"] == "offer-current-1")
        fail_game = next(g for g in current if g["offer_id"] == "offer-second-2")

        cls._orig_fetch = epic.fetch_free_games
        cls._orig_post = epic.post_webhook
        epic.fetch_free_games = staticmethod(lambda cfg, timeout=12: payload)

        state_path = os.path.join(cls.data_dir, "state.json")
        state = epic.State.load(state_path)
        claimed = epic.make_result(cur_game, "claimed", "", "")
        failed = epic.make_result(fail_game, "failed", "下单按钮定位失败", "未找到 Place Order 按钮")
        state.record(cur_game, claimed, now)
        state.record(fail_game, failed, now)
        epic.remember_offers(state, games, now)
        state.data["last_offers"] = {"time": epic.iso_local(now), "current": games["current"], "upcoming": games["upcoming"]}
        state.data["last_run"] = {
            "time": epic.iso_local(now), "status": "ok", "trigger": "scheduled", "trigger_text": "定时任务",
            "duration_s": 6.5, "failures": 1, "results": [claimed, failed],
        }
        cls.next_run = epic.compute_next_scheduled(now, cls.cfg.run_times())
        state.data["next_run_ts"] = cls.next_run
        state.data["manual"] = {"time": epic.iso_local(now), "ok": True, "status": "成功", "dry_run": False}
        epic.record_notification(state, epic.build_failure_payload([failed], {"log_hint": "logs"}, now), True, note="已发送", now=now)
        state.save()

        cls.runner = epic.Runner(cls.cfg, cls.log)
        cls.servers = epic_claimer_web.start_servers(epic, cls.cfg, cls.log, runner=cls.runner, host="127.0.0.1", port=0, bind_sockets=False)
        cls.port = cls.servers.tcp.server_address[1]
        cls.base = f"http://127.0.0.1:{cls.port}"

    @classmethod
    def tearDownClass(cls):
        try:
            cls.servers.shutdown_all()
        finally:
            epic.fetch_free_games = cls._orig_fetch
            epic.post_webhook = cls._orig_post
            cls.tmp.cleanup()

    def request(self, path, method="GET", body=None, headers=None):
        data = None
        hdrs = dict(headers or {})
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            hdrs.setdefault("Content-Type", "application/json")
        req = urllib.request.Request(self.base + path, data=data, method=method, headers=hdrs)
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                raw = resp.read()
                return resp.status, dict(resp.headers), raw
        except urllib.error.HTTPError as exc:
            return exc.code, dict(exc.headers), exc.read()

    def get_json(self, path):
        code, _, raw = self.request(path)
        return code, json.loads(raw.decode("utf-8"))

    def post_json(self, path, body):
        code, _, raw = self.request(path, method="POST", body=body)
        return code, json.loads(raw.decode("utf-8"))


class WebTests(BaseWebTest):
    def test_01_overview_shape(self):
        code, data = self.get_json("/api/overview")
        self.assertEqual(code, 200)
        self.assertTrue(data["ok"])
        self.assertEqual(data["app"]["version"], epic.APP_VERSION)
        self.assertEqual(len(data["current"]), 2)
        by_id = {g["offer_id"]: g for g in data["current"]}
        self.assertEqual(by_id["offer-current-1"]["status"], "claimed")
        self.assertTrue(by_id["offer-current-1"]["claimed_by_app"])
        self.assertEqual(by_id["offer-current-1"]["status_text"], "已领取")
        self.assertEqual(by_id["offer-second-2"]["status"], "failed")
        self.assertIn("下单按钮定位失败", by_id["offer-second-2"]["reason"])
        self.assertEqual(data["counts"], {"current": 2, "claimed": 1, "pending": 0, "failed": 1, "upcoming": 1})
        self.assertEqual(len(data["upcoming"]), 1)
        self.assertEqual(data["upcoming"][0]["status"], "upcoming")
        self.assertEqual(data["daemon"]["run_state"], "idle")
        self.assertTrue(data["daemon"]["active"])
        self.assertEqual(data["config"]["run_times"], ["09:20", "21:20"])
        self.assertTrue(data["config"]["webhook_configured"])
        self.assertNotIn("secret-token", json.dumps(data["config"]))
        self.assertTrue(data["schedule"]["next_run_at"])
        self.assertGreaterEqual(len(data["schedule"]["upcoming_runs"]), 1)
        self.assertAlmostEqual(data["schedule"]["next_run_at"], self.next_run, places=3)
        self.assertEqual(data["last_run"]["status"], "ok")
        self.assertEqual(data["last_run"]["trigger_text"], "定时任务")
        self.assertEqual(len(data["last_run"]["results"]), 2)
        self.assertEqual(data["manual"]["status"], "成功")

    def test_02_history_endpoints(self):
        code, free = self.get_json("/api/history/free")
        self.assertEqual(code, 200)
        self.assertGreaterEqual(free["total"], 2)
        ids = {it["offer_id"] for it in free["items"]}
        self.assertIn("offer-current-1", ids)
        self.assertIn("offer-upcoming-1", ids)
        up = next(it for it in free["items"] if it["offer_id"] == "offer-upcoming-1")
        self.assertEqual(up["status"], "upcoming")
        self.assertTrue(up["start_epoch"])

        code, claimed = self.get_json("/api/history/claimed")
        self.assertEqual(code, 200)
        self.assertEqual(claimed["total"], 1)
        row = claimed["items"][0]
        self.assertEqual(row["title"], "Current Free Game")
        self.assertEqual(row["status_text"], "新领取")
        self.assertTrue(row["image"].startswith("https://"))
        self.assertIn("/p/current-free-game", row["store_url"])

    def test_03_notifications_and_logs(self):
        code, data = self.get_json("/api/notifications")
        self.assertEqual(code, 200)
        self.assertTrue(data["webhook_configured"])
        self.assertEqual(len(data["recent"]), 1)
        self.assertEqual(data["recent"][0]["event"], "claim_failed")
        self.assertTrue(data["recent"][0]["ok"])
        self.assertEqual(len(data["recent_failures"]), 1)
        self.assertEqual(data["notify_cooldown_hours"], 12)
        self.assertFalse(data["notify_success"])
        self.assertEqual([e["label"] for e in data["events"]], ["领取成功", "领取失败", "登录丢失", "无法访问"])
        self.assertFalse(data["webhook_special_configured"])
        self.assertEqual(data["heartbeat"]["interval_min"], 5)
        self.assertTrue(data["heartbeat"]["enabled"])  # 默认开启，统一渠道已配置

        code, logs = self.get_json("/api/logs")
        self.assertEqual(code, 200)
        self.assertIn("lines", logs)
        self.assertEqual(logs.get("exists"), False)

        code, logs2 = self.get_json("/api/logs?lines=5")
        self.assertEqual(code, 200)

    def test_04_static_files_and_prefix(self):
        code, headers, raw = self.request("/")
        self.assertEqual(code, 200)
        html = raw.decode("utf-8")
        self.assertIn("Epic 免费游戏", html)
        self.assertIn("免责声明", html)
        self.assertIn("disclaimer-more", html)
        self.assertIn("script-src 'self'", headers.get("Content-Security-Policy", ""))
        self.assertEqual(headers.get("X-Content-Type-Options"), "nosniff")
        self.assertNotIn("style=", html)  # 不得出现被 CSP style-src 'self' 拦截的内联样式
        self.assertNotIn("<script>", html)

        for path, needle in (("/app.css", ".app-disclaimer"), ("/app.js", "fetch("), ("/app.js", "免责声明与使用边界"), ("/favicon.svg", "<svg")):
            code, _, body = self.request(path)
            self.assertEqual(code, 200, path)
            self.assertIn(needle, body.decode("utf-8"), path)

        # fnOS 网关前缀 /app/epic-claimer：无论地址有没有尾斜杠，HTML 都要注入 <base href="/app/epic-claimer/">，
        # 否则 index.html 里的相对路径 app.css / app.js 会被解析成 /app/app.css → 无样式、按钮无响应
        for url in ("/app/epic-claimer", "/app/epic-claimer/"):
            code, headers, raw = self.request(url)
            self.assertEqual(code, 200, url)
            html = raw.decode("utf-8")
            self.assertIn("Epic 免费游戏", html)
            self.assertIn('<base href="/app/epic-claimer/">', html, url)
            self.assertIn("app.js", html)
            self.assertIn("base-uri 'self'", headers.get("Content-Security-Policy", ""))
            self.assertNotIn("base-uri 'none'", headers.get("Content-Security-Policy", ""))
        # 根路径（本地预览 / 反代到根）注入 <base href="/">
        code, _, raw = self.request("/")
        self.assertIn('<base href="/">', raw.decode("utf-8"))
        code, data = self.get_json("/app/epic-claimer/api/overview")
        self.assertEqual(code, 200)
        self.assertTrue(data["ok"])
        code, _, raw = self.request("/app/epic-claimer/app.js")
        self.assertEqual(code, 200)
        code, _, raw = self.request("/app/epic-claimer/static/../app.js")
        self.assertIn(code, (200, 404))

        code, data = self.get_json("/api/health")
        self.assertEqual(code, 200)
        self.assertEqual(data["version"], epic.APP_VERSION)
        code, data = self.get_json("/api/does-not-exist")
        self.assertEqual(code, 404)

    def test_05_settings_validation_and_save(self):
        code, data = self.get_json("/api/settings")
        self.assertEqual(code, 200)
        self.assertEqual(data["run_times_text"], "09:20,21:20")
        self.assertEqual(data["run_times"], ["09:20", "21:20"])
        self.assertEqual(data["daily_check_time"], "18:00")
        self.assertTrue(data["reminder_enabled"])
        self.assertEqual(data["reminder_count"], 3)
        self.assertEqual(data["reminder_interval_min"], 60)
        self.assertTrue(data["env_file"].endswith("epic-claimer.env"))

        code, data = self.post_json("/api/settings", {"run_times": "25:99"})
        self.assertEqual(code, 400)
        self.assertIn("run_times", data["errors"])
        code, data = self.post_json("/api/settings", {"daily_check_time": "25:99"})
        self.assertEqual(code, 400)
        self.assertIn("daily_check_time", data["errors"])

        code, data = self.post_json("/api/settings", {"retry_cooldown_min": 1, "claim_timeout": "abc", "webhook_url": "ftp://x"})
        self.assertEqual(code, 400)
        self.assertEqual(set(data["errors"].keys()), {"retry_cooldown_min", "claim_timeout", "webhook_url"})

        code, data = self.post_json("/api/settings", {"run_times": "08:05, 22:10,08:05", "retry_cooldown_min": 60, "notify_cooldown_hours": 6,
                                                     "claim_timeout": 90, "page_timeout": 50, "library_cache_hours": 12,
                                                     "daily_check_time": "18:30", "reminder_enabled": False,
                                                     "reminder_count": 4, "reminder_interval_min": 30,
                                                     "notify_success": True, "dry_run": True})
        self.assertEqual(code, 200, data)
        self.assertTrue(data["ok"])
        s = data["settings"]
        self.assertEqual(s["run_times"], ["08:05", "22:10"])
        self.assertEqual(s["retry_cooldown_min"], 60)
        self.assertEqual(s["notify_cooldown_hours"], 6)
        self.assertEqual(s["claim_timeout"], 90)
        self.assertEqual(s["page_timeout"], 50)
        self.assertEqual(s["library_cache_hours"], 12)
        self.assertEqual(s["daily_check_time"], "18:30")
        self.assertFalse(s["reminder_enabled"])
        self.assertEqual(s["reminder_count"], 4)
        self.assertEqual(s["reminder_interval_min"], 30)
        self.assertTrue(s["notify_success"])
        self.assertTrue(s["dry_run"])
        self.assertTrue(self.runner.wake.is_set())
        with open(self.cfg.env_file, "r", encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn("# 测试配置", text)  # 注释保留
        self.assertIn("RUN_TIMES=08:05,22:10", text)
        self.assertIn("DAILY_CHECK_TIME=18:30", text)
        self.assertIn("REMINDER_ENABLED=0", text)
        self.assertIn("REMINDER_COUNT=4", text)
        self.assertIn("REMINDER_INTERVAL_MIN=30", text)
        self.assertIn("NOTIFY_SUCCESS=1", text)
        self.assertIn("LIBRARY_CACHE_HOURS=12", text)
        self.assertIn("DRY_RUN=1", text)
        self.assertIn("RETRY_COOLDOWN_MIN=60", text)
        self.assertIn("WEBHOOK_URL=http://example.com/hook/epic-claimer/secret-token", text)  # 未提供 webhook_url 时不改动
        if os.name == "posix":
            self.assertEqual(os.stat(self.cfg.env_file).st_mode & 0o777, 0o600)

        # 清除 Webhook URL
        code, data = self.post_json("/api/settings", {"clear_webhook": True})
        self.assertEqual(code, 200, data)
        self.assertFalse(data["settings"]["webhook_configured"])
        self.assertNotIn("secret", data["settings"]["webhook_masked"])
        with open(self.cfg.env_file, "r", encoding="utf-8") as fh:
            text = fh.read()
        self.assertNotIn("WEBHOOK_URL=", text)

        # 写回一个新地址
        code, data = self.post_json("/api/settings", {"webhook_url": "http://example.com/hook/epic-claimer/new-token"})
        self.assertEqual(code, 200, data)
        self.assertTrue(data["settings"]["webhook_configured"])
        self.assertIn("http://example.com/hook/epic-claimer/new-token", open(self.cfg.env_file, encoding="utf-8").read())

        # 空 POST：无修改
        code, data = self.post_json("/api/settings", {})
        self.assertEqual(code, 200)
        self.assertIn("没有需要保存", data["message"])

    def test_06_actions(self):
        # 立即领取：排队一次成功，重复排队 409
        code, data = self.post_json("/api/actions/run-now", {})
        self.assertEqual(code, 200, data)
        self.assertTrue(data["queued"])
        self.assertEqual(self.runner.status(), "queued")
        code, data = self.get_json("/api/overview")
        self.assertEqual(data["daemon"]["run_state"], "queued")
        code, data = self.post_json("/api/actions/run-now", {})
        self.assertEqual(code, 409)
        # 清空队列，避免影响后续用例
        self.runner.pending = None

        # 无守护进程（--web 预览）时 409
        ctx = epic_claimer_web.WebContext(epic, self.cfg, self.log, None)
        code, data = ctx.api_action_run_now({})
        self.assertEqual(code, 409)
        self.assertIn("预览", data["message"])

        # 测试通知：真实 post_webhook 用桩替换
        calls = []

        def fake_post(cfg, payload, log, **kwargs):
            calls.append(payload)
            return True

        epic.post_webhook = fake_post
        before = self.get_json("/api/notifications")[1]["recent"]
        code, data = self.post_json("/api/actions/test-webhook", {})
        self.assertEqual(code, 200, data)
        self.assertTrue(data["sent"])
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["event"], "test")
        after = self.get_json("/api/notifications")[1]["recent"]
        self.assertEqual(len(after), len(before) + 1)
        self.assertEqual(after[0]["event"], "test")
        self.assertTrue(after[0]["ok"])

        # 发送失败时返回 502 且记录未发送
        epic.post_webhook = lambda cfg, payload, log, **kwargs: False
        code, data = self.post_json("/api/actions/test-webhook", {})
        self.assertEqual(code, 502)
        self.assertFalse(data["ok"])
        after2 = self.get_json("/api/notifications")[1]["recent"]
        self.assertEqual(after2[0]["event"], "test")
        self.assertFalse(after2[0]["ok"])

    def test_07_test_webhook_without_url(self):
        code, data = self.post_json("/api/settings", {"clear_webhook": True})
        self.assertEqual(code, 200)
        code, data = self.post_json("/api/actions/test-webhook", {})
        self.assertEqual(code, 400)
        self.assertIn("Webhook", data["message"])
        # 恢复
        code, data = self.post_json("/api/settings", {"webhook_url": "http://example.com/hook/epic-claimer/secret-token"})
        self.assertEqual(code, 200)

    def test_08_event_channels_heartbeat_and_actions(self):
        calls = []

        def fake(cfg, payload, log, **kwargs):
            calls.append((payload, kwargs))
            return True

        with mock.patch.object(epic, "post_webhook", side_effect=fake):
            code, data = self.post_json("/api/settings", {
                "notify_success": True, "notify_failure": False, "notify_login_lost": True, "notify_unreachable": False,
                "notify_special_login_lost": True, "notify_special_unreachable": True,
                "heartbeat_enabled": True, "heartbeat_interval_min": 7,
                "webhook_special_url": "http://example.com/hook/epic-claimer-alert/special-token",
            })
            self.assertEqual(code, 200, data)
            s = data["settings"]
            self.assertTrue(s["notify_success"])
            self.assertFalse(s["notify_failure"])
            self.assertTrue(s["notify_login_lost"])
            self.assertFalse(s["notify_unreachable"])
            self.assertTrue(s["webhook_special_configured"])
            self.assertNotIn("special-token", s["webhook_special_masked"])
            self.assertEqual(s["heartbeat_interval_min"], 7)
            with open(self.cfg.env_file, "r", encoding="utf-8") as fh:
                env_text = fh.read()
            self.assertIn("NOTIFY_FAILURE=0", env_text)
            self.assertIn("NOTIFY_LOGIN_LOST=1", env_text)
            self.assertIn("HEARTBEAT_INTERVAL_MIN=7", env_text)
            self.assertIn("WEBHOOK_SPECIAL_URL=http://example.com/hook/epic-claimer-alert/special-token", env_text)

            code, n = self.get_json("/api/notifications")
            self.assertEqual(code, 200)
            self.assertTrue(n["webhook_special_configured"])
            ev = {e["event"]: e for e in n["events"]}
            self.assertFalse(ev["claim_failed"]["enabled"])
            self.assertTrue(ev["login_lost"]["special"])
            self.assertTrue(ev["unreachable"]["special"])
            self.assertFalse(ev["claim_success"]["special"])

            # 测试「登录丢失」：统一 + 特殊都发，event 保持 login_lost 供 Webhook Hub 路由匹配
            code, data = self.post_json("/api/actions/test-webhook", {"event": "login_lost"})
            self.assertEqual(code, 200, data)
            self.assertEqual([kw.get("channel") for _p, kw in calls], ["统一", "特殊"])
            self.assertEqual(calls[0][0]["event"], "login_lost")
            self.assertTrue(calls[0][0]["test"])
            self.assertEqual(calls[0][0]["level"], "info")

            # 不支持的事件 → 400
            code, data = self.post_json("/api/actions/test-webhook", {"event": "nope"})
            self.assertEqual(code, 400)

            # 手动心跳
            calls.clear()
            code, data = self.post_json("/api/actions/heartbeat", {})
            self.assertEqual(code, 200, data)
            self.assertEqual(len(calls), 1)
            self.assertEqual(calls[0][0]["event"], "heartbeat")
            self.assertEqual([kw.get("channel") for _p, kw in calls], ["统一"])
            n2 = self.get_json("/api/notifications")[1]
            self.assertEqual(n2["heartbeat"]["count"], 1)
            self.assertTrue(n2["heartbeat"]["last_ok"])
            self.assertTrue(n2["heartbeat"]["next_at"])

            # 清除特殊渠道
            code, data = self.post_json("/api/settings", {"clear_special_webhook": True})
            self.assertEqual(code, 200, data)
            self.assertFalse(data["settings"]["webhook_special_configured"])
            with open(self.cfg.env_file, "r", encoding="utf-8") as fh:
                self.assertNotIn("WEBHOOK_SPECIAL_URL=", fh.read())
            # 还原通知开关，避免影响其他用例
            self.post_json("/api/settings", {
                "notify_success": False, "notify_failure": True, "notify_login_lost": True, "notify_unreachable": True,
                "notify_special_login_lost": True, "notify_special_unreachable": True, "heartbeat_enabled": True, "heartbeat_interval_min": 5,
            })

    def test_09_gateway_mode_no_token_prerequisites(self):
        # 统一网关模式：接口不需要任何访问令牌，页面也不再依赖 trim-web-app 宿主 SDK 或 /api/auth/status
        code, data = self.get_json("/api/overview")
        self.assertEqual(code, 200)
        self.assertTrue(data["ok"])
        for removed in ("/api/auth/status", "/trim-web-app.js", "/api/overview-nope"):
            code, _, _ = self.request(removed)
            self.assertEqual(code, 404, removed)

    def test_10_debug_files_and_log_download(self):
        # 初始没有诊断文件 / 日志
        code, data = self.get_json("/api/debug/files")
        self.assertEqual(code, 200)
        self.assertEqual(data["files"], [])
        code, _, _ = self.request("/api/logs/download")
        self.assertEqual(code, 404)
        code, _, _ = self.request("/api/debug/file?name=not-exist.png")
        self.assertEqual(code, 404)

        dbg_dir = os.path.join(self.cfg.data_dir, "debug")
        os.makedirs(dbg_dir, exist_ok=True)
        png = os.path.join(dbg_dir, "20261225-101500-abcdef12-fail.png")
        with open(png, "wb") as fh:
            fh.write(b"\x89PNG\r\n\x1a\nfake")
        txt = os.path.join(dbg_dir, "20261225-101500-abcdef12-fail.txt")
        with open(txt, "w", encoding="utf-8") as fh:
            fh.write("title: Test\n")
        log_path = os.path.join(self.cfg.data_dir, "logs", "claimer.log")
        os.makedirs(os.path.dirname(log_path), exist_ok=True)
        with open(log_path, "w", encoding="utf-8") as fh:
            fh.write("line1\nline2\n")

        code, data = self.get_json("/api/debug/files")
        self.assertEqual(code, 200)
        self.assertEqual(data["total"], 2)
        self.assertEqual([f["name"] for f in data["files"]], ["20261225-101500-abcdef12-fail.txt", "20261225-101500-abcdef12-fail.png"])
        kinds = {f["name"]: f["kind"] for f in data["files"]}
        self.assertEqual(kinds[png and os.path.basename(png)], "image")
        self.assertEqual(kinds[os.path.basename(txt)], "text")

        code, headers, body = self.request("/api/debug/file?name=20261225-101500-abcdef12-fail.png")
        self.assertEqual(code, 200)
        self.assertEqual(headers.get("Content-Type"), "image/png")
        self.assertTrue(body.startswith(b"\x89PNG"))
        self.assertNotIn("attachment", headers.get("Content-Disposition", ""))
        code, headers, body = self.request("/api/debug/file?name=20261225-101500-abcdef12-fail.png&download=1")
        self.assertEqual(code, 200)
        self.assertIn("attachment", headers.get("Content-Disposition", ""))
        code, headers, body = self.request("/api/debug/file?name=20261225-101500-abcdef12-fail.txt")
        self.assertEqual(code, 200)
        self.assertIn("attachment", headers.get("Content-Disposition", ""))
        self.assertEqual(body.decode("utf-8").strip(), "title: Test")
        # 目录穿越被拒绝
        for bad in ("..%2F..%2Fepic-claimer.env", "..", ""):
            code, _, _ = self.request("/api/debug/file?name=" + bad)
            self.assertEqual(code, 404, bad)

        code, headers, body = self.request("/api/logs/download")
        self.assertEqual(code, 200)
        self.assertEqual(headers.get("Content-Type"), "text/plain; charset=utf-8")
        self.assertIn("attachment", headers.get("Content-Disposition", ""))
        self.assertIn("claimer.log", headers.get("Content-Disposition", ""))
        self.assertEqual(body.decode("utf-8").splitlines(), ["line1", "line2"])

        # 清理，避免影响其他用例对 debug 文件的统计
        os.remove(png)
        os.remove(txt)
        os.remove(log_path)

    def test_12_session_import_endpoint(self):
        # 请求体校验
        code, data = self.post_json("/api/session/import", {})
        self.assertEqual(code, 400)
        self.assertFalse(data["ok"])
        code, data = self.post_json("/api/session/import", {"cookies": []})
        self.assertEqual(code, 400)
        # 成功导入（mock epic.import_cookies，不连真实 CDP）
        sample = [{"name": "EPIC_BEARER_TOKEN", "value": "tok", "domain": ".epicgames.com", "path": "/"}]
        called = {}
        def fake_import(cfg, log, cookies, **kw):
            called["cookies"] = cookies
            return {"imported": 1, "cleared": 2, "failed": 0, "skipped": 0, "login_state": "logged_in", "detail": "已登录"}
        with mock.patch.object(epic, "import_cookies", side_effect=fake_import):
            code, data = self.post_json("/api/session/import", {"cookies": sample})
        self.assertEqual(code, 200)
        self.assertTrue(data["ok"])
        self.assertEqual(data["imported"], 1)
        self.assertEqual(data["login_state"], "logged_in")
        self.assertEqual(called["cookies"], sample)

        # 写入成功但仍未登录 → 422 且给出提示
        with mock.patch.object(epic, "import_cookies", return_value={"imported": 1, "cleared": 0, "failed": 0, "skipped": 0, "login_state": "not_logged_in", "detail": "未登录（跳转到 Epic 登录页）"}):
            code, data = self.post_json("/api/session/import", {"cookies": sample})
        self.assertEqual(code, 422)
        self.assertFalse(data["ok"])
        self.assertIn("仍未登录", data["message"])

        # 没有可导入的 Epic Cookie → 400
        with mock.patch.object(epic, "import_cookies", side_effect=ValueError("没有可导入的 Epic Cookie")):
            code, data = self.post_json("/api/session/import", {"cookies": sample})
        self.assertEqual(code, 400)
        self.assertIn("没有可导入", data["message"])

        # 领取任务运行中 → 409
        self.runner.running = True
        try:
            code, data = self.post_json("/api/session/import", {"cookies": sample})
        finally:
            self.runner.running = False
        self.assertEqual(code, 409)
        self.assertIn("正在运行", data["message"])

    def test_13_log_rotation_api(self):
        # 没有日志时手动切割返回 400
        code, data = self.post_json("/api/logs/rotate", {})
        self.assertEqual(code, 400)
        self.assertFalse(data["ok"])

        log_path = os.path.join(self.cfg.data_dir, "logs", "claimer.log")
        os.makedirs(os.path.dirname(log_path), exist_ok=True)
        with open(log_path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write("line-a\nline-b\nline-c\n")

        code, data = self.get_json("/api/logs?lines=2")
        self.assertEqual(code, 200)
        self.assertEqual(data["lines"], ["line-b", "line-c"])
        rot = data["rotation"]
        self.assertIn("rotate_hours", rot)
        self.assertIn("next_rotate_at", rot)
        self.assertIn("journal_retention_days", rot)
        self.assertIsInstance(data["archives"], list)
        self.assertEqual(data["archive_count"], len(data["archives"]))

        code, data = self.post_json("/api/logs/rotate", {})
        self.assertEqual(code, 200, data)
        self.assertTrue(data["ok"])
        self.assertEqual(data["rotated"]["reason"], "manual")
        name = data["rotated"]["name"]
        self.assertTrue(name.startswith("claimer-"))
        self.assertIn(name, [a["name"] for a in data["archives"]])
        self.assertTrue(any(a["download_url"].startswith("api/logs/archive?name=") for a in data["archives"]))
        self.assertFalse(os.path.exists(log_path))

        code, headers, body = self.request("/api/logs/archive?name=" + name)
        self.assertEqual(code, 200)
        self.assertIn("text/plain", headers.get("Content-Type", ""))
        self.assertIn("attachment", headers.get("Content-Disposition", ""))
        self.assertEqual(body.decode("utf-8"), "line-a\nline-b\nline-c\n")

        # inline=1 供日志页右侧终端读取归档全文，不再附加下载头
        code, headers, body = self.request("/api/logs/archive?name=" + name + "&inline=1")
        self.assertEqual(code, 200)
        self.assertIn("text/plain", headers.get("Content-Type", ""))
        self.assertNotIn("attachment", headers.get("Content-Disposition", ""))
        self.assertEqual(body.decode("utf-8"), "line-a\nline-b\nline-c\n")

        # 非 claimer-*.log 或目录穿越一律 404
        for bad in ("..%2Fclaimer.log", "..%2F..%2Fepic-claimer.env", "evil.log", ""):
            code, _, _ = self.request("/api/logs/archive?name=" + bad)
            self.assertEqual(code, 404, bad)

        # 设置日志切割周期/保留份数/轨迹保留天数
        code, data = self.post_json("/api/settings", {"log_rotate_hours": 0, "log_keep_files": 200, "journal_retention_days": 999})
        self.assertEqual(code, 400)
        self.assertEqual(set(data["errors"].keys()), {"log_rotate_hours", "log_keep_files", "journal_retention_days"})
        code, data = self.post_json("/api/settings", {"log_rotate_hours": 12, "log_keep_files": 7, "journal_retention_days": 14})
        self.assertEqual(code, 200, data)
        s = data["settings"]
        self.assertEqual(s["log_rotate_hours"], 12)
        self.assertEqual(s["log_keep_files"], 7)
        self.assertEqual(s["journal_retention_days"], 14)

        # 清理归档，避免影响其他用例
        archive = os.path.join(self.cfg.data_dir, "logs", "archive")
        if os.path.isdir(archive):
            for n in os.listdir(archive):
                os.remove(os.path.join(archive, n))
        if os.path.exists(log_path):
            os.remove(log_path)

    def test_11_gateway_base_from_env(self):
        # 若飞牛网关把前缀剥掉后再转发，服务器仍可通过启动脚本导出的 EPIC_BASE_PATH 注入正确 <base>
        with mock.patch.dict(os.environ, {"EPIC_BASE_PATH": "/app/epic-claimer"}):
            code, _, raw = self.request("/")
            self.assertEqual(code, 200)
            self.assertIn('<base href="/app/epic-claimer/">', raw.decode("utf-8"))
            code, _, raw = self.request("/index.html")
            self.assertIn('<base href="/app/epic-claimer/">', raw.decode("utf-8"))
        with mock.patch.dict(os.environ, {"EPIC_BASE_PATH": ""}):
            code, _, raw = self.request("/")
            self.assertIn('<base href="/">', raw.decode("utf-8"))


class HelperTests(unittest.TestCase):
    def test_normalize_daily_check_time(self):
        f = epic_claimer_web.normalize_daily_check_time
        self.assertEqual(f("18:00"), "18:00")
        self.assertEqual(f("7:5"), "07:05")
        self.assertEqual(f(""), "")
        self.assertEqual(f("  "), "")
        for bad in ("25:00", "18:99", "abc", "18", "18:00:00"):
            with self.assertRaises(ValueError):
                f(bad)

    def test_normalize_run_times(self):
        f = epic_claimer_web.normalize_run_times
        self.assertEqual(f("9:5, 21:20，08:00"), "08:00,09:05,21:20")
        self.assertEqual(f(["10:00"]), "10:00")
        for bad in ("", "25:00", "ab:cd", "12", "12:60"):
            with self.assertRaises(ValueError):
                f(bad)
        with self.assertRaises(ValueError):
            f(",".join(f"{i:02d}:00" for i in range(13)))

    def test_upcoming_runs(self):
        dt = datetime(2026, 12, 25, 12, 0, 0, tzinfo=TZ)
        runs = epic_claimer_web.upcoming_runs(epic, dt, [(9, 20), (21, 20)], 5)
        self.assertEqual(len(runs), 5)
        self.assertEqual(datetime.fromtimestamp(runs[0], TZ).strftime("%m-%d %H:%M"), "12-25 21:20")
        self.assertEqual(datetime.fromtimestamp(runs[1], TZ).strftime("%m-%d %H:%M"), "12-26 09:20")
        self.assertEqual(runs, sorted(runs))

    def test_socket_paths(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = epic.Config.load(d)
            self.assertEqual(epic_claimer_web.socket_paths(cfg, epic), [])
            cfg["WEB_SOCKETS"] = "/tmp/a.sock:/tmp/b.sock"
            self.assertEqual(epic_claimer_web.socket_paths(cfg, epic), ["/tmp/a.sock", "/tmp/b.sock"])
            cfg["WEB_SOCKETS"] = ""
            with mock.patch.dict(os.environ, {"TRIM_APPDEST": "/var/apps/epic-claimer/target", "TRIM_PKGVAR": "/var/apps/epic-claimer/var"}):
                self.assertEqual(
                    epic_claimer_web.socket_paths(cfg, epic),
                    [os.path.join("/var/apps/epic-claimer/target", "app.sock"), os.path.join("/var/apps/epic-claimer/var", "app.sock")],
                )

    def test_unix_socket_server(self):
        if epic_claimer_web._UnixServer is None:
            self.skipTest("当前平台不支持 unix socket")
        with tempfile.TemporaryDirectory() as d:
            env_file = os.path.join(d, "epic-claimer.env")
            with open(env_file, "w", encoding="utf-8", newline="\n") as fh:
                fh.write("RUN_TIMES=09:20\n")
            cfg = epic.Config.load(d)
            sock = os.path.join(d, "app.sock")
            cfg["WEB_SOCKETS"] = sock
            log = epic.Logger(None, echo=False)
            # 让 TCP 监听失败（端口被占/非法），只验证 unix socket 路径
            servers = None
            try:
                with mock.patch.object(epic_claimer_web, "_TCPServer", side_effect=OSError("tcp disabled")):
                    servers = epic_claimer_web.start_servers(epic, cfg, log, runner=None, host="127.0.0.1", port=0)
                self.assertTrue(os.path.exists(sock))
                self.assertEqual(len(servers.unix), 1)
                if os.name == "posix":
                    self.assertEqual(os.stat(sock).st_mode & 0o777, 0o666)
            finally:
                if servers is not None:
                    servers.shutdown_all()
                    self.assertFalse(os.path.exists(sock))

    def test_gateway_only_no_tcp_and_no_token_by_default(self):
        self.assertEqual(str(epic.DEFAULTS["WEB_TCP"]), "0")
        with tempfile.TemporaryDirectory() as d:
            cfg = epic.Config.load(d)
            log = epic.Logger(None, echo=False)
            ctx = epic_claimer_web.WebContext(epic, cfg, log, None)
            self.assertFalse(hasattr(ctx, "access_token"))
            self.assertFalse(os.path.exists(os.path.join(d, "web-access-token.txt")))
            # 默认不打开 TCP 端口：不传 tcp/host/port 时不会创建 _TCPServer
            with mock.patch.object(epic_claimer_web, "_TCPServer") as tcp_cls:
                with self.assertRaises(RuntimeError):
                    epic_claimer_web.start_servers(epic, cfg, log, None, bind_sockets=False)
                tcp_cls.assert_not_called()

    def test_update_env_file_preserves_comments(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "epic-claimer.env")
            with open(path, "w", encoding="utf-8", newline="\n") as fh:
                fh.write("# c1\nRUN_TIMES=09:20\n# c2\nWEBHOOK_URL=http://a/b\n")
            epic.update_env_file(path, {"RUN_TIMES": "07:00", "WEBHOOK_URL": None, "NOTIFY_SUCCESS": "1"})
            text = open(path, encoding="utf-8").read()
            self.assertIn("# c1", text)
            self.assertIn("# c2", text)
            self.assertIn("RUN_TIMES=07:00", text)
            self.assertNotIn("WEBHOOK_URL", text)
            self.assertTrue(text.rstrip().endswith("NOTIFY_SUCCESS=1"))
            # 幂等：再次更新同一键不会重复追加
            epic.update_env_file(path, {"RUN_TIMES": "08:00"})
            text2 = open(path, encoding="utf-8").read()
            self.assertEqual(text2.count("RUN_TIMES="), 1)
            self.assertIn("RUN_TIMES=08:00", text2)

    def test_overview_falls_back_to_state_when_live_fails(self):
        with tempfile.TemporaryDirectory() as d:
            env_file = os.path.join(d, "epic-claimer.env")
            with open(env_file, "w", encoding="utf-8", newline="\n") as fh:
                fh.write("RUN_TIMES=09:20\n")
            cfg = epic.Config.load(d)
            log = epic.Logger(None, echo=False)
            now = epic.now_local()
            games = epic.parse_free_games(build_payload(now), now)
            state = epic.State.load(os.path.join(d, "state.json"))
            state.data["last_offers"] = {"time": epic.iso_local(now), "current": games["current"], "upcoming": games["upcoming"]}
            state.save()

            def boom(cfg, timeout=12):
                raise RuntimeError("network down")

            with mock.patch.object(epic, "fetch_free_games", side_effect=boom):
                ctx = epic_claimer_web.WebContext(epic, cfg, log, None)
                data = ctx.api_overview()
            self.assertEqual(data["offers_source"], "state")
            self.assertIn("network down", data["offers_error"])
            self.assertEqual(len(data["current"]), 2)
            self.assertEqual(data["daemon"]["active"], False)

    def test_state_history_records_after_run(self):
        """run_once 成功后 offers_seen / history / notifications 能被 Web 接口读到（不启动浏览器）。"""
        with tempfile.TemporaryDirectory() as d:
            env_file = os.path.join(d, "epic-claimer.env")
            with open(env_file, "w", encoding="utf-8", newline="\n") as fh:
                fh.write("RUN_TIMES=09:20\nWEBHOOK_URL=http://example.com/hook/x\n")
            cfg = epic.Config.load(d)
            log = epic.Logger(os.path.join(d, "logs", "claimer.log"), echo=False)
            state = epic.State.load(os.path.join(d, "state.json"))
            now = epic.now_local()
            games = epic.parse_free_games(build_payload(now), now)
            epic.remember_offers(state, games, now)
            state.data["history"] = [{"offer_id": "offer-current-1", "title": "Current Free Game", "status": "claimed", "time": epic.iso_local(now), "promo_end": games["current"][0]["end"]}]
            state.save()

            def boom(cfg, timeout=12):
                raise RuntimeError("net down")

            with mock.patch.object(epic, "fetch_free_games", side_effect=boom), mock.patch.object(epic, "post_webhook", return_value=True) as posted:
                rc = epic.run_once(cfg, state, log)
            self.assertEqual(rc, 1)
            self.assertTrue(posted.called)
            saved = epic.State.load(os.path.join(d, "state.json"))
            notes = saved.data.get("notifications") or []
            self.assertEqual(len(notes), 1)
            self.assertEqual(notes[0]["event"], "unreachable")
            self.assertTrue(notes[0]["ok"])
            ctx = epic_claimer_web.WebContext(epic, cfg, log, None)
            n = ctx.api_notifications()
            self.assertEqual(len(n["recent"]), 1)
            self.assertEqual(n["last_run"]["status"], "api_error")
            self.assertTrue(ctx.api_history_claimed()["total"] == 1)


class LogRotationTests(unittest.TestCase):
    def test_rotate_log_file_moves_and_prunes(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = epic.Config.load(d)
            logs = os.path.join(d, "logs")
            archive = os.path.join(logs, "archive")
            os.makedirs(archive, exist_ok=True)
            for old in ("claimer-20260101-000000.log", "claimer-20260102-000000.log"):
                with open(os.path.join(archive, old), "w", encoding="utf-8") as fh:
                    fh.write(old + "\n")
            path = os.path.join(logs, "claimer.log")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("line1\nline2\n")
            res = epic.rotate_log_file(path, keep_files=2, reason="manual", stamp="20260103-010203")
            self.assertIsNotNone(res)
            self.assertEqual(res["name"], "claimer-20260103-010203.log")
            self.assertEqual(res["reason"], "manual")
            self.assertEqual(res["removed_archives"], 1)
            self.assertFalse(os.path.exists(path))
            names = sorted(os.listdir(archive))
            self.assertEqual(names, ["claimer-20260102-000000.log", "claimer-20260103-010203.log"])
            with open(os.path.join(archive, "claimer-20260103-010203.log"), encoding="utf-8") as fh:
                self.assertEqual(fh.read(), "line1\nline2\n")
            meta = epic.read_log_meta(cfg)
            self.assertEqual(meta["last_rotate_reason"], "manual")
            self.assertEqual(meta["last_archive"], "claimer-20260103-010203.log")
            # 空文件或不存在返回 None
            self.assertIsNone(epic.rotate_log_file(path, keep_files=2))
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("")
            self.assertIsNone(epic.rotate_log_file(path, keep_files=2))

    def test_maintain_logs_due_rotates_and_empty_advances(self):
        with tempfile.TemporaryDirectory() as d:
            env = os.path.join(d, "epic-claimer.env")
            with open(env, "w", encoding="utf-8", newline="\n") as fh:
                fh.write("LOG_ROTATE_HOURS=1\nLOG_KEEP_FILES=3\nJOURNAL_RETENTION_DAYS=30\n")
            cfg = epic.Config.load(d)
            logs = os.path.join(d, "logs")
            os.makedirs(logs, exist_ok=True)
            path = os.path.join(logs, "claimer.log")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("old line\n")
            old_ts = time.time() - 7200
            epic._write_log_meta(os.path.join(logs, "maintenance.json"), {"last_rotate_ts": old_ts, "last_rotate_at": epic._ts_iso(old_ts)})
            out = epic.maintain_logs(cfg, None)
            self.assertIsNotNone(out["rotated"])
            self.assertEqual(out["rotated"]["reason"], "schedule")
            self.assertFalse(os.path.exists(path))

            # 日志为空/不存在时到周期只推进上次切割时间，避免随后第一条日志立即被切走
            epic._write_log_meta(os.path.join(logs, "maintenance.json"), {"last_rotate_ts": old_ts, "last_rotate_at": epic._ts_iso(old_ts)})
            out2 = epic.maintain_logs(cfg, None)
            self.assertIsNone(out2["rotated"])
            meta = epic.read_log_meta(cfg)
            self.assertGreater(meta["last_rotate_ts"], old_ts + 3600)
            self.assertEqual(meta["last_rotate_reason"], "empty")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("fresh line\n")
            out3 = epic.maintain_logs(cfg, None)
            self.assertIsNone(out3["rotated"])
            self.assertTrue(os.path.isfile(path))

    def test_prune_journal_runs_by_age_and_keep(self):
        with tempfile.TemporaryDirectory() as d:
            root = os.path.join(d, "journal")
            now_ts = time.time()
            def make_run(run_id, started_ts, status="done"):
                rdir = os.path.join(root, run_id)
                os.makedirs(rdir, exist_ok=True)
                with open(os.path.join(rdir, "journal.json"), "w", encoding="utf-8") as fh:
                    json.dump({"id": run_id, "status": status, "started_at": epic._ts_iso(started_ts)}, fh)
            make_run("20261118-000000-old", now_ts - 40 * 86400)
            make_run("20261223-000000-mid", now_ts - 5 * 86400)
            make_run("20261227-000000-new", now_ts - 86400)
            make_run("20261118-000001-running", now_ts - 40 * 86400, status="running")
            self.assertEqual(epic.prune_journal_runs(root, keep=2, max_age_days=30, now_ts=now_ts), 1)
            self.assertEqual(sorted(os.listdir(root)), ["20261118-000001-running", "20261223-000000-mid", "20261227-000000-new"])
            # max_age_days=0 只按次数保留（运行中的旧任务仍跳过）
            make_run("20260101-000000-old2", now_ts - 400 * 86400)
            self.assertEqual(epic.prune_journal_runs(root, keep=2, max_age_days=0, now_ts=now_ts), 1)
            self.assertEqual(sorted(os.listdir(root)), ["20261118-000001-running", "20261223-000000-mid", "20261227-000000-new"])


class LibraryWebTests(unittest.TestCase):
    """登录态探测 + Epic 账号库（订单历史）缓存核对。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.data_dir = self.tmp.name
        self.cfg = epic.Config.load(self.data_dir)
        self.cfg["LIBRARY_CACHE_HOURS"] = "6"
        self.log = epic.Logger(None, echo=False)
        self.now = epic.now_local()
        self.payload = build_payload(self.now)
        self.games = epic.parse_free_games(self.payload, self.now)
        self._orig_fetch = epic.fetch_free_games
        epic.fetch_free_games = staticmethod(lambda cfg, timeout=12: self.payload)
        self.addCleanup(lambda: setattr(epic, "fetch_free_games", self._orig_fetch))
        self.state_path = os.path.join(self.data_dir, "state.json")
        state = epic.State.load(self.state_path)
        epic.remember_offers(state, self.games, self.now)
        state.data["last_offers"] = {
            "time": epic.iso_local(self.now),
            "current": self.games["current"],
            "upcoming": self.games["upcoming"],
        }
        state.save()
        self.ctx = epic_claimer_web.WebContext(epic, self.cfg, self.log, None)

    def test_library_overrides_current_and_history_status(self):
        lib = epic.build_library_from_items([
            {"offer_id": "offer-current-1", "namespace": "ns-1", "title": "Current Free Game"},
            {"offer_id": "old-free-1", "namespace": "ns-old", "title": "Old Free Game"},
        ], pages=2)
        state = epic.State.load(self.state_path)
        cur = next(g for g in self.games["current"] if g["offer_id"] == "offer-current-1")
        row = epic_claimer_web.enrich_game(epic, state, cur, time.time(), library=lib)
        self.assertEqual(row["status"], "already_owned")
        self.assertEqual(row["status_source"], "library")
        self.assertTrue(row["in_library"])
        self.assertEqual(row["library_checked_at"], lib["synced_at"])
        self.assertEqual(row["updated_at"], lib["synced_at"])
        # 历史免费游戏：本地没有领取记录，但账号库里有 → already_owned，而不是已错过
        past = {
            "offer_id": "old-free-1", "namespace": "ns-old", "title": "Old Free Game",
            "start": "2026-11-01T00:00:00+08:00", "end": "2026-11-08T00:00:00+08:00",
            "start_epoch": time.time() - 86400 * 30, "end_epoch": time.time() - 86400 * 20,
        }
        past_missing = dict(past, offer_id="old-free-2", namespace="ns-old-2", title="Missed Free Game")
        row_owned = epic_claimer_web.enrich_game(epic, state, past, time.time(), library=lib)
        row_missed = epic_claimer_web.enrich_game(epic, state, past_missing, time.time(), library=lib)
        self.assertEqual(row_owned["status"], "already_owned")
        self.assertEqual(row_owned["status_source"], "library")
        self.assertEqual(row_missed["status"], "missed")
        self.assertFalse(row_missed["in_library"])

    def test_apply_library_to_state_marks_already_owned_and_history(self):
        lib = epic.build_library_from_items([
            {"offer_id": "offer-current-1", "namespace": "ns-1", "title": "Current Free Game"},
        ])
        # 测试夹具里两个免费游戏共用 ns-1；这里只按 offerId 精确匹配，避免跨游戏命名空间碰撞
        lib["namespaces"] = {}
        state = epic.State.load(self.state_path)
        marked = epic.apply_library_to_state(state, lib, self.games["current"], self.now)
        self.assertEqual([g["offer_id"] for g in marked], ["offer-current-1"])
        entry = state.data["offers"]["offer-current-1"]
        self.assertEqual(entry["status"], "already_owned")
        self.assertIn("订单历史", entry["detail"])
        self.assertTrue(state.is_done(marked[0]))
        self.assertEqual(state.data["history"][-1]["offer_id"], "offer-current-1")
        # 已拥有后再次应用不重复标记
        self.assertEqual(epic.apply_library_to_state(state, lib, self.games["current"], self.now), [])

    def test_library_cache_ttl_stale(self):
        lib = epic.build_library_from_items([], now_ts=time.time())
        self.assertFalse(epic.library_stale(self.cfg, lib))
        self.assertTrue(epic.library_stale(self.cfg, lib, now_ts=time.time() + 7 * 3600))
        self.cfg["LIBRARY_CACHE_HOURS"] = "0"
        self.assertTrue(epic.library_stale(self.cfg, lib))
        self.assertTrue(epic.library_stale(self.cfg, epic.empty_library()))

    def test_login_check_syncs_library_and_force_refresh(self):
        calls = []

        def fake_probe(cfg, log, want_library=False, force_library=False):
            calls.append({"want_library": want_library, "force_library": force_library})
            return {
                "login": epic.default_login_view("logged_in", "已登录", checked_at=epic.iso_local(), browser="Chrome/Test"),
                "library": {
                    "ok": True, "pages": 1,
                    "items": [{"offer_id": "offer-current-1", "namespace": "ns-1", "title": "Current Free Game"}],
                },
                "library_attempted": True,
                "browser": "Chrome/Test",
            }

        with mock.patch.object(epic, "probe_browser", side_effect=fake_probe):
            code, res = self.ctx.api_login_check({})
            self.assertEqual(code, 200)
            self.assertTrue(res["ok"])
            self.assertEqual(res["login"]["state"], "logged_in")
            self.assertTrue(res["library_synced"])
            self.assertTrue(res["library"]["has_data"])
            self.assertEqual(res["library"]["count"], 1)
            self.assertEqual(calls[-1], {"want_library": True, "force_library": False})
            ov = self.ctx.api_overview()
            self.assertEqual(ov["login"]["state"], "logged_in")
            self.assertTrue(ov["library"]["has_data"])
            cur = next(g for g in ov["current"] if g["offer_id"] == "offer-current-1")
            self.assertEqual(cur["status"], "already_owned")
            self.assertEqual(cur["status_source"], "library")
            # 手动刷新账号库必须强制重新探测订单历史
            code2, res2 = self.ctx.api_library_sync({})
            self.assertEqual(code2, 200)
            self.assertTrue(res2["library_synced"])
            self.assertEqual(calls[-1], {"want_library": True, "force_library": True})
        saved = epic.State.load(self.state_path)
        self.assertEqual(saved.data["login"]["state"], "logged_in")
        lib = epic.load_library(self.cfg)
        self.assertIn("offer-current-1", lib["offers"])
        self.assertIn("ns-1", lib["namespaces"])

    def test_login_check_not_logged_in_returns_hint_without_library(self):
        def fake_probe(cfg, log, want_library=False, force_library=False):
            return {
                "login": epic.default_login_view("not_logged_in", "未登录（跳转到 Epic 登录页）", checked_at=epic.iso_local()),
                "library": None, "library_attempted": False, "browser": "Chrome/Test",
            }

        with mock.patch.object(epic, "probe_browser", side_effect=fake_probe):
            code, res = self.ctx.api_login_check({})
        self.assertEqual(code, 200)
        self.assertEqual(res["login"]["state"], "not_logged_in")
        self.assertIn("Chrome", res["login"]["hint"])
        self.assertFalse(res["library_synced"])
        self.assertIn("需要先登录", res["library_error"])
        self.assertFalse(epic.load_library(self.cfg)["synced_ts"])

    def test_probe_browser_sequence_cdp_unreachable_and_cache(self):
        with mock.patch.object(epic, "cdp_version", side_effect=RuntimeError("refused")):
            res = epic.probe_browser(self.cfg, self.log, want_library=True)
        self.assertEqual(res["login"]["state"], "unreachable")
        self.assertIn("CDP", res["login"]["detail"])
        self.assertFalse(res["library_attempted"])

        closed = {"page": False, "tab": None}
        calls = []

        class FakePage:
            def __init__(self, tab, log):
                self.tab = tab

            def snapshot(self):
                return {"href": "https://accounts.epicgames.com/account/personal", "title": "Account"}

            def close(self):
                closed["page"] = True

        def fake_fetch(page, cfg, log):
            calls.append("fetch")
            return {"ok": True, "items": [
                {"offer_id": "offer-current-1", "namespace": "ns-1", "title": "Current Free Game"},
            ], "pages": 1, "status": 200, "error": "", "login_required": False}

        with mock.patch.object(epic, "cdp_version", return_value={"Browser": "Chrome/Test"}), \
                mock.patch.object(epic, "cdp_new_tab", return_value={"id": "tab-1"}), \
                mock.patch.object(epic, "cdp_close_tab", side_effect=lambda tab_id, log: closed.update(tab=tab_id)), \
                mock.patch.object(epic, "Page", FakePage), \
                mock.patch.object(epic, "check_login", return_value=("logged_in", "已登录")), \
                mock.patch.object(epic, "fetch_library_orders", side_effect=fake_fetch):
            res1 = epic.probe_browser(self.cfg, self.log, want_library=True)
            self.assertEqual(res1["login"]["state"], "logged_in")
            self.assertTrue(res1["library_attempted"])
            self.assertTrue(closed["page"])
            self.assertEqual(closed["tab"], "tab-1")
            self.assertEqual(len(calls), 1)
            # 保存快照后，缓存未过期：再次探测只检查登录态，不再读取订单历史
            epic.save_library_snapshot(self.cfg, res1["library"]["items"], pages=1)
            res2 = epic.probe_browser(self.cfg, self.log, want_library=True)
            self.assertFalse(res2["library_attempted"])
            self.assertTrue(res2["library"]["skipped"])
            self.assertEqual(len(calls), 1)
            # 强制刷新会再次读取订单历史
            res3 = epic.probe_browser(self.cfg, self.log, want_library=True, force_library=True)
            self.assertTrue(res3["library_attempted"])
            self.assertEqual(len(calls), 2)

    def test_http_routes_login_check_and_library_sync(self):
        def fake_probe(cfg, log, want_library=False, force_library=False):
            return {
                "login": epic.default_login_view("logged_in", "已登录", checked_at=epic.iso_local()),
                "library": {"ok": True, "pages": 1, "items": []},
                "library_attempted": True, "browser": "Chrome/Test",
            }

        runner = epic.Runner(self.cfg, self.log)
        with mock.patch.object(epic, "probe_browser", side_effect=fake_probe):
            servers = epic_claimer_web.start_servers(
                epic, self.cfg, self.log, runner=runner, host="127.0.0.1", port=0, bind_sockets=False
            )
            try:
                base = f"http://127.0.0.1:{servers.tcp.server_address[1]}"
                for path in ("/api/login/check", "/api/library/sync"):
                    req = urllib.request.Request(
                        base + path, data=b"{}", method="POST",
                        headers={"Content-Type": "application/json", "Accept": "application/json"},
                    )
                    with urllib.request.urlopen(req, timeout=5) as resp:
                        body = json.loads(resp.read().decode("utf-8"))
                    self.assertTrue(body["ok"], body)
                    self.assertEqual(body["login"]["state"], "logged_in")
                    self.assertTrue(body["library_synced"])
            finally:
                servers.shutdown_all()

    def test_library_truncated_flag_and_order_history_budget(self):
        # 分页上限从 30 提到 300，并带时间预算 / truncated 标记，避免老账号更早订单查不到却显示「已同步」
        self.assertGreaterEqual(epic.LIBRARY_MAX_PAGES, 300)
        js = epic._order_history_js("https://accounts.epicgames.com/account/v2/payment/ajaxGetOrderHistory")
        self.assertIn(str(epic.LIBRARY_MAX_PAGES), js)
        self.assertIn(str(epic.LIBRARY_SYNC_BUDGET_MS), js)
        self.assertIn("truncated", js)
        self.assertIn("next_page_token", js)
        lib = epic.build_library_from_items(
            [{"offer_id": "o1", "namespace": "n1", "title": "G1"}], pages=epic.LIBRARY_MAX_PAGES,
            truncated=True, next_page_token="tok-next",
        )
        self.assertTrue(lib["truncated"])
        self.assertEqual(lib["next_page_token"], "tok-next")
        epic.save_library_snapshot(self.cfg, [{"offer_id": "o1", "namespace": "n1", "title": "G1"}],
                                   pages=epic.LIBRARY_MAX_PAGES, truncated=True, next_page_token="tok-next")
        view = self.ctx.library_view()
        self.assertTrue(view["truncated"])
        self.assertEqual(view["pages"], epic.LIBRARY_MAX_PAGES)

    def test_fetch_library_orders_parses_truncated(self):
        class FakePage:
            def eval_js(self, expr, timeout=20, await_promise=False):
                self.timeout = timeout
                return json.dumps({"ok": True, "items": [{"offer_id": "o1", "namespace": "n1", "title": "G1"}],
                                   "pages": 300, "status": 200, "error": "", "login_required": False,
                                   "truncated": True, "next_page_token": "tok"})

        page = FakePage()
        res = epic.fetch_library_orders(page, self.cfg, self.log)
        self.assertTrue(res["ok"])
        self.assertTrue(res["truncated"])
        self.assertEqual(res["next_page_token"], "tok")
        self.assertGreaterEqual(page.timeout, 150)

    def test_history_claimed_merges_account_library_items(self):
        epic.save_library_snapshot(self.cfg, [
            {"offer_id": "paid-or-old-1", "namespace": "ns-paid-1", "title": "Old Account Game"},
            {"offer_id": "offer-current-1", "namespace": "ns-1", "title": "Current Free Game"},
        ], pages=2)
        # 本地 history 为空时，领取记录也应列出账号库里的游戏（不再只显示本软件领取记录）
        res = self.ctx.api_history_claimed()
        self.assertEqual(res["total"], 2)
        self.assertEqual(res["local_total"], 0)
        self.assertEqual(res["library_total"], 2)
        self.assertTrue(all(r["source"] == "library" for r in res["items"]))
        self.assertTrue(all(r["status"] == "in_library" for r in res["items"]))
        self.assertTrue(res["library"]["has_data"])
        # 本地已有记录的同 offer 不重复列出，本地条目排前面且保留来源标记
        state = epic.State.load(self.state_path)
        cur = next(g for g in self.games["current"] if g["offer_id"] == "offer-current-1")
        state.record(cur, epic.make_result(cur, "claimed", "领取成功"), self.now)
        state.save()
        res2 = self.ctx.api_history_claimed()
        self.assertEqual(res2["local_total"], 1)
        self.assertEqual(res2["library_total"], 1)
        self.assertEqual(res2["total"], 2)
        self.assertEqual(res2["items"][0]["offer_id"], "offer-current-1")
        self.assertEqual(res2["items"][0]["source"], "app")
        self.assertEqual(res2["items"][1]["offer_id"], "paid-or-old-1")

    def _write_catalog(self, games):
        path = os.path.join(self.data_dir, "fake-catalog.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({"version": 1, "updated_at": "2026-12-28", "currency": "USD", "games": games}, fh)
        return epic.get_giveaway_catalog(path)

    def test_library_has_matches_promo_offer_via_catalog_alias_and_title(self):
        # 真实账号订单里记录的是游戏本体 offerId/namespace，与每周免费活动 offerId/namespace 不同：
        # 通过赠送目录里的 price_id / 历史活动 offerId 及标题兜底，当前限免应显示「已在库中」而不是「领取失败」
        catalog = self._write_catalog([
            {"title": "Monument Valley 3", "titles": ["Monument Valley 3"], "key": "monument valley 3",
             "epic_ids": ["promo-mv3"], "price_id": "base-mv3", "price": 1499, "currency": "USD",
             "latest_date": "2026-12-24", "first_date": "2026-12-24", "count": 1},
        ])
        lib = epic.build_library_from_items([
            {"offer_id": "base-mv3", "namespace": "real-game-ns", "title": "Monument Valley 3",
             "createdAtMillis": 1798430590148},
        ])
        promo_game = {"offer_id": "promo-mv3", "namespace": "promo-ns", "title": "Monument Valley 3"}
        self.assertTrue(epic.library_has(lib, promo_game, catalog))
        # 标题兜底：连 price_id 都对不上时，仍能按归一化标题确认
        lib2 = epic.build_library_from_items([
            {"offer_id": "some-other-id", "namespace": "some-other-ns", "title": "Monument Valley 3"},
        ])
        self.assertTrue(epic.library_has(lib2, promo_game, catalog))
        # 概览/历史免费游戏被纠偏为 already_owned（不再显示 failed）
        state = epic.State.load(self.state_path)
        state.data["offers"]["promo-mv3"] = {
            "offer_id": "promo-mv3", "namespace": "promo-ns", "title": "Monument Valley 3",
            "status": "failed", "reason": "等待订单结果超时", "updated_at": epic.iso_local(self.now),
            "promo_end": "2027-01-01T00:00:00+08:00",
        }
        game = {"offer_id": "promo-mv3", "namespace": "promo-ns", "title": "Monument Valley 3",
                "start_epoch": time.time() - 3600, "end_epoch": time.time() + 86400,
                "end": "2027-01-01T00:00:00+08:00"}
        with mock.patch.object(epic, "get_giveaway_catalog", return_value=catalog):
            row = epic_claimer_web.enrich_game(epic, state, game, time.time(), library=lib)
        self.assertEqual(row["status"], "already_owned")
        self.assertEqual(row["status_source"], "library")
        self.assertTrue(row["in_library"])

    def test_history_claimed_sorted_by_actual_acquired_time(self):
        epic.save_library_snapshot(self.cfg, [
            {"offer_id": "older", "namespace": "n1", "title": "Older Game", "createdAtMillis": 1767225600000},
            {"offer_id": "unknown", "namespace": "n3", "title": "Unknown Time"},
            {"offer_id": "newer", "namespace": "n2", "title": "Newer Game", "obtained_ts": 1798000000},
        ], pages=1)
        res = self.ctx.api_history_claimed()
        self.assertEqual([r["title"] for r in res["items"]], ["Newer Game", "Older Game", "Unknown Time"])
        self.assertTrue(res["items"][0]["acquired_at"].startswith("2026-12-"))
        self.assertTrue(res["items"][1]["acquired_at"].startswith("2026-01-01"))
        self.assertEqual(res["items"][2]["acquired_at"], "")
        self.assertEqual(res["items"][0]["acquired_ts"], 1798000000)
        # 订单历史 JS 必须采集入库时间
        js = epic._order_history_js("https://accounts.epicgames.com/account/v2/payment/ajaxGetOrderHistory")
        self.assertIn("createdAtMillis", js)
        self.assertIn("obtained_ts", js)

    def test_history_giveaways_marks_owned_and_value(self):
        catalog = self._write_catalog([
            {"title": "Monument Valley 3", "titles": ["Monument Valley 3"], "key": "monument valley 3",
             "epic_ids": ["promo-mv3"], "price_id": "base-mv3", "price": 1499, "currency": "USD",
             "latest_date": "2026-12-24", "first_date": "2026-12-24", "count": 1},
            {"title": "DEATHLOOP", "titles": ["DEATHLOOP"], "key": "deathloop",
             "epic_ids": ["promo-dl"], "price_id": "base-dl", "price": 5999, "currency": "USD",
             "latest_date": "2025-06-05", "first_date": "2025-06-05", "count": 1},
            {"title": "Unclaimed Game", "titles": ["Unclaimed Game"], "key": "unclaimed game",
             "epic_ids": ["promo-unclaimed"], "price_id": "", "price": 0, "currency": "USD",
             "latest_date": "2024-01-01", "first_date": "2024-01-01", "count": 1},
        ])
        epic.save_library_snapshot(self.cfg, [
            {"offer_id": "base-mv3", "namespace": "ns-mv3", "title": "Monument Valley 3",
             "createdAtMillis": 1798430590148},
        ], pages=1)
        with mock.patch.object(epic, "get_giveaway_catalog", return_value=catalog):
            res = self.ctx.api_history_giveaways()
        self.assertEqual(res["total"], 3)
        self.assertEqual(res["stats"]["owned_count"], 1)
        self.assertEqual(res["stats"]["owned_value_cents"], 1499)
        self.assertEqual(res["stats"]["catalog_value_cents"], 7498)
        mv3 = next(x for x in res["items"] if x["title"] == "Monument Valley 3")
        self.assertTrue(mv3["owned"])
        self.assertEqual(mv3["owned_source"], "library")
        self.assertTrue(mv3["acquired_at"])
        self.assertFalse(next(x for x in res["items"] if x["title"] == "DEATHLOOP")["owned"])
        self.assertEqual(res["items"][0]["title"], "Monument Valley 3")

    def test_history_giveaways_exposes_sync_and_manual_refresh(self):
        catalog = self._write_catalog([
            {"title": "Monument Valley 3", "titles": ["Monument Valley 3"], "key": "monument valley 3",
             "epic_ids": ["promo-mv3"], "price_id": "base-mv3", "price": 1499, "currency": "USD",
             "latest_date": "2026-12-24", "first_date": "2026-12-24", "count": 1},
            {"title": "DEATHLOOP", "titles": ["DEATHLOOP"], "key": "deathloop",
             "epic_ids": ["promo-dl"], "price_id": "base-dl", "price": 5999, "currency": "USD",
             "latest_date": "2025-06-05", "first_date": "2025-06-05", "count": 1},
        ])
        with mock.patch.object(epic, "get_giveaway_catalog", return_value=catalog):
            hist = self.ctx.api_history_giveaways()
            self.assertIn("sync", hist)
            self.assertEqual(hist["sync"]["interval_hours"], 24)
            self.assertFalse(hist["sync"]["runtime_file"])
            ok_res = {"ok": True, "count": 2, "priced_count": 2, "added": 1, "source": "mirror",
                      "sync": {"last_success_at": "2026-12-28T12:00:00+08:00", "last_count": 2}}
            with mock.patch.object(epic, "refresh_giveaway_catalog", return_value=ok_res) as rf:
                code, payload = self.ctx.api_giveaway_catalog_refresh()
            self.assertEqual(code, 200, payload)
            self.assertTrue(payload["ok"])
            self.assertIn("赠送目录已更新", payload["message"])
            self.assertEqual(payload["history"]["total"], 2)
            rf.assert_called_once()
            fail_res = {"ok": False, "errors": ["a: down"], "kept_count": 2, "notified": True, "sync": {}}
            with mock.patch.object(epic, "refresh_giveaway_catalog", return_value=fail_res):
                code2, payload2 = self.ctx.api_giveaway_catalog_refresh()
            self.assertEqual(code2, 502, payload2)
            self.assertFalse(payload2["ok"])
            self.assertIn("已继续使用本地现有目录", payload2["message"])
            self.assertIn("已发送「无法访问」通知", payload2["message"])


if __name__ == "__main__":
    unittest.main()