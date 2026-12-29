"""Unit tests for UX Batch 2 improvements:
1. Reload/query feedback & button disable states
2. Context menus & clipboard copy helpers
3. Empty-state guidance buttons (Clear Filters / Retry)
4. Responsive wrapping grid for Relic & Resource Wiki filter bars
5. Habit persistence (last_main_tab_key, last_subview_keys, watchlist collapse, relic/orders filters)
"""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PyQt6.QtWidgets import QApplication, QGridLayout

from src.control_panel import RivenControlPanel
from src.player_builds_dialog import PlayerBuildsDialog
from src.settings_manager import (
    UserSettings,
    load_user_settings,
    save_user_settings,
    update_ui_habit_fields,
)


class TestUXBatch2(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])

    def test_habit_settings_roundtrip_and_control_panel_restore(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {"APPDATA": tmp}, clear=False):
                cfg = Path(tmp) / "RivenLens" / "user_settings.json"
                base = UserSettings()
                save_user_settings(base, path=cfg)

                update_ui_habit_fields(
                    path=cfg,
                    last_main_tab_key="relic",
                    subview_pair=("worldstate", "fissures"),
                    market_watchlist_collapsed=False,
                    relic_sort_mode="ev_rad",
                    relic_status_filter="active",
                    relic_tier_filter="Axi",
                    my_orders_side_filter="buy",
                    my_orders_sort_key="price",
                    my_orders_sort_asc=False,
                )
                update_ui_habit_fields(path=cfg, subview_pair=("resources", "mods"))
                update_ui_habit_fields(path=cfg, subview_pair=("relics", "ducanator"))

                loaded = load_user_settings(path=cfg)
                self.assertEqual(loaded.last_main_tab_key, "relic")
                self.assertEqual(loaded.last_subview_keys.get("worldstate"), "fissures")
                self.assertEqual(loaded.last_subview_keys.get("resources"), "mods")
                self.assertEqual(loaded.last_subview_keys.get("relics"), "ducanator")
                self.assertFalse(loaded.market_watchlist_collapsed)
                self.assertEqual(loaded.relic_sort_mode, "ev_rad")
                self.assertEqual(loaded.relic_status_filter, "active")
                self.assertEqual(loaded.relic_tier_filter, "Axi")
                self.assertEqual(loaded.my_orders_side_filter, "buy")
                self.assertEqual(loaded.my_orders_sort_key, "price")
                self.assertFalse(loaded.my_orders_sort_asc)

                # Verify RivenControlPanel restores last_main_tab_key & tab habits cleanly
                panel = RivenControlPanel(loaded, initial_ui_lang="zh_CN")
                try:
                    cur_w = panel._main_tabs.currentWidget()
                    self.assertEqual(panel._tab_key_for_widget(cur_w), "relic")
                    relic_tab = panel._tab_instances["relic"]
                    self.assertEqual(relic_tab._status_filter, "active")
                    self.assertEqual(relic_tab._tier_filter, "Axi")
                    self.assertEqual(relic_tab._sort_mode, "ev_rad")
                    self.assertTrue(relic_tab._ducanator_mode)

                    # Verify responsive wrapping _FlowLayout on Relic filters & QGridLayout on Resource Wiki subview bar
                    from src.relic_tab import _FlowLayout

                    self.assertIsInstance(relic_tab._relic_filters_wrap.layout().itemAt(0).layout(), _FlowLayout)
                    rw_tab = panel._ensure_tab_loaded("resource_wiki")
                    self.assertIsNotNone(rw_tab)
                    self.assertIsInstance(rw_tab._subview_drawer.layout(), QGridLayout)
                    self.assertFalse(rw_tab._subview_drawer.isVisibleTo(rw_tab))
                    self.assertEqual(rw_tab._active_subview, "mods")

                    # Verify MarketPriceTab watchlist collapse habit restored
                    mk_tab = panel._ensure_tab_loaded("market_price")
                    self.assertIsNotNone(mk_tab)
                    self.assertTrue(mk_tab._watchlist_expanded)

                    # Verify MyOrdersTab side & sort habits restored + empty-state guidance button exists
                    ord_tab = panel._ensure_tab_loaded("my_orders")
                    self.assertIsNotNone(ord_tab)
                    self.assertEqual(ord_tab._order_type_filter, "buy")
                    self.assertEqual(ord_tab._sort_key, "price")
                    self.assertTrue(ord_tab._sort_desc)
                    self.assertTrue(hasattr(ord_tab, "_btn_empty_action"))
                finally:
                    panel.close()
                    panel.deleteLater()

    def test_player_builds_reload_feedback_and_slot_copy(self) -> None:
        dlg = PlayerBuildsDialog(
            kind="warframe",
            lang="zh_CN",
        )
        dlg.show_for_entity("Khora Prime", "Khora Prime")
        try:
            dlg._on_reload_clicked()
            self.assertIn("已刷新", dlg._btn_reload.text())
            dlg._copy_slot_name("持久力 Prime")
            self.assertIn("持久力 Prime", dlg._lbl_footer_hint.text())
            cb = QApplication.clipboard()
            if cb is not None:
                self.assertEqual(cb.text(), "持久力 Prime")

            # Verify right-click QMenu has explicit item color & no dark-on-dark conflict
            menu = dlg.build_slot_context_menu(dlg, "过度延展")
            try:
                qss = menu.styleSheet()
                self.assertIn("QMenu::item {", qss)
                self.assertIn("background-color: transparent;", qss)
                self.assertIn("QMenu::item:selected {", qss)
                self.assertIn("QMenu::item:disabled {", qss)
                self.assertIn("QMenu::separator {", qss)
                import re
                m_bg = re.search(r"QMenu\s*\{[^}]*background-color:\s*(#[0-9A-Fa-f]{6})", qss)
                m_fg = re.search(r"QMenu::item\s*\{[^}]*color:\s*(#[0-9A-Fa-f]{6})", qss)
                self.assertIsNotNone(m_bg)
                self.assertIsNotNone(m_fg)
                self.assertNotEqual(m_bg.group(1).upper(), m_fg.group(1).upper())
            finally:
                menu.deleteLater()

            # Verify light custom theme adaptation
            from src.settings_manager import build_themed_menu_qss
            light_qss = build_themed_menu_qss({"bg": "#F4F6FA", "accent": "#2563EB", "text": "#111827"}, 13)
            self.assertIn("color: #111827;", light_qss)
            self.assertIn("rgba(0, 0, 0, 0.14)", light_qss)
        finally:
            dlg.close()
            dlg.deleteLater()


if __name__ == "__main__":
    unittest.main()
