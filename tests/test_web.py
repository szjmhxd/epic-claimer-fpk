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
        self.assertIn("script-src 'self'", headers.get("Content-Security-Policy", ""))
        self.assertEqual(headers.get("X-Content-Type-Options"), "nosniff")
        self.assertNotIn("style=", html)  # 不得出现被 CSP style-src 'self' 拦截的内联样式
        self.assertNotIn("<script>", html)

        for path, needle in (("/app.css", ".game-card"), ("/app.js", "fetch("), ("/favicon.svg", "<svg")):
            code, _, body = self.request(path)
            self.assertEqual(code, 200, path)
            self.assertIn(needle, body.decode("utf-8"), path)

        # fnOS 网关前缀 /app/epic-claimer（无尾斜杠时可把 index.html 里的相对路径解析到前缀根？页面为相对路径 + JS 计算 BASE）
        code, _, raw = self.request("/app/epic-claimer")
        self.assertEqual(code, 200)
        self.assertIn("Epic 免费游戏", raw.decode("utf-8"))
        code, _, raw = self.request("/app/epic-claimer/")
        self.assertEqual(code, 200)
        self.assertIn("app.js", raw.decode("utf-8"))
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
        self.assertTrue(data["env_file"].endswith("epic-claimer.env"))

        code, data = self.post_json("/api/settings", {"run_times": "25:99"})
        self.assertEqual(code, 400)
        self.assertIn("run_times", data["errors"])

        code, data = self.post_json("/api/settings", {"retry_cooldown_min": 1, "claim_timeout": "abc", "webhook_url": "ftp://x"})
        self.assertEqual(code, 400)
        self.assertEqual(set(data["errors"].keys()), {"retry_cooldown_min", "claim_timeout", "webhook_url"})

        code, data = self.post_json("/api/settings", {"run_times": "08:05, 22:10,08:05", "retry_cooldown_min": 60, "notify_cooldown_hours": 6,
                                                     "claim_timeout": 90, "page_timeout": 50, "notify_success": True, "dry_run": True})
        self.assertEqual(code, 200, data)
        self.assertTrue(data["ok"])
        s = data["settings"]
        self.assertEqual(s["run_times"], ["08:05", "22:10"])
        self.assertEqual(s["retry_cooldown_min"], 60)
        self.assertEqual(s["notify_cooldown_hours"], 6)
        self.assertEqual(s["claim_timeout"], 90)
        self.assertEqual(s["page_timeout"], 50)
        self.assertTrue(s["notify_success"])
        self.assertTrue(s["dry_run"])
        self.assertTrue(self.runner.wake.is_set())
        with open(self.cfg.env_file, "r", encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn("# 测试配置", text)  # 注释保留
        self.assertIn("RUN_TIMES=08:05,22:10", text)
        self.assertIn("NOTIFY_SUCCESS=1", text)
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

    def test_09_auth_status_public_and_no_auth_on_loopback(self):
        code, data = self.get_json("/api/auth/status")
        self.assertEqual(code, 200)
        self.assertFalse(data["auth_required"])
        self.assertTrue(data["host_bridge"])
        # 静态资源里包含飞牛宿主桥 SDK（供页面获取 token）
        code, _, js = self.request("/trim-web-app.js")
        self.assertEqual(code, 200)
        self.assertIn("getSessionCredentials", js.decode("utf-8", "replace"))


class HelperTests(unittest.TestCase):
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

    def test_access_token_auto_generated_for_non_loopback(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = epic.Config.load(d)
            cfg["WEB_HOST"] = "0.0.0.0"
            log = epic.Logger(None, echo=False)
            ctx1 = epic_claimer_web.WebContext(epic, cfg, log, None)
            self.assertTrue(ctx1.tcp_bind_non_loopback)
            self.assertTrue(ctx1.access_token)
            self.assertTrue(os.path.exists(ctx1.token_file))
            tok = open(ctx1.token_file, encoding="utf-8").read().strip()
            self.assertEqual(tok, ctx1.access_token)
            ctx2 = epic_claimer_web.WebContext(epic, cfg, log, None)
            self.assertEqual(ctx2.access_token, tok)
            # 回环监听不启用令牌门槛
            cfg2 = epic.Config.load(d)
            ctx3 = epic_claimer_web.WebContext(epic, cfg2, log, None)
            self.assertFalse(ctx3.tcp_bind_non_loopback)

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


if __name__ == "__main__":
    unittest.main()