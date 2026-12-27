"""Tests for UserSettings, DynamicHotkeyManager, TrayManager, and RivenControlPanel."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication

from src.control_panel import RivenControlPanel, read_local_db_metadata
from src.hotkey_manager import DynamicHotkeyManager, parse_hotkey_string
from src.overlay_ui import RivenOverlayWindow
from src.settings_manager import UserSettings, load_user_settings, save_user_settings
from src.tray_manager import TrayManager, get_assets_dir, load_app_icon
from src.wm_client import WMMarketReport, WMStatFreq


class TestSettingsAndHotkeys(unittest.TestCase):
    def test_settings_roundtrip_and_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "user_settings.json"
            default_s = load_user_settings(p)
            self.assertEqual(default_s.hotkey_toggle_monitor, "F8")
            self.assertEqual(default_s.hotkey_fetch_wm, "F9")
            self.assertEqual(default_s.hotkey_hide_overlay, "ESC")
            self.assertEqual(default_s.language_mode, "auto")
            self.assertFalse(default_s.start_monitoring_on_launch)
            self.assertIsNone(default_s.overlay_pos_x_ratio)
            self.assertIsNone(default_s.overlay_pos_y_ratio)
            self.assertEqual(default_s.overlay_font_size, 13)

            custom = UserSettings(
                hotkey_toggle_monitor="Alt+R",
                hotkey_fetch_wm="Ctrl+Shift+M",
                hotkey_hide_overlay="F7",
                language_mode="en_US",
                start_monitoring_on_launch=True,
                overlay_pos_x_ratio=0.425,
                overlay_pos_y_ratio=0.185,
                overlay_font_size=19,
            )
            save_user_settings(custom, p)
            loaded = load_user_settings(p)
            self.assertEqual(loaded, custom)

            # Out-of-bounds font size and ratios are safely clamped
            clamped = UserSettings.from_dict(
                {"overlay_font_size": 99, "overlay_pos_x_ratio": 1.5, "overlay_pos_y_ratio": -0.2}
            )
            self.assertEqual(clamped.overlay_font_size, 24)
            self.assertEqual(clamped.overlay_pos_x_ratio, 1.0)
            self.assertEqual(clamped.overlay_pos_y_ratio, 0.0)

    def test_parse_hotkey_string_variants(self) -> None:
        p1 = parse_hotkey_string("f8")
        self.assertEqual(p1.display, "F8")
        self.assertEqual(p1.win_mods, 0)
        self.assertFalse(p1.is_plain_esc)

        p2 = parse_hotkey_string("ctrl+shift+r")
        self.assertEqual(p2.display, "Ctrl+Shift+R")
        self.assertEqual(p2.kb_spec, "ctrl+shift+r")

        p3 = parse_hotkey_string("Alt + M")
        self.assertEqual(p3.display, "Alt+M")

        p4 = parse_hotkey_string("esc")
        self.assertEqual(p4.display, "ESC")
        self.assertTrue(p4.is_plain_esc)

        with self.assertRaises(ValueError):
            parse_hotkey_string("")
        with self.assertRaises(ValueError):
            parse_hotkey_string("Ctrl+Shift")
        with self.assertRaises(ValueError):
            parse_hotkey_string("NotAKey")

    def test_dynamic_hotkey_duplicate_rejected_and_hot_reload(self) -> None:
        _app = QApplication.instance() or QApplication([])
        mgr = DynamicHotkeyManager()
        try:
            bad = mgr.apply_hotkeys("F8", "F8", "ESC")
            self.assertFalse(bad.ok)
            self.assertTrue(any("冲突" in e for e in bad.errors))

            # Hot-reload custom hotkeys cleanly
            ok1 = mgr.apply_hotkeys("Ctrl+Alt+F7", "Ctrl+Alt+F6", "ESC")
            self.assertTrue(ok1.ok)
            self.assertEqual(ok1.toggle_hotkey, "Ctrl+Alt+F7")
            self.assertEqual(ok1.wm_hotkey, "Ctrl+Alt+F6")
            self.assertEqual(ok1.hide_hotkey, "ESC")
            self.assertIsNotNone(mgr.active_hide)
            self.assertTrue(mgr.active_hide.is_plain_esc)

            # Rebind again without restart
            ok2 = mgr.apply_hotkeys("Ctrl+Alt+F4", "Ctrl+Alt+F3", "Ctrl+Alt+F2")
            self.assertTrue(ok2.ok)
            self.assertFalse(mgr.active_hide.is_plain_esc)
        finally:
            mgr.unregister_all()


class TestTrayAndControlPanel(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])

    def test_app_icon_asset_exists_and_loads(self) -> None:
        assets = get_assets_dir()
        self.assertTrue((assets / "icon.png").is_file())
        self.assertTrue((assets / "icon.ico").is_file())
        icon = load_app_icon()
        self.assertFalse(icon.isNull())

    def test_tray_menu_items_and_no_f10(self) -> None:
        called = []
        tray = TrayManager(
            on_toggle_monitor=lambda: called.append("toggle"),
            on_open_panel=lambda: called.append("panel"),
            on_fetch_wm=lambda: called.append("wm"),
            on_update_db=lambda: called.append("db"),
            on_quit=lambda: called.append("quit"),
            on_open_optimizer=lambda: called.append("optimizer"),
            initial_ui_lang="zh_CN",
            toggle_hotkey="Alt+R",
            wm_hotkey="Ctrl+Shift+M",
        )
        try:
            actions = tray.menu.actions()
            # 1 next-mode + 1 mode-submenu + 5 actions (panel, lock, wm, optimizer, db) + 1 separator + 1 exit = 9 actions
            self.assertEqual(len(actions), 9)
            self.assertTrue(actions[7].isSeparator())

            non_sep = [a for a in actions if not a.isSeparator()]
            texts = [a.text() for a in non_sep]
            self.assertIn("Alt+R", texts[0])
            self.assertIn("工作模式", texts[1])
            self.assertEqual(texts[2], "打开主控面板")
            self.assertIn("Ctrl+Alt+L", texts[3])
            self.assertIn("Ctrl+Shift+M", texts[4])
            self.assertEqual(texts[5], "本地配装器")
            self.assertEqual(texts[6], "更新数据")
            self.assertEqual(texts[7], "退出软件")
            # Strictly verify F10 and legacy colorful Emoji are completely absent, and monochrome icons are bound
            forbidden = ("F10", "🎯", "⚙", "🔒", "🔓", "⚡", "🧠", "🔄", "⟳", "✖", "▶")
            for act in non_sep:
                self.assertFalse(act.icon().isNull(), f"Missing monochrome icon on tray action: {act.text()}")
                for tok in forbidden:
                    self.assertNotIn(tok, act.text())

            # Refresh to running & English
            tray.refresh_state(ui_lang="en_US", monitoring=True, toggle_hotkey="F6", wm_hotkey="F7")
            en_texts = [a.text() for a in actions if not a.isSeparator()]
            self.assertIn("F6", en_texts[0])
            self.assertIn("Work Mode", en_texts[1])
            self.assertEqual(en_texts[2], "Open Control Panel")
            self.assertIn("Ctrl+Alt+L", en_texts[3])
            self.assertEqual(en_texts[5], "Local Builder")
            self.assertEqual(en_texts[6], "Update Data")
            self.assertEqual(en_texts[7], "Exit Software")
            for txt in en_texts:
                for tok in forbidden:
                    self.assertNotIn(tok, txt)
        finally:
            tray.hide()

    def test_control_panel_signals_retranslate_and_status(self) -> None:
        settings = UserSettings(
            hotkey_toggle_monitor="F8",
            hotkey_fetch_wm="F9",
            hotkey_hide_overlay="ESC",
            language_mode="auto",
            start_monitoring_on_launch=False,
        )
        panel = RivenControlPanel(settings=settings, initial_ui_lang="zh_CN")

        hk_events = []
        wm_events = []
        db_events = []
        lang_events = []
        start_events = []

        panel.hotkeys_apply_requested.connect(lambda a, b, c: hk_events.append((a, b, c)))
        panel.wm_fetch_requested.connect(lambda w: wm_events.append(w))
        panel.db_update_requested.connect(lambda: db_events.append(True))
        panel.language_mode_changed.connect(lambda m: lang_events.append(m))
        panel.start_monitoring_changed.connect(lambda v: start_events.append(v))

        # Trigger hotkey apply
        panel._inp_hk_toggle.setText("Alt+R")
        panel._btn_apply_hk.click()
        self.assertEqual(hk_events, [("Alt+R", "F9", "ESC")])

        # Trigger manual WM fetch
        panel._inp_weapon.setText("托里德")
        panel._btn_fetch_wm.click()
        self.assertEqual(wm_events, ["托里德"])

        # Display WM report
        rep = WMMarketReport(
            weapon_name="托里德",
            weapon_slug="torid",
            weapon_class="rifle",
            sample_count=40,
            online_count=22,
            top_positives=[WMStatFreq("暴击几率", 28, 70.0)],
            top_negatives=[WMStatFreq("变焦", 12, 30.0)],
            min_price=400,
            median_price=650,
            high_tier_median=1200,
            saved_to_local=True,
        )
        panel.set_wm_report(rep)
        self.assertIn("托里德", panel._lbl_wm_status.text())
        self.assertIn("650p", panel._lbl_wm_status.text())

        # Trigger DB update & check progress state
        panel._btn_update_db.click()
        self.assertEqual(len(db_events), 1)
        panel.set_db_updating(True)
        self.assertFalse(panel._btn_update_db.isEnabled())
        panel.set_db_updating(False, "✓ Done")
        self.assertTrue(panel._btn_update_db.isEnabled())

        # Language switch & startup preference
        en_idx = panel._cmb_lang.findData("en_US")
        self.assertGreaterEqual(en_idx, 0)
        panel._cmb_lang.setCurrentIndex(en_idx)  # en_US
        self.assertEqual(lang_events, ["en_US"])
        panel.retranslate_ui("en_US")
        from src.version_info import APP_BUILD_DATE

        self.assertEqual(panel.windowTitle(), f"Riven Lens ({APP_BUILD_DATE})")

        panel._chk_start_monitor.setChecked(True)
        self.assertEqual(start_events, [True])

        # Verify local DB metadata reads cleanly
        ts, cnt = read_local_db_metadata()
        self.assertIsNotNone(ts)
        self.assertGreater(cnt, 100)

    def test_overlay_footer_uses_custom_hotkeys_and_no_f10(self) -> None:
        win = RivenOverlayWindow(
            click_through=True,
            lang="zh_CN",
            toggle_hotkey="Alt+R",
            wm_hotkey="Ctrl+M",
            hide_hotkey="F7",
        )
        win.show_monitoring_waiting()
        footer = win._footer.text()
        self.assertIn("Alt+R", footer)
        self.assertIn("Ctrl+M", footer)
        self.assertIn("F7", footer)
        self.assertNotIn("F10", footer)
        win.hide()

    def test_overlay_drag_unlock_position_memory_and_font_scaling(self) -> None:
        win = RivenOverlayWindow(
            click_through=True,
            lang="zh_CN",
            font_size_px=13,
            pos_x_ratio=0.30,
            pos_y_ratio=0.20,
        )
        # Starts locked with WindowTransparentForInput
        self.assertFalse(win.is_drag_unlocked)
        self.assertTrue(bool(win.windowFlags() & Qt.WindowType.WindowTransparentForInput))

        # Unlock drag -> removes click-through and shows preview card + drag banner
        win.set_drag_unlocked(True, show_preview_if_empty=True)
        self.assertTrue(win.is_drag_unlocked)
        self.assertFalse(bool(win.windowFlags() & Qt.WindowType.WindowTransparentForInput))
        self.assertFalse(win._drag_banner.isHidden())
        self.assertEqual(win.display_mode, "preview")

        # Verify dynamic font scaling adjusts overlay dimensions cleanly (10px -> 22px)
        win.set_font_size(10)
        h_small = win.height()
        w_small = win.width()
        win.set_font_size(22)
        h_large = win.height()
        w_large = win.width()
        self.assertGreater(h_large, h_small)
        self.assertGreaterEqual(w_large, w_small)
        self.assertEqual(win.font_size_px, 22)

        # Verify saved ratio positioning and reset_position
        rx, ry = win._compute_current_ratios()
        self.assertGreaterEqual(rx, 0.0)
        self.assertLessEqual(rx, 1.0)
        self.assertGreaterEqual(ry, 0.0)
        self.assertLessEqual(ry, 1.0)

        win.reset_position()
        self.assertIsNone(win._pos_x_ratio)
        self.assertIsNone(win._pos_y_ratio)

        # Re-lock restores click-through and hides preview card
        win.set_drag_unlocked(False)
        self.assertFalse(win.is_drag_unlocked)
        self.assertTrue(bool(win.windowFlags() & Qt.WindowType.WindowTransparentForInput))
        self.assertTrue(win._drag_banner.isHidden())
        self.assertEqual(win.display_mode, "none")

    def test_control_panel_appearance_and_close_auto_relocks(self) -> None:
        settings = UserSettings(overlay_font_size=15, overlay_pos_x_ratio=0.5, overlay_pos_y_ratio=0.25)
        panel = RivenControlPanel(settings=settings, initial_ui_lang="zh_CN")

        drag_events = []
        reset_events = []
        font_events = []
        closed_events = []

        panel.drag_unlock_changed.connect(lambda v: drag_events.append(v))
        panel.reset_position_requested.connect(lambda: reset_events.append(True))
        panel.font_size_changed.connect(lambda px: font_events.append(px))
        panel.panel_closed.connect(lambda: closed_events.append(True))

        # Initial font slider & spinbox match saved settings; verbose pos hint stays hidden
        self.assertEqual(panel._slider_font.value(), 15)
        self.assertEqual(panel._spin_font.value(), 15)
        self.assertEqual(panel._settings.overlay_pos_x_ratio, 0.5)
        self.assertTrue(panel._lbl_pos_info.isHidden())

        # Adjusting slider syncs spinbox and emits font_size_changed
        panel._slider_font.setValue(20)
        self.assertEqual(panel._spin_font.value(), 20)
        self.assertEqual(font_events[-1], 20)

        # Clicking reset position emits signal
        panel._btn_reset_pos.click()
        self.assertEqual(len(reset_events), 1)

        # Unlocking drag then closing control panel auto-relocks drag!
        panel._btn_drag_unlock.setChecked(True)
        self.assertEqual(drag_events, [True])
        panel.close()
        self.assertFalse(panel._btn_drag_unlock.isChecked())
        self.assertEqual(drag_events, [True, False])
        self.assertEqual(len(closed_events), 1)

    def test_p0_p1_p2_ui_polish_deboxing_collapsibles_and_multifont(self) -> None:
        from datetime import datetime, timezone
        from PyQt6.QtWidgets import QLabel, QPushButton
        from src.hotkey_manager import HotkeyApplyReport
        from src.settings_manager import THEME_PRESET_ORDER
        from src.version_info import APP_BUILD_DATE
        from src.worldstate_client import (
            ArchimedeaInfo,
            ArchimedeaMission,
            ArchimedeaModifier,
            FissureInfo,
            InvasionInfo,
            WorldstateSnapshot,
        )

        settings = UserSettings(
            hotkey_toggle_monitor="F1",
            hotkey_fetch_wm="F2",
            hotkey_snip_price="Alt+X",
            wm_ign="TennoUI",
        )
        panel = RivenControlPanel(settings=settings, initial_ui_lang="zh_CN", is_admin=False)
        panel._worldstate_tab._auto_fetch = False
        panel._arbitration_tab._auto_fetch = False
        panel._my_orders_tab._auto_fetch = False
        try:
            # P0.2: Admin warning dynamically reflects actual toggle hotkey (F1) & updates on hotkey apply
            self.assertIn("F1", panel._lbl_admin_warn.text())
            self.assertNotIn("F8", panel._lbl_admin_warn.text())
            rep = HotkeyApplyReport(
                ok=True,
                toggle_hotkey="F6",
                wm_hotkey="F7",
                hide_hotkey="ESC",
                open_panel_hotkey="Ctrl+Alt+D",
                snip_price_hotkey="Alt+Q",
            )
            panel.show_hotkey_report(rep, show_dialog_on_issue=False)
            self.assertIn("F6", panel._lbl_admin_warn.text())
            self.assertIn("F6", panel._btn_toggle_hotkeys.text())
            self.assertIn("F7", panel._btn_toggle_hotkeys.text())
            self.assertIn("Alt+Q", panel._btn_toggle_hotkeys.text())

            # P0.3: Version bar stays hidden for checking / up-to-date / offline; shows ONLY when newer exists
            self.assertTrue(panel._version_bar.isHidden())
            panel.set_latest_update_info(APP_BUILD_DATE)
            self.assertTrue(panel._version_bar.isHidden())
            panel.set_latest_update_info(None)
            self.assertTrue(panel._version_bar.isHidden())
            panel.set_latest_update_info("2099-01-01")
            self.assertFalse(panel._version_bar.isHidden())

            # P0.3: Duplicate buttons hidden; IGN is edited exclusively in Settings while My Orders is read-only
            self.assertTrue(panel._btn_lock_hotkeys.isHidden())
            self.assertTrue(panel._btn_export_card.isHidden())
            self.assertFalse(panel._inp_wm_ign.isHidden())
            self.assertEqual(panel._inp_wm_ign.text(), "TennoUI")
            orders_tab = panel._ensure_tab_loaded("my_orders")
            self.assertTrue(orders_tab._inp_ign.isReadOnly())
            self.assertTrue(orders_tab._btn_apply_ign.isHidden())
            orders_tab._inp_search.setText("旧搜索词")
            orders_tab.refresh_orders(force=True)
            self.assertEqual(orders_tab._inp_search.text(), "")
            self.assertEqual(orders_tab._search_text, "")
            orders_tab._btn_jump_settings.click()
            self.assertIs(panel._main_tabs.currentWidget(), panel._scroll_area)

            # P0.4: Weapon dropdown button has proper width & centered styling
            self.assertEqual(panel._btn_weapon_dropdown.objectName(), "DropdownIconBtn")
            self.assertGreaterEqual(panel._btn_weapon_dropdown.width(), 38)

            # P1.1 & P1.2: Compact single-row header uses scoped #PanelHeaderBar (no child QLabel border leak)
            self.assertTrue(panel._header_status.isHidden())
            self.assertTrue(panel._btn_quick_toggle.isHidden())
            self.assertIn("QFrame#PanelHeaderBar", panel._header_box.styleSheet())
            self.assertIn("border: none", panel._header_title.styleSheet())

            # P2: Hotkeys & Advanced sections collapsed by default and toggle cleanly
            self.assertTrue(panel._hotkeys_body.isHidden())
            self.assertTrue(panel._advanced_body.isHidden())
            panel._btn_toggle_hotkeys.click()
            self.assertFalse(panel._hotkeys_body.isHidden())
            panel._btn_toggle_hotkeys.click()
            self.assertTrue(panel._hotkeys_body.isHidden())
            panel._btn_toggle_advanced.click()
            self.assertFalse(panel._advanced_body.isHidden())
            panel._btn_toggle_advanced.click()
            self.assertTrue(panel._advanced_body.isHidden())

            # P0.1, P0.3, P1.3: Worldstate Archimedea risk wrapping, 0-item auto-collapse, & collapsed fissure chips
            ws = panel._worldstate_tab
            now = datetime.now(tz=timezone.utc)
            m1 = ArchimedeaMission(
                mission_type="Mirror Defense",
                deviation=ArchimedeaModifier("d1", "侵蚀感官", "防御目标持续损失护盾且敌人移速显著提高。"),
                risks=[
                    ArchimedeaModifier(
                        "r1",
                        "吸血鬼潮汐",
                        "所有敌人在靠近玩家时每秒吸取大量生命值并在死亡后爆炸造成范围毒素异常状态与持续伤害效果，需要保持距离。",
                        is_hard=False,
                    ),
                    ArchimedeaModifier(
                        "r2",
                        "超宏增幅协议",
                        "所有卓越者与精英单位获得额外超宏防护护盾且移动速度显著提升，请优先集火击破护盾。",
                        is_hard=True,
                    ),
                ],
            )
            snap = WorldstateSnapshot(
                fetched_at_utc=now,
                archimedeas=[
                    ArchimedeaInfo(
                        kind="CT_LAB",
                        title_zh="深层科研 · 解剖圣所",
                        title_en="Deep Archimedea",
                        missions=[m1],
                        personal_modifiers=[],
                    )
                ],
                fissures=[
                    FissureInfo("Hepit (Void)", "Capture", "Orokin", "Lith", 1, False, False, None),
                    FissureInfo("Ukko (Void)", "Extermination", "Orokin", "Neo", 3, True, False, None),
                ],
                invasions=[
                    InvasionInfo(
                        node="Ceres",
                        desc="Grineer Offensive",
                        attacker_faction="Grineer",
                        defender_faction="Corpus",
                        attacker_reward="Orokin Catalyst Blueprint",
                        defender_reward="Fieldron",
                        completion_pct=52.0,
                        vs_infested=False,
                    )
                ],
                alerts=[],
                events=[],
            )
            ws.set_snapshot(snap)
            panel.resize(600, 800)
            panel.show()
            panel._main_tabs.setCurrentWidget(ws)
            ws.set_subview("sortie")
            ws.toggle_all_sections()
            self._app.processEvents()

            # Verify Archimedea risk labels do not overlap vertically at 12px, 15px, and 20px
            for fpx in (12, 15, 20):
                panel.set_font_size(fpx)
                self._app.processEvents()
                self._app.processEvents()
                r_lbls = [
                    lbl for lbl in ws._scroll_body.findChildren(QLabel)
                    if "吸血鬼潮汐" in lbl.text() or "超宏增幅协议" in lbl.text()
                ]
                self.assertEqual(len(r_lbls), 2)
                g0 = r_lbls[0].geometry()
                g1 = r_lbls[1].geometry()
                self.assertGreater(g0.width(), 100)
                self.assertLessEqual(g0.bottom(), g1.top(), f"Overlap at {fpx}px: {g0} vs {g1}")
                self.assertGreaterEqual(g0.height(), r_lbls[0].heightForWidth(g0.width()))

            # All sections default to collapsed in Invasions subview
            ws.set_subview("invasions")
            self.assertTrue(ws.is_section_collapsed("sec_events"))
            self.assertTrue(ws.is_section_collapsed("sec_alerts"))
            self.assertTrue(ws.is_section_collapsed("sec_invasions"))

            # Fissures collapsed active filter tags + 1-click Reset
            ws.set_subview("fissures")
            ws._fissure_missions = {"Capture", "Extermination"}
            ws._expanded_sections.discard("fissure_filter_box")
            ws._render_current_view()
            tag_lbls = [w for w in ws._scroll_body.findChildren(QLabel) if w.objectName() == "WsActiveFilterTags"]
            self.assertEqual(len(tag_lbls), 1)
            self.assertIn("[捕获]", tag_lbls[0].text())
            self.assertIn("[歼灭]", tag_lbls[0].text())
            reset_btns = [b for b in ws._scroll_body.findChildren(QPushButton) if b.objectName() == "WsMiniResetBtn"]
            self.assertEqual(len(reset_btns), 1)
            reset_btns[0].click()
            self.assertEqual(ws._fissure_missions, set())

            # Multi-theme sweep across all 6 presets at 12px/15px/20px completes without error
            for pkey in THEME_PRESET_ORDER:
                idx = panel._cmb_theme_preset.findData(pkey)
                if idx >= 0:
                    panel._cmb_theme_preset.setCurrentIndex(idx)
            panel.retranslate_ui("en_US")
            self.assertFalse(any("\u4e00" <= ch <= "\u9fff" for ch in panel._btn_toggle_hotkeys.text()))
            self.assertFalse(any("\u4e00" <= ch <= "\u9fff" for ch in panel._btn_toggle_advanced.text()))
            self.assertFalse(any("\u4e00" <= ch <= "\u9fff" for ch in panel._btn_goto_my_orders_ign.text()))
        finally:
            panel.shutdown()
            panel.close()

    def test_native_qss_polish_dynamic_relic_hotkey_zero_warnings_and_states(self) -> None:
        from PyQt6.QtCore import Qt, qInstallMessageHandler

        from src.settings_manager import THEME_PRESET_ORDER

        qss_warnings: list[str] = []

        def _qt_msg_handler(_mode, _ctx, msg: str) -> None:
            lower = str(msg).lower()
            if "stylesheet" in lower or "unknown property" in lower or "could not parse" in lower:
                qss_warnings.append(str(msg))

        s = UserSettings(hotkey_toggle_monitor="F1", hotkey_fetch_wm="F2", overlay_font_size=15)
        prev_handler = qInstallMessageHandler(_qt_msg_handler)
        panel = RivenControlPanel(settings=s, initial_ui_lang="zh_CN", is_admin=False)
        panel._worldstate_tab._auto_fetch = False
        panel._arbitration_tab._auto_fetch = False
        panel._my_orders_tab._auto_fetch = False
        try:
            # 1. Dynamic relic auto-detect hotkey (no hardcoded F9)
            panel.sync_from_settings(s)
            self.assertIn("F2", panel._chk_relic_auto_ee_log.text())
            self.assertNotIn("F9", panel._chk_relic_auto_ee_log.text())

            panel.refresh_manual_hotkeys("F3", "F4", "ESC", "Ctrl+Alt+D", "Alt+X")
            self.assertIn("F4", panel._chk_relic_auto_ee_log.text())
            self.assertNotIn("F2", panel._chk_relic_auto_ee_log.text())

            panel.retranslate_ui("en_US")
            self.assertIn("F4", panel._chk_relic_auto_ee_log.text())
            self.assertFalse(any("\u4e00" <= ch <= "\u9fff" for ch in panel._chk_relic_auto_ee_log.text()))
            panel.retranslate_ui("zh_CN")

            # 2. Global QSS removes dashed focus outlines & contains zero forbidden Web CSS properties
            all_qss = "\n".join(
                [
                    panel.styleSheet(),
                    panel._worldstate_tab.styleSheet(),
                    panel._arbitration_tab.styleSheet(),
                    panel._my_orders_tab.styleSheet(),
                ]
            )
            self.assertIn("outline: none;", panel.styleSheet())
            self.assertIn("QCheckBox, QRadioButton", panel.styleSheet())
            for forbidden in ("box-shadow", "backdrop-filter", "transition:", "display: flex", "display: grid", "gap:"):
                self.assertNotIn(forbidden, all_qss.lower())

            # 3. Interactive controls carry PointingHandCursor
            for widget in (
                panel._btn_toggle_hotkeys,
                panel._btn_toggle_advanced,
                panel._btn_preview_overlay,
                panel._chk_relic_auto_ee_log,
                panel._worldstate_tab._btn_refresh,
                panel._arbitration_tab._btn_refresh,
                panel._my_orders_tab._btn_refresh_orders,
                panel._my_orders_tab._btn_filter_high,
                panel._my_orders_tab._btn_filter_low,
            ):
                self.assertEqual(widget.cursor().shape(), Qt.CursorShape.PointingHandCursor)

            # 4. Sweep all 6 themes at 15px and 20px -> zero Qt QSS parse warnings
            for fpx in (15, 20):
                panel.set_font_size(fpx)
                for pkey in THEME_PRESET_ORDER:
                    idx = panel._cmb_theme_preset.findData(pkey)
                    if idx >= 0:
                        panel._cmb_theme_preset.setCurrentIndex(idx)
                self._app.processEvents()

            self.assertEqual(qss_warnings, [], f"Unexpected Qt QSS warnings: {qss_warnings}")
        finally:
            panel.shutdown()
            panel.close()
            qInstallMessageHandler(prev_handler)

    def test_kuva_worldstate_squad_join_whisper_stack_and_narrow_panel(self) -> None:
        from datetime import datetime, timedelta, timezone
        from PyQt6.QtWidgets import QCheckBox, QComboBox, QLabel, QLineEdit, QPushButton, QWidget
        from src.companion_overlays import WhisperPopupManager, WhisperPopupWindow
        from src.settings_manager import MIN_PANEL_WIDTH
        from src.worldstate_client import parse_worldstate_payload
        from src.worldstate_tab import WorldstateTabWidget

        # 1. Worldstate Kuva Siphon / Flood parsing (Flood sorted first; expired filtered)
        now = datetime.now(tz=timezone.utc)
        raw_ws = {
            "timestamp": now.isoformat(),
            "kuva": [
                {
                    "node": "Adaro (Sedna)",
                    "enemy": "Grineer",
                    "type": "Extermination",
                    "isFlood": False,
                    "activation": (now - timedelta(minutes=10)).isoformat(),
                    "expiry": (now + timedelta(minutes=35)).isoformat(),
                },
                {
                    "node": "Cassini (Saturn)",
                    "enemy": "Grineer",
                    "type": "Capture",
                    "isFlood": True,
                    "activation": (now - timedelta(minutes=5)).isoformat(),
                    "expiry": (now + timedelta(minutes=50)).isoformat(),
                },
                {
                    "node": "Expired (Mars)",
                    "enemy": "Grineer",
                    "type": "Survival",
                    "isFlood": False,
                    "expiry": (now - timedelta(minutes=1)).isoformat(),
                },
            ],
        }
        snap = parse_worldstate_payload(raw_ws, lang="zh_CN", now=now)
        self.assertEqual(len(snap.kuva), 2)
        self.assertTrue(snap.kuva[0].is_flood)
        self.assertEqual(snap.kuva[0].node, "Cassini (Saturn)")
        self.assertFalse(snap.kuva[1].is_flood)

        ws_tab = WorldstateTabWidget(initial_lang="zh_CN")
        try:
            ws_tab._snapshot = snap
            ws_tab._active_subview = "invasions"
            ws_tab._render_current_view(preserve_scroll=False)
            self._app.processEvents()
            texts = [lbl.text() for lbl in ws_tab.findChildren(QLabel)]
            # Kuva Siphon / Flood section has been intentionally removed from the Invasions sub-tab
            self.assertFalse(any("赤毒洪潮" in t for t in texts))
            self.assertFalse(any("赤毒虹吸器" in t for t in texts))
        finally:
            ws_tab.shutdown()
            ws_tab.close()

        # 2. Squad Join popup hides copy buttons and blocks clipboard copy
        cb = QApplication.clipboard()
        cb.setText("UNCHANGED_SENTINEL")
        sq_pop = WhisperPopupWindow(lang="zh_CN")
        try:
            sq_pop.show_squad_event("player_joined", "TeammateOne", timestamp_str="12:00:00")
            self._app.processEvents()
            self.assertTrue(sq_pop.isVisible())
            self.assertFalse(sq_pop._action_row.isVisible())
            self.assertFalse(sq_pop._btn_copy_w.isVisible())
            self.assertFalse(sq_pop._btn_copy_inv.isVisible())
            sq_pop._copy_whisper_cmd()
            sq_pop._copy_invite_cmd()
            self.assertEqual(cb.text(), "UNCHANGED_SENTINEL")
        finally:
            sq_pop.dismiss()

        # 3. Multiple simultaneous Whisper/Squad popups stack vertically with 8px gap and reflow on dismiss
        mgr = WhisperPopupManager(lang="zh_CN", auto_hide_ms=10000)
        try:
            p1 = mgr.show_whisper("BuyerOne", raw_message="wtb riven 100p")
            p2 = mgr.show_whisper("BuyerTwo", raw_message="wtb mod 50p")
            p3 = mgr.show_squad_event("player_joined", "SquadMate")
            self._app.processEvents()
            self.assertEqual(len(mgr.active_popups), 3)
            assert p1 is not None and p2 is not None and p3 is not None
            r1, r2, r3 = p1.geometry(), p2.geometry(), p3.geometry()
            self.assertFalse(r1.intersects(r2))
            self.assertFalse(r2.intersects(r3))
            self.assertFalse(r1.intersects(r3))
            self.assertEqual(r1.y() - (r2.y() + r2.height()), WhisperPopupManager.STACK_GAP_PX)
            self.assertEqual(r2.y() - (r3.y() + r3.height()), WhisperPopupManager.STACK_GAP_PX)

            # Dismiss bottom popup -> remaining 2 reflow cleanly downward without overlap
            p1.dismiss()
            self._app.processEvents()
            self.assertEqual(len(mgr.active_popups), 2)
            r2_after, r3_after = p2.geometry(), p3.geometry()
            self.assertGreater(r2_after.y(), r2.y())
            self.assertFalse(r2_after.intersects(r3_after))
            self.assertEqual(r2_after.y() - (r3_after.y() + r3_after.height()), WhisperPopupManager.STACK_GAP_PX)
        finally:
            mgr.dismiss()

        # 4. Control Panel narrow-width zero-overlap verification (zh_CN & en_US at 15px & 20px)
        for lang in ("zh_CN", "en_US"):
            for fpx in (15, 20):
                s = UserSettings(overlay_font_size=fpx)
                panel = RivenControlPanel(settings=s, initial_ui_lang=lang, is_admin=False)
                try:
                    panel._hotkeys_expanded = True
                    panel._hotkeys_body.show()
                    panel._advanced_expanded = True
                    panel._advanced_body.show()
                    panel.resize(MIN_PANEL_WIDTH, 1100)
                    panel.show()
                    self._app.processEvents()
                    if lang == "zh_CN":
                        self.assertLessEqual(panel._scroll_content.minimumSizeHint().width(), MIN_PANEL_WIDTH)
                    for container in (panel._header_box, panel._scroll_content):
                        leaves = [
                            w for w in container.findChildren(QWidget)
                            if w.isVisible()
                            and isinstance(w, (QPushButton, QCheckBox, QComboBox, QLineEdit, QLabel))
                            and w.objectName() not in ("WrapChkLabel", "WrapSectionLabel")
                            and not isinstance(w.parentWidget(), (QComboBox, QLineEdit))
                        ]
                        rects = [(w, w.rect().translated(w.mapTo(container, w.rect().topLeft()))) for w in leaves]
                        for i in range(len(rects)):
                            w1, rect1 = rects[i]
                            for j in range(i + 1, len(rects)):
                                w2, rect2 = rects[j]
                                if w1.isAncestorOf(w2) or w2.isAncestorOf(w1):
                                    continue
                                inter = rect1.intersected(rect2)
                                self.assertFalse(
                                    inter.width() > 2 and inter.height() > 2,
                                    f"Overlap in {lang} {fpx}px: {w1.objectName()} vs {w2.objectName()} ({inter.getRect()})",
                                )
                finally:
                    panel.shutdown()
                    panel.close()

    def test_unified_notification_toast_categories_stacking_actions_and_no_tray_showmessage(self) -> None:
        from pathlib import Path
        from PyQt6.QtCore import Qt
        from PyQt6.QtWidgets import QPushButton
        from src.companion_overlays import WhisperPopupManager

        # 1. Verify main.py no longer calls Windows native tray show_message / showMessage
        main_src = Path("main.py").read_text(encoding="utf-8")
        self.assertNotIn("show_message(", main_src)
        self.assertNotIn("showMessage(", main_src)

        # 2. Verify all unified notification categories create, stack, support optional actions, and clean up
        mgr = WhisperPopupManager(lang="zh_CN", auto_hide_ms=10000)
        clicked_actions: list[str] = []
        try:
            p_whisper = mgr.show_whisper("TraderOne", raw_message="wtb riven 200p")
            p_squad = mgr.show_squad_event("invite_received", "SquadLead")
            p_arb = mgr.show_arbitration_alert(
                "Casta (谷神星 · 防御)",
                "S 级高效率仲裁已开始",
                actions=[("查看详情", lambda: clicked_actions.append("arb"))],
            )
            p_ws = mgr.show_notification(
                "奥罗金催化剂蓝图入侵",
                "塞德娜 · Grineer vs Corpus",
                category="worldstate",
                actions=[("查看详情", lambda: clicked_actions.append("ws"))],
            )
            p_wish = mgr.show_notification(
                "Wisp Prime 蓝图",
                "当前最低价 15p ≤ 目标 20p",
                category="wishlist",
            )
            self._app.processEvents()

            popups = [p_whisper, p_squad, p_arb, p_ws, p_wish]
            self.assertTrue(all(p is not None and p.isVisible() for p in popups))
            self.assertEqual(len(mgr.active_popups), 5)

            # Non-focus-stealing window flag + NoFocus on all buttons
            for p in popups:
                assert p is not None
                self.assertTrue(bool(p.windowFlags() & Qt.WindowType.WindowDoesNotAcceptFocus))
                for btn in p.findChildren(QPushButton):
                    self.assertEqual(btn.focusPolicy(), Qt.FocusPolicy.NoFocus)

            # Verify category modes & semantic badge colors
            assert p_arb is not None and p_ws is not None and p_wish is not None
            self.assertEqual(p_arb.current_mode, "arbitration_fav")
            self.assertIn(p_arb._tokens["success_text"], p_arb._card.styleSheet())
            self.assertEqual(p_ws.current_mode, "worldstate")
            self.assertIn("#6D28D9" if p_ws._tokens["is_light"] else "#A78BFA", p_ws._card.styleSheet())
            self.assertEqual(p_wish.current_mode, "wishlist")
            self.assertIn(p_wish._tokens["warning_text"], p_wish._card.styleSheet())

            # Optional action bar: shown when actions passed, hidden when empty
            self.assertTrue(p_ws._custom_action_row.isVisible())
            self.assertEqual(len(p_ws._custom_action_btns), 1)
            p_ws._custom_action_btns[0].click()
            self.assertEqual(clicked_actions, ["ws"])
            self.assertFalse(p_wish._custom_action_row.isVisible())

            # Vertical stacking: zero overlap among all 5 active notifications
            rects = [p.geometry() for p in popups if p is not None]
            for i in range(len(rects)):
                for j in range(i + 1, len(rects)):
                    self.assertFalse(
                        rects[i].intersects(rects[j]),
                        f"Toast {i} {rects[i].getRect()} overlapped toast {j} {rects[j].getRect()}",
                    )

            # Dismiss one middle notification and verify stack reflows
            p_arb.dismiss()
            self._app.processEvents()
            self.assertEqual(len(mgr.active_popups), 4)
        finally:
            mgr.shutdown()
            self._app.processEvents()
            self.assertEqual(len(mgr.active_popups), 0)
            self.assertFalse(mgr.isVisible())


class TestMainTabFadeAnimation(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])

    def test_main_tab_switch_fade_animation_and_cleanup(self) -> None:
        import time
        from PyQt6.QtCore import (
            QAbstractAnimation,
            QEasingCurve,
            QParallelAnimationGroup,
            QPoint,
            QPropertyAnimation,
        )
        from PyQt6.QtWidgets import QGraphicsOpacityEffect

        panel = RivenControlPanel(settings=UserSettings(), initial_ui_lang="zh_CN")
        try:
            # Cold start: no animation running, no lingering opacity effect, tabBar remains NoFocus
            self.assertEqual(panel._main_tabs.tabBar().focusPolicy(), Qt.FocusPolicy.NoFocus)
            self.assertIsNone(panel._tab_fade_anim)
            self.assertIsNone(panel._main_tabs.currentWidget().graphicsEffect())

            # Rightward switch (0 -> relic_idx) -> parallel OutCubic fade (0.15->1.0) + slide (+14px->0)
            relic_idx = panel._main_tabs.indexOf(panel._main_tab_widgets["relic"])
            self.assertGreater(relic_idx, 0)
            panel._main_tabs.setCurrentIndex(relic_idx)
            relic_w = panel._main_tab_widgets["relic"]

            grp1 = panel._tab_fade_anim
            self.assertIsInstance(grp1, QParallelAnimationGroup)
            assert isinstance(grp1, QParallelAnimationGroup)
            self.assertEqual(grp1.animationCount(), 2)
            self.assertEqual(grp1.state(), QAbstractAnimation.State.Running)
            self.assertIsInstance(relic_w.graphicsEffect(), QGraphicsOpacityEffect)

            op1 = grp1.animationAt(0)
            pos1 = grp1.animationAt(1)
            self.assertIsInstance(op1, QPropertyAnimation)
            self.assertIsInstance(pos1, QPropertyAnimation)
            assert isinstance(op1, QPropertyAnimation) and isinstance(pos1, QPropertyAnimation)
            self.assertGreaterEqual(op1.duration(), 190)
            self.assertLessEqual(op1.duration(), 220)
            self.assertAlmostEqual(float(op1.startValue()), 0.15, places=2)
            self.assertAlmostEqual(float(op1.endValue()), 1.0, places=2)
            self.assertEqual(op1.easingCurve().type(), QEasingCurve.Type.OutCubic)
            self.assertEqual(pos1.startValue(), QPoint(14, 0))
            self.assertEqual(pos1.endValue(), QPoint(0, 0))
            self.assertEqual(pos1.easingCurve().type(), QEasingCurve.Type.OutCubic)

            # Rapid leftward switch (relic_idx -> wiki_idx < relic_idx) -> stops grp1, resets relic pos & effect, slides -14px->0
            wiki_idx = panel._main_tabs.indexOf(panel._main_tab_widgets["resource_wiki"])
            self.assertGreaterEqual(wiki_idx, 0)
            self.assertLess(wiki_idx, relic_idx)
            panel._main_tabs.setCurrentIndex(wiki_idx)
            wiki_w = panel._main_tab_widgets["resource_wiki"]

            self.assertIsNone(relic_w.graphicsEffect())
            self.assertEqual(relic_w.pos(), QPoint(0, 0))
            grp2 = panel._tab_fade_anim
            self.assertIsInstance(grp2, QParallelAnimationGroup)
            self.assertIsNot(grp2, grp1)
            assert isinstance(grp2, QParallelAnimationGroup)
            pos2 = grp2.animationAt(1)
            assert isinstance(pos2, QPropertyAnimation)
            self.assertEqual(pos2.startValue(), QPoint(-14, 0))
            self.assertEqual(pos2.endValue(), QPoint(0, 0))
            self.assertIsInstance(wiki_w.graphicsEffect(), QGraphicsOpacityEffect)

            # Wait for animation to complete -> pos must be (0, 0) and effect uninstalled immediately
            deadline = time.monotonic() + 1.0
            while panel._tab_fade_anim is not None and time.monotonic() < deadline:
                self._app.processEvents()
                time.sleep(0.015)
            self._app.processEvents()

            self.assertIsNone(panel._tab_fade_anim)
            self.assertIsNone(panel._tab_fade_target)
            self.assertIsNone(wiki_w.graphicsEffect())
            self.assertEqual(wiki_w.pos(), QPoint(0, 0))
        finally:
            panel.shutdown()
            panel.close()

    def test_paper_brutal_theme_registration_qss_badges_and_icons(self) -> None:
        from src.i18n import I18N
        from src.settings_manager import (
            THEME_PRESET_ORDER,
            THEME_PRESETS,
            is_paper_brutal_theme,
            resolve_theme_colors,
        )

        self.assertIn("paper_brutal", THEME_PRESET_ORDER)
        self.assertIn("paper_brutal", THEME_PRESETS)
        pb = resolve_theme_colors("paper_brutal")
        self.assertEqual(pb["bg"], "#F7F3EC")
        self.assertEqual(pb["border"], "#181818")
        self.assertEqual(pb["accent"], "#D62828")
        self.assertEqual(pb["text"], "#181818")
        self.assertTrue(is_paper_brutal_theme(pb))
        self.assertEqual(I18N.t("panel.theme_preset_paper_brutal", "zh_CN"), "复古纸刊")

        panel = RivenControlPanel(
            settings=UserSettings(theme_preset="paper_brutal"),
            initial_ui_lang="zh_CN",
        )
        try:
            qss = panel.styleSheet()
            self.assertIn("#F7F3EC", qss)
            self.assertIn("#D62828", qss)
            self.assertIn("border-right: 4px solid #181818", qss)
            self.assertIn("border-bottom: 4px solid #181818", qss)
            self.assertIn("background-color: transparent;", qss)
            for forbidden in ("box-shadow", "transition", "var("):
                self.assertNotIn(forbidden, qss)

            # Verify tabs render crisp icons & retain NoFocus
            self.assertEqual(panel._main_tabs.tabBar().focusPolicy(), Qt.FocusPolicy.NoFocus)
            for i in range(panel._main_tabs.count()):
                self.assertFalse(panel._main_tabs.tabIcon(i).isNull())

            # Load worldstate, relic, and resource_wiki under paper_brutal
            ws = panel._ensure_tab_loaded("worldstate")
            rel = panel._ensure_tab_loaded("relic")
            wiki = panel._ensure_tab_loaded("resource_wiki")
            assert ws is not None and rel is not None and wiki is not None
            for tab_w in (ws, rel, wiki):
                tq = tab_w.styleSheet()
                self.assertIn("border-right: 4px solid #181818", tq)
                for forbidden in ("box-shadow", "transition", "var("):
                    self.assertNotIn(forbidden, tq)

            # Verify square editorial badges in worldstate & relic
            ws_badge = ws._make_badge("钢铁", "#5C1D24", "#FCA5A5")
            self.assertIn("border: 1px solid #181818", ws_badge.styleSheet())
            self.assertIn("border-radius: 2px", ws_badge.styleSheet())
            rel_badge = rel._make_badge("在库", "#10B981")
            self.assertIn("border: 1px solid #181818", rel_badge.styleSheet())
            self.assertIn("border-radius: 2px", rel_badge.styleSheet())

            # Switching back to dark preset removes Neo-Brutalist hard shadow cleanly
            idx_dark = panel._cmb_theme_preset.findData("orokin_void")
            self.assertGreaterEqual(idx_dark, 0)
            panel._cmb_theme_preset.setCurrentIndex(idx_dark)
            self.assertNotIn("border-right: 4px solid #181818", panel.styleSheet())
        finally:
            panel.shutdown()
            panel.close()

    def test_dropdown_popup_and_collapsible_animations_and_cleanup(self) -> None:
        import time
        from PyQt6.QtCore import (
            QAbstractAnimation,
            QEasingCurve,
            QParallelAnimationGroup,
            QPropertyAnimation,
        )
        from PyQt6.QtWidgets import QGraphicsOpacityEffect

        panel = RivenControlPanel(settings=UserSettings(), initial_ui_lang="zh_CN")
        try:
            # 1. Collapsible dropdown section reveal animation (fade 0.15->1.0 + drop-in -10px->0)
            panel._toggle_hotkeys_section()
            self.assertTrue(panel._hotkeys_expanded)
            key = id(panel._hotkeys_body)
            self.assertIn(key, panel._dropdown_anims)
            grp, target, _unused = panel._dropdown_anims[key]
            self.assertIs(target, panel._hotkeys_body)
            self.assertIsInstance(grp, QParallelAnimationGroup)
            self.assertEqual(grp.animationCount(), 2)
            self.assertEqual(grp.state(), QAbstractAnimation.State.Running)
            self.assertIsInstance(panel._hotkeys_body.graphicsEffect(), QGraphicsOpacityEffect)
            op_a = grp.animationAt(0)
            h_a = grp.animationAt(1)
            assert isinstance(op_a, QPropertyAnimation) and isinstance(h_a, QPropertyAnimation)
            self.assertEqual(op_a.easingCurve().type(), QEasingCurve.Type.OutCubic)
            self.assertEqual(h_a.easingCurve().type(), QEasingCurve.Type.OutCubic)
            self.assertEqual(bytes(h_a.propertyName()), b"maximumHeight")
            self.assertAlmostEqual(float(op_a.startValue()), 0.15, places=2)
            self.assertGreater(int(h_a.endValue()), 0)

            # During and after expand -> hotkeys_body never overlaps advanced header below
            deadline = time.monotonic() + 1.0
            while key in panel._dropdown_anims and time.monotonic() < deadline:
                self._app.processEvents()
                if panel._hotkeys_body.height() > 0:
                    self.assertLessEqual(
                        panel._hotkeys_body.geometry().bottom(),
                        panel._btn_toggle_advanced.geometry().top(),
                    )
                time.sleep(0.015)
            self._app.processEvents()
            self.assertNotIn(key, panel._dropdown_anims)
            self.assertIsNone(panel._hotkeys_body.graphicsEffect())
            self.assertEqual(panel._hotkeys_body.maximumHeight(), 16777215)
            self.assertLessEqual(
                panel._hotkeys_body.geometry().bottom(),
                panel._btn_toggle_advanced.geometry().top(),
            )

            # Collapse hotkeys smoothly -> finishes hidden with maximumHeight == 0
            panel._toggle_hotkeys_section()
            deadline_c = time.monotonic() + 1.0
            while key in panel._dropdown_anims and time.monotonic() < deadline_c:
                self._app.processEvents()
                time.sleep(0.015)
            self._app.processEvents()
            self.assertFalse(panel._hotkeys_body.isVisible())
            self.assertEqual(panel._hotkeys_body.maximumHeight(), 0)
            self.assertIsNone(panel._hotkeys_body.graphicsEffect())

            # Rapid toggle expand -> collapse on advanced section stops previous animation cleanly
            panel._toggle_advanced_section()
            adv_key = id(panel._advanced_body)
            self.assertIn(adv_key, panel._dropdown_anims)
            panel._toggle_advanced_section()
            deadline_adv = time.monotonic() + 1.0
            while adv_key in panel._dropdown_anims and time.monotonic() < deadline_adv:
                self._app.processEvents()
                time.sleep(0.015)
            self._app.processEvents()
            self.assertNotIn(adv_key, panel._dropdown_anims)
            self.assertFalse(panel._advanced_body.isVisible())
            self.assertEqual(panel._advanced_body.maximumHeight(), 0)
            self.assertIsNone(panel._advanced_body.graphicsEffect())

            # 2. QComboBox dropdown popup window animation + hidePopup cleanup
            panel._cmb_theme_preset.showPopup()
            self._app.processEvents()
            popup_grp = panel._cmb_theme_preset._popup_anim
            self.assertIsInstance(popup_grp, QParallelAnimationGroup)
            assert isinstance(popup_grp, QParallelAnimationGroup)
            self.assertEqual(popup_grp.animationCount(), 2)
            panel._cmb_theme_preset.hidePopup()
            self.assertIsNone(panel._cmb_theme_preset._popup_anim)
            popup_win = panel._cmb_theme_preset.view().window()
            if popup_win is not None and popup_win is not panel.window():
                self.assertAlmostEqual(popup_win.windowOpacity(), 1.0, places=2)

            # 3. Expandable content card (ResourceAccordionCard) reveal animation + cleanup
            wiki = panel._ensure_tab_loaded("resource_wiki")
            assert wiki is not None and len(wiki._card_order) > 0
            card = wiki._card_order[0]
            card.set_expanded(True)
            self.assertTrue(card.is_expanded())
            state = getattr(card._detail_box, "_ui_reveal_state", None)
            self.assertIsNotNone(state)
            self.assertIsInstance(card._detail_box.graphicsEffect(), QGraphicsOpacityEffect)
            deadline2 = time.monotonic() + 1.0
            while getattr(card._detail_box, "_ui_reveal_state", None) is not None and time.monotonic() < deadline2:
                self._app.processEvents()
                time.sleep(0.015)
            self._app.processEvents()
            self.assertIsNone(getattr(card._detail_box, "_ui_reveal_state", None))
            self.assertIsNone(card._detail_box.graphicsEffect())
            card.set_expanded(False)
            self.assertIsNone(card._detail_box.graphicsEffect())

            # 4. RetroToggleSwitch replaces all 6 common switches with QCheckBox API + NoFocus + signal
            from PyQt6.QtWidgets import QCheckBox
            from src.control_panel import RetroToggleSwitch

            common_switches = (
                panel._chk_start_monitor,
                panel._chk_auto_hide_focus,
                panel._chk_relic_auto_ee_log,
                panel._chk_whisper_popup,
                panel._chk_squad_popup,
                panel._chk_arb_fav_popup,
            )
            for sw in common_switches:
                self.assertIsInstance(sw, RetroToggleSwitch)
                self.assertIsInstance(sw, QCheckBox)
                self.assertEqual(sw.focusPolicy(), Qt.FocusPolicy.NoFocus)

            toggled_vals: list[bool] = []
            panel._chk_start_monitor.toggled.connect(toggled_vals.append)
            before = panel._chk_start_monitor.isChecked()
            panel._chk_start_monitor.click()
            self._app.processEvents()
            self.assertEqual(panel._chk_start_monitor.isChecked(), not before)
            self.assertEqual(toggled_vals[-1], not before)
            panel._chk_start_monitor.click()
            self._app.processEvents()
            self.assertEqual(panel._chk_start_monitor.isChecked(), before)
        finally:
            panel.shutdown()
            panel.close()


if __name__ == "__main__":
    unittest.main()
