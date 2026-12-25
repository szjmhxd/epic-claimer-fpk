#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""setup_webhook_hub.py 的离线单元测试：本地 mock Webhook Hub Agent API（标准库）。"""
import http.server
import importlib.util
import json
import os
import tempfile
import threading
import unittest
from urllib.parse import urlparse, parse_qs

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT_PATH = os.path.join(HERE, "..", "scripts", "setup_webhook_hub.py")

spec = importlib.util.spec_from_file_location("setup_webhook_hub", SCRIPT_PATH)
setup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(setup)


class MockHub:
    def __init__(self):
        self.calls = []
        self.scopes = ["sessions:read", "sessions:write", "tasks:read", "tasks:write", "tasks:run"]
        self.sessions = {}
        self.tasks = {}
        self.next_id = 1
        self.secret_counter = 0
        hub = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _json(self, code, payload):
                data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def _body(self):
                n = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(n).decode("utf-8") if n else "{}"
                return json.loads(raw) if raw.strip() else {}

            def _auth(self):
                auth = self.headers.get("Authorization") or ""
                if auth != "Bearer whk_test_key":
                    self._json(401, {"ok": False, "error": "invalid api key"})
                    return False
                return True

            def do_GET(self):
                if not self._auth():
                    return
                u = urlparse(self.path)
                hub.calls.append(("GET", u.path, None))
                if u.path == "/api/agent/me":
                    return self._json(200, {"ok": True, "key": {"name": "测试 Key", "key_prefix": "whk_test", "scopes": hub.scopes, "remaining_seconds": 100}})
                if u.path == "/api/agent/sessions":
                    return self._json(200, {"ok": True, "count": len(hub.sessions), "sessions": list(hub.sessions.values())})
                if u.path == "/api/agent/tasks":
                    qs = parse_qs(u.query)
                    sess = (qs.get("session") or [""])[0]
                    tasks = [t for t in hub.tasks.values() if not sess or t["session"] == sess]
                    return self._json(200, {"ok": True, "tasks": tasks})
                return self._json(404, {"ok": False, "error": "not found"})

            def do_POST(self):
                if not self._auth():
                    return
                u = urlparse(self.path)
                body = self._body()
                hub.calls.append(("POST", u.path, body))
                if u.path == "/api/agent/sessions":
                    sess = body["session"]
                    hub.secret_counter += 1
                    token = f"TOKEN{hub.secret_counter:04d}abcdefghijklmnop"
                    hub.sessions[sess] = {"id": len(hub.sessions) + 1, "session": sess, "display_name": body.get("display_name"), "token_masked": "TOKE••••••mnop", "display_fields": body.get("display_fields")}
                    url = f"http://127.0.0.1:{hub.port}/hook/{sess}/{token}"
                    return self._json(201, {"ok": True, "session": hub.sessions[sess], "secret": {"token": token, "receive_url": url}})
                if u.path.startswith("/api/agent/sessions/") and u.path.endswith("/rotate-token"):
                    sess = u.path.split("/")[4]
                    hub.secret_counter += 1
                    token = f"TOKEN{hub.secret_counter:04d}ROTATEDabcdefghij"
                    url = f"http://127.0.0.1:{hub.port}/hook/{sess}/{token}"
                    return self._json(200, {"ok": True, "kind": "receive", "session": hub.sessions[sess], "secret": {"token": token, "receive_url": url}})
                if u.path == "/api/agent/tasks":
                    tid = hub.next_id
                    hub.next_id += 1
                    task = dict(body, id=tid, schedule={"next_run_at": "2026-12-25 16:30:00", "interval_text": "约 30 分钟"})
                    hub.tasks[tid] = task
                    return self._json(201, {"ok": True, "task": task})
                if u.path.endswith("/test-notify"):
                    return self._json(200, {"ok": True, "sent": 1, "failures": [], "all_ok": True})
                if u.path.endswith("/run"):
                    return self._json(200, {"ok": True, "task_id": 1, "result": {"status": "skipped", "message": "未命中", "matched": False, "notified": 0}})
                return self._json(404, {"ok": False, "error": "not found"})

            def do_PATCH(self):
                if not self._auth():
                    return
                u = urlparse(self.path)
                body = self._body()
                hub.calls.append(("PATCH", u.path, body))
                tid = int(u.path.rsplit("/", 1)[-1])
                task = hub.tasks[tid]
                before = dict(task)
                task.update(body)
                return self._json(200, {"ok": True, "task": task, "kept_notifiers": "notifiers" not in body and before})

        class QuietServer(http.server.ThreadingHTTPServer):
            def handle_error(self, request, client_address):
                pass

        self.server = QuietServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def start(self):
        self.thread.start()
        return self

    def stop(self):
        self.server.shutdown()
        self.server.server_close()


class SetupWebhookHubTests(unittest.TestCase):
    def setUp(self):
        self.hub = MockHub().start()
        self.base = f"http://127.0.0.1:{self.hub.port}"
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.hub.stop()
        self.tmp.cleanup()

    def run_cli(self, *extra):
        argv = ["--base-url", self.base, "--key", "whk_test_key", *extra]
        return setup.main(argv)

    def _post_tasks(self):
        return [b for m, p, b in self.hub.calls if m == "POST" and p == "/api/agent/tasks"]

    def test_create_sessions_tasks_and_write_env(self):
        env_path = os.path.join(self.tmp.name, "epic-claimer.env")
        with open(env_path, "w", encoding="utf-8") as fh:
            fh.write("# demo\nRUN_TIMES=09:20,21:20\nWEBHOOK_URL=\n")
        rc = self.run_cli(
            "--email-to", "a@example.com", "--smtp-user", "bot@example.com", "--smtp-pass", "s3cret-pass",
            "--special-session", "epic-claimer-alert", "--special-pushplus-token", "pp-special",
            "--write-env", env_path, "--test",
        )
        self.assertEqual(rc, 0)
        created_sessions = [b for m, p, b in self.hub.calls if m == "POST" and p == "/api/agent/sessions"]
        self.assertEqual([s["session"] for s in created_sessions], ["epic-claimer", "epic-claimer-alert"])
        self.assertEqual(created_sessions[0]["display_fields"], ["event", "message"])
        self.assertEqual(created_sessions[0]["retention_days"], 30)

        tasks = self._post_tasks()
        self.assertEqual(len(tasks), 4)
        def pick(session, name):
            return next(t for t in tasks if t["session"] == session and t["name"] == name)
        ev = pick("epic-claimer", "Epic 领取结果通知")
        self.assertEqual(ev["scope_type"], "recent_min")
        self.assertEqual(ev["scope_minutes"], 6)
        self.assertEqual(ev["notify_when"], "matched")
        self.assertEqual(ev["condition_logic"], "any")
        self.assertEqual(ev["conditions"], [
            {"type": "field_equals", "path": "event", "value": "claim_success"},
            {"type": "field_equals", "path": "event", "value": "claim_failed"},
        ])
        self.assertEqual(ev["notifiers"][0]["type"], "email")
        self.assertEqual(ev["notifiers"][0]["config"]["smtp_password"], "s3cret-pass")
        self.assertEqual(ev["notifiers"][0]["config"]["to"], "a@example.com")

        alert_main = pick("epic-claimer", "Epic 登录丢失与无法访问提醒")
        self.assertEqual([c["value"] for c in alert_main["conditions"]], ["login_lost", "unreachable"])
        self.assertEqual(alert_main["notifiers"][0]["type"], "email")
        alert_special = pick("epic-claimer-alert", "Epic 登录丢失与无法访问提醒")
        self.assertEqual(alert_special["notifiers"][0]["type"], "pushplus")
        self.assertEqual(alert_special["notifiers"][0]["config"]["token"], "pp-special")

        hb = pick("epic-claimer", "Epic 领取器心跳监测")
        self.assertEqual(hb["notify_when"], "unmatched")
        self.assertEqual(hb["scope_minutes"], 10)
        self.assertEqual(hb["conditions"], [{"type": "keyword", "value": "Epic 领取器心跳"}])
        self.assertIn("*/5 * * * *", hb["cron"])
        self.assertIn("30 8 * * *", hb["cron"])
        self.assertEqual(hb["notifiers"][0]["type"], "email")

        content = open(env_path, encoding="utf-8").read()
        self.assertIn("RUN_TIMES=09:20,21:20", content)
        self.assertRegex(content, r"WEBHOOK_URL=http://127\.0\.0\.1:\d+/hook/epic-claimer/TOKEN0001abcdefghijklmnop")
        self.assertRegex(content, r"WEBHOOK_SPECIAL_URL=http://127\.0\.0\.1:\d+/hook/epic-claimer-alert/TOKEN0002abcdefghijklmnop")
        test_paths = [p for m, p, b in self.hub.calls if m == "POST" and p.endswith("/test-notify")]
        self.assertEqual(len(test_paths), 4)

    def test_alert_task_gets_unified_plus_special_without_special_session(self):
        rc = self.run_cli("--pushplus-token", "pp-token-123", "--special-email-to", "alert@example.com", "--special-smtp-pass", "s3cret-special")
        self.assertEqual(rc, 0)
        tasks = {t["name"]: t for t in self._post_tasks()}
        alert = tasks["Epic 登录丢失与无法访问提醒"]
        self.assertEqual([n["type"] for n in alert["notifiers"]], ["pushplus", "email"])
        self.assertEqual(alert["notifiers"][1]["config"]["to"], "alert@example.com")
        self.assertEqual(alert["notifiers"][1]["config"]["subject_prefix"], "[Epic 领取告警] ")
        self.assertEqual(tasks["Epic 领取结果通知"]["notifiers"][0]["type"], "pushplus")

    def test_alert_task_falls_back_to_unified_notifier(self):
        rc = self.run_cli("--pushplus-token", "pp-token-123")
        self.assertEqual(rc, 0)
        tasks = {t["name"]: t for t in self._post_tasks()}
        alert = tasks["Epic 登录丢失与无法访问提醒"]
        self.assertEqual(alert["notifiers"][0]["type"], "pushplus")
        self.assertEqual(alert["notifiers"][0]["config"]["token"], "pp-token-123")

    def test_existing_session_and_tasks_patch_without_notifiers(self):
        self.run_cli("--pushplus-token", "pp-token-123")
        self.hub.calls.clear()
        rc = self.run_cli("--event-cron", "*/15 * * * *")
        self.assertEqual(rc, 0)
        self.assertEqual([c for c in self.hub.calls if c[0] == "POST" and c[1] == "/api/agent/sessions"], [])
        patches = [b for m, p, b in self.hub.calls if m == "PATCH"]
        self.assertEqual(len(patches), 3)
        for patch in patches:
            self.assertNotIn("notifiers", patch)
            if patch["name"] == "Epic 领取器心跳监测":
                self.assertIn("*/5 * * * *", patch["cron"])
            else:
                self.assertEqual(patch["cron"], "*/15 * * * *")
        self.assertEqual(len(self.hub.tasks), 3)
        for task in self.hub.tasks.values():
            self.assertEqual(task["notifiers"][0]["type"], "pushplus")

    def test_existing_session_rotate_token(self):
        self.run_cli("--no-task")
        self.hub.calls.clear()
        rc = self.run_cli("--no-task", "--rotate-token", "--write-env", os.path.join(self.tmp.name, "x.env"))
        self.assertEqual(rc, 0)
        self.assertTrue(any(p.endswith("/rotate-token") for m, p, b in self.hub.calls))
        content = open(os.path.join(self.tmp.name, "x.env"), encoding="utf-8").read()
        self.assertIn("ROTATED", content)

    def test_new_task_without_notifier_fails(self):
        rc = self.run_cli()
        self.assertEqual(rc, 1)
        self.assertEqual(self._post_tasks(), [])

    def test_bad_key(self):
        rc = setup.main(["--base-url", self.base, "--key", "whk_wrong_key"])
        self.assertEqual(rc, 1)

    def test_notifiers_json_file(self):
        nf = os.path.join(self.tmp.name, "notifiers.json")
        with open(nf, "w", encoding="utf-8") as fh:
            json.dump([{"type": "ntfy", "config": {"server": "https://ntfy.sh", "topic": "epic-demo"}}], fh)
        rc = self.run_cli("--notifiers-json", nf)
        self.assertEqual(rc, 0)
        tasks = self._post_tasks()
        self.assertEqual(len(tasks), 3)
        self.assertEqual(tasks[0]["notifiers"][0]["type"], "ntfy")


if __name__ == "__main__":
    unittest.main(verbosity=2)