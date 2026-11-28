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

    def test_drag_button_inverted_styles_multi_overlay_drag_and_clean_riven_wm_rotation(self) -> None:
        from PyQt6.QtWidgets import QLabel

        from src.overlay_ui import EvaluatedRivenCard, RivenOverlayWindow
        from src.wm_client import analyze_auctions_payload, extract_top_priced_stats

        # 1. DragToggleBtn has explicit inverted :checked, :checked:hover, :checked:pressed CSS
        panel = RivenControlPanel(settings=UserSettings(), initial_ui_lang="zh_CN")
        try:
            css = panel.styleSheet()
            self.assertIn("QPushButton#DragToggleBtn:checked {", css)
            self.assertIn("QPushButton#DragToggleBtn:checked:hover {", css)
            self.assertIn("QPushButton#DragToggleBtn:checked:pressed {", css)
            self.assertNotIn("WeGame", panel._lbl_admin_warn.text())
        finally:
            panel.hide()

        # 2. Extract top-10 highest-priced WM cards (ignoring cheap listings & >50k troll listings)
        auctions = []
        # 10 high-priced god-rolls (1200p .. 2100p) with multishot + critical_damage - zoom
        for i in range(10):
            auctions.append(
                {
                    "id": f"hi_{i}",
                    "closed": False,
                    "visible": True,
                    "buyout_price": 1200 + i * 100,
                    "owner": {"status": "ingame"},
                    "item": {
                        "re_rolls": 15,
                        "attributes": [
                            {"url_name": "multishot", "positive": True},
                            {"url_name": "critical_damage", "positive": True},
                            {"url_name": "zoom", "positive": False},
                        ],
                    },
                }
            )
        # 15 cheap trash rolls (50p .. 190p) with impact_damage - fire_rate
        for i in range(15):
            auctions.append(
                {
                    "id": f"lo_{i}",
                    "closed": False,
                    "visible": True,
                    "buyout_price": 50 + i * 10,
                    "owner": {"status": "ingame"},
                    "item": {
                        "re_rolls": 0,
                        "attributes": [
                            {"url_name": "impact_damage", "positive": True},
                            {"url_name": "fire_rate_/_attack_speed", "positive": False},
                        ],
                    },
                }
            )
        t10_pos, t10_neg = extract_top_priced_stats(auctions, "rifle", top_cards=10)
        self.assertEqual([x.stat_name for x in t10_pos[:2]], ["多重射击", "暴击伤害"])
        self.assertEqual([x.stat_name for x in t10_neg[:1]], ["变焦"])

        # 3. Overlay checks: no avg_roll, hidden footer shortcut bar, split pos/neg rec, WM overlay clean, 5s rotation, multi-overlay drag
        win = RivenOverlayWindow(click_through=True, lang="zh_CN", toggle_hotkey="F7")
        try:
            # Drag mode shows ALL 4 overlays simultaneously + F7 mode hint in drag banner
            win.set_drag_unlocked(True, show_preview_if_empty=True)
            self.assertIn("F7", win._drag_banner.text())
            self.assertTrue(win.isVisible())
            self.assertTrue(win.wm_window.isVisible())
            self.assertTrue(win.synergy_window.isVisible())
            self.assertTrue(win.relic_window.isVisible())
            self.assertTrue(win._footer.isHidden())
            self.assertEqual(len(win._active_card_widgets), 1)

            # Toggling drag preview mode switches Single -> Dual -> Single cleanly
            self.assertTrue(win.toggle_drag_preview_mode())
            self.assertEqual(len(win._active_card_widgets), 2)
            self.assertFalse(win.toggle_drag_preview_mode())
            self.assertEqual(len(win._active_card_widgets), 1)

            # Exiting drag mode hides all drag previews cleanly
            win.set_drag_unlocked(False)
            self.assertFalse(win.isVisible())
            self.assertFalse(win.wm_window.isVisible())
            self.assertFalse(win.synergy_window.isVisible())
            self.assertFalse(win.relic_window.isVisible())

            # Real card render: no '均分', footer hidden, split pos/neg rec widgets
            r = RivenParser().parse(["托里德 Crita-satiata", "+160% 暴击几率", "+110% 多重射击", "-50% 变焦", "段位 16 O 5"])
            ev = RivenEvaluator().evaluate(r)
            win.update_cards([EvaluatedRivenCard(label="当前紫卡", riven=r, evaluation=ev)], force_redraw=True)
            self.assertTrue(win._footer.isHidden())
            cw = win._active_card_widgets[0]
            all_lbl_texts = [lbl.text() for lbl in cw.findChildren(QLabel)]
            self.assertFalse(any("均分" in t for t in all_lbl_texts), msg=f"Should not show 均分: {all_lbl_texts}")
            self.assertIn("推荐正", cw._rec_pos_lbl.text())
            self.assertIn("推荐负", cw._rec_neg_lbl.text())
            self.assertNotIn("推荐负", cw._rec_pos_lbl.text())

            # Show WM report -> WM overlay omits pos/neg (_wm_body hidden) & omits tip (_wm_hint hidden),
            # AND injects Top-10 WM stats into Riven card with 5000ms rotation timer!
            report = analyze_auctions_payload(
                weapon_name="托里德",
                weapon_slug="torid",
                weapon_class="rifle",
                desc_auctions=auctions,
                asc_auctions=auctions,
                top10_source_auctions=auctions,
            )
            win.show_wm_report(report, weapon_display="托里德")
            self.assertTrue(win.wm_window._wm_body.isHidden())
            self.assertTrue(win.wm_window._wm_hint.isHidden())
            self.assertEqual(cw._rec_rotate_timer.interval(), 5000)
            self.assertTrue(cw._rec_rotate_timer.isActive())
            self.assertIn("自带推荐", cw._rec_header_lbl.text())
            self.assertIn("1/2", cw._rec_header_lbl.text())

            # Simulate 5s tick -> switches to WM Top-10 recommendations!
            cw._on_rec_rotate_tick()
            self.assertIn("WM", cw._rec_header_lbl.text())
            self.assertIn("2/2", cw._rec_header_lbl.text())
            self.assertIn("多重射击", cw._rec_pos_lbl.text())
            self.assertIn("变焦", cw._rec_neg_lbl.text())

            # Next 5s tick -> rotates back to Built-in recommendations!
            cw._on_rec_rotate_tick()
            self.assertIn("自带推荐", cw._rec_header_lbl.text())
            self.assertIn("1/2", cw._rec_header_lbl.text())
        finally:
            win.close()
            self.app.processEvents()

    def test_wm_top10_24h_cache_drag_hint_and_no_detect_guidance(self) -> None:
        from src.overlay_ui import RivenOverlayWindow
        from src.wm_client import WMMarketReport, WMStatFreq, load_wm_top10_cache, save_wm_top10_entry

        with tempfile.TemporaryDirectory() as tmp:
            cache_p = Path(tmp) / "wm_top10_cache.json"
            # Save fresh entry -> loaded by new RivenOverlayWindow instance across restarts!
            self.assertTrue(
                save_wm_top10_entry(
                    "托里德",
                    "torid",
                    ["多重射击", "暴击伤害"],
                    ["变焦"],
                    cache_path=cache_p,
                )
            )
            loaded = load_wm_top10_cache(cache_p)
            self.assertIn("torid", loaded)
            self.assertEqual(loaded["torid"][0], ["多重射击", "暴击伤害"])

            # Expired TTL returns empty
            expired = load_wm_top10_cache(cache_p, ttl_sec=0)
            self.assertIn("torid", expired)
            raw = cache_p.read_text(encoding="utf-8")
            import json as _json

            obj = _json.loads(raw)
            for v in obj["entries"].values():
                v["updated_ts"] = 1000.0
            cache_p.write_text(_json.dumps(obj), encoding="utf-8")
            self.assertEqual(load_wm_top10_cache(cache_p, ttl_sec=3600), {})

            # Overlay persists on cache_wm_top10_from_report and reloads cleanly in next instance
            w1 = RivenOverlayWindow(click_through=True, lang="zh_CN", wm_top10_cache_path=cache_p)
            try:
                rep = WMMarketReport(
                    weapon_name="拉特昂",
                    weapon_slug="latron",
                    weapon_class="rifle",
                    top10_priced_positives=[WMStatFreq("暴击伤害", 9, 90.0)],
                    top10_priced_negatives=[WMStatFreq("冲击伤害", 6, 60.0)],
                )
                w1.cache_wm_top10_from_report(rep)
            finally:
                w1.close()

            w2 = RivenOverlayWindow(click_through=True, lang="zh_CN", wm_top10_cache_path=cache_p)
            try:
                pos2, neg2 = w2._lookup_wm_top10("拉特昂", "latron")
                self.assertEqual(pos2, ["暴击伤害"])
                self.assertEqual(neg2, ["冲击伤害"])
            finally:
                w2.close()

        # Control Panel inline drag hint & 20s no-detect hint toggle cleanly
        panel = RivenControlPanel(settings=UserSettings(hotkey_toggle_monitor="F6"), initial_ui_lang="zh_CN")
        try:
            self.assertTrue(panel._lbl_drag_active_hint.isHidden())
            panel._btn_drag_unlock.setChecked(True)
            self.assertFalse(panel._lbl_drag_active_hint.isHidden())
            self.assertIn("F6", panel._lbl_drag_active_hint.text())
            panel._btn_drag_unlock.setChecked(False)
            self.assertTrue(panel._lbl_drag_active_hint.isHidden())

            self.assertTrue(panel._lbl_no_detect_hint.isHidden())
            panel.set_no_detect_hint(True)
            self.assertFalse(panel._lbl_no_detect_hint.isHidden())
            self.assertIn("20 秒", panel._lbl_no_detect_hint.text())
            panel.set_no_detect_hint(False)
            self.assertTrue(panel._lbl_no_detect_hint.isHidden())
        finally:
            panel.hide()
            self.app.processEvents()


if __name__ == "__main__":
    unittest.main()
