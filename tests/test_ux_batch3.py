"""Tests for UX/Visual Polish Batch 3:
1. Mod right-click 'View Max-Rank Stats & Drops' popup in PlayerBuildsDialog.
2. Ctrl+F active search focus & Esc progressive close/clear in RivenControlPanel.
3. Fissure reset button label restoration & 4px thin horizontal scrollbar in MarketPriceTab.
"""

from __future__ import annotations

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QKeyEvent
from PyQt6.QtWidgets import QApplication, QPushButton


class TestUxBatch3(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])

    def test_mod_detail_lookup_context_menu_and_popup(self) -> None:
        from src.player_builds_dialog import (
            ModDetailPopup,
            PlayerBuildsDialog,
            lookup_mod_detail_info,
        )

        info_zh = lookup_mod_detail_info("盲怒", is_zh=True)
        self.assertTrue(info_zh["stats_text"])
        self.assertEqual(info_zh["polarity"].lower(), "madurai")
        self.assertEqual(info_zh["drain"], 16)
        self.assertGreaterEqual(len(info_zh["sources"]), 1)
        self.assertLessEqual(len(info_zh["sources"]), 3)

        info_en = lookup_mod_detail_info("Blind Rage", is_zh=False)
        self.assertIn("Ability Strength", info_en["stats_text"])

        dlg = PlayerBuildsDialog(lang="zh_CN")
        try:
            dlg.show_for_entity("Khora Prime", "warframe")
            menu = dlg.build_slot_context_menu(dlg, "盲怒", raw_mod_name="盲怒")
            texts = [a.text() for a in menu.actions() if not a.isSeparator()]
            self.assertTrue(any("复制" in t for t in texts))
            self.assertTrue(any("满级属性" in t for t in texts))
            self.assertIn("QMenu::item", menu.styleSheet())
            menu.deleteLater()

            popup = dlg.show_mod_detail_popup(dlg, "盲怒")
            self.assertIsInstance(popup, ModDetailPopup)
            self.assertTrue(popup.isVisible())
            # Esc closes popup (WA_DeleteOnClose destroys C++ wrapper on close)
            ev = QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier)
            popup.keyPressEvent(ev)
            self._app.processEvents()
            closed = False
            try:
                closed = not popup.isVisible()
            except RuntimeError:
                closed = True
            self.assertTrue(closed)
        finally:
            dlg.close()

    def test_ctrl_f_and_escape_progressive_in_control_panel(self) -> None:
        from src.control_panel import RivenControlPanel
        from src.settings_manager import UserSettings

        panel = RivenControlPanel(UserSettings())
        try:
            panel.show()
            self._app.processEvents()

            # Switch to Relic tab, verify Ctrl+F focuses & selects text
            panel.select_main_tab("relic")
            self._app.processEvents()
            rel_tab = panel._tab_instances.get("relic")
            self.assertIsNotNone(rel_tab)
            rel_inp = rel_tab.get_active_search_input()
            self.assertIsNotNone(rel_inp)
            rel_inp.setText("Lith")
            self.assertTrue(panel.focus_active_search())
            self.assertEqual(rel_inp.selectedText(), "Lith")

            # Esc on focused non-empty search clears it
            self.assertTrue(panel.handle_escape_shortcut())
            self.assertEqual(rel_inp.text(), "")

            # Esc on empty search does not hide the main panel
            self.assertFalse(panel.handle_escape_shortcut())
            self.assertTrue(panel.isVisible())

            # Switch to Resource Wiki tab and verify Ctrl+F resolves active subview search
            panel.select_main_tab("resource_wiki")
            self._app.processEvents()
            wiki_tab = panel._tab_instances.get("resource_wiki")
            self.assertIsNotNone(wiki_tab)
            wiki_inp = wiki_tab.get_active_search_input()
            self.assertIsNotNone(wiki_inp)
            self.assertTrue(panel.focus_active_search())
        finally:
            panel.shutdown()
            panel.close()

    def test_worldstate_fissure_reset_text_and_market_scrollbar_height(self) -> None:
        from src.control_panel import RivenControlPanel
        from src.settings_manager import UserSettings

        panel = RivenControlPanel(UserSettings())
        try:
            panel.select_main_tab("market_price")
            self._app.processEvents()
            mp = panel._tab_instances.get("market_price")
            self.assertIsNotNone(mp)
            qss = mp.styleSheet()
            self.assertIn("QScrollArea#MarketChipScroll QScrollBar:horizontal", qss)
            self.assertIn("height: 4px;", qss)

            panel.select_main_tab("worldstate")
            self._app.processEvents()
            ws = panel._tab_instances.get("worldstate")
            self.assertIsNotNone(ws)
            ws.set_subview("fissures")
            self._app.processEvents()
            reset_btns = [
                b for b in ws.findChildren(QPushButton)
                if "重置全部裂缝筛选条件" in (b.toolTip() or "")
            ]
            for b in reset_btns:
                self.assertIn("重置", b.text())
                self.assertGreater(b.maximumWidth(), 30)
            self.assertIn("Consolas", ws.styleSheet())
        finally:
            panel.shutdown()
            panel.close()


if __name__ == "__main__":
    unittest.main()
