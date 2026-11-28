"""Unit tests for all dummy-proof (防呆) runtime safeguards, UI guards, and recovery paths."""

from __future__ import annotations

import os
import socket
import ssl
import tempfile
import time
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QKeyEvent
from PyQt6.QtWidgets import QApplication

from src.build_optimizer_dialog import BuildOptimizerDialog
from src.control_panel import RivenControlPanel
from src.dummy_proof import (
    SingleInstanceGuard,
    compute_contrast_ratio,
    format_friendly_network_error,
    is_readable_theme_contrast,
    is_safe_global_hotkey,
    rotate_log_if_needed,
)
from src.card_exporter import export_riven_showcase
from src.evaluator import RivenEvaluator
from src.hotkey_manager import DynamicHotkeyManager, parse_hotkey_string
from src.riven_parser import RivenParser
from src.roi_manager import ROIManager
from src.settings_manager import UserSettings, load_user_settings


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


class TestDummyProofSafeguards(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = _ensure_qapp()

    def test_single_instance_guard_blocks_duplicate_and_wakes_primary(self) -> None:
        srv_name = f"RivenLens_TestGuard_{os.getpid()}"
        g1 = SingleInstanceGuard(server_name=srv_name)
        g2 = SingleInstanceGuard(server_name=srv_name)
        woken = []
        g1.activate_requested.connect(lambda: woken.append(True))
        try:
            self.assertTrue(g1.try_acquire_or_notify())
            self.assertFalse(g2.try_acquire_or_notify())
            deadline = time.monotonic() + 1.0
            while not woken and time.monotonic() < deadline:
                self.app.processEvents()
                time.sleep(0.01)
            self.assertEqual(woken, [True])
        finally:
            g2.release()
            g1.release()

    def test_hotkey_safety_blocks_bare_gameplay_keys_allows_combos_and_fn(self) -> None:
        for unsafe_key in ("W", "A", "S", "D", "Space", "1", "E"):
            ok, msg = is_safe_global_hotkey(parse_hotkey_string(unsafe_key))
            self.assertFalse(ok, msg=f"{unsafe_key} MUST be rejected without modifier")
            self.assertIn("误触", msg)

        for safe_key in ("F8", "F9", "ESC", "Pause", "Ctrl+W", "Alt+Space", "Ctrl+Alt+D"):
            ok, _msg = is_safe_global_hotkey(parse_hotkey_string(safe_key))
            self.assertTrue(ok, msg=f"{safe_key} MUST be allowed")

        hm = DynamicHotkeyManager()
        rep = hm.apply_hotkeys("W", "F9", "ESC")
        self.assertFalse(rep.ok)
        self.assertTrue(any("误触" in e for e in rep.errors))

    def test_control_panel_admin_banner_dirty_hotkeys_contrast_guard_and_tray_tip(self) -> None:
        settings = UserSettings(tray_minimize_tip_shown=False)
        panel = RivenControlPanel(settings=settings, initial_ui_lang="zh_CN", is_admin=False)
        try:
            # Non-admin banner visible on Windows & env bar shows borderless reminder
            self.assertIn("无边框全屏", panel._lbl_env_status.text())
            self.assertIsNotNone(panel._btn_preview_overlay)
            self.assertIsNotNone(panel._btn_factory_reset)

            # Bare 'W' in HotkeyInput is rejected & feedback shown without altering value
            old_hk = panel._inp_hk_toggle.text()
            ev_w = QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_W, Qt.KeyboardModifier.NoModifier, "w")
            panel._inp_hk_toggle.keyPressEvent(ev_w)
            self.assertEqual(panel._inp_hk_toggle.text(), old_hk)
            self.assertIn("误触", panel._lbl_hk_feedback.text())

            # Valid 'F7' marks hotkeys dirty with '*' unsaved indicator, and reopening panel reverts unsaved edit!
            ev_f7 = QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_F7, Qt.KeyboardModifier.NoModifier, "")
            panel._inp_hk_toggle.keyPressEvent(ev_f7)
            self.assertEqual(panel._inp_hk_toggle.text(), "F7")
            self.assertTrue(panel._hotkeys_dirty)
            self.assertIn("*", panel._btn_apply_hk.text())
            panel.show_and_activate()
            self.assertFalse(panel._hotkeys_dirty)
            self.assertEqual(panel._inp_hk_toggle.text(), old_hk)

            # Low-contrast custom theme guard prevents invisible black-on-black text!
            panel.set_custom_color("bg", "#0A0A0A")
            panel.set_custom_color("text", "#121212")
            self.assertTrue(is_readable_theme_contrast(panel._theme_colors["bg"], panel._theme_colors["text"]))
            self.assertGreaterEqual(compute_contrast_ratio(panel._theme_colors["bg"], panel._theme_colors["text"]), 4.0)

            # First close emits first_minimize_to_tray once; second close does not repeat
            tips = []
            panel.first_minimize_to_tray.connect(lambda: tips.append(1))
            panel.close()
            panel.close()
            self.assertEqual(tips, [1])
            self.assertTrue(settings.tray_minimize_tip_shown)
        finally:
            panel.hide()
            self.app.processEvents()

    def test_corrupt_settings_backup_log_rotation_and_friendly_network_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "user_settings.json"
            p.write_text("{broken json!!!", encoding="utf-8")
            loaded = load_user_settings(p)
            self.assertEqual(loaded.hotkey_toggle_monitor, "F8")
            bak = Path(tmp) / "user_settings.json.corrupt.bak"
            self.assertTrue(bak.is_file())
            self.assertEqual(bak.read_text(encoding="utf-8"), "{broken json!!!")

            log_p = Path(tmp) / "裂罅透镜.log"
            log_p.write_bytes(b"x" * 2048)
            self.assertFalse(rotate_log_if_needed(log_p, max_bytes=4096))
            self.assertTrue(rotate_log_if_needed(log_p, max_bytes=1024))
            self.assertFalse(log_p.exists())
            self.assertTrue((Path(tmp) / "裂罅透镜.log.1").is_file())

        self.assertIn("超时", format_friendly_network_error(TimeoutError("timed out")))
        self.assertIn("域名", format_friendly_network_error(socket.gaierror("getaddrinfo failed")))
        self.assertIn("SSL", format_friendly_network_error(ssl.SSLError("certificate verify failed")))
        self.assertIn("重置", format_friendly_network_error(ConnectionResetError("WinError 10054")))
        self.assertIn("429", format_friendly_network_error(urllib.error.HTTPError("https://x", 429, "Too Many", {}, None)))

    def test_optimizer_practice_mode_no_match_search_hint_and_inline_arcane_warning(self) -> None:
        settings = UserSettings()
        dlg = BuildOptimizerDialog(settings=settings, lang="zh_CN")
        try:
            # 1. Practice Mode opens cleanly without any scanned Riven, and disables 'Riven-only' export!
            dlg.show_practice_mode("kuva_bramma")
            self.assertTrue(dlg._is_practice_mode)
            self.assertFalse(dlg._practice_bar.isHidden())
            self.assertFalse(dlg._btn_send_riven_only.isEnabled())
            self.assertEqual(dlg._current_eval.weapon_slug, "kuva_bramma")
            self.assertEqual(dlg._spin_valence_pct.value(), 60)

            # 2. Search for non-existent Mod shows muted '__NO_MATCH__' hint instead of hiding silently!
            sel0 = dlg._slot_combos[0]
            orig_id = sel0._current_id
            sel0._on_text_edited("根本不存在的modxyz")
            self.assertTrue(sel0._popup.isVisible())
            self.assertEqual(sel0._popup.count(), 1)
            self.assertEqual(sel0._popup.item(0).data(int(Qt.ItemDataRole.UserRole) + 1), "__NO_MATCH__")
            # Pressing Enter on '__NO_MATCH__' MUST NOT clear the equipped Mod!
            sel0._on_return_pressed()
            self.assertEqual(sel0._current_id, orig_id)

            # 3. Forcing Primary Blight without standalone Toxin shows prominent inline amber warning!
            r = RivenParser().parse(["托里德 Crita-satiata", "+160% 暴击几率", "+110% 多重射击", "段位 16 O 5"])
            ev = RivenEvaluator().evaluate(r)
            dlg.show_for_card(ev, r)
            self.assertFalse(dlg._is_practice_mode)
            self.assertTrue(dlg._practice_bar.isHidden())
            # Force Viral (Cold + Toxin merged -> 0 standalone Toxin) + Primary Blight
            dlg.set_slot_mod(0, "infected_clip")
            dlg.set_slot_mod(1, "primed_cryo_rounds")
            dlg.set_selected_arcane("primary_blight")
            self.assertFalse(dlg._lbl_arcane_warn.isHidden())
            self.assertIn("主要·毒侵", dlg._lbl_arcane_warn.text())
            self.assertTrue(dlg._btn_send_riven_only.isEnabled())
        finally:
            dlg.close()
            self.app.processEvents()

    def test_corrupt_roi_backup_and_desktop_export_permission_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            roi_p = Path(tmp) / "roi_profiles.json"
            roi_p.write_text("{corrupt_roi", encoding="utf-8")
            rm = ROIManager(profiles_path=roi_p)
            self.assertEqual(rm.resolutions, {})
            self.assertTrue((Path(tmp) / "roi_profiles.json.corrupt.bak").is_file())

            # Simulate Desktop PermissionError -> falls back cleanly to data/exports/
            r = RivenParser().parse(["托里德 Crita-satiata", "+160% 暴击几率", "+110% 多重射击", "段位 16 O 5"])
            ev = RivenEvaluator().evaluate(r)
            from src.overlay_ui import EvaluatedRivenCard

            card = EvaluatedRivenCard(label="单卡", riven=r, evaluation=ev)
            fallback_root = Path(tmp) / "fallback_data"
            (fallback_root / "exports").mkdir(parents=True, exist_ok=True)
            with mock.patch("src.card_exporter.resolve_desktop_dir", return_value=Path(tmp) / "locked_desktop"), \
                 mock.patch.object(Path, "mkdir", side_effect=[PermissionError("Access denied"), None]), \
                 mock.patch("src.data_updater.get_data_dir", return_value=fallback_root):
                res = export_riven_showcase(card, copy_to_clipboard=False)
                self.assertTrue(res.ok, msg=res.error)
                self.assertIsNotNone(res.path)
                self.assertEqual(res.path.parent, fallback_root / "exports")


if __name__ == "__main__":
    unittest.main()
