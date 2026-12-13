"""Unit tests for Phase 2 slimming: lazy tabs, lazy Codex subviews, and deferred CV/OCR imports."""

from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path


class TestLazyLoading(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        from PyQt6.QtWidgets import QApplication

        cls._app = QApplication.instance() or QApplication([])

    def test_control_panel_lazy_tabs_and_cross_tab_jump(self) -> None:
        from src.control_panel import RivenControlPanel
        from src.settings_manager import UserSettings

        panel = RivenControlPanel(settings=UserSettings(), initial_ui_lang="zh_CN")
        try:
            # Default first tab is `settings`; all 7 independent tabs must start unloaded
            self.assertTrue(panel.is_tab_loaded("settings"))
            for key in (
                "worldstate",
                "arbitration",
                "my_orders",
                "market_price",
                "wishlist",
                "relic",
                "resource_wiki",
            ):
                self.assertFalse(panel.is_tab_loaded(key), f"Tab {key} should not be eagerly loaded")

            # Global theme / font / language broadcasts must NOT prematurely wake unloaded tabs
            panel.set_font_size(14)
            panel.retranslate_ui("en_US")
            self.assertFalse(panel.is_tab_loaded("relic"))
            self.assertFalse(panel.is_tab_loaded("resource_wiki"))

            # Switching to a tab via QTabWidget instantiates it on demand
            rw_idx = panel._main_tabs.indexOf(panel._main_tab_widgets["resource_wiki"])
            self.assertGreaterEqual(rw_idx, 0)
            panel._main_tabs.setCurrentIndex(rw_idx)
            self.assertTrue(panel.is_tab_loaded("resource_wiki"))
            self.assertFalse(panel.is_tab_loaded("relic"))

            # Cross-tab jump wakes target tab automatically
            panel._jump_to_relic("Lith C7")
            self.assertTrue(panel.is_tab_loaded("relic"))
            self.assertEqual(panel._main_tabs.currentWidget(), panel._main_tab_widgets["relic"])

            panel._jump_to_market_item("wisp_prime_set")
            self.assertTrue(panel.is_tab_loaded("market_price"))
            self.assertEqual(panel._main_tabs.currentWidget(), panel._main_tab_widgets["market_price"])
        finally:
            panel.shutdown()
            panel.close()

    def test_control_panel_eagerly_loads_custom_first_tab_only(self) -> None:
        from src.control_panel import RivenControlPanel
        from src.settings_manager import UserSettings

        settings = UserSettings(
            main_tab_order=[
                "relic",
                "settings",
                "worldstate",
                "arbitration",
                "my_orders",
                "market_price",
                "wishlist",
                "resource_wiki",
            ]
        )
        panel = RivenControlPanel(settings=settings, initial_ui_lang="zh_CN")
        try:
            self.assertTrue(panel.is_tab_loaded("settings"))
            self.assertTrue(panel.is_tab_loaded("relic"))
            for key in ("worldstate", "arbitration", "my_orders", "market_price", "wishlist", "resource_wiki"):
                self.assertFalse(panel.is_tab_loaded(key), f"Non-first tab {key} should stay unloaded")
        finally:
            panel.shutdown()
            panel.close()

    def test_resource_wiki_lazy_subviews(self) -> None:
        from src.resource_wiki_tab import ResourceWikiTabWidget

        tab = ResourceWikiTabWidget(initial_lang="zh_CN")
        try:
            self.assertTrue(tab.is_subview_loaded("resources"))
            self.assertFalse(tab.is_subview_loaded("mods"))
            self.assertFalse(tab.is_subview_loaded("warframes"))
            self.assertFalse(tab.is_subview_loaded("weapons"))

            # Broadcasts keep unloaded subviews untouched
            tab.set_language("en_US")
            tab.set_font_size(14)
            self.assertFalse(tab.is_subview_loaded("mods"))
            self.assertFalse(tab.is_subview_loaded("warframes"))
            self.assertFalse(tab.is_subview_loaded("weapons"))

            # Clicking chip loads only that subview
            tab._btn_sub_mods.click()
            self.assertTrue(tab.is_subview_loaded("mods"))
            self.assertFalse(tab.is_subview_loaded("warframes"))
            self.assertFalse(tab.is_subview_loaded("weapons"))

            tab._btn_sub_warframes.click()
            self.assertTrue(tab.is_subview_loaded("warframes"))
            self.assertFalse(tab.is_subview_loaded("weapons"))

            tab._btn_sub_weapons.click()
            self.assertTrue(tab.is_subview_loaded("weapons"))
        finally:
            tab.shutdown()
            tab.close()

    def test_cold_start_does_not_import_cv2_or_onnxruntime(self) -> None:
        project_root = Path(__file__).resolve().parent.parent
        probe = (
            "import json, sys; "
            "import main; "
            "from PyQt6.QtWidgets import QApplication; "
            "from src.control_panel import RivenControlPanel; "
            "from src.settings_manager import UserSettings; "
            "app = QApplication([]); "
            "p = RivenControlPanel(settings=UserSettings()); "
            "res = {k: (k in sys.modules) for k in ('cv2', 'onnxruntime', 'numpy', 'rapidocr_onnxruntime')}; "
            "p.shutdown(); p.close(); "
            "print(json.dumps(res))"
        )
        proc = subprocess.run(
            [sys.executable, "-c", probe],
            cwd=str(project_root),
            capture_output=True,
            text=True,
            timeout=30,
            check=True,
        )
        loaded = json.loads(proc.stdout.strip().splitlines()[-1])
        self.assertFalse(loaded["cv2"], f"cv2 should not be loaded at cold start: {loaded}")
        self.assertFalse(loaded["onnxruntime"], f"onnxruntime should not be loaded at cold start: {loaded}")
        self.assertFalse(loaded["rapidocr_onnxruntime"], f"rapidocr_onnxruntime should not be loaded: {loaded}")
        self.assertFalse(loaded["numpy"], f"numpy should not be loaded at cold start: {loaded}")


if __name__ == "__main__":
    unittest.main()
