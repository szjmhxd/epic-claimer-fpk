#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""运行轨迹 Journal、Agent 高权限临时 Key 与独立 Agent API 的测试（纯标准库，不走外网）。"""
import importlib.util
import json
import os
import socket
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
APP_DIR = os.path.abspath(os.path.join(HERE, "..", "vendor", "app"))
APP_PATH = os.path.join(APP_DIR, "epic-claimer.py")
if APP_DIR not in sys.path:
    sys.path.insert(0, APP_DIR)

spec = importlib.util.spec_from_file_location("epic_claimer", APP_PATH)
epic = importlib.util.module_from_spec(spec)
spec.loader.exec_module(epic)

import epic_agent_api  # noqa: E402
import epic_claimer_web  # noqa: E402


class FakePage:
    def __init__(self):
        self.snap = {"href": "https://store.epicgames.com/checkout", "title": "Epic Checkout", "text": "Place Order 下订单"}

    def snapshot(self):
        return dict(self.snap)

    def screenshot(self, path):
        with open(path, "wb") as fh:
            fh.write(b"\x89PNG\r\n\x1a\n" + b"fake-png-data")
        return path

    def click_at(self, x, y):
        pass


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class JournalTest(unittest.TestCase):
    def test_steps_screenshots_and_file_listing(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = epic.Logger(None, echo=False)
            jr = epic.Journal(tmp, log=log, trigger="run_now")
            page = FakePage()
            jr.step("run_start", "开始检查")
            jr.click(page, "click_order", "下订单", 321.4, 456.7)
            jr.step("result", "结果：failed — 等待订单结果超时", page=page, screenshot=True, level="error")
            jr.finish("failed", summary={"failures": 1}, error="超时")

            run_dir = os.path.join(tmp, jr.run_id)
            self.assertTrue(os.path.isfile(os.path.join(run_dir, "journal.json")))
            data = epic.load_journal(tmp, jr.run_id)
            self.assertEqual(data["status"], "failed")
            self.assertEqual(data["trigger"], "run_now")
            self.assertEqual(len(data["steps"]), 4)
            click = data["steps"][1]
            self.assertEqual(click["action"], "click_order")
            self.assertEqual(click["click"], {"x": 321.4, "y": 456.7, "text": "下订单"})
            self.assertEqual(click["url"], "https://store.epicgames.com/checkout")
            self.assertIn("screenshot", click)
            self.assertIn("screenshot", data["steps"][0 + 2])
            self.assertEqual(data["steps"][-1]["level"], "error")
            self.assertIn("Place Order", data["steps"][-1]["detail"])

            runs = epic.list_journal_runs(tmp)
            self.assertEqual(len(runs), 1)
            self.assertEqual(runs[0]["id"], jr.run_id)
            self.assertEqual(runs[0]["step_count"], 4)
            self.assertEqual(runs[0]["screenshot_count"], 3)
            self.assertFalse(runs[0]["running"])

            found = epic.journal_file_path(tmp, jr.run_id, click["screenshot"])
            self.assertIsNotNone(found)
            self.assertTrue(found[0].endswith(".png"))
            self.assertEqual(found[1], "image/png")
            self.assertIsNone(epic.journal_file_path(tmp, jr.run_id, "../journal.json"))
            self.assertIsNone(epic.journal_file_path(tmp, "bad id", "journal.json"))
            self.assertIsNone(epic.journal_file_path(tmp, jr.run_id, "journal.json.tmp"))

    def test_retention_prune_and_max_shots(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = epic.Logger(None, echo=False)
            jr = epic.Journal(tmp, log=log, keep=2, max_shots=1)
            page = FakePage()
            jr.step("a", "one", page=page, screenshot=True)
            jr.step("b", "two", page=page, screenshot=True)
            self.assertEqual(len(jr.data["steps"]), 2)
            self.assertEqual(jr.data["screenshots"], 1)
            self.assertIn("screenshot", jr.data["steps"][0])
            self.assertNotIn("screenshot", jr.data["steps"][1])
            for idx in range(3):
                other = epic.Journal(tmp, log=log, keep=2)
                other.finish("ok")
            dirs = [d for d in os.listdir(tmp) if os.path.isdir(os.path.join(tmp, d))]
            self.assertLessEqual(len(dirs), 2)

    def test_journal_survives_dry_run_claim_without_page(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = epic.Logger(None, echo=False)
            jr = epic.Journal(tmp, log=log)
            jr.step("result", "无页面步骤")
            jr.finish("ok")
            data = epic.load_journal(tmp, jr.run_id)
            self.assertEqual(data["steps"][0]["message"], "无页面步骤")
            self.assertIsNone(data["steps"][0].get("screenshot"))


class RunOnceJournalTest(unittest.TestCase):
    def test_run_once_writes_journal_and_links_last_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = epic.Config.load(tmp)
            log = epic.Logger(None, echo=False)
            state = epic.State.load(os.path.join(tmp, "state.json"))
            orig = epic.fetch_free_games
            try:
                epic.fetch_free_games = staticmethod(
                    lambda cfg, timeout=15: {"data": {"Catalog": {"searchStore": {"elements": []}}}}
                )
                rc = epic.run_once(cfg, state, log, trigger="run_now")
            finally:
                epic.fetch_free_games = orig
            self.assertEqual(rc, 0)
            runs = epic.list_journal_runs(epic.journal_root(cfg))
            self.assertEqual(len(runs), 1)
            self.assertEqual(runs[0]["status"], "no_free_games")
            self.assertFalse(runs[0]["running"])
            self.assertGreaterEqual(runs[0]["step_count"], 2)
            data = epic.load_journal(epic.journal_root(cfg), runs[0]["id"])
            actions = [st["action"] for st in data["steps"]]
            self.assertIn("run_start", actions)
            self.assertIn("free_games", actions)
            with open(os.path.join(tmp, "state.json"), encoding="utf-8") as fh:
                saved = json.load(fh)
            self.assertEqual(saved["last_run"]["journal_id"], runs[0]["id"])


class AgentKeyStoreTest(unittest.TestCase):
    def test_create_verify_revoke_expire_and_storage(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = epic.Logger(None, echo=False)
            store = epic_agent_api.AgentKeyStore(tmp, log=log)
            rec, token = store.create(name="调试 Agent", ttl_minutes=30)
            self.assertTrue(token.startswith("epk_"))
            self.assertEqual(rec["status"], "active")
            self.assertEqual(rec["scopes"], ["read", "run"])
            self.assertGreaterEqual(rec["remaining_sec"], 29 * 60)
            self.assertNotIn("hash", rec)
            # 磁盘只保存 SHA-256 摘要，不含明文
            with open(store.path, encoding="utf-8") as fh:
                raw = fh.read()
            self.assertNotIn(token, raw)
            self.assertIn("hash", raw)
            if os.name != "nt":
                self.assertEqual(oct(os.stat(store.path).st_mode & 0o777), "0o600")

            ok_rec, err = store.verify(token, scope="read")
            self.assertIsNone(err)
            self.assertEqual(ok_rec["name"], "调试 Agent")
            self.assertEqual(store.active_count(), 1)
            self.assertEqual(store.verify("epk_wrong_key_000000000000", scope="read")[1][0], "invalid_key")

            # 参数校验
            with self.assertRaises(ValueError):
                store.create(name="", ttl_minutes=60)
            with self.assertRaises(ValueError):
                store.create(name="x", ttl_minutes=0)
            with self.assertRaises(ValueError):
                store.create(name="x", ttl_minutes=1441)

            # 吊销
            self.assertTrue(store.revoke(rec["id"]))
            self.assertFalse(store.revoke(rec["id"]))
            self.assertEqual(store.verify(token, scope="read")[1][0], "key_revoked")
            self.assertEqual(store.active_count(), 0)

            # 过期
            rec2, token2 = store.create(name="短期", ttl_minutes=1)
            with open(store.path, encoding="utf-8") as fh:
                data = json.load(fh)
            for k in data["keys"]:
                if k["id"] == rec2["id"]:
                    k["expires_ts"] = time.time() - 1
            with open(store.path, "w", encoding="utf-8") as fh:
                json.dump(data, fh)
            store2 = epic_agent_api.AgentKeyStore(tmp, log=log)
            self.assertEqual(store2.verify(token2, scope="read")[1][0], "key_expired")
            self.assertEqual(store2.active_count(), 0)

            # 新 store 加载后旧明文仍可校验（只要未过期/未吊销）
            rec3, token3 = store2.create(name="读权限", ttl_minutes=5, scopes=["read"])
            store3 = epic_agent_api.AgentKeyStore(tmp, log=log)
            self.assertEqual(store3.verify(token3, scope="read")[1], None)
            self.assertEqual(store3.verify(token3, scope="run")[1][0], "insufficient_scope")


class AgentApiIntegrationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.data_dir = cls.tmp.name
        with open(os.path.join(cls.data_dir, "epic-claimer.env"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write("RUN_TIMES=09:20,21:20\nWEBHOOK_URL=http://example.com/hook/epic-claimer/token\n")
        os.makedirs(os.path.join(cls.data_dir, "logs"), exist_ok=True)
        with open(os.path.join(cls.data_dir, "logs", "claimer.log"), "w", encoding="utf-8") as fh:
            fh.write("line one\nline two\n")
        cls.log = epic.Logger(None, echo=False)
        cls.cfg = epic.Config.load(cls.data_dir)
        cls.agent_port = free_port()
        cls.cfg["AGENT_API_HOST"] = "127.0.0.1"
        cls.cfg["AGENT_API_PORT"] = str(cls.agent_port)
        # 旧的无 Key 启动不应占用 Agent 端口
        cls.runner = epic.Runner(cls.cfg, cls.log)
        cls._orig_fetch = epic.fetch_free_games
        epic.fetch_free_games = staticmethod(lambda cfg, timeout=12: {"data": {"Catalog": {"searchStore": {"elements": []}}}})
        cls.servers = epic_claimer_web.start_servers(
            epic, cls.cfg, cls.log, runner=cls.runner, host="127.0.0.1", port=0, bind_sockets=False
        )
        cls.agent_srv = cls.servers.agent_server
        cls.web_port = cls.servers.tcp.server_address[1]
        cls.web_base = f"http://127.0.0.1:{cls.web_port}"
        cls.agent_base = f"http://127.0.0.1:{cls.agent_port}"

        # 写入一条带截图的运行轨迹
        jr = epic.Journal(epic.journal_root(cls.cfg), log=cls.log, trigger="run_now")
        page = FakePage()
        jr.step("run_start", "开始检查")
        jr.click(page, "click_order", "下订单", 100, 200)
        jr.finish("ok")
        cls.run_id = jr.run_id
        cls.shot = jr.data["steps"][1]["screenshot"]

    @classmethod
    def tearDownClass(cls):
        try:
            cls.servers.shutdown_all()
        finally:
            epic.fetch_free_games = cls._orig_fetch
            cls.tmp.cleanup()

    @staticmethod
    def req(base, path, method="GET", body=None, headers=None, timeout=8):
        data = None
        hdrs = dict(headers or {})
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            hdrs.setdefault("Content-Type", "application/json")
        req = urllib.request.Request(base + path, data=data, method=method, headers=hdrs)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
                return resp.status, raw, dict(resp.headers)
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read(), dict(exc.headers)

    def web_json(self, path, method="GET", body=None):
        code, raw, _ = self.req(self.web_base, path, method=method, body=body)
        return code, json.loads(raw.decode("utf-8"))

    def agent(self, path, key=None, method="GET", body=None, use_x_api_key=False, headers=None):
        hdrs = dict(headers or {})
        if key:
            if use_x_api_key:
                hdrs["X-API-Key"] = key
            else:
                hdrs["Authorization"] = "Bearer " + key
        code, raw, resp_headers = self.req(self.agent_base, path, method=method, body=body, headers=hdrs)
        return code, raw, resp_headers

    def test_01_no_listener_without_key(self):
        self.assertFalse(self.agent_srv.status()["running"])
        with self.assertRaises(OSError):
            self.agent(" /api/agent/health".strip())

    def test_02_web_journal_routes(self):
        code, body = self.web_json("/api/journal/runs?limit=5")
        self.assertEqual(code, 200)
        self.assertEqual(body["runs"][0]["id"], self.run_id)
        code, body = self.web_json("/api/journal/run?id=" + self.run_id)
        self.assertEqual(code, 200)
        self.assertEqual(body["run"]["id"], self.run_id)
        step = body["run"]["steps"][1]
        self.assertTrue(step["screenshot_url"].startswith("api/journal/file?run="))
        code, raw, headers = self.req(self.web_base, "/" + step["screenshot_url"])
        self.assertEqual(code, 200)
        self.assertTrue(headers.get("Content-Type", "").startswith("image/png"))
        self.assertTrue(raw.startswith(b"\x89PNG"))
        code, body = self.web_json("/api/journal/run?id=not-exist")
        self.assertEqual(code, 404)
        code, body = self.web_json("/api/overview")
        self.assertEqual(code, 200)
        self.assertEqual(body["latest_journal"]["id"], self.run_id)

    def test_03_create_key_listener_and_agent_endpoints(self):
        # 校验错误参数
        code, body = self.web_json("/api/agent-keys", "POST", {"name": "", "ttl_minutes": 60})
        self.assertEqual(code, 400)
        code, body = self.web_json("/api/agent-keys", "POST", {"name": "x", "ttl_minutes": 0})
        self.assertEqual(code, 400)
        code, body = self.web_json("/api/agent-keys", "POST", {"name": "x", "ttl_minutes": 2000})
        self.assertEqual(code, 400)

        code, body = self.web_json("/api/agent-keys", "POST", {"name": "调试领取 Agent", "ttl_minutes": 30})
        self.assertEqual(code, 200, body)
        key = body["key"]
        self.assertTrue(key.startswith("epk_"))
        self.assertEqual(body["record"]["name"], "调试领取 Agent")
        self.assertEqual(body["record"]["ttl_minutes"], 30)
        self.assertTrue(body["server"]["running"])
        self.assertEqual(body["server"]["port"], self.agent_port)
        type(self).key = key
        type(self).key_id = body["record"]["id"]
        # 明文不入库
        keys_file = os.path.join(self.data_dir, "agent_keys.json")
        with open(keys_file, encoding="utf-8") as fh:
            self.assertNotIn(key, fh.read())

        # 列表接口不泄露明文/摘要
        code, listing = self.web_json("/api/agent-keys")
        self.assertEqual(code, 200)
        self.assertEqual(listing["keys"][0]["name"], "调试领取 Agent")
        self.assertNotIn("hash", listing["keys"][0])
        self.assertNotIn(key, json.dumps(listing))

        # /health 不需要 Key
        code, raw, _ = self.agent("/api/agent/health")
        self.assertEqual(code, 200)
        self.assertTrue(json.loads(raw)["ok"])

        # 缺 Key / 错 Key 401
        code, raw, headers = self.agent("/api/agent/status")
        self.assertEqual(code, 401)
        self.assertEqual(json.loads(raw)["error"], "missing_key")
        self.assertIn("Bearer", headers.get("WWW-Authenticate", ""))
        code, raw, _ = self.agent("/api/agent/status", key="epk_not_a_real_key_000000")
        self.assertEqual(code, 401)
        self.assertEqual(json.loads(raw)["error"], "invalid_key")

        # me / status
        code, raw, _ = self.agent("/api/agent/me", key=key)
        self.assertEqual(code, 200)
        me = json.loads(raw)
        self.assertEqual(me["key"]["name"], "调试领取 Agent")
        self.assertEqual(me["key"]["scopes"], ["read", "run"])
        self.assertTrue(me["server"]["running"])

        code, raw, _ = self.agent("/api/agent/status", key=key, use_x_api_key=True)
        self.assertEqual(code, 200)
        st = json.loads(raw)
        self.assertFalse(st["running"])
        self.assertEqual(st["latest_journal"]["id"], self.run_id)
        self.assertIn("schedule", st)

        # overview / overview may call free_games stub
        code, raw, _ = self.agent("/api/agent/overview", key=key)
        self.assertEqual(code, 200)
        ov = json.loads(raw)
        self.assertEqual(ov["latest_journal"]["id"], self.run_id)
        self.assertIn("counts", ov)

        # 轨迹与截图
        code, raw, _ = self.agent("/api/agent/journal/runs?limit=5", key=key)
        self.assertEqual(code, 200)
        runs = json.loads(raw)["runs"]
        self.assertEqual(runs[0]["id"], self.run_id)
        self.assertEqual(runs[0]["screenshot_count"], 2)

        code, raw, _ = self.agent("/api/agent/journal/latest", key=key)
        self.assertEqual(code, 200)
        run = json.loads(raw)["run"]
        step = run["steps"][1]
        self.assertEqual(step["click"], {"x": 100.0, "y": 200.0, "text": "下订单"})
        self.assertTrue(step["screenshot_url"].startswith("/api/agent/journal/file?run="))
        code, raw, headers = self.agent(step["screenshot_url"], key=key)
        self.assertEqual(code, 200)
        self.assertTrue(headers.get("Content-Type", "").startswith("image/png"))
        self.assertTrue(raw.startswith(b"\x89PNG"))

        code, raw, _ = self.agent("/api/agent/journal/run?id=" + self.run_id, key=key)
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(raw)["run"]["id"], self.run_id)
        code, raw, _ = self.agent("/api/agent/journal/file?run=" + self.run_id + "&name=journal.json", key=key)
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(raw)["id"], self.run_id)

        # 日志 / 调试文件 / 配置（脱敏）
        code, raw, _ = self.agent("/api/agent/logs?lines=20", key=key)
        self.assertEqual(code, 200)
        logs = json.loads(raw)
        self.assertIn("line two", logs["lines"][-1])
        code, raw, _ = self.agent("/api/agent/debug/files", key=key)
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(raw)["files"], [])
        code, raw, _ = self.agent("/api/agent/config", key=key)
        self.assertEqual(code, 200)
        cfg_view = json.loads(raw)
        self.assertTrue(cfg_view["webhook_configured"])
        self.assertNotIn("secret", json.dumps(cfg_view.get("webhook_masked", "")))

        # 未知路径
        code, raw, _ = self.agent("/api/agent/nope", key=key)
        self.assertEqual(code, 404)

    def test_04_trigger_run_and_scope(self):
        key = type(self).key
        code, raw, _ = self.agent("/api/agent/actions/run-now", key=key, method="POST", body={"dry_run": True})
        self.assertEqual(code, 200)
        body = json.loads(raw)
        self.assertTrue(body["queued"])
        self.assertIsNotNone(self.runner.pending)
        self.assertTrue(self.runner.pending["dry_run"])
        with self.runner.lock:
            self.runner.pending = None

        # 只有 read 权限的 Key 不能触发操作
        rec, ro_key = type(self).servers.agent_server.store.create(name="只读 Agent", ttl_minutes=5, scopes=["read"])
        code, raw, _ = self.agent("/api/agent/actions/run-now", key=ro_key, method="POST", body={})
        self.assertEqual(code, 403)
        self.assertEqual(json.loads(raw)["error"], "insufficient_scope")
        code, raw, _ = self.agent("/api/agent/status", key=ro_key)
        self.assertEqual(code, 200)
        type(self).ro_key = ro_key
        type(self).ro_id = rec["id"]

    def test_05_revoke_stops_listener_and_invalidates_key(self):
        key = type(self).key
        # 先吊销只读 Key，还有其他有效 Key，服务继续监听
        code, body = self.web_json("/api/agent-keys/revoke", "POST", {"id": type(self).ro_id})
        self.assertEqual(code, 200)
        self.assertTrue(body["server"]["running"])
        code, raw, _ = self.agent("/api/agent/status", key=type(self).ro_key)
        self.assertEqual(code, 401)
        self.assertEqual(json.loads(raw)["error"], "key_revoked")

        # 吊销最后一个有效 Key → 停止监听
        code, body = self.web_json("/api/agent-keys/revoke", "POST", {"id": type(self).key_id})
        self.assertEqual(code, 200)
        self.assertFalse(body["server"]["running"])
        with self.assertRaises(OSError):
            self.agent("/api/agent/status", key=key)
        # 再次吊销 404
        code, body = self.web_json("/api/agent-keys/revoke", "POST", {"id": type(self).key_id})
        self.assertEqual(code, 404)

    def test_06_key_expiry_returns_401(self):
        # 新生成一个 Key 会重新启动监听
        code, body = self.web_json("/api/agent-keys", "POST", {"name": "到期测试", "ttl_minutes": 1})
        self.assertEqual(code, 200)
        key = body["key"]
        self.assertTrue(body["server"]["running"])
        # 把到期时间改到过去并写回（模拟已到期）
        store = self.agent_srv.store
        with store.lock:
            for rec in store.data["keys"]:
                if rec["id"] == body["record"]["id"]:
                    rec["expires_ts"] = time.time() - 5
            store._save()
        code, raw, _ = self.agent("/api/agent/me", key=key)
        self.assertEqual(code, 401)
        self.assertEqual(json.loads(raw)["error"], "key_expired")


if __name__ == "__main__":
    unittest.main()