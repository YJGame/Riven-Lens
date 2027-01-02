"""Unit tests for src/webhook_notifier.py (100% mocked HTTP, zero live network calls)."""

from __future__ import annotations

import json
import os
import threading
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from src.settings_manager import UserSettings
from src.webhook_notifier import (
    WebhookNotifier,
    build_webhook_request,
    mask_webhook_url,
)


class TestWebhookRequestBuilders(unittest.TestCase):
    def test_bark_payload_and_url_normalization(self) -> None:
        url, data, headers = build_webhook_request(
            "bark", "https://api.day.app/DUMMY_KEY/", "仲裁提醒", "塞德娜 防御"
        )
        self.assertEqual(url, "https://api.day.app/DUMMY_KEY")
        self.assertIn("application/json", headers["Content-Type"])
        body = json.loads(data.decode("utf-8"))
        self.assertEqual(body["title"], "仲裁提醒")
        self.assertEqual(body["body"], "塞德娜 防御")

        # Raw key shorthand
        url2, _, _ = build_webhook_request("bark", "RAW_KEY_123", "T", "B")
        self.assertEqual(url2, "https://api.day.app/RAW_KEY_123")

        # Domain without scheme auto-prepends https://
        url3, _, _ = build_webhook_request("bark", "api.day.app/MY_KEY/", "T", "B")
        self.assertEqual(url3, "https://api.day.app/MY_KEY")
        url4, _, _ = build_webhook_request("bark", "bark.example.com/KEY", "T", "B")
        self.assertEqual(url4, "https://bark.example.com/KEY")

    def test_ntfy_headers_and_utf8_title(self) -> None:
        url, data, headers = build_webhook_request(
            "ntfy", "https://ntfy.sh/riven-test-topic", "高价值警报", "奥罗金催化剂"
        )
        self.assertEqual(url, "https://ntfy.sh/riven-test-topic")
        self.assertEqual(data.decode("utf-8"), "奥罗金催化剂")
        # Header must be latin-1 encodable (RFC 2047 encoded for CJK)
        headers["Title"].encode("latin-1")

        # Domain without scheme auto-prepends https:// (e.g. ntfy.sh/WF_Lens)
        url2, _, _ = build_webhook_request("ntfy", "ntfy.sh/WF_Lens", "T", "B")
        self.assertEqual(url2, "https://ntfy.sh/WF_Lens")
        url3, _, _ = build_webhook_request("ntfy", "WF_Lens", "T", "B")
        self.assertEqual(url3, "https://ntfy.sh/WF_Lens")

    def test_serverchan_key_and_full_url(self) -> None:
        url1, data1, _ = build_webhook_request("serverchan", "SCT_FAKE_KEY", "标题", "正文")
        self.assertEqual(url1, "https://sctapi.ftqq.com/SCT_FAKE_KEY.send")
        p1 = json.loads(data1.decode("utf-8"))
        self.assertEqual(p1, {"title": "标题", "desp": "正文"})

        url2, _, _ = build_webhook_request(
            "serverchan", "https://sctapi.ftqq.com/SCT_FAKE_KEY.send", "T", "B"
        )
        self.assertEqual(url2, "https://sctapi.ftqq.com/SCT_FAKE_KEY.send")

    def test_pushplus_token_payload(self) -> None:
        url, data, _ = build_webhook_request("pushplus", "PP_FAKE_TOKEN", "标题", "内容")
        self.assertEqual(url, "https://www.pushplus.plus/send")
        p = json.loads(data.decode("utf-8"))
        self.assertEqual(p["token"], "PP_FAKE_TOKEN")
        self.assertEqual(p["title"], "标题")
        self.assertEqual(p["content"], "内容")

    def test_custom_json_auto_detection(self) -> None:
        # Discord
        _, d_discord, _ = build_webhook_request(
            "custom_json", "https://discord.com/api/webhooks/123/abc", "Alert", "Catalyst"
        )
        self.assertEqual(json.loads(d_discord.decode("utf-8")), {"content": "**Alert**\nCatalyst"})

        # Feishu
        _, d_feishu, _ = build_webhook_request(
            "custom_json", "https://open.feishu.cn/open-apis/bot/v2/hook/xyz", "Alert", "Catalyst"
        )
        self.assertEqual(
            json.loads(d_feishu.decode("utf-8")),
            {"msg_type": "text", "content": {"text": "Alert\nCatalyst"}},
        )

        # DingTalk
        _, d_ding, _ = build_webhook_request(
            "custom_json", "https://oapi.dingtalk.com/robot/send?access_token=abc", "Alert", "Catalyst"
        )
        self.assertEqual(
            json.loads(d_ding.decode("utf-8")),
            {"msgtype": "text", "text": {"content": "Alert\nCatalyst"}},
        )

        # WeCom
        _, d_wecom, _ = build_webhook_request(
            "custom_json", "https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=abc", "Alert", "Catalyst"
        )
        self.assertEqual(
            json.loads(d_wecom.decode("utf-8")),
            {"msgtype": "text", "text": {"content": "Alert\nCatalyst"}},
        )

        # Generic fallback
        _, d_gen, _ = build_webhook_request(
            "custom_json", "https://example.invalid/hook", "Alert", "Catalyst"
        )
        p_gen = json.loads(d_gen.decode("utf-8"))
        self.assertEqual(p_gen["title"], "Alert")
        self.assertEqual(p_gen["body"], "Catalyst")
        self.assertEqual(p_gen["text"], "Alert\nCatalyst")

    def test_mask_webhook_url_redacts_secrets(self) -> None:
        masked = mask_webhook_url("https://api.day.app/MY_SUPER_SECRET_KEY")
        self.assertNotIn("MY_SUPER_SECRET_KEY", masked)
        self.assertIn("api.day.app", masked)

        masked_q = mask_webhook_url("https://oapi.dingtalk.com/robot/send?access_token=SECRET123")
        self.assertNotIn("SECRET123", masked_q)


class TestWebhookDispatchAndSettings(unittest.TestCase):
    def test_dedup_cooldown_and_category_filters(self) -> None:
        now_box = [1000.0]
        sent = []
        ev = threading.Event()

        def fake_sender(url: str, data: bytes, headers: dict, timeout_s: float):
            sent.append((url, data, headers, timeout_s))
            ev.set()
            return 200, ""

        notifier = WebhookNotifier(http_sender=fake_sender, clock=lambda: now_box[0])
        s = UserSettings(
            webhook_enabled=True,
            webhook_provider="ntfy",
            webhook_url="https://ntfy.sh/test-topic",
            webhook_notify_worldstate=True,
            webhook_notify_arbitration=True,
            webhook_notify_wishlist=False,
            webhook_notify_market=False,
        )

        # Category filtering
        self.assertTrue(notifier.should_notify(s, "worldstate"))
        self.assertTrue(notifier.should_notify(s, "alert"))
        self.assertTrue(notifier.should_notify(s, "arbitration"))
        self.assertFalse(notifier.should_notify(s, "wishlist"))
        self.assertFalse(notifier.should_notify(s, "market_alert"))
        # Default settings: whisper push is disabled by default; party / info never push
        self.assertFalse(s.webhook_notify_whisper)
        self.assertFalse(notifier.should_notify(s, "whisper"))
        self.assertFalse(notifier.should_notify(s, "party"))
        self.assertFalse(notifier.should_notify(s, "info"))

        # First send succeeds
        ev.clear()
        self.assertTrue(notifier.send_if_enabled(s, "Alert", "Catalyst", category="worldstate", dedup_key="k1", cooldown_s=300))
        self.assertTrue(ev.wait(timeout=2.0))
        self.assertEqual(len(sent), 1)

        # Duplicate within cooldown is suppressed
        self.assertFalse(notifier.send_if_enabled(s, "Alert", "Catalyst", category="worldstate", dedup_key="k1", cooldown_s=300))

        # After cooldown expires, sends again
        now_box[0] += 301.0
        ev.clear()
        self.assertTrue(notifier.send_if_enabled(s, "Alert", "Catalyst", category="worldstate", dedup_key="k1", cooldown_s=300))
        self.assertTrue(ev.wait(timeout=2.0))
        self.assertEqual(len(sent), 2)

    def test_whisper_push_default_off_enabled_and_45s_cooldown(self) -> None:
        now_box = [2000.0]
        sent = []
        ev = threading.Event()

        def fake_sender(url: str, data: bytes, headers: dict, timeout_s: float):
            sent.append((url, data, headers, timeout_s))
            ev.set()
            return 200, ""

        notifier = WebhookNotifier(http_sender=fake_sender, clock=lambda: now_box[0])
        s = UserSettings(
            webhook_enabled=True,
            webhook_provider="bark",
            webhook_url="https://api.day.app/WHISPER_TEST_KEY",
        )
        # Default is OFF
        self.assertFalse(s.webhook_notify_whisper)
        self.assertFalse(notifier.should_notify(s, "whisper"))
        self.assertFalse(
            notifier.send_if_enabled(
                s,
                "Warframe 私聊 · BuyerTenno",
                "BuyerTenno 发来私聊，请回到游戏查看",
                category="whisper",
                dedup_key="whisper:buyertenno",
                cooldown_s=45.0,
            )
        )

        # Turn ON: sends player name only
        s.webhook_notify_whisper = True
        self.assertTrue(notifier.should_notify(s, "whisper"))
        ev.clear()
        self.assertTrue(
            notifier.send_if_enabled(
                s,
                "Warframe 私聊 · BuyerTenno",
                "BuyerTenno 发来私聊，请回到游戏查看",
                category="whisper",
                dedup_key="whisper:buyertenno",
                cooldown_s=45.0,
            )
        )
        self.assertTrue(ev.wait(timeout=2.0))
        self.assertEqual(len(sent), 1)
        payload = json.loads(sent[0][1].decode("utf-8"))
        self.assertEqual(payload["title"], "Warframe 私聊 · BuyerTenno")
        self.assertEqual(payload["body"], "BuyerTenno 发来私聊，请回到游戏查看")

        # Same player within 45s cooldown is suppressed
        now_box[0] += 30.0
        self.assertFalse(
            notifier.send_if_enabled(
                s,
                "Warframe 私聊 · BuyerTenno",
                "BuyerTenno 发来私聊，请回到游戏查看",
                category="whisper",
                dedup_key="whisper:buyertenno",
                cooldown_s=45.0,
            )
        )

        # Different player is NOT blocked by first player's cooldown
        ev.clear()
        self.assertTrue(
            notifier.send_if_enabled(
                s,
                "Warframe 私聊 · AnotherBuyer",
                "AnotherBuyer 发来私聊，请回到游戏查看",
                category="whisper",
                dedup_key="whisper:anotherbuyer",
                cooldown_s=45.0,
            )
        )
        self.assertTrue(ev.wait(timeout=2.0))
        self.assertEqual(len(sent), 2)

        # Same player after 45s cooldown expires sends again
        now_box[0] += 16.0
        ev.clear()
        self.assertTrue(
            notifier.send_if_enabled(
                s,
                "Warframe 私聊 · BuyerTenno",
                "BuyerTenno 发来私聊，请回到游戏查看",
                category="whisper",
                dedup_key="whisper:buyertenno",
                cooldown_s=45.0,
            )
        )
        self.assertTrue(ev.wait(timeout=2.0))
        self.assertEqual(len(sent), 3)

    def test_settings_roundtrip_and_control_panel_widget(self) -> None:
        s = UserSettings(
            webhook_enabled=True,
            webhook_provider="bark",
            webhook_url="https://api.day.app/TEST_KEY",
            webhook_notify_worldstate=True,
            webhook_notify_arbitration=False,
            webhook_notify_wishlist=True,
            webhook_notify_market=True,
            webhook_notify_whisper=True,
        )
        rt = UserSettings.from_dict(s.to_dict())
        self.assertTrue(rt.webhook_enabled)
        self.assertEqual(rt.webhook_provider, "bark")
        self.assertEqual(rt.webhook_url, "https://api.day.app/TEST_KEY")
        self.assertTrue(rt.webhook_notify_worldstate)
        self.assertFalse(rt.webhook_notify_arbitration)
        self.assertTrue(rt.webhook_notify_wishlist)
        self.assertTrue(rt.webhook_notify_market)
        self.assertTrue(rt.webhook_notify_whisper)

        from PyQt6.QtCore import Qt
        from PyQt6.QtWidgets import QApplication, QLineEdit
        from src.control_panel import RivenControlPanel

        app = QApplication.instance() or QApplication([])
        panel = RivenControlPanel(rt)
        try:
            self.assertTrue(hasattr(panel, "_webhook_panel"))
            self.assertEqual(panel._webhook_panel._inp_url.echoMode(), QLineEdit.EchoMode.PasswordEchoOnEdit)
            self.assertEqual(panel._btn_toggle_webhook.focusPolicy(), Qt.FocusPolicy.NoFocus)
            self.assertEqual(panel._webhook_panel._btn_test.focusPolicy(), Qt.FocusPolicy.NoFocus)
            self.assertEqual(panel._webhook_panel._chk_whisper.focusPolicy(), Qt.FocusPolicy.NoFocus)
            self.assertTrue(panel._webhook_panel._chk_whisper.isChecked())
            panel._webhook_panel.retranslate("en_US")
            self.assertIn("Test", panel._webhook_panel._btn_test.text())
            self.assertIn("Whispers", panel._webhook_panel._chk_whisper.text())
            app.processEvents()
        finally:
            panel.shutdown()
            panel.close()


if __name__ == "__main__":
    unittest.main()
