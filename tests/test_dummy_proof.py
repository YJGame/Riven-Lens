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
            # AND immediately closes built-in recommendation on the Riven card (showing WM Top-10 exclusively, no rotation)!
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
            self.assertFalse(cw._rec_rotate_timer.isActive())
            self.assertIn("WM", cw._rec_header_lbl.text())
            self.assertNotIn("自带推荐", cw._rec_header_lbl.text())
            self.assertNotIn("1/2", cw._rec_header_lbl.text())
            self.assertNotIn("2/2", cw._rec_header_lbl.text())
            self.assertIn("多重射击", cw._rec_pos_lbl.text())
            self.assertIn("变焦", cw._rec_neg_lbl.text())

            # Clearing WM recommendations restores built-in recommendation fallback
            cw.set_wm_recommendations([], [])
            self.assertFalse(cw._rec_rotate_timer.isActive())
            self.assertIn("自带推荐", cw._rec_header_lbl.text())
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

    def test_overlay_resizing_persistence_and_f9_working_spinner(self) -> None:
        from PyQt6.QtCore import QPoint, QRect

        from src.companion_overlays import WorkingSpinnerWidget, cursor_for_resize_edges, detect_resize_edges
        from src.overlay_ui import RivenOverlayWindow
        from src.relic_prices import RelicRewardMatch
        from src.roi_manager import MODE_CHAT_RIVEN, MODE_RELIC_REWARDS
        from src.settings_manager import save_user_settings

        # 1. Resize edge detection & cursor mapping
        rect = QRect(0, 0, 400, 120)
        self.assertEqual(detect_resize_edges(QPoint(4, 60), rect), "l")
        self.assertEqual(detect_resize_edges(QPoint(396, 60), rect), "r")
        self.assertEqual(detect_resize_edges(QPoint(396, 116), rect), "br")
        self.assertEqual(detect_resize_edges(QPoint(200, 60), rect), "")
        self.assertEqual(cursor_for_resize_edges("r"), Qt.CursorShape.SizeHorCursor)
        self.assertEqual(cursor_for_resize_edges("br"), Qt.CursorShape.SizeFDiagCursor)

        # 2. UserSettings persists all 4 window custom sizes & resets them cleanly
        with tempfile.TemporaryDirectory() as tmp:
            sp = Path(tmp) / "user_settings.json"
            s = UserSettings()
            s.set_window_size("relic", 0.56, 0.08)
            s.set_window_size("riven", 0.24, 0.0)
            s.set_window_size("wm", 0.28, 0.0)
            s.set_window_size("synergy", 0.22, 0.0)
            save_user_settings(s, sp)
            s2 = load_user_settings(sp)
            self.assertEqual(s2.get_window_size("relic"), (0.56, 0.08))
            self.assertEqual(s2.get_window_size("riven"), (0.24, 0.0))
            self.assertEqual(s2.get_window_size("wm"), (0.28, 0.0))
            self.assertEqual(s2.get_window_size("synergy"), (0.22, 0.0))
            s2.reset_all_positions()
            self.assertEqual(s2.get_window_size("relic"), (None, None))
            self.assertEqual(s2.get_window_size("riven"), (None, None))

        # 3. WorkingSpinnerWidget starts and auto-stops on hide
        sp_w = WorkingSpinnerWidget(size_px=24)
        sp_w.start()
        self.assertTrue(sp_w.is_spinning)
        sp_w.hide()
        self.assertFalse(sp_w.is_spinning)

        # 4. All 4 overlays accept saved custom sizes, support live resize, and show F9 working spinner!
        win = RivenOverlayWindow(
            click_through=True,
            lang="zh_CN",
            riven_size=(0.25, 0.0),
            wm_size=(0.26, 0.0),
            synergy_size=(0.24, 0.0),
            relic_size=(0.60, 0.0),
        )
        try:
            # Custom saved relic size scales 4-card strip cleanly (proportional to active screen width)
            win.set_drag_unlocked(True, show_preview_if_empty=True)
            self.assertIn("调大小", win._drag_banner.text())
            self.assertIn("对齐 4 卡", win.relic_window._drag_banner.text())
            avail_w = win.relic_window.screen().availableGeometry().width() if win.relic_window.screen() else 800
            self.assertGreaterEqual(win.relic_window.width(), int(avail_w * 0.55))

            # Live resize helper adjusts width on all 4 windows
            win.relic_window._apply_custom_size_px(960, 96)
            self.assertEqual(win.relic_window._box.minimumWidth(), 946)
            win.wm_window._apply_custom_size_px(480, None)
            self.assertEqual(win.wm_window._wm_panel.minimumWidth(), 466)
            win.synergy_window._apply_custom_size_px(420, None)
            self.assertEqual(win.synergy_window._card.minimumWidth(), 406)
            win._apply_live_resize_px(460, None)
            self.assertEqual(win._active_card_widgets[0].minimumWidth(), 444)

            win.set_drag_unlocked(False)

            # F9 working feedback in Relic mode -> animated spinner shown, then stopped when results arrive
            win.show_f9_working(MODE_RELIC_REWARDS)
            self.assertTrue(win.relic_window.isVisible())
            self.assertIsNotNone(win.relic_window._loading_spinner)
            self.assertTrue(win.relic_window._loading_spinner.is_spinning)

            win.show_relic_rewards(
                [RelicRewardMatch(raw_text="A", matched_zh="战刃 Prime 蓝图", matched_en="Glaive Prime Blueprint", plat_price=90, ducats=100)]
            )
            self.assertIsNone(win.relic_window._loading_spinner)

            # F9 working feedback in Chat Riven mode -> animated spinner shown on main overlay
            win.show_f9_working(MODE_CHAT_RIVEN)
            self.assertEqual(win.display_mode, "working")
            self.assertIsNotNone(win._f9_working_spinner)
            self.assertTrue(win._f9_working_spinner.is_spinning)

            # WM loading also activates animated spinner and stops on notice
            win.show_wm_loading("托里德")
            self.assertTrue(win.wm_window._wm_spinner.is_spinning)
            win.show_wm_notice("测试结束")
            self.assertFalse(win.wm_window._wm_spinner.is_spinning)
        finally:
            win.close()
            self.app.processEvents()

    def test_build_date_in_settings_title_and_remote_latest_date_display(self) -> None:
        from src.version_info import (
            APP_BUILD_DATE,
            fetch_latest_update_date,
            is_newer_build_date,
        )

        # 1. Version date comparison & fallback parsing (version.json + GitHub Release API)
        self.assertTrue(is_newer_build_date("2026-12-01", "2026-11-29"))
        self.assertFalse(is_newer_build_date("2026-11-29", "2026-11-29"))
        self.assertFalse(is_newer_build_date("2026-11-28", "2026-11-29"))

        d1, u1 = fetch_latest_update_date(
            urls=("https://a", "https://b"),
            fetcher=lambda u, _t: (
                (_ for _ in ()).throw(TimeoutError("timeout"))
                if u == "https://a"
                else {"updated_date": "2026-12-05", "release_url": "https://github.com/YJGame/Riven-Lens/releases/tag/v3.0.0"}
            ),
        )
        self.assertEqual(d1, "2026-12-05")
        self.assertIn("releases/tag/v3.0.0", u1)

        d2, _ = fetch_latest_update_date(
            urls=("https://api",),
            fetcher=lambda _u, _t: {
                "html_url": "https://github.com/YJGame/Riven-Lens/releases/tag/v3.0.0",
                "published_at": "2026-11-20T00:00:00Z",
                "assets": [{"updated_at": "2026-12-03T12:00:00Z"}],
            },
        )
        self.assertEqual(d2, "2026-12-03")

        # 1b. When version.json is stale (<= local_date), probe GitHub Releases API fallback
        d3, _ = fetch_latest_update_date(
            urls=(
                "https://fastly.jsdelivr.net/gh/YJGame/Riven-Lens@main/version.json",
                "https://api.github.com/repos/YJGame/Riven-Lens/releases/tags/v3.0.0",
            ),
            local_date="2026-12-13",
            fetcher=lambda u, _t: (
                {"updated_date": "2026-12-13", "release_url": "https://github.com/YJGame/Riven-Lens/releases/tag/v3.0.0"}
                if "version.json" in u
                else {
                    "html_url": "https://github.com/YJGame/Riven-Lens/releases/tag/v3.0.0",
                    "assets": [{"updated_at": "2026-12-15T10:00:00Z"}],
                }
            ),
        )
        self.assertEqual(d3, "2026-12-15")

        # 1c. Release-package-first: Windows ignores Android-only uploads, ignores main/version.json when Release API succeeds,
        #     and normalizes UTC +1-day midnight rollover against the Release title date
        d_win, _ = fetch_latest_update_date(
            urls=(
                "https://api.github.com/repos/YJGame/Riven-Lens/releases/latest",
                "https://fastly.jsdelivr.net/gh/YJGame/Riven-Lens@main/version.json",
            ),
            local_date="2027-01-01",
            platform="win32",
            fetcher=lambda u, _t: (
                {
                    "name": "Riven Lens v3.0.0 (2027-01-01)",
                    "html_url": "https://github.com/YJGame/Riven-Lens/releases/tag/v3.0.0",
                    "assets": [
                        {"name": "RivenLens_v3.0.0_Windows_Installer.exe", "updated_at": "2027-01-02T03:55:47Z"},
                        {"name": "RivenLens_v3.0.0_Android.apk", "updated_at": "2027-01-05T12:00:00Z"},
                    ],
                }
                if "api.github.com" in u
                else {"updated_date": "2027-01-09"}
            ),
        )
        self.assertEqual(d_win, "2027-01-01")
        self.assertFalse(is_newer_build_date(d_win, "2027-01-01"))

        # 2. Control Panel shows build date in title & updates latest-date strip cleanly
        panel = RivenControlPanel(settings=UserSettings(), initial_ui_lang="zh_CN")
        try:
            self.assertIn(APP_BUILD_DATE, panel.windowTitle())
            self.assertIn(APP_BUILD_DATE, panel._header_title.text())
            self.assertIn("检测中", panel._lbl_latest_update.text())
            self.assertTrue(panel._btn_open_release.isHidden())

            # Up-to-date
            panel.set_latest_update_info(APP_BUILD_DATE)
            self.assertIn(APP_BUILD_DATE, panel._lbl_latest_update.text())
            self.assertIn("已是最新", panel._lbl_latest_update.text())
            self.assertTrue(panel._btn_open_release.isHidden())

            # Newer remote date shows Download button
            panel.set_latest_update_info("2099-01-01")
            self.assertIn("2099-01-01", panel._lbl_latest_update.text())
            self.assertIn("新版本", panel._lbl_latest_update.text())
            self.assertFalse(panel._btn_open_release.isHidden())

            # Offline fallback
            panel.set_latest_update_info(None)
            self.assertIn("暂无法联网", panel._lbl_latest_update.text())
            self.assertTrue(panel._btn_open_release.isHidden())
        finally:
            panel.hide()
            self.app.processEvents()

    def test_unified_riven_mode_dedup_single_dual_transition_and_working_feedback(self) -> None:
        from src.evaluator import should_play_reroll_rare_sound
        from src.ocr_worker import RivenFrameDeduplicator
        from src.overlay_ui import EvaluatedRivenCard, RivenOverlayWindow
        from src.roi_manager import MODE_RIVEN_UNIFIED

        parser = RivenParser()
        ev = RivenEvaluator()
        r1 = parser.parse(["托里德 Crita-satiata", "+196.4% 暴击几率", "+118.2% 多重射击", "-58.6% 变焦", "段位 16 O 12"])
        e1 = ev.evaluate(r1)
        r2 = parser.parse(["托里德 Visi-acri", "+190.0% 伤害", "+156.8% 暴击伤害", "-55.0% 变焦", "段位 16 O 13"])
        e2 = ev.evaluate(r2)

        # Unified deduplicator transitions cleanly between 1-card (Single/Chat) and 2-card (Dual Reroll)!
        dedup = RivenFrameDeduplicator(work_mode=MODE_RIVEN_UNIFIED, change_debounce_frames=1, miss_debounce=2)
        self.assertEqual(dedup.process_frame([(r1, e1)]), "emit")
        self.assertEqual(dedup.process_frame([(r1, e1)]), "skip_duplicate")
        self.assertEqual(dedup.process_frame([(r1, e1), (r2, e2)]), "emit")
        self.assertEqual(dedup.process_frame([(r1, e1), (r2, e2)]), "skip_duplicate")
        self.assertEqual(dedup.process_frame([(r2, e2)]), "emit")

        # Rare drop audio triggers ONLY on 2-card dual reroll in unified mode, NEVER on 1-card!
        c1 = EvaluatedRivenCard(label="[当前]", riven=r1, evaluation=e1)
        c2 = EvaluatedRivenCard(label="[新循环]", riven=r2, evaluation=e2)
        self.assertFalse(should_play_reroll_rare_sound([c1], MODE_RIVEN_UNIFIED))

        # Unified F9 working feedback shows animated spinner
        win = RivenOverlayWindow(click_through=True, lang="zh_CN")
        try:
            win.show_f9_working(MODE_RIVEN_UNIFIED)
            self.assertEqual(win.display_mode, "working")
            self.assertIsNotNone(win._f9_working_spinner)
            self.assertTrue(win._f9_working_spinner.is_spinning)
        finally:
            win.close()
            self.app.processEvents()


if __name__ == "__main__":
    unittest.main()
