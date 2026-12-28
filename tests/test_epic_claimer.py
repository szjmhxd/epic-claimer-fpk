#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""epic-claimer 纯函数单元测试（标准库 unittest，不依赖浏览器/网络）。"""
import importlib.util
import json
import os
import tempfile
import time
import unittest
from unittest import mock
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
APP_PATH = os.path.join(HERE, "..", "vendor", "app", "epic-claimer.py")

spec = importlib.util.spec_from_file_location("epic_claimer", APP_PATH)
epic = importlib.util.module_from_spec(spec)
spec.loader.exec_module(epic)

TZ = timezone(timedelta(hours=8))


def iso_utc(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def make_payload(now):
    """构造与 Epic freeGamesPromotions 真实返回结构一致的示例数据。"""
    return {
        "data": {
            "Catalog": {
                "searchStore": {
                    "elements": [
                        {
                            "title": "Current Free Game",
                            "id": "offer-current-1",
                            "namespace": "ns-1",
                            "productSlug": "current-free-game",
                            "description": "free now",
                            "keyImages": [{"url": "https://img/1.jpg", "type": "OfferImageWide"}],
                            "price": {"totalPrice": {"discountPrice": 0, "originalPrice": 0}},
                            "promotions": {
                                "promotionalOffers": [
                                    {
                                        "promotionalOffers": [
                                            {
                                                "startDate": iso_utc(now - timedelta(hours=1)),
                                                "endDate": iso_utc(now + timedelta(hours=20)),
                                                "discountSetting": {"discountType": "PERCENTAGE", "discountPercentage": 0},
                                            }
                                        ]
                                    }
                                ],
                                "upcomingPromotionalOffers": [],
                            },
                        },
                        {
                            "title": "Upcoming Free Game",
                            "id": "offer-upcoming-1",
                            "namespace": "ns-1",
                            "productSlug": "upcoming-free-game",
                            "price": {"totalPrice": {"discountPrice": 0}},
                            "promotions": {
                                "promotionalOffers": [],
                                "upcomingPromotionalOffers": [
                                    {
                                        "promotionalOffers": [
                                            {
                                                "startDate": iso_utc(now + timedelta(days=1)),
                                                "endDate": iso_utc(now + timedelta(days=2)),
                                                "discountSetting": {"discountType": "PERCENTAGE", "discountPercentage": 0},
                                            }
                                        ]
                                    }
                                ],
                            },
                        },
                        {
                            # 促销已结束：不应出现
                            "title": "Expired Free Game",
                            "id": "offer-expired",
                            "namespace": "ns-1",
                            "price": {"totalPrice": {"discountPrice": 0}},
                            "promotions": {
                                "promotionalOffers": [
                                    {
                                        "promotionalOffers": [
                                            {
                                                "startDate": iso_utc(now - timedelta(days=2)),
                                                "endDate": iso_utc(now - timedelta(days=1)),
                                                "discountSetting": {"discountPercentage": 0},
                                            }
                                        ]
                                    }
                                ]
                            },
                        },
                        {
                            # 打折但不是 100% 免费（discountPercentage=50）
                            "title": "Half Price Game",
                            "id": "offer-half",
                            "namespace": "ns-1",
                            "price": {"totalPrice": {"discountPrice": 0}},
                            "promotions": {
                                "promotionalOffers": [
                                    {
                                        "promotionalOffers": [
                                            {
                                                "startDate": iso_utc(now - timedelta(hours=1)),
                                                "endDate": iso_utc(now + timedelta(hours=1)),
                                                "discountSetting": {"discountPercentage": 50},
                                            }
                                        ]
                                    }
                                ]
                            },
                        },
                        {
                            # 未公布的占位条目（如 Mystery Game）：无促销信息
                            "title": "Mystery Game 10 - Holiday Sale 2026",
                            "id": "offer-mystery",
                            "namespace": "ns-1",
                            "productSlug": [],
                            "price": {"totalPrice": {"discountPrice": 0}},
                            "promotions": {"promotionalOffers": [], "upcomingPromotionalOffers": []},
                        },
                        {
                            # 重复 id 只保留一个
                            "title": "Current Free Game (dup)",
                            "id": "offer-current-1",
                            "namespace": "ns-1",
                            "price": {"totalPrice": {"discountPrice": 0}},
                            "promotions": {
                                "promotionalOffers": [
                                    {
                                        "promotionalOffers": [
                                            {
                                                "startDate": iso_utc(now - timedelta(hours=1)),
                                                "endDate": iso_utc(now + timedelta(hours=20)),
                                                "discountSetting": {"discountPercentage": 0},
                                            }
                                        ]
                                    }
                                ]
                            },
                        },
                    ]
                }
            }
        }
    }


class ParseFreeGamesTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 25, 20, 0, tzinfo=TZ)
        self.result = epic.parse_free_games(make_payload(self.now), self.now)

    def test_current_only_contains_active_100_percent_offers(self):
        cur = self.result["current"]
        self.assertEqual([g["offer_id"] for g in cur], ["offer-current-1"])
        self.assertEqual(cur[0]["title"], "Current Free Game")
        self.assertEqual(cur[0]["namespace"], "ns-1")
        self.assertEqual(cur[0]["image"], "https://img/1.jpg")

    def test_upcoming_game_detected(self):
        up = self.result["upcoming"]
        self.assertEqual([g["offer_id"] for g in up], ["offer-upcoming-1"])
        self.assertIn("start_epoch", up[0])

    def test_bad_payload_returns_empty(self):
        self.assertEqual(epic.parse_free_games({}, self.now), {"current": [], "upcoming": []})
        self.assertEqual(epic.parse_free_games(None, self.now), {"current": [], "upcoming": []})

    def test_real_world_sample_shape(self):
        """用真实接口响应片段（2026-12-25：Sea of Stars 免费 + 神秘游戏占位）验证解析。"""
        now = datetime(2026, 12, 25, 16, 30, tzinfo=TZ)
        payload = {
            "data": {"Catalog": {"searchStore": {"elements": [
                {
                    "title": "Sea of Stars: Sunset Edition",
                    "id": "b515df1279a240a493e3841f3e6a0dc3",
                    "namespace": "d5241c76f178492ea1540fce45616757",
                    "productSlug": "sea-of-stars-sunset-edition-c9cf97",
                    "urlSlug": "holidaysale-mysterygame9-2026",
                    "price": {"totalPrice": {"discountPrice": 0, "originalPrice": 0}},
                    "promotions": {"promotionalOffers": [{"promotionalOffers": [{
                        "startDate": "2026-12-24T16:00:00.000Z",
                        "endDate": "2026-12-25T16:00:00.000Z",
                        "discountSetting": {"discountType": "PERCENTAGE", "discountPercentage": 0},
                    }]}], "upcomingPromotionalOffers": []},
                },
                {
                    "title": "Mystery Game 10 - Holiday Sale 2026",
                    "id": "b147a2be906141109b85a94b5a8d54e0",
                    "namespace": "d5241c76f178492ea1540fce45616757",
                    "productSlug": [],
                    "price": {"totalPrice": {"discountPrice": 0}},
                    "promotions": {"promotionalOffers": [], "upcomingPromotionalOffers": []},
                },
            ]}}},
        }
        out = epic.parse_free_games(payload, now)
        self.assertEqual(len(out["current"]), 1)
        self.assertEqual(out["current"][0]["title"], "Sea of Stars: Sunset Edition")
        self.assertEqual(out["current"][0]["slug"], "sea-of-stars-sunset-edition-c9cf97")


class PageFlagsTests(unittest.TestCase):
    def snap(self, href="https://www.epicgames.com/store/purchase", text=""):
        return {"href": href, "text": text}

    def test_login_redirect(self):
        f = epic.page_flags(self.snap(href="https://www.epicgames.com/id/login?redirectUrl=x"))
        self.assertTrue(f["not_logged_in"])

    def test_cloudflare_security_check(self):
        f = epic.page_flags(self.snap(text="再进行一步操作 请完成安全检查以继续 challenges.cloudflare.com"))
        self.assertTrue(f["security_check"])

    def test_success_text(self):
        f = epic.page_flags(self.snap(text="感谢您的购买！订单已确认"))
        self.assertTrue(f["success"])

    def test_already_owned(self):
        f = epic.page_flags(self.snap(text="该产品已在您的库中"))
        self.assertTrue(f["already_owned"] and not f["success"])

    def test_captcha(self):
        f = epic.page_flags(self.snap(text="请完成验证码以继续"))
        self.assertTrue(f["captcha"])

    def test_captcha_in_cross_origin_iframe(self):
        # 真实页面里 hCaptcha 文本藏在跨域 iframe 内，body.innerText 看不到，只能从可见 iframe 的 src/title 识别
        snap = self.snap(text="结账 Monument Valley 3 ¥0.00 这是免费内容。添加到库即可开始体验。 添加到库")
        snap["iframes"] = [{"src": "https://newassets.hcaptcha.com/captcha/v1/abc/static/hcaptcha.html#frame=challenge&id=xyz",
                            "title": "Widget containing checkbox for hCaptcha security challenge", "w": 520, "h": 560}]
        f = epic.page_flags(snap)
        self.assertTrue(f["captcha"])
        self.assertTrue(f["captcha_frame"])
        self.assertFalse(f["success"])

    def test_cloudflare_turnstile_in_iframe(self):
        snap = self.snap(text="结账")
        snap["iframes"] = [{"src": "https://challenges.cloudflare.com/cdn-cgi/challenge-platform/h/b/turnstile", "title": "", "w": 300, "h": 80}]
        f = epic.page_flags(snap)
        self.assertTrue(f["security_check"])


class MiscTests(unittest.TestCase):
    def test_purchase_url(self):
        game = {"offer_id": "b515df1279a240a493e3841f3e6a0dc3", "namespace": "d5241c76f178492ea1540fce45616757"}
        url = epic.purchase_url(game)
        self.assertTrue(url.startswith("https://www.epicgames.com/store/purchase?"))
        self.assertIn("offers=1-d5241c76f178492ea1540fce45616757-b515df1279a240a493e3841f3e6a0dc3", url)
        self.assertIn("showNavigation=true", url)

    def test_mask_secret(self):
        masked = epic.mask_secret("http://100.100.10.77:8787/hook/epic-claimer/SECRETTOKEN123456")
        self.assertIn("/hook/epic-claimer/", masked)
        self.assertNotIn("SECRETTOKEN123456", masked)
        self.assertEqual(epic.mask_secret(""), "(未配置)")

    def test_failure_payload_contains_keyword(self):
        failures = [
            {"offer_id": "a", "title": "Game A", "reason": "未登录 Epic 账号", "detail": "x" * 500},
            {"offer_id": "b", "title": "Game B", "reason": "结算页未找到下单/获取按钮", "detail": ""},
        ]
        p = epic.build_failure_payload(failures, {"log_hint": "/tmp/logs"})
        self.assertIn("领取失败", p["message"])
        self.assertEqual(p["event"], "claim_failed")
        self.assertEqual(p["total_failures"], 2)
        self.assertIn("Game A", p["message"])
        self.assertEqual(p["source"], "epic-claimer")
        self.assertLess(len(p["failures"][0]["detail"]), 300)


class ConfigTests(unittest.TestCase):
    def test_env_file_and_env_override(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "epic-claimer.env"), "w", encoding="utf-8") as fh:
                fh.write('# comment\nRUN_TIMES=01:05, 23:55\nWEBHOOK_URL="http://127.0.0.1:8787/hook/a/b"\nRETRY_COOLDOWN_MIN=60\n')
            cfg = epic.Config.load(d)
            self.assertEqual(cfg.run_times(), [(1, 5), (23, 55)])
            self.assertEqual(cfg["WEBHOOK_URL"], "http://127.0.0.1:8787/hook/a/b")
            self.assertEqual(cfg.int("RETRY_COOLDOWN_MIN"), 60)
            os.environ["RETRY_COOLDOWN_MIN"] = "99"
            try:
                cfg2 = epic.Config.load(d)
                self.assertEqual(cfg2.int("RETRY_COOLDOWN_MIN"), 99)
            finally:
                os.environ.pop("RETRY_COOLDOWN_MIN", None)

    def test_invalid_run_times_ignored(self):
        cfg = epic.Config()
        cfg["RUN_TIMES"] = "25:00, abc, 08:30，7:5"
        self.assertEqual(cfg.run_times(), [(7, 5), (8, 30)])

    def test_configure_cdp_host_header(self):
        cfg = epic.Config()
        cfg["CDP_BASE"] = "http://127.0.0.1:16002"
        epic.configure_cdp(cfg)
        self.assertEqual(epic.cdp_host_header(), "127.0.0.1:16002")
        self.assertEqual(epic.rewrite_ws_url("ws://127.0.0.1:16003/devtools/page/ABC"),
                         "ws://127.0.0.1:16002/devtools/page/ABC")
        cfg["CDP_BASE"] = "http://192.168.1.5:9222"
        epic.configure_cdp(cfg)
        self.assertEqual(epic.cdp_host_header(), "127.0.0.1:9222")
        self.assertEqual(epic.rewrite_ws_url("ws://127.0.0.1:9222/devtools/page/ABC"),
                         "ws://192.168.1.5:9222/devtools/page/ABC")


class StateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "state.json")
        self.game = {"offer_id": "o1", "namespace": "n1", "title": "T1", "end": "2026-12-26T00:00:00+08:00"}

    def tearDown(self):
        self.tmp.cleanup()

    def test_record_and_is_done_same_promo(self):
        st = epic.State.load(self.path)
        self.assertFalse(st.is_done(self.game))
        st.record(self.game, {"status": "claimed", "reason": "", "detail": ""})
        st.save()
        st2 = epic.State.load(self.path)
        self.assertTrue(st2.is_done(self.game))
        self.assertEqual(len(st2.data["history"]), 1)
        # 同一 offer 新的免费轮次（结束时间不同）需要重新尝试
        new_round = dict(self.game, end="2026-13-01T00:00:00+08:00")
        self.assertFalse(st2.is_done(new_round))

    def test_failed_not_done(self):
        st = epic.State.load(self.path)
        st.record(self.game, {"status": "failed", "reason": "x", "detail": ""})
        self.assertFalse(st.is_done(self.game))


class NotifyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = epic.Config()
        self.cfg.data_dir = self.tmp.name
        self.cfg["WEBHOOK_URL"] = "http://127.0.0.1:1/hook/epic-claimer/tok"
        self.cfg["NOTIFY_COOLDOWN_HOURS"] = "12"
        self.state = epic.State(os.path.join(self.tmp.name, "state.json"))
        self.payloads = []
        self.calls = []
        self._orig_post = epic.post_webhook

        def fake_post(cfg, payload, log, **kwargs):
            self.payloads.append(payload)
            self.calls.append({"url": kwargs.get("url"), "channel": kwargs.get("channel")})
            return True

        epic.post_webhook = fake_post
        self.log = epic.Logger(None, echo=False)

    def tearDown(self):
        epic.post_webhook = self._orig_post
        self.tmp.cleanup()

    def test_cooldown_dedupes_same_failure(self):
        failures = [{"offer_id": "o1", "title": "T1", "reason": "超时", "detail": ""}]
        epic.notify_failures(self.cfg, self.state, failures, {"log_hint": "x"}, self.log)
        epic.notify_failures(self.cfg, self.state, failures, {"log_hint": "x"}, self.log)
        self.assertEqual(len(self.payloads), 1)
        # 不同失败内容不受前一条冷却影响
        failures2 = [{"offer_id": "o2", "title": "T2", "reason": "未登录 Epic 账号", "detail": ""}]
        epic.notify_failures(self.cfg, self.state, failures2, {"log_hint": "x"}, self.log)
        self.assertEqual(len(self.payloads), 2)
        # force=True 可强制发出
        epic.notify_failures(self.cfg, self.state, failures, {"log_hint": "x"}, self.log, force=True)
        self.assertEqual(len(self.payloads), 3)

    def test_no_webhook_url_no_post(self):
        self.cfg["WEBHOOK_URL"] = ""
        epic.notify_failures(self.cfg, self.state, [{"offer_id": "o1", "title": "T", "reason": "x"}], {}, self.log)
        self.assertEqual(self.payloads, [])

    def test_event_payload_builders(self):
        lost = epic.build_login_lost_payload("not_logged_in", "redirect /id/login", [{"title": "T1"}], {"log_hint": "logs"})
        self.assertEqual(lost["event"], "login_lost")
        self.assertEqual(lost["login_state"], "not_logged_in")
        self.assertIn("登录已丢失", lost["message"])
        sec = epic.build_login_lost_payload("security_check", "captcha", [], {})
        self.assertEqual(sec["reason"], "Epic 安全验证拦截")
        un = epic.build_unreachable_payload("chrome_cdp", "Chrome 浏览器 CDP", "conn refused", [{"title": "T1"}], {"log_hint": "logs"})
        self.assertEqual(un["event"], "unreachable")
        self.assertEqual(un["kind"], "chrome_cdp")
        self.assertIn("无法访问", un["message"])
        test_ev = epic.build_test_payload("claim_failed")
        self.assertEqual(test_ev["event"], "claim_failed")
        self.assertTrue(test_ev["test"])
        self.assertIn("测试", test_ev["message"])

    def test_special_channel_only_for_alert_events(self):
        self.cfg["WEBHOOK_SPECIAL_URL"] = "http://127.0.0.1:1/hook/epic-claimer-alert/tok"
        # 领取失败只走统一渠道
        epic.notify_failures(self.cfg, self.state, [{"offer_id": "o1", "title": "T1", "reason": "超时"}], {}, self.log)
        self.assertEqual([c["channel"] for c in self.calls], ["统一"])
        # 登录丢失：统一 + 特殊
        self.calls.clear()
        lost = epic.build_login_lost_payload("not_logged_in", "x", [], {})
        ok = epic.deliver_notification(self.cfg, self.state, lost, self.log)
        self.assertTrue(ok)
        self.assertEqual([c["channel"] for c in self.calls], ["统一", "特殊"])
        self.assertEqual(self.calls[1]["url"], "http://127.0.0.1:1/hook/epic-claimer-alert/tok")
        records = self.state.data["notifications"]
        self.assertEqual(records[-1]["channel"], "特殊")
        self.assertEqual(records[-1]["event"], "login_lost")

    def test_verification_failure_routes_to_login_lost_alert(self):
        # 领取阶段撞到 hCaptcha / 安全验证：走 login_lost 事件（统一 + 特殊渠道），而不是只发普通 claim_failed
        self.cfg["WEBHOOK_SPECIAL_URL"] = "http://127.0.0.1:1/hook/epic-claimer-alert/tok"
        failures = [{
            "offer_id": "o-captcha", "title": "Captcha Game", "status": "failed",
            "reason": "下单后遇到安全验证 / 人机校验", "detail": "页面弹出 hCaptcha 等人机验证",
            "failure_kind": "verification_required",
        }]
        epic._finish_run(self.cfg, self.state, self.log, time.time(), failures, failures, "ok")
        # 统一渠道 + 特殊渠道各收到一条 login_lost
        self.assertEqual(len(self.payloads), 2)
        for p in self.payloads:
            self.assertEqual(p["event"], "login_lost")
            self.assertEqual(p["login_state"], "security_check")
            self.assertIn("安全验证", p["message"])
            self.assertEqual(p["pending"], ["Captcha Game"])
        self.assertEqual([c["channel"] for c in self.calls], ["统一", "特殊"])
        self.assertEqual(self.state.data["last_run"]["failures"], 1)

    def test_generic_failure_still_uses_claim_failed(self):
        failures = [{
            "offer_id": "o-timeout", "title": "Timeout Game", "status": "failed",
            "reason": "等待订单结果超时", "detail": "最后页面: x",
        }]
        epic._finish_run(self.cfg, self.state, self.log, time.time(), failures, failures, "ok")
        self.assertEqual(len(self.payloads), 1)
        self.assertEqual(self.payloads[0]["event"], "claim_failed")

    def test_event_switches_control_unified_and_special(self):
        self.cfg["WEBHOOK_SPECIAL_URL"] = "http://127.0.0.1:1/hook/epic-claimer-alert/tok"
        self.cfg["NOTIFY_FAILURE"] = "0"
        epic.notify_failures(self.cfg, self.state, [{"offer_id": "o1", "title": "T1", "reason": "超时"}], {}, self.log)
        self.assertEqual(self.payloads, [])
        self.assertIn("开关已关闭", self.state.data["notifications"][-1]["note"])
        # 登录丢失：统一关闭、特殊开启 → 只走特殊
        self.cfg["NOTIFY_LOGIN_LOST"] = "0"
        lost = epic.build_login_lost_payload("not_logged_in", "x", [], {})
        epic.deliver_notification(self.cfg, self.state, lost, self.log)
        self.assertEqual([c["channel"] for c in self.calls], ["特殊"])
        # 两者都关闭 → 不发
        self.calls.clear()
        self.cfg["NOTIFY_SPECIAL_LOGIN_LOST"] = "0"
        epic.deliver_notification(self.cfg, self.state, lost, self.log)
        self.assertEqual(self.calls, [])

    def test_heartbeat_send_and_interval(self):
        state = self.state
        self.cfg["HEARTBEAT_INTERVAL_MIN"] = "5"
        ok = epic.maybe_send_heartbeat(self.cfg, state, self.log, force=True)
        self.assertTrue(ok)
        self.assertEqual(len(self.payloads), 1)
        self.assertEqual(self.payloads[0]["event"], "heartbeat")
        self.assertIn("Epic 领取器心跳", self.payloads[0]["message"])
        self.assertEqual(state.data["heartbeat"]["count"], 1)
        self.assertTrue(state.data["heartbeat"]["last_ok"])
        # 冷却期内普通调用不再发
        self.assertFalse(epic.maybe_send_heartbeat(self.cfg, state, self.log))
        self.assertEqual(len(self.payloads), 1)
        # 到期后会再发
        state.data["heartbeat"]["last_sent_ts"] = time.time() - 6 * 60
        self.assertTrue(epic.maybe_send_heartbeat(self.cfg, state, self.log))
        self.assertEqual(len(self.payloads), 2)
        self.assertEqual(state.data["heartbeat"]["count"], 2)
        # 关闭开关后不再发
        self.cfg["HEARTBEAT_ENABLED"] = "0"
        state.data["heartbeat"]["last_sent_ts"] = 0
        self.assertFalse(epic.maybe_send_heartbeat(self.cfg, state, self.log))
        self.assertEqual(len(self.payloads), 2)

    def test_clear_alert_cooldowns(self):
        now_ts = time.time()
        self.state.data["notify"] = {"login_lost:not_logged_in": now_ts, "unreachable:chrome_cdp": now_ts, "claim_failed:x": now_ts}
        epic.clear_alert_cooldowns(self.state)
        self.assertEqual(list(self.state.data["notify"].keys()), ["claim_failed:x"])


class DaemonScheduleTests(unittest.TestCase):
    def test_compute_next_scheduled(self):
        now = datetime(2026, 12, 25, 10, 0, tzinfo=TZ)
        nxt = epic.compute_next_scheduled(now, [(9, 20), (21, 20)])
        self.assertEqual(datetime.fromtimestamp(nxt, TZ).strftime("%Y-%m-%d %H:%M"), "2026-12-25 21:20")
        nxt2 = epic.compute_next_scheduled(now, [(9, 20)])
        self.assertEqual(datetime.fromtimestamp(nxt2, TZ).strftime("%Y-%m-%d %H:%M"), "2026-12-26 09:20")
        self.assertEqual(epic.compute_next_scheduled(now, []), 0)


class ReminderAndDailyCheckTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = epic.Config()
        self.cfg.data_dir = self.tmp.name
        self.cfg["WEBHOOK_URL"] = "http://127.0.0.1:1/hook/epic-claimer/tok"
        self.cfg["NOTIFY_COOLDOWN_HOURS"] = "12"
        self.cfg["REMINDER_ENABLED"] = "1"
        self.cfg["REMINDER_COUNT"] = "3"
        self.cfg["REMINDER_INTERVAL_MIN"] = "60"
        self.cfg["DAILY_CHECK_TIME"] = "18:00"
        self.state = epic.State(os.path.join(self.tmp.name, "state.json"))
        self.payloads = []
        self._orig_post = epic.post_webhook

        def fake_post(cfg, payload, log, **kwargs):
            self.payloads.append(payload)
            return True

        epic.post_webhook = fake_post
        self.log = epic.Logger(None, echo=False)

    def tearDown(self):
        epic.post_webhook = self._orig_post
        self.tmp.cleanup()

    def _game(self, offer_id, title, start, end):
        return {
            "offer_id": offer_id, "id": offer_id, "namespace": "ns-test", "title": title,
            "slug": title.lower().replace(" ", "-"),
            "start": iso_utc(start), "end": iso_utc(end), "end_epoch": end.timestamp(),
        }

    def test_one_day_game_reminds_immediately_then_hourly_three_times(self):
        now = datetime(2026, 12, 28, 9, 20, tzinfo=TZ)
        game = self._game("o-daily", "Daily Game", now - timedelta(minutes=20), now + timedelta(hours=14))
        self.assertTrue(epic.game_is_one_day(game))
        epic.handle_reminders_for_games(self.cfg, self.state, [game], now.timestamp(), self.log, include_last_day=False)
        rem = self.state.data["reminders"][epic._reminder_key("o-daily", game["end"])]
        self.assertEqual(rem["kind"], "one_day")
        self.assertEqual(rem["status"], "active")
        self.assertEqual(rem["count"], 0)
        # 第 1 次立即发送
        self.assertEqual(epic.process_due_reminders(self.cfg, self.state, self.log, now.timestamp() + 1), 1)
        self.assertEqual(len(self.payloads), 1)
        p = self.payloads[0]
        self.assertEqual(p["event"], "claim_failed")
        self.assertEqual(p["kind"], "expiry_reminder")
        self.assertEqual(p["reminder_count"], 1)
        self.assertEqual(p["reminder_total"], 3)
        self.assertIn("第 1/3 次", p["message"])
        self.assertIn("仅限今日", p["message"])
        self.assertEqual(self.state.data["reminders"][rem["key"]]["next_ts"], now.timestamp() + 1 + 3600)
        # 未到 1 小时不提醒
        self.assertEqual(epic.process_due_reminders(self.cfg, self.state, self.log, now.timestamp() + 30 * 60), 0)
        # 每小时一次，共 3 次后停止
        self.assertEqual(epic.process_due_reminders(self.cfg, self.state, self.log, now.timestamp() + 1 + 3600), 1)
        self.assertEqual(epic.process_due_reminders(self.cfg, self.state, self.log, now.timestamp() + 1 + 7200), 1)
        self.assertEqual(epic.process_due_reminders(self.cfg, self.state, self.log, now.timestamp() + 1 + 10800), 0)
        self.assertEqual([x["reminder_count"] for x in self.payloads], [1, 2, 3])
        self.assertEqual(self.state.data["reminders"][rem["key"]]["status"], "done")
        self.assertEqual(self.state.data["reminders"][rem["key"]]["count"], 3)
        rec = [r for r in self.state.data["notifications"] if r.get("kind") == "expiry_reminder"]
        self.assertEqual(len(rec), 3)

    def test_claimed_game_cancels_pending_reminder(self):
        now = datetime(2026, 12, 28, 9, 20, tzinfo=TZ)
        game = self._game("o-daily", "Daily Game", now - timedelta(minutes=20), now + timedelta(hours=14))
        epic.handle_reminders_for_games(self.cfg, self.state, [game], now.timestamp(), self.log)
        key = epic._reminder_key("o-daily", game["end"])
        self.assertEqual(self.state.data["reminders"][key]["status"], "active")
        self.state.record(game, epic.make_result(game, "claimed", "", ""), now)
        epic.handle_reminders_for_games(self.cfg, self.state, [game], now.timestamp() + 10, self.log)
        self.assertEqual(self.state.data["reminders"][key]["status"], "cancelled")
        # 已领取后即使到期也不发提醒
        self.assertEqual(epic.process_due_reminders(self.cfg, self.state, self.log, now.timestamp() + 20), 0)
        self.assertEqual(self.payloads, [])

    def test_daily_check_last_day_sends_at_6pm_then_hourly_three_times(self):
        now = datetime(2026, 12, 28, 18, 0, tzinfo=TZ)
        last_day = self._game("o-week", "Week Game", now - timedelta(days=6), now + timedelta(hours=3))
        self.assertFalse(epic.game_is_one_day(last_day))
        self.assertTrue(epic.game_is_last_day(last_day, now.timestamp()))
        probe = {"login": {"state": "logged_in"}, "library": {"ok": False, "skipped": True}, "browser": "Chrome"}
        with mock.patch.object(epic, "fetch_free_games", return_value={"data": {}}), \
             mock.patch.object(epic, "parse_free_games", return_value={"current": [last_day], "upcoming": []}), \
             mock.patch.object(epic, "remember_offers", return_value=None), \
             mock.patch.object(epic, "load_library", return_value={}), \
             mock.patch.object(epic, "apply_library_to_state", return_value=[]), \
             mock.patch.object(epic, "probe_browser", return_value=probe):
            res = epic.daily_status_check(self.cfg, self.state, self.log, now)
        self.assertTrue(res["ok"])
        self.assertEqual(len(self.payloads), 1)
        self.assertEqual(self.payloads[0]["kind"], "expiry_reminder")
        self.assertEqual(self.payloads[0]["reminder_count"], 1)
        self.assertIn("今天是最后一天", self.payloads[0]["message"])
        self.assertIn("第 1/3 次", self.payloads[0]["message"])
        self.assertEqual(epic.process_due_reminders(self.cfg, self.state, self.log, now.timestamp() + 3600), 1)
        self.assertEqual(epic.process_due_reminders(self.cfg, self.state, self.log, now.timestamp() + 7200), 1)
        self.assertEqual(epic.process_due_reminders(self.cfg, self.state, self.log, now.timestamp() + 10800), 0)
        self.assertEqual([x["reminder_count"] for x in self.payloads], [1, 2, 3])
        self.assertEqual(self.state.data["daily_check"]["current"][0]["status"], "unclaimed")

    def test_daily_check_not_last_day_no_reminder_and_claimed_cancels(self):
        now = datetime(2026, 12, 27, 18, 0, tzinfo=TZ)
        not_last = self._game("o-later", "Later Game", now - timedelta(days=1), now + timedelta(days=2))
        self.assertFalse(epic.game_is_last_day(not_last, now.timestamp()))
        claimed = self._game("o-claimed", "Claimed Game", now - timedelta(days=1), now + timedelta(hours=3))
        # 先给 claimed 建一条活跃提醒，日常检查发现已领取后应取消
        epic.ensure_reminder(self.cfg, self.state, claimed, (now - timedelta(hours=1)).timestamp(), "last_day", self.log)
        key = epic._reminder_key("o-claimed", claimed["end"])
        self.assertEqual(self.state.data["reminders"][key]["status"], "active")
        self.state.record(claimed, epic.make_result(claimed, "claimed", "", ""), now)
        probe = {"login": {"state": "logged_in"}, "library": {"ok": False, "skipped": True}, "browser": "Chrome"}
        with mock.patch.object(epic, "fetch_free_games", return_value={"data": {}}), \
             mock.patch.object(epic, "parse_free_games", return_value={"current": [not_last, claimed], "upcoming": []}), \
             mock.patch.object(epic, "remember_offers", return_value=None), \
             mock.patch.object(epic, "load_library", return_value={}), \
             mock.patch.object(epic, "apply_library_to_state", return_value=[]), \
             mock.patch.object(epic, "probe_browser", return_value=probe):
            res = epic.daily_status_check(self.cfg, self.state, self.log, now)
        self.assertTrue(res["ok"])
        self.assertEqual(self.payloads, [])
        self.assertNotIn(epic._reminder_key("o-later", not_last["end"]), self.state.data["reminders"])
        self.assertEqual(self.state.data["reminders"][key]["status"], "cancelled")

    def test_daily_check_schedule_runs_once_at_configured_time(self):
        now = datetime(2026, 12, 28, 17, 59, tzinfo=TZ)
        self.assertFalse(epic.maybe_run_daily_check(self.cfg, self.state, self.log, now))
        next_ts = self.state.data["next_daily_check_ts"]
        self.assertEqual(datetime.fromtimestamp(next_ts, TZ).strftime("%Y-%m-%d %H:%M"), "2026-12-28 18:00")
        with mock.patch.object(epic, "daily_status_check", return_value={"ok": True}) as m:
            due = datetime(2026, 12, 28, 18, 0, 5, tzinfo=TZ)
            self.assertTrue(epic.maybe_run_daily_check(self.cfg, self.state, self.log, due))
            m.assert_called_once()
            self.assertEqual(datetime.fromtimestamp(self.state.data["next_daily_check_ts"], TZ).strftime("%Y-%m-%d %H:%M"), "2026-12-29 18:00")
            self.assertFalse(epic.maybe_run_daily_check(self.cfg, self.state, self.log, due + timedelta(seconds=5)))
            m.assert_called_once()
        # 关闭状态检查（空字符串）
        self.cfg["DAILY_CHECK_TIME"] = ""
        self.assertFalse(epic.maybe_run_daily_check(self.cfg, self.state, self.log, due + timedelta(days=1)))

    def test_verification_failure_blocks_auto_retry_and_records_reason(self):
        end_dt = epic.now_local() + timedelta(days=1)
        failure = {
            "offer_id": "o-cap", "title": "Captcha Game", "status": "failed",
            "reason": "下单后遇到安全验证 / 人机校验", "detail": "页面弹出 hCaptcha",
            "failure_kind": "verification_required", "promo_end": iso_utc(end_dt),
        }
        epic._finish_run(self.cfg, self.state, self.log, time.time(), [failure], [failure], "verification_required")
        self.assertEqual(self.state.data["next_retry_ts"], 0)
        game = {"offer_id": "o-cap", "title": "Captcha Game", "end": failure["promo_end"], "end_epoch": end_dt.timestamp()}
        self.assertTrue(epic.is_verification_blocked(self.state, game))
        self.assertEqual(self.state.data["last_run"]["status"], "verification_required")
        # 手动触发允许重试（不清除阻断），清除后不再阻断
        epic.clear_verification_block(self.state, "o-cap", failure["promo_end"])
        self.assertFalse(epic.is_verification_blocked(self.state, game))

    def test_blocked_game_skips_automatic_run_without_opening_browser(self):
        now = epic.now_local()
        end_dt = now + timedelta(days=1)
        game = self._game("o-cap", "Captcha Game", now - timedelta(hours=2), end_dt)
        epic.mark_verification_blocked(self.state, {"offer_id": "o-cap", "title": "Captcha Game", "promo_end": game["end"], "end_epoch": end_dt.timestamp(), "reason": "需要安全验证"}, now)
        with mock.patch.object(epic, "fetch_free_games", return_value={"data": {}}), \
             mock.patch.object(epic, "parse_free_games", return_value={"current": [game], "upcoming": []}), \
             mock.patch.object(epic, "load_library", return_value={}), \
             mock.patch.object(epic, "apply_library_to_state", return_value=[]), \
             mock.patch.object(epic, "cdp_version") as cdp:
            rc = epic.run_once(self.cfg, self.state, self.log, trigger="scheduled")
        self.assertEqual(rc, 0)
        cdp.assert_not_called()
        self.assertEqual(self.state.data["last_run"]["status"], "verification_blocked")
        self.assertEqual(self.state.data["next_retry_ts"], 0)

    def test_reminder_config_defaults_and_manual_override(self):
        cfg = epic.Config()
        self.assertEqual(cfg.daily_check_time(), (18, 0))
        self.assertEqual(epic.DEFAULTS["REMINDER_ENABLED"], "1")
        self.assertEqual(epic.DEFAULTS["REMINDER_COUNT"], "3")
        self.assertEqual(epic.DEFAULTS["REMINDER_INTERVAL_MIN"], "60")
        cfg["DAILY_CHECK_TIME"] = "7:5"
        self.assertEqual(cfg.daily_check_time(), (7, 5))
        cfg["DAILY_CHECK_TIME"] = ""
        self.assertIsNone(cfg.daily_check_time())
        cfg["DAILY_CHECK_TIME"] = "25:00"
        self.assertIsNone(cfg.daily_check_time())


class DebugDumpTests(unittest.TestCase):
    class FakePage:
        def __init__(self, payload=b"\x89PNG\r\n\x1a\nfake"):
            self.payload = payload
            self.calls = []

        def screenshot(self, path):
            self.calls.append(path)
            with open(path, "wb") as fh:
                fh.write(self.payload)
            return path

    def test_dump_debug_writes_text_and_screenshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            page = self.FakePage()
            logs = []
            dbg = epic._dump_debug(
                tmp, {"offer_id": "offer-12345678", "title": "Test Game"},
                {"href": "https://store.epicgames.com/zh-CN/p/test", "readyState": "complete", "text": "页面文本 " * 2000},
                suffix="-fail", page=page, log=logs.append)
            self.assertTrue(dbg["text"].endswith("-fail.txt"))
            self.assertTrue(dbg["screenshot"].endswith("-fail.png"))
            self.assertEqual(len(page.calls), 1)
            with open(dbg["text"], encoding="utf-8") as fh:
                body = fh.read()
            self.assertIn("title: Test Game", body)
            self.assertIn("href: https://store.epicgames.com/zh-CN/p/test", body)
            self.assertLess(len(body), 9000)  # 页面文本裁剪到 8000 字符
            with open(dbg["screenshot"], "rb") as fh:
                self.assertEqual(fh.read(), b"\x89PNG\r\n\x1a\nfake")
            self.assertTrue(any("已保存失败现场" in line for line in logs))

        res = epic.make_result({"offer_id": "x", "title": "T"}, "failed", "r", "d")
        epic._attach_debug(res, {"text": "/tmp/a.txt", "screenshot": "/tmp/a.png"})
        self.assertEqual(res["debug_text"], "/tmp/a.txt")
        self.assertEqual(res["debug_screenshot"], "/tmp/a.png")
        # 没有诊断信息时不附加字段
        res2 = epic._attach_debug(epic.make_result({"offer_id": "x", "title": "T"}, "failed", "r", "d"), None)
        self.assertNotIn("debug_screenshot", res2)

    def test_dump_debug_without_page_still_saves_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            dbg = epic._dump_debug(tmp, {"offer_id": "abc", "title": "T"}, {"text": "hello"}, suffix="-login")
            self.assertTrue(os.path.isfile(dbg["text"]))
            self.assertIsNone(dbg["screenshot"])
            self.assertEqual(epic._dump_debug("", {"offer_id": "x"}, {}), {"text": None, "screenshot": None})

    def test_prune_debug_keeps_newest(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths = []
            for i in range(6):
                p = os.path.join(tmp, "f%d.txt" % i)
                with open(p, "w", encoding="utf-8") as fh:
                    fh.write(str(i))
                os.utime(p, (1000 + i, 1000 + i))
                paths.append(p)
            with open(os.path.join(tmp, "ignore.log"), "w", encoding="utf-8") as fh:
                fh.write("keep")
            epic._prune_debug(tmp, keep=2)
            left = sorted(n for n in os.listdir(tmp) if n.endswith(".txt"))
            self.assertEqual(left, ["f4.txt", "f5.txt"])
            self.assertTrue(os.path.exists(os.path.join(tmp, "ignore.log")))


class GiveawayCatalogUpdateTests(unittest.TestCase):
    """运行时赠送目录更新：镜像回退、增量合并保留原价、全失败保留本地并通知。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = epic.Config()
        self.cfg.data_dir = self.tmp.name
        self.cfg["WEBHOOK_URL"] = "http://127.0.0.1:1/hook/epic-claimer/tok"
        self.cfg["NOTIFY_COOLDOWN_HOURS"] = "12"
        self.cfg["GIVEAWAY_UPDATE_HOURS"] = "24"
        self.cfg["GIVEAWAY_UPDATE_RETRY_MIN"] = "60"
        self.state = epic.State(os.path.join(self.tmp.name, "state.json"))
        self.log = epic.Logger(None, echo=False)
        self.payloads = []
        self._orig_post = epic.post_webhook
        self._orig_runtime = dict(epic._GIVEAWAY_CATALOG_RUNTIME)
        self._orig_min = epic.GIVEAWAY_MIN_UPSTREAM_GAMES
        self._orig_resolve = epic._resolve_giveaway_price
        self._orig_cache = dict(epic._GIVEAWAY_PRICE_CACHE)
        self._orig_catalog_cache = dict(epic._GIVEAWAY_CATALOG_CACHE)

        def fake_post(cfg, payload, log, **kwargs):
            self.payloads.append(payload)
            return True

        epic.post_webhook = fake_post
        epic.GIVEAWAY_MIN_UPSTREAM_GAMES = 2
        epic._GIVEAWAY_PRICE_CACHE.clear()
        epic._resolve_giveaway_price = lambda title, timeout=10: (
            (3, 2999, "price-new", "ns-new", title) if "New" in str(title) else None
        )
        # 预置一个运行时目录：已有游戏带原价，便于验证合并时原价不会丢失
        os.makedirs(self.cfg.data_dir, exist_ok=True)
        with open(epic.giveaway_runtime_path(self.cfg.data_dir), "w", encoding="utf-8") as fh:
            json.dump({
                "version": 1, "updated_at": "2026-12-20", "currency": "USD",
                "games": [{
                    "key": "old game", "title": "Old Game", "titles": ["Old Game"],
                    "latest_date": "2026-12-17", "first_date": "2026-12-17", "dates": ["2026-12-17"],
                    "count": 1, "link": "", "epic_ids": ["old-id"], "price": 3999,
                    "currency": "USD", "price_id": "price-old", "price_namespace": "ns-old",
                }],
            }, fh)
        epic.set_giveaway_catalog_runtime_path(self.cfg.data_dir)

    def tearDown(self):
        epic.post_webhook = self._orig_post
        epic.GIVEAWAY_MIN_UPSTREAM_GAMES = self._orig_min
        epic._resolve_giveaway_price = self._orig_resolve
        epic._GIVEAWAY_PRICE_CACHE.clear()
        epic._GIVEAWAY_PRICE_CACHE.update(self._orig_cache)
        epic._GIVEAWAY_CATALOG_RUNTIME.clear()
        epic._GIVEAWAY_CATALOG_RUNTIME.update(self._orig_runtime)
        epic._GIVEAWAY_CATALOG_CACHE.clear()
        epic._GIVEAWAY_CATALOG_CACHE.update(self._orig_catalog_cache)
        self.tmp.cleanup()

    def _raw_upstream(self):
        return [
            {"gameTitle": "Old Game", "platform": "pc", "freeDate": "2026-12-24", "epicId": "old-promo"},
            {"gameTitle": "Brand New Game", "platform": "pc", "freeDate": "2026-12-31", "epicId": "new-promo"},
            {"gameTitle": "Console Only", "platform": "xbox", "freeDate": "2026-12-31", "epicId": "xbox-1"},
        ]

    def test_mirror_fallback_merges_catalog_and_keeps_prices(self):
        calls = []

        def fake_http(url, data=None, headers=None, timeout=12):
            calls.append(url)
            if url == epic.GIVEAWAY_HISTORY_URLS[0]:
                raise RuntimeError("mirror timeout")
            return self._raw_upstream()

        with mock.patch.object(epic, "_giveaway_http_json", side_effect=fake_http):
            res = epic.refresh_giveaway_catalog(self.cfg, self.log, state=self.state, now_ts=2000000000.0)
        self.assertTrue(res["ok"], res)
        self.assertEqual(calls[0], epic.GIVEAWAY_HISTORY_URLS[0])
        self.assertEqual(calls[1], epic.GIVEAWAY_HISTORY_URLS[1])
        self.assertEqual(res["source"], epic.GIVEAWAY_HISTORY_URLS[1])
        self.assertEqual(res["count"], 2)
        self.assertEqual(res["added"], 1)
        self.assertEqual(res["priced_new"], 1)
        catalog = epic.get_giveaway_catalog()
        old = next(g for g in catalog["games"] if g["title"] == "Old Game")
        new = next(g for g in catalog["games"] if g["title"] == "Brand New Game")
        self.assertEqual(old["price"], 3999)
        self.assertEqual(new["price"], 2999)
        self.assertEqual(new["price_id"], "price-new")
        self.assertEqual(new["latest_date"], "2026-12-31")
        self.assertNotIn("Console Only", [g["title"] for g in catalog["games"]])
        sync = res["sync"]
        self.assertEqual(sync["last_count"], 2)
        self.assertTrue(sync["last_success_at"])
        self.assertEqual(sync["last_error"], "")
        self.assertTrue(sync["runtime_file"])
        self.assertGreater(sync["next_check_ts"], 2000000000.0)
        self.assertEqual(self.payloads, [])

    def test_all_sources_fail_keeps_local_catalog_and_notifies_once(self):
        calls = []

        def fake_http(url, data=None, headers=None, timeout=12):
            calls.append(url)
            raise RuntimeError("network down")

        with mock.patch.object(epic, "_giveaway_http_json", side_effect=fake_http):
            res = epic.refresh_giveaway_catalog(self.cfg, self.log, state=self.state, now_ts=time.time())
            self.assertFalse(res["ok"])
            self.assertEqual(len(calls), len(epic.GIVEAWAY_HISTORY_URLS))
            self.assertTrue(res["notified"])
            self.assertEqual(res["kept_count"], 1)
            catalog = epic.get_giveaway_catalog()
            self.assertEqual([g["title"] for g in catalog["games"]], ["Old Game"])
            self.assertEqual(len(self.payloads), 1)
            p = self.payloads[0]
            self.assertEqual(p["event"], "unreachable")
            self.assertEqual(p["kind"], "giveaway_catalog")
            self.assertEqual(p["kept_count"], 1)
            self.assertIn("历史赠送目录更新失败", p["message"])
            sync = res["sync"]
            self.assertEqual(sync["consecutive_failures"], 1)
            self.assertTrue(sync["last_error"])
            self.assertGreater(sync["next_check_ts"], time.time())
            # 冷却期内再次全失败：仍保留本地目录，但不重复推送同一条告警
            res2 = epic.refresh_giveaway_catalog(self.cfg, self.log, state=self.state, now_ts=time.time())
            self.assertFalse(res2["ok"])
            self.assertFalse(res2["notified"])
            self.assertEqual(len(self.payloads), 1)
            self.assertEqual(res2["sync"]["consecutive_failures"], 2)

    def test_schedule_skips_when_not_due_or_disabled(self):
        self.cfg["GIVEAWAY_UPDATE_HOURS"] = "0"
        self.assertIsNone(epic.maybe_update_giveaway_catalog(self.cfg, self.state, self.log))
        self.cfg["GIVEAWAY_UPDATE_HOURS"] = "24"
        self.state.data["giveaway_catalog"] = {"next_check_ts": time.time() + 3600}
        self.assertIsNone(epic.maybe_update_giveaway_catalog(self.cfg, self.state, self.log))


class ImportCookiesTests(unittest.TestCase):
    def test_domain_filter(self):
        self.assertTrue(epic._cookie_domain_allowed(".epicgames.com"))
        self.assertTrue(epic._cookie_domain_allowed("store.epicgames.com"))
        self.assertTrue(epic._cookie_domain_allowed("epicgames.com"))
        self.assertTrue(epic._cookie_domain_allowed(".epicgames.dev"))
        self.assertFalse(epic._cookie_domain_allowed("evil-epicgames.com"))
        self.assertFalse(epic._cookie_domain_allowed("example.com"))
        self.assertFalse(epic._cookie_domain_allowed(""))

    def test_normalize_cookies(self):
        items = [
            {"name": "EPIC_BEARER_TOKEN", "value": "tok", "domain": ".epicgames.com", "path": "/", "secure": True, "httpOnly": True, "expires": 1893456000, "sameSite": "lax"},
            {"name": "sid", "value": "v", "domain": "store.epicgames.com", "path": "/zh-CN", "secure": False, "httpOnly": False, "sameSite": "None"},
            {"name": "evil", "value": "v", "domain": "example.com", "path": "/"},
            {"name": "", "value": "v", "domain": ".epicgames.com"},
            {"name": "noval", "domain": ".epicgames.com"},
            "bad-item",
        ]
        out, skipped = epic.normalize_import_cookies(items)
        self.assertEqual(skipped, 4)
        self.assertEqual([c["name"] for c in out], ["EPIC_BEARER_TOKEN", "sid"])
        self.assertEqual(out[0]["sameSite"], "Lax")
        self.assertEqual(out[0]["expires"], 1893456000.0)
        # sameSite=None 强制 secure
        self.assertEqual(out[1]["sameSite"], "None")
        self.assertTrue(out[1]["secure"])
        self.assertNotIn("expires", out[1])
        p0 = epic._cookie_cdp_params(out[0])
        self.assertEqual(p0["domain"], ".epicgames.com")
        self.assertNotIn("url", p0)
        p1 = epic._cookie_cdp_params(out[1])
        self.assertEqual(p1["url"], "https://store.epicgames.com/zh-CN")
        self.assertNotIn("domain", p1)
        with self.assertRaises(ValueError):
            epic.normalize_import_cookies("not-a-list")
        out2, skipped2 = epic.normalize_import_cookies([{"name": "x", "value": "y", "domain": "example.com"}])
        self.assertEqual(out2, [])
        self.assertEqual(skipped2, 1)

    def test_import_cookies_mocked_cdp(self):
        # 用假的 CDP / Page 验证清理旧 Cookie、写入、验证登录态流程，不依赖真实浏览器
        calls = []

        class FakeCDP:
            def __init__(self):
                self.closed = False
            def call(self, method, params=None, timeout=10):
                calls.append((method, params or {}))
                if method == "Network.getCookies":
                    return {"cookies": [{"name": "old", "domain": ".epicgames.com", "path": "/"}, {"name": "other", "domain": "example.com", "path": "/"}]}
                if method == "Network.setCookie":
                    return {"success": params.get("name") != "bad"}
                return {}
            def close(self):
                self.closed = True

        class FakePage:
            def __init__(self, tab, log):
                self.cdp = FakeCDP()
            def goto(self, url, timeout=30):
                return {"href": "https://www.epicgames.com/account/personal", "readyState": "complete", "text": "x" * 60, "title": "Account"}
            def snapshot(self):
                return {"href": "https://www.epicgames.com/account/personal", "readyState": "complete", "text": "x" * 60}
            def close(self):
                pass

        with tempfile.TemporaryDirectory() as tmp:
            cfg = epic.Config.load(tmp)
            orig_page, orig_new, orig_close, orig_cfg = epic.Page, epic.cdp_new_tab, epic.cdp_close_tab, epic.configure_cdp
            orig_ver = epic.cdp_version
            try:
                epic.Page = FakePage
                epic.cdp_new_tab = lambda url="about:blank": {"id": "tab-1"}
                epic.cdp_close_tab = lambda tab_id, log=None: calls.append(("close", {"id": tab_id}))
                epic.configure_cdp = lambda cfg: None
                epic.cdp_version = lambda timeout=6: {"Browser": "Fake/1.0"}
                res = epic.import_cookies(cfg, lambda *a, **k: None, [
                    {"name": "EPIC_BEARER_TOKEN", "value": "v1", "domain": ".epicgames.com", "path": "/", "secure": True, "httpOnly": True},
                    {"name": "bad", "value": "v2", "domain": ".epicgames.com", "path": "/"},
                    {"name": "skip", "value": "v3", "domain": "example.com", "path": "/"},
                ])
            finally:
                epic.Page, epic.cdp_new_tab, epic.cdp_close_tab, epic.configure_cdp, epic.cdp_version = orig_page, orig_new, orig_close, orig_cfg, orig_ver
        self.assertEqual(res["imported"], 1)
        self.assertEqual(res["failed"], 1)
        self.assertEqual(res["skipped"], 1)
        self.assertEqual(res["login_state"], "logged_in")
        methods = [m for m, _ in calls]
        self.assertIn("Network.deleteCookies", methods)
        deleted = [p for m, p in calls if m == "Network.deleteCookies"]
        self.assertEqual(deleted, [{"name": "old", "domain": ".epicgames.com", "path": "/"}])
        self.assertIn(("close", {"id": "tab-1"}), calls)


if __name__ == "__main__":
    unittest.main()