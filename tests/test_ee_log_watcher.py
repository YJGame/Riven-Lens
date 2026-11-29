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
)
from src.settings_manager import (
    DEFAULT_EE_LOG_DELAY_MS,
    UserSettings,
    load_user_settings,
    normalize_ee_log_delay_ms,
    save_user_settings,
)


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


class TestEELogWatcher(unittest.TestCase):
    def test_trigger_line_matching_and_false_positive_guards(self) -> None:
        self.assertTrue(is_relic_reward_trigger_line("123.456 Script [Info]: ProjectionRewardChoice.lua: Got rewards"))
        self.assertTrue(is_relic_reward_trigger_line("123.456 Net [Info]: Got rewards for void fissure"))
        self.assertTrue(
            is_relic_reward_trigger_line("123.456 Sys [Info]: Created /Lotus/Interface/ProjectionRewardChoice.swf")
        )
        # Teardown / unrelated lines must NOT trigger
        self.assertFalse(
            is_relic_reward_trigger_line("125.000 Sys [Info]: Unloading /Lotus/Interface/ProjectionRewardChoice.swf")
        )
        self.assertFalse(is_relic_reward_trigger_line("125.000 Sys [Info]: Destroy ProjectionRewardChoice.swf"))
        self.assertFalse(is_relic_reward_trigger_line("125.000 Game [Info]: Normal mission log line"))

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


if __name__ == "__main__":
    unittest.main()
