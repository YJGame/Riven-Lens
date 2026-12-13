"""Unit tests for strictly read-only Warframe `EE.log` Relic auto-recognition watcher."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QEventLoop, QTimer
from PyQt6.QtWidgets import QApplication

from src.control_panel import RivenControlPanel
from src.ee_log_watcher import (
    EELogRelicWatcher,
    EELogTailReader,
    inspect_ee_log_status,
    is_relic_reward_trigger_line,
    parse_whisper_line,
)
from src.settings_manager import (
    DEFAULT_EE_LOG_DELAY_MS,
    UserSettings,
    load_user_settings,
    normalize_ee_log_delay_ms,
    save_user_settings,
)


_QAPP_REF: QApplication | None = None


def _ensure_qapp() -> QApplication:
    global _QAPP_REF
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    _QAPP_REF = app
    return app


class TestEELogWatcher(unittest.TestCase):
    def test_trigger_line_matching_and_false_positive_guards(self) -> None:
        self.assertTrue(is_relic_reward_trigger_line("123.456 Script [Info]: ProjectionRewardChoice.lua: Got rewards"))
        self.assertTrue(is_relic_reward_trigger_line("123.456 Net [Info]: Got rewards for void fissure"))
        self.assertTrue(
            is_relic_reward_trigger_line("123.900 Script [Info]: ProjectionRewardChoice.lua: Pause countdown done")
        )
        # Mission entry preload, in-mission relic selector, countdown end, and teardown MUST NOT trigger
        self.assertFalse(
            is_relic_reward_trigger_line(
                "18356.248 Sys [Info]: Resloader 0x00000194AD4003E0 (/Lotus/Interface/ProjectionRewardChoice.swf) starting"
            )
        )
        self.assertFalse(
            is_relic_reward_trigger_line("123.456 Sys [Info]: Created /Lotus/Interface/ProjectionRewardChoice.swf")
        )
        self.assertFalse(
            is_relic_reward_trigger_line("10462.188 Script [Info]: ProjectionRewardChoice.lua: Selection countdown done")
        )
        self.assertFalse(
            is_relic_reward_trigger_line("10318.023 Script [Info]: ProjectionRewardChoice.lua: Relic reward screen shut down")
        )
        self.assertFalse(
            is_relic_reward_trigger_line("125.000 Sys [Info]: Unloading /Lotus/Interface/ProjectionRewardChoice.swf")
        )
        self.assertFalse(is_relic_reward_trigger_line("125.000 Sys [Info]: Destroy ProjectionRewardChoice.swf"))
        self.assertFalse(is_relic_reward_trigger_line("125.000 Game [Info]: Normal mission log line"))

    def test_whisper_line_parsing_popup_snip_and_panel_layout(self) -> None:
        import numpy as np
        from PyQt6.QtCore import QRect
        from src.companion_overlays import SnipPricePopupWindow, WhisperPopupWindow
        from src.hotkey_manager import DynamicHotkeyManager
        from src.region_calibrator import ScreenSnipOverlay
        from src.relic_prices import PrimeItemPrice, PrimePriceStore

        app = _ensure_qapp()

        # 1. Whisper EE.log parsing + system channel exclusions
        self.assertEqual(
            parse_whisper_line("1743.266 Script [Info]: ChatRedux::AddTab: Adding tab with channel name: FTennoBuyer to index 6."),
            "TennoBuyer",
        )
        self.assertEqual(
            parse_whisper_line("1744.100 Script [Info]: ChatRedux::AddTab: Adding tab with channel name: FFaker\ue000 to index 7."),
            "Faker",
        )
        self.assertIsNone(
            parse_whisper_line("10.000 Script [Info]: ChatRedux::AddTab: Adding tab with channel name: R_ZH_AS to index 1.")
        )
        self.assertIsNone(
            parse_whisper_line("10.000 Script [Info]: ChatRedux::AddTab: Adding tab with channel name: T_EN_NA to index 2.")
        )
        self.assertIsNone(
            parse_whisper_line("10.000 Script [Info]: ChatRedux::AddTab: Adding tab with channel name: C64a1b2c3d4e5f67890123456 to index 3.")
        )
        self.assertIsNone(
            parse_whisper_line("10.000 Script [Info]: ChatRedux::AddTab: Adding tab with channel name: Region to index 0.")
        )

        # 2. Whisper emits even when Relic auto-scan is disabled or silenced
        with tempfile.TemporaryDirectory() as td:
            log_file = Path(td) / "EE.log"
            log_file.write_text("0.001 Boot\n", encoding="utf-8")
            watcher = EELogRelicWatcher(log_file, poll_interval_ms=40, whisper_debounce_sec=1.0)
            whispers = []
            watcher.whisper_received.connect(lambda p, raw: whispers.append(p))
            watcher.set_whisper_enabled(True)
            watcher.silence_after_success(20.0)
            with log_file.open("a", encoding="utf-8") as fh:
                fh.write("20.000 Script [Info]: ChatRedux::AddTab: Adding tab with channel name: FMarketBuyer to index 6.\n")
            loop = QEventLoop()
            QTimer.singleShot(180, loop.quit)
            loop.exec()
            self.assertEqual(whispers, ["MarketBuyer"])
            watcher.stop()

        # 3. WhisperPopupWindow quick-copy commands
        wpop = WhisperPopupWindow(lang="zh_CN")
        wpop.show_whisper("MarketBuyer", timestamp_str="12:34:56")
        self.assertEqual(wpop.current_player, "MarketBuyer")
        wpop._copy_whisper_cmd()
        self.assertEqual(QApplication.clipboard().text(), "/w MarketBuyer ")
        wpop._copy_invite_cmd()
        self.assertEqual(QApplication.clipboard().text(), "/invite MarketBuyer")
        wpop.dismiss()

        # 4. Manual snip region crop + Prime price/Ducat matching + SnipPricePopupWindow
        dummy_frame = np.zeros((200, 300, 3), dtype=np.uint8)
        snipper = ScreenSnipOverlay(dummy_frame, lang="zh_CN")
        crop = snipper.crop_for_logical_rect(QRect(10, 10, 80, 50))
        self.assertIsNotNone(crop)
        self.assertGreater(crop.shape[0], 0)
        self.assertGreater(crop.shape[1], 0)
        snipper.close()

        with tempfile.TemporaryDirectory() as td_pp:
            store = PrimePriceStore(cache_path=Path(td_pp) / "prime_prices.json")
            store.items = [
                PrimeItemPrice("1", "glaive_prime_blueprint", "战刃 Prime 蓝图", "Glaive Prime Blueprint", 95.0, 100, 10, True),
                PrimeItemPrice("2", "wisp_prime_chassis", "Wisp Prime 机体", "Wisp Prime Chassis", 28.0, 45, 20, False),
            ]
            store._rebuild_indices()
            matches = store.match_snip_ocr([], ["战刃 Prime 蓝图", "Wisp Prime 机体"])
            self.assertEqual(len(matches), 2)
            self.assertEqual(matches[0].plat_price, 95.0)
            self.assertEqual(matches[0].ducats, 100)
            spop = SnipPricePopupWindow(lang="zh_CN")
            spop.show_results(matches, anchor_rect=QRect(100, 120, 200, 80), elapsed_ms=35.0)
            self.assertEqual(spop.item_count, 2)
            self.assertIn("123", spop._footer_lbl.text())
            self.assertIn("145", spop._footer_lbl.text())
            spop.dismiss()

        # 5. Snip hotkey dispatch + admin/preview moved inside Settings & Control tab
        hkm = DynamicHotkeyManager()
        fired = []
        hkm.snip_price_triggered.connect(fired.append)
        self.assertTrue(hkm.dispatch_action_name("snip_price", "UnitTest"))
        self.assertEqual(fired, ["UnitTest"])

        panel = RivenControlPanel(UserSettings(), initial_ui_lang="zh_CN", is_admin=False)
        self.assertIs(panel._admin_banner.parentWidget(), panel._scroll_content)
        self.assertIs(panel._env_bar.parentWidget(), panel._scroll_content)
        self.assertEqual(panel._inp_hk_snip_price.text(), "Alt+X")
        self.assertTrue(panel._chk_whisper_popup.isChecked())
        panel.close()
        app.processEvents()

    def test_tail_reader_ignores_history_reads_appends_and_handles_truncation(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            log_file = Path(td) / "EE.log"
            # Missing file -> silent empty list
            reader = EELogTailReader(log_file)
            self.assertEqual(reader.poll_new_lines(), [])

            # Historical lines before watcher enabled must be skipped
            log_file.write_text("old line: Got rewards\n", encoding="utf-8")
            reader.reset_to_end()
            self.assertEqual(reader.poll_new_lines(), [])

            # Append partial line then complete it
            with log_file.open("a", encoding="utf-8") as fh:
                fh.write("10.000 Script [Info]: Got ")
            self.assertEqual(reader.poll_new_lines(), [])
            with log_file.open("a", encoding="utf-8") as fh:
                fh.write("rewards\n")
            self.assertEqual(reader.poll_new_lines(), ["10.000 Script [Info]: Got rewards"])

            # Unchanged file -> empty list without error
            self.assertEqual(reader.poll_new_lines(), [])

            # Simulated Warframe restart (file truncated smaller than previous offset)
            log_file.write_text("0.100 Sys [Info]: Restarted\n", encoding="utf-8")
            self.assertEqual(reader.poll_new_lines(), ["0.100 Sys [Info]: Restarted"])

    def test_watcher_delay_and_cooldown_dedup(self) -> None:
        app = _ensure_qapp()
        with tempfile.TemporaryDirectory() as td:
            log_file = Path(td) / "EE.log"
            log_file.write_text("0.001 Boot\n", encoding="utf-8")

            watcher = EELogRelicWatcher(
                log_file,
                poll_interval_ms=50,
                capture_delay_ms=120,
                cooldown_sec=10.0,
            )
            self.assertFalse(watcher.is_enabled)
            self.assertFalse(watcher._poll_timer.isActive())

            hits = []
            watcher.relic_screen_triggered.connect(hits.append)
            watcher.set_enabled(True)
            self.assertTrue(watcher._poll_timer.isActive())

            # Emit BOTH canonical triggers back-to-back -> must fire only ONCE after delay
            with log_file.open("a", encoding="utf-8") as fh:
                fh.write("50.100 Sys [Info]: Created /Lotus/Interface/ProjectionRewardChoice.swf\n")
                fh.write("50.250 Script [Info]: ProjectionRewardChoice.lua: Got rewards\n")

            loop = QEventLoop()
            QTimer.singleShot(350, loop.quit)
            loop.exec()
            self.assertEqual(len(hits), 1)

            # Second trigger inside cooldown must be suppressed
            with log_file.open("a", encoding="utf-8") as fh:
                fh.write("51.000 Script [Info]: Got rewards\n")
            QTimer.singleShot(250, loop.quit)
            loop.exec()
            self.assertEqual(len(hits), 1)

            watcher.set_enabled(False)
            self.assertFalse(watcher._poll_timer.isActive())
            self.assertFalse(watcher._delay_timer.isActive())

            # Manual F9 capture cancels pending auto-trigger so duplicate scan never fires
            watcher2 = EELogRelicWatcher(log_file, poll_interval_ms=40, capture_delay_ms=200, cooldown_sec=10.0)
            hits2 = []
            watcher2.relic_screen_triggered.connect(hits2.append)
            watcher2.set_enabled(True)
            with log_file.open("a", encoding="utf-8") as fh:
                fh.write("99.000 Script [Info]: ProjectionRewardChoice.lua: Got rewards\n")
            QTimer.singleShot(80, watcher2.notify_manual_capture)
            QTimer.singleShot(320, loop.quit)
            loop.exec()
            self.assertEqual(hits2, [])
            watcher2.stop()
            app.processEvents()

    def test_settings_and_control_panel_toggle(self) -> None:
        _ensure_qapp()
        with tempfile.TemporaryDirectory() as td:
            sp = Path(td) / "user_settings.json"
            s = UserSettings()
            self.assertFalse(s.ee_log_relic_auto_enabled)  # Safe opt-in default
            s.ee_log_relic_auto_enabled = True
            save_user_settings(s, sp)
            loaded = load_user_settings(sp)
            self.assertTrue(loaded.ee_log_relic_auto_enabled)

        panel = RivenControlPanel(UserSettings(), initial_ui_lang="zh_CN")
        toggled = []
        panel.relic_auto_ee_log_changed.connect(toggled.append)
        self.assertFalse(panel._chk_relic_auto_ee_log.isChecked())
        self.assertIn("EE.log", panel._chk_relic_auto_ee_log.text())
        panel._chk_relic_auto_ee_log.setChecked(True)
        self.assertEqual(toggled, [True])

        panel.retranslate_ui("ja_JP")
        self.assertFalse(any("\u4e00" <= ch <= "\u9fff" for ch in panel._chk_relic_auto_ee_log.text()))
        panel.close()

    def test_overlay_pill_and_badge_show_manual_vs_auto(self) -> None:
        _ensure_qapp()
        from src.overlay_ui import RivenOverlayWindow
        from src.roi_manager import MODE_RELIC_REWARDS

        win = RivenOverlayWindow(lang="zh_CN")
        win.set_work_mode(MODE_RELIC_REWARDS)
        win.set_relic_auto_enabled(False)
        self.assertIn("手动抓取", win._pill_label.text())
        self.assertIn("手动抓取", win._mode_badge.text())

        win.set_relic_auto_enabled(True)
        self.assertIn("自动抓取", win._pill_label.text())
        self.assertIn("自动抓取", win._mode_badge.text())

        win.set_language("en_US")
        self.assertIn("Auto", win._pill_label.text())
        win.set_relic_auto_enabled(False)
        self.assertIn("Manual", win._pill_label.text())
        win.close()

    def test_ee_log_status_inspection_delay_and_custom_path_persistence(self) -> None:
        _ensure_qapp()
        with tempfile.TemporaryDirectory() as td:
            existing_log = Path(td) / "EE.log"
            existing_log.write_text("0.001 Sys [Info]: Warframe started\n", encoding="utf-8")
            st_ok = inspect_ee_log_status(existing_log)
            self.assertTrue(st_ok.exists)
            self.assertEqual(st_ok.path, existing_log)
            self.assertGreater(st_ok.size_bytes, 0)
            self.assertTrue(st_ok.modified_str)

            missing_log = Path(td) / "NonExistent" / "EE.log"
            st_miss = inspect_ee_log_status(missing_log)
            self.assertFalse(st_miss.exists)
            self.assertEqual(st_miss.size_bytes, 0)

            # Watcher dynamic delay + custom path setters
            watcher = EELogRelicWatcher(existing_log, capture_delay_ms=1000)
            self.assertEqual(watcher.capture_delay_ms, 1000)
            watcher.set_capture_delay_ms(600)
            self.assertEqual(watcher.capture_delay_ms, 600)
            watcher.set_log_path(missing_log)
            self.assertEqual(watcher.log_path, missing_log)
            watcher.stop()

            # UserSettings round-trip for delay, custom path, collapsed sections & alerts
            self.assertEqual(normalize_ee_log_delay_ms(600), 600)
            self.assertEqual(normalize_ee_log_delay_ms(1400), 1400)
            self.assertEqual(normalize_ee_log_delay_ms(9999), 3000)
            self.assertEqual(normalize_ee_log_delay_ms("invalid"), DEFAULT_EE_LOG_DELAY_MS)

            sp = Path(td) / "user_settings.json"
            s = UserSettings(
                ee_log_relic_auto_enabled=True,
                ee_log_capture_delay_ms=1400,
                ee_log_custom_path=str(existing_log),
                worldstate_collapsed_sections=["ov_cycles", "sec_news"],
                worldstate_alerts={
                    "enabled": True,
                    "cetus_night": True,
                    "potato_invasion": False,
                    "forma_alert": True,
                    "baro_arrived": False,
                },
            )
            save_user_settings(s, sp)
            loaded = load_user_settings(sp)
            self.assertEqual(loaded.ee_log_capture_delay_ms, 1400)
            self.assertEqual(loaded.ee_log_custom_path, str(existing_log))
            self.assertEqual(loaded.worldstate_collapsed_sections, ["ov_cycles", "sec_news"])
            self.assertTrue(loaded.worldstate_alerts["enabled"])
            self.assertTrue(loaded.worldstate_alerts["cetus_night"])
            self.assertFalse(loaded.worldstate_alerts["potato_invasion"])
            self.assertFalse(loaded.worldstate_alerts["baro_arrived"])

            # Control Panel delay combobox emits signal and has zero Simplified Chinese in ja_JP
            panel = RivenControlPanel(loaded, initial_ui_lang="zh_CN")
            delays = []
            panel.relic_auto_delay_changed.connect(delays.append)
            self.assertEqual(panel._cmb_relic_delay.currentData(), 1400)
            idx_600 = panel._cmb_relic_delay.findData(600)
            self.assertGreaterEqual(idx_600, 0)
            panel._cmb_relic_delay.setCurrentIndex(idx_600)
            self.assertEqual(delays, [600])

            panel.retranslate_ui("ja_JP")
            for i in range(panel._cmb_relic_delay.count()):
                txt = panel._cmb_relic_delay.itemText(i)
                self.assertFalse(any("\u4e00" <= ch <= "\u9fff" for ch in txt), f"ZH leak in delay option: {txt}")
            panel.close()

    def test_post_success_20s_silence_and_manual_override(self) -> None:
        app = _ensure_qapp()
        with tempfile.TemporaryDirectory() as td:
            log_file = Path(td) / "EE.log"
            log_file.write_text("0.001 Boot\n", encoding="utf-8")

            watcher = EELogRelicWatcher(
                log_file,
                poll_interval_ms=40,
                capture_delay_ms=80,
                cooldown_sec=1.0,
            )
            hits = []
            watcher.relic_screen_triggered.connect(hits.append)
            watcher.set_enabled(True)

            # Simulate auto-capture succeeding -> silence for 20s
            watcher.silence_after_success(20.0)
            self.assertTrue(watcher.is_silenced)
            self.assertGreater(watcher.silence_remaining_sec, 15.0)

            # Appended trigger lines during silence must NOT fire
            with log_file.open("a", encoding="utf-8") as fh:
                fh.write("10.000 Script [Info]: ProjectionRewardChoice.lua: Got rewards\n")
            loop = QEventLoop()
            QTimer.singleShot(220, loop.quit)
            loop.exec()
            self.assertEqual(hits, [])

            # Manual F9 capture lifts the 20s silence immediately
            watcher.notify_manual_capture()
            self.assertFalse(watcher.is_silenced)
            self.assertEqual(watcher.silence_remaining_sec, 0.0)

            # Stale line emitted during silence was drained, so it never replays retroactively
            QTimer.singleShot(150, loop.quit)
            loop.exec()
            self.assertEqual(hits, [])

            watcher.stop()
            app.processEvents()

    def test_global_font_size_applies_to_all_ui_windows(self) -> None:
        from src.evaluator import RivenEvaluator
        from src.favorite_stats_dialog import FavoriteStatsDialog
        from src.settings_manager import scale_ui_font_px
        from src.user_manual_dialog import UserManualDialog, render_user_manual_html
        from src.worldstate_tab import WorldstateAlertDialog

        _ensure_qapp()
        self.assertEqual(scale_ui_font_px(13, 13), 13)
        self.assertEqual(scale_ui_font_px(13, 18), 18)
        self.assertEqual(scale_ui_font_px(11, 18), 16)
        self.assertEqual(scale_ui_font_px(11, 10), 9)

        s = UserSettings(overlay_font_size=18)
        panel = RivenControlPanel(s, initial_ui_lang="zh_CN")
        panel._worldstate_tab._auto_fetch = False
        self.assertIn("font-size: 18px;", panel.styleSheet())
        self.assertEqual(panel._header_title.font().pixelSize(), 21)
        self.assertIn("font-size: 17px;", panel._worldstate_tab.styleSheet())

        # Live font size change updates panel + worldstate tab dynamically
        panel.set_font_size(11)
        panel._header_title.ensurePolished()
        self.assertIn("font-size: 11px;", panel.styleSheet())
        self.assertIn("font-size: 14px;", panel._header_title.styleSheet())
        self.assertEqual(panel._header_title.font().pixelSize(), 14)
        self.assertIn("font-size: 10px;", panel._worldstate_tab.styleSheet())
        panel.close()

        # UserManualDialog scales CSS & HTML body/headings
        manual = UserManualDialog(s, lang="zh_CN")
        self.assertIn("font-size: 18px;", manual.styleSheet())
        self.assertEqual(manual._lbl_title.font().pixelSize(), 22)
        html_doc = render_user_manual_html(lang="zh_CN", theme_colors=s.theme_colors, font_px=18)
        self.assertIn("font-size: 18px;", html_doc)
        self.assertIn("font-size: 19px;", html_doc)
        manual.set_font_size(12)
        self.assertIn("font-size: 12px;", manual.styleSheet())
        manual.close()

        # FavoriteStatsDialog scales stylesheet & title fonts
        ev = RivenEvaluator()
        fav_dlg = FavoriteStatsDialog(evaluator=ev, settings=s, lang="zh_CN")
        self.assertIn("font-size: 18px;", fav_dlg.styleSheet())
        self.assertEqual(fav_dlg._lbl_title.font().pixelSize(), 21)
        fav_dlg.set_font_size(12)
        self.assertIn("font-size: 12px;", fav_dlg.styleSheet())
        fav_dlg.close()

        # WorldstateAlertDialog honors global font_px
        al_dlg = WorldstateAlertDialog({"enabled": False}, lang="zh_CN", font_px=18)
        self.assertIn("font-size: 17px;", al_dlg.styleSheet())
        al_dlg.close()

    def test_snip_price_under_text_badges_and_persistent_esc_close(self) -> None:
        from PyQt6.QtCore import QRect
        from src.companion_overlays import SnipPricePopupWindow
        from src.relic_prices import PrimeItemPrice, PrimePriceStore

        _ensure_qapp()
        with tempfile.TemporaryDirectory() as td:
            store = PrimePriceStore(cache_path=Path(td) / "prime_prices.json")
            store.items = [
                PrimeItemPrice(
                    item_id="1",
                    slug="rhino_prime_blueprint",
                    en_name="Rhino Prime Blueprint",
                    zh_name="Rhino Prime 蓝图",
                    plat_price=45.0,
                    ducats=45,
                    vaulted=True,
                ),
                PrimeItemPrice(
                    item_id="2",
                    slug="wisp_prime_chassis_blueprint",
                    en_name="Wisp Prime Chassis Blueprint",
                    zh_name="Wisp Prime 机体蓝图",
                    plat_price=18.0,
                    ducats=100,
                    vaulted=False,
                ),
            ]
            store._rebuild_indices()

            # Simulate a 2-column warehouse grid screenshot (600x300)
            boxes = [
                {"text": "Rhino Prime 蓝图", "bbox": [[30, 120], [220, 120], [220, 145], [30, 145]]},
                {"text": "Wisp Prime 机体蓝图", "bbox": [[330, 120], [540, 120], [540, 145], [330, 145]]},
            ]
            lines = ["Rhino Prime 蓝图", "Wisp Prime 机体蓝图"]
            matches = store.match_snip_ocr(boxes, lines, image_width=600, image_height=300)
            self.assertEqual(len(matches), 2)
            for m in matches:
                self.assertIsNotNone(m.box_norm_rect)
                x0_r, y0_r, x1_r, y1_r = m.box_norm_rect
                self.assertGreater(x1_r, x0_r)
                self.assertGreater(y1_r, y0_r)

            # SnipPricePopupWindow places compact Plat+Ducat badges underneath each text box
            # and has NO auto-hide timer (stays open until ESC / hide_popup())
            popup = SnipPricePopupWindow(lang="zh_CN")
            anchor = QRect(100, 100, 600, 300)
            popup.show_results(matches, anchor_rect=anchor, elapsed_ms=35.0)
            self.assertTrue(popup.isVisible())
            # 1 top ESC-hint pill + 2 per-item price badges
            self.assertEqual(len(popup._badge_widgets), 3)
            self.assertFalse(hasattr(popup, "_auto_hide_timer"))
            # Each price badge must sit below the text bottom (global y1 = 100 + 145 = 245)
            from PyQt6.QtWidgets import QLabel as _QLabel

            all_badge_txts = []
            for badge in popup._badge_widgets[1:]:
                global_top = popup.geometry().top() + badge.geometry().top()
                self.assertGreaterEqual(global_top, 240)
                badge_txt = " ".join(lbl.text() for lbl in badge.findChildren(_QLabel))
                all_badge_txts.append(badge_txt)
            joined_badges = " ".join(all_badge_txts)
            self.assertIn("45", joined_badges)
            self.assertIn("18", joined_badges)
            self.assertIn("100", joined_badges)
            popup.dismiss()
            self.assertFalse(popup.isVisible())
            popup.close()

    def test_snip_multi_prime_box_presplit_and_single_cjk_wrap_recovery(self) -> None:
        from src.relic_prices import PrimeItemPrice, PrimePriceStore

        with tempfile.TemporaryDirectory() as tmp:
            store = PrimePriceStore(cache_path=Path(tmp) / "prime_prices.json")
            store.load_records_in_memory(
                [
                    PrimeItemPrice(
                        item_id="z1",
                        slug="zephyr_prime_blueprint",
                        zh_name="Zephyr Prime 蓝图",
                        en_name="Zephyr Prime Blueprint",
                        plat_price=43.0,
                        ducats=100,
                        vaulted=True,
                    ),
                    PrimeItemPrice(
                        item_id="z2",
                        slug="zephyr_prime_neuroptics_blueprint",
                        zh_name="Zephyr Prime 头部神经光元 蓝图",
                        en_name="Zephyr Prime Neuroptics Blueprint",
                        plat_price=8.0,
                        ducats=15,
                        vaulted=True,
                    ),
                ]
            )
            # Simulate RapidOCR gluing two adjacent cards into one wide box + single-char '图' wrap
            boxes = [
                {"text": "Zephyr Prime 蓝·Zephyr Prime头", "bbox": [[919, 217], [1469, 217], [1469, 259], [919, 259]]},
                {"text": "图", "bbox": [[1043, 253], [1079, 253], [1079, 281], [1043, 281]]},
                {"text": "部神经光元蓝图", "bbox": [[1230, 250], [1464, 250], [1464, 283], [1230, 283]]},
            ]
            matches = store.match_snip_ocr(boxes, [], image_width=1800, image_height=960)
            self.assertEqual(len(matches), 2)
            names = [m.matched_zh for m in matches]
            self.assertEqual(names, ["Zephyr Prime 蓝图", "Zephyr Prime 头部神经光元 蓝图"])
            # Both share the same aligned row bottom below the wrapped '图' / '部神经光元蓝图'
            self.assertAlmostEqual(matches[0].box_norm_rect[3], matches[1].box_norm_rect[3], places=3)

    def test_snip_wrapped_prime_prefix_line_and_orphan_guard(self) -> None:
        from src.relic_prices import PrimeItemPrice, PrimePriceStore

        with tempfile.TemporaryDirectory() as tmp:
            store = PrimePriceStore(cache_path=Path(tmp) / "prime_prices.json")
            store.load_records_in_memory(
                [
                    PrimeItemPrice(
                        item_id="b1",
                        slug="ballistica_prime_upper_limb",
                        zh_name="布里斯提卡 Prime 上弓臂",
                        en_name="Ballistica Prime Upper Limb",
                        plat_price=13.3,
                        ducats=45,
                        vaulted=True,
                    ),
                    PrimeItemPrice(
                        item_id="b2",
                        slug="ballistica_prime_lower_limb",
                        zh_name="布里斯提卡 Prime 下弓臂",
                        en_name="Ballistica Prime Lower Limb",
                        plat_price=9.7,
                        ducats=15,
                        vaulted=True,
                    ),
                    PrimeItemPrice(
                        item_id="b3",
                        slug="ballistica_prime_string",
                        zh_name="布里斯提卡 Prime 弓弦",
                        en_name="Ballistica Prime String",
                        plat_price=21.8,
                        ducats=45,
                        vaulted=True,
                    ),
                    PrimeItemPrice(
                        item_id="b4",
                        slug="ballistica_prime_receiver",
                        zh_name="布里斯提卡 Prime 枪机",
                        en_name="Ballistica Prime Receiver",
                        plat_price=8.8,
                        ducats=45,
                        vaulted=True,
                    ),
                    PrimeItemPrice(
                        item_id="c1",
                        slug="cernos_prime_upper_limb",
                        zh_name="西诺斯 Prime 上弓臂",
                        en_name="Cernos Prime Upper Limb",
                        plat_price=9.1,
                        ducats=15,
                        vaulted=False,
                    ),
                    PrimeItemPrice(
                        item_id="k1",
                        slug="corvas_prime_receiver",
                        zh_name="黑鸦 Prime 枪机",
                        en_name="Corvas Prime Receiver",
                        plat_price=8.8,
                        ducats=15,
                        vaulted=True,
                    ),
                ]
            )
            # Orphaned part fragments without weapon name prefix must NEVER hallucinate another weapon
            self.assertFalse(store.lookup_single("Prime 上弓臂").is_matched)
            self.assertFalse(store.lookup_single("Prime 枪机").is_matched)

            # Long weapon names wrap BEFORE "Prime": line 1 = "布里斯提卡", line 2 = "Prime <Part>"
            boxes = [
                {"text": "布里斯提卡", "bbox": [[164, 368], [451, 368], [451, 425], [164, 425]]},
                {"text": "Prime 上弓臂", "bbox": [[134, 421], [476, 421], [476, 479], [134, 479]]},
                {"text": "布里斯提卡", "bbox": [[681, 368], [969, 368], [969, 425], [681, 425]]},
                {"text": "Prime 下弓臂", "bbox": [[655, 421], [995, 421], [995, 479], [655, 479]]},
                {"text": "布里斯提卡", "bbox": [[1201, 370], [1490, 370], [1490, 424], [1201, 424]]},
                {"text": "Prime 弓弦", "bbox": [[1203, 422], [1490, 422], [1490, 479], [1203, 479]]},
                {"text": "布里斯提卡", "bbox": [[1721, 368], [2006, 368], [2006, 424], [1721, 424]]},
                {"text": "Prime 枪机", "bbox": [[1720, 422], [2006, 422], [2006, 478], [1720, 478]]},
            ]
            matches = store.match_snip_ocr(boxes, [], image_width=2200, image_height=700)
            self.assertEqual(len(matches), 4)
            self.assertEqual(
                [m.matched_zh for m in matches],
                [
                    "布里斯提卡 Prime 上弓臂",
                    "布里斯提卡 Prime 下弓臂",
                    "布里斯提卡 Prime 弓弦",
                    "布里斯提卡 Prime 枪机",
                ],
            )
            self.assertTrue(all(m.is_vaulted for m in matches))
            self.assertEqual([m.ducats for m in matches], [45, 15, 45, 45])

    def test_tail_reader_large_backlog_and_split_utf8_char(self) -> None:
        from src.ee_log_watcher import EELogTailReader, MAX_READ_CHUNK_BYTES

        with tempfile.TemporaryDirectory() as tmp:
            log_file = Path(tmp) / "EE.log"
            log_file.write_bytes(b"initial\n")
            reader = EELogTailReader(log_file)
            reader.reset_to_end()

            # Place a 3-byte UTF-8 Chinese character ("密") right across the MAX_READ_CHUNK_BYTES boundary
            # so chunk 1 ends mid-character and chunk 2 completes it, with >256KB total appended at once.
            pad_len = MAX_READ_CHUNK_BYTES - 1
            payload = (b"A" * pad_len) + "密语测试\n".encode("utf-8") + b"tail_after_256kb\n"
            with log_file.open("ab") as fh:
                fh.write(payload)

            # First poll reads first 256KB; second poll must drain the unread backlog without waiting for new writes!
            lines1 = reader.poll_new_lines()
            lines2 = reader.poll_new_lines()
            all_lines = lines1 + lines2
            self.assertTrue(any("密语测试" in ln and "\ufffd" not in ln for ln in all_lines), f"Corrupted UTF-8: {all_lines}")
            self.assertIn("tail_after_256kb", all_lines)
            # Once fully drained, next poll returns empty
            self.assertEqual(reader.poll_new_lines(), [])
            reader.close()

    def test_persistent_handle_direct_read_100ms_poll_and_recreation_reconnect(self) -> None:
        from unittest.mock import patch
        from src.ee_log_watcher import DEFAULT_POLL_INTERVAL_MS, EELogTailReader

        self.assertEqual(DEFAULT_POLL_INTERVAL_MS, 100)

        with tempfile.TemporaryDirectory() as tmp:
            log_file = Path(tmp) / "EE.log"
            log_file.write_bytes(b"0.001 Boot\n")

            reader = EELogTailReader(log_file, rotation_check_interval_sec=0.0)
            try:
                reader.reset_to_end()
                self.assertIsNotNone(reader._fh)

                # 1. Hot-path incremental append must read directly via persistent handle WITHOUT calling Path.stat()
                with log_file.open("ab") as writer:
                    writer.write("12.345 Sys [Info]: Received whisper from TennoFast: hi\n".encode("utf-8"))
                    writer.flush()
                    with patch.object(Path, "stat", side_effect=AssertionError("hot path must not gate on Path.stat()")):
                        lines = reader.poll_new_lines()
                self.assertEqual(lines, ["12.345 Sys [Info]: Received whisper from TennoFast: hi"])
                self.assertFalse(reader.last_poll_was_reset)

                # 2. In-place truncation (Warframe restart) -> immediately resets & reads from byte 0
                log_file.write_bytes("0.100 Sys [Info]: Restarted after truncate\n".encode("utf-8"))
                lines_trunc = reader.poll_new_lines()
                self.assertTrue(reader.last_poll_was_reset)
                self.assertEqual(lines_trunc, ["0.100 Sys [Info]: Restarted after truncate"])

                # 3. File rotated/recreated with a brand-new inode while handle is open (even if larger than previous offset)
                old_id = reader._file_id
                rotated_old = Path(tmp) / "EE.old.log"
                os.rename(log_file, rotated_old)
                log_file.write_bytes(
                    b"0.001 Sys [Info]: Freshly recreated log with more bytes than previous offset\n"
                )
                lines_recreated = reader.poll_new_lines()
                self.assertTrue(reader.last_poll_was_reset)
                self.assertEqual(
                    lines_recreated,
                    ["0.001 Sys [Info]: Freshly recreated log with more bytes than previous offset"],
                )
                if old_id is not None and reader._file_id is not None:
                    self.assertNotEqual(reader._file_id, old_id)
            finally:
                reader.close()
                self.assertIsNone(reader._fh)

    def test_stale_ntfs_path_stat_size_never_resets_reader_or_cancels_relic_trigger(self) -> None:
        from types import SimpleNamespace
        from unittest.mock import patch
        from src.ee_log_watcher import EELogRelicWatcher

        app = _ensure_qapp()
        with tempfile.TemporaryDirectory() as tmp:
            log_file = Path(tmp) / "EE.log"
            log_file.write_bytes(b"0.001 Sys [Info]: Boot\n")

            watcher = EELogRelicWatcher(
                log_file,
                poll_interval_ms=30,
                capture_delay_ms=120,
                cooldown_sec=1.0,
            )
            watcher._reader._rotation_check_interval_sec = 0.0
            hits = []
            restarts = []
            watcher.relic_screen_triggered.connect(hits.append)
            watcher.game_restarted.connect(restarts.append)
            watcher.set_enabled(True)

            # Simulate Windows NTFS lagging directory-entry `Path.stat().st_size` (smaller than true EOF!)
            real_st = log_file.stat()
            stale_st = SimpleNamespace(
                st_dev=real_st.st_dev,
                st_ino=real_st.st_ino,
                st_size=10,  # Stale NTFS metadata much smaller than current offset
            )
            try:
                with patch.object(Path, "stat", return_value=stale_st):
                    with log_file.open("ab") as writer:
                        writer.write(b"18384.445 Script [Info]: ProjectionRewardChoice.lua: Got rewards\n")
                        writer.flush()
                    loop = QEventLoop()
                    QTimer.singleShot(280, loop.quit)
                    loop.exec()
                self.assertEqual(restarts, [])
                self.assertEqual(len(hits), 1)
                self.assertIn("Got rewards", hits[0])
            finally:
                watcher.stop()
                app.processEvents()

    def test_snip_popup_dynamic_hide_hotkey_banner(self) -> None:
        from types import SimpleNamespace
        from PyQt6.QtCore import QRect
        from PyQt6.QtWidgets import QApplication, QLabel

        from src.companion_overlays import SnipPricePopupWindow
        from src.user_manual_dialog import render_user_manual_html

        app = QApplication.instance() or QApplication([])
        _ = app

        def _banner_text(win: SnipPricePopupWindow) -> str:
            self.assertGreaterEqual(len(win.badge_widgets), 1)
            return " ".join(lbl.text() for lbl in win.badge_widgets[0].findChildren(QLabel))

        sample = SimpleNamespace(
            plat_price=50.0,
            ducats=100,
            is_forma=False,
            is_vaulted=False,
            recommend_rank=1,
            display_name="Wisp Prime 蓝图",
            box_norm_rect=(0.1, 0.1, 0.4, 0.3),
        )
        anchor = QRect(100, 100, 500, 260)

        popup = SnipPricePopupWindow(lang="zh_CN")
        try:
            # 1. Default hide hotkey -> ESC
            popup.show_results([sample], anchor_rect=anchor, elapsed_ms=12.0)
            txt_default = _banner_text(popup)
            self.assertIn("按 ESC 关闭", txt_default)

            # 2. Live update to F10 -> banner re-renders dynamically without residual ESC
            popup.set_hide_hotkey("F10")
            txt_f10 = _banner_text(popup)
            self.assertIn("按 F10 关闭", txt_f10)
            self.assertNotIn("ESC", txt_f10)

            # 3. Live update to combo key (lowercase input normalized to uppercase)
            popup.set_hide_hotkey("ctrl+q")
            txt_combo = _banner_text(popup)
            self.assertIn("按 CTRL+Q 关闭", txt_combo)
            self.assertNotIn("ESC", txt_combo)

            # 4. Empty match & error banners also use dynamic hide hotkey
            popup.show_results([], anchor_rect=anchor)
            txt_empty = _banner_text(popup)
            self.assertIn("按 CTRL+Q 关闭", txt_empty)
            self.assertNotIn("ESC", txt_empty)

            popup.show_error("OCR 失败", anchor_rect=anchor)
            txt_err = _banner_text(popup)
            self.assertIn("CTRL+Q", txt_err)
            self.assertNotIn("ESC", txt_err)

            # 5. English UI mode
            popup.set_language("en_US")
            popup.show_results([sample], anchor_rect=anchor)
            txt_en = _banner_text(popup)
            self.assertIn("Press CTRL+Q to close", txt_en)
            self.assertNotIn("ESC", txt_en)

            # 6. Empty hotkey falls back to ESC
            popup.set_hide_hotkey("")
            self.assertEqual(popup.hide_hotkey, "ESC")
            self.assertIn("Press ESC to close", _banner_text(popup))

            # 7. User manual HTML reflects custom hide hotkey rather than hardcoded ESC
            html_zh = render_user_manual_html(lang="zh_CN", theme_colors={}, hotkey_hide="F10")
            self.assertIn('<span class="kbd">F10</span> 关闭', html_zh)
            self.assertNotIn('<span class="kbd">ESC</span> 关闭', html_zh)
        finally:
            popup.dismiss()
            popup.close()


if __name__ == "__main__":
    unittest.main()
