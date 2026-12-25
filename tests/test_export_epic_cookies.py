import importlib.util
import os
import time
import unittest


def load_export_module():
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts", "export_epic_cookies.py")
    spec = importlib.util.spec_from_file_location("export_epic_cookies", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class CdpCookieConversionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = load_export_module()

    def test_filters_domains_and_expired_and_converts_samesite(self):
        now = 1_900_000_000.0
        raw = [
            {"name": "EPIC_BEARER_TOKEN", "value": "tok", "domain": ".epicgames.com", "path": "/", "expires": now + 3600,
             "secure": True, "httpOnly": True, "sameSite": "None"},
            {"name": "host_only", "value": "v", "domain": "store.epicgames.com", "path": "/", "expires": -1,
             "secure": False, "httpOnly": False, "sameSite": "Lax"},
            {"name": "dev_cookie", "value": "d", "domain": "epicgames.dev", "path": "/", "expires": 0,
             "secure": False, "httpOnly": False, "sameSite": "Unspecified"},
            {"name": "expired", "value": "x", "domain": ".epicgames.com", "path": "/", "expires": now - 3600,
             "secure": True, "httpOnly": True, "sameSite": "Lax"},
            {"name": "other", "value": "y", "domain": ".example.com", "path": "/", "expires": now + 3600,
             "secure": True, "httpOnly": True, "sameSite": "Lax"},
            {"name": "empty", "value": "", "domain": ".epicgames.com", "path": "/", "expires": now + 3600,
             "secure": True, "httpOnly": True, "sameSite": "Lax"},
        ]
        items, stats = self.mod.cdp_cookies_to_items(raw, now=now)
        by_name = {c["name"]: c for c in items}
        self.assertEqual(stats, {"expired": 1, "failed": 0})
        self.assertEqual(set(by_name), {"EPIC_BEARER_TOKEN", "host_only", "dev_cookie"})
        self.assertEqual(by_name["EPIC_BEARER_TOKEN"]["expires"], int(now + 3600))
        self.assertEqual(by_name["EPIC_BEARER_TOKEN"]["sameSite"], "None")
        self.assertTrue(by_name["EPIC_BEARER_TOKEN"]["secure"])
        self.assertNotIn("expires", by_name["host_only"])
        self.assertEqual(by_name["host_only"]["sameSite"], "Lax")
        self.assertNotIn("sameSite", by_name["dev_cookie"])
        self.assertNotIn("expires", by_name["dev_cookie"])


if __name__ == "__main__":
    unittest.main()
