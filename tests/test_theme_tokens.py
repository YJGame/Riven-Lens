"""Unit tests for the WCAG 2.1 theme color auto-healing engine (`src/theme_tokens.py`)."""

from __future__ import annotations

import os
import unittest

from src.settings_manager import (
    THEME_PRESET_ORDER,
    THEME_PRESETS,
    UserSettings,
    adjust_lightness,
    blend_hex,
    build_themed_menu_qss,
    contrast_ratio,
    relative_luminance,
    resolve_safe_theme_tokens,
)


class TestThemeTokensAutoHealing(unittest.TestCase):
    def test_wcag_primitives(self) -> None:
        self.assertAlmostEqual(relative_luminance("#000000"), 0.0, places=5)
        self.assertAlmostEqual(relative_luminance("#FFFFFF"), 1.0, places=5)
        self.assertAlmostEqual(contrast_ratio("#000000", "#FFFFFF"), 21.0, places=2)
        self.assertAlmostEqual(contrast_ratio("#181818", "#181818"), 1.0, places=5)
        self.assertEqual(blend_hex("#000000", "#FFFFFF", 0.0), "#000000")
        self.assertEqual(blend_hex("#000000", "#FFFFFF", 1.0), "#FFFFFF")
        darker = adjust_lightness("#FFFF00", -0.3)
        self.assertLess(relative_luminance(darker), relative_luminance("#FFFF00"))

    def test_white_on_white_auto_heals_text(self) -> None:
        tokens = resolve_safe_theme_tokens("#FFFFFF", "#CCCCCC", "#D62828", "#FFFFFF")
        self.assertTrue(tokens["is_light"])
        self.assertTrue(tokens["healed"])
        self.assertIn("text", tokens["healed_fields"])
        self.assertGreaterEqual(contrast_ratio(tokens["text"], tokens["bg_canvas"]), 4.5)
        self.assertGreaterEqual(contrast_ratio(tokens["text"], tokens["bg_card"]), 4.5)
        self.assertGreaterEqual(contrast_ratio(tokens["text_muted"], tokens["bg_canvas"]), 3.0)

    def test_black_on_black_auto_heals_text(self) -> None:
        tokens = resolve_safe_theme_tokens("#111111", "#444444", "#38BDF8", "#151515")
        self.assertFalse(tokens["is_light"])
        self.assertTrue(tokens["healed"])
        self.assertIn("text", tokens["healed_fields"])
        self.assertGreaterEqual(contrast_ratio(tokens["text"], tokens["bg_canvas"]), 4.5)
        self.assertGreaterEqual(contrast_ratio(tokens["text"], tokens["bg_card"]), 4.5)
        self.assertGreaterEqual(contrast_ratio(tokens["text_muted"], tokens["bg_canvas"]), 3.0)

    def test_neon_yellow_accent_on_cream_auto_heals_accent_text(self) -> None:
        tokens = resolve_safe_theme_tokens("#F7F3EC", "#181818", "#FFFF00", "#181818")
        self.assertTrue(tokens["is_light"])
        self.assertTrue(tokens["healed"])
        self.assertIn("accent_text", tokens["healed_fields"])
        self.assertGreaterEqual(contrast_ratio(tokens["accent_text"], tokens["bg_canvas"]), 3.2)
        self.assertGreaterEqual(contrast_ratio(tokens["accent_text"], tokens["bg_card"]), 3.2)
        # Solid neon yellow button gets dark foreground text (#181818)
        self.assertEqual(tokens["accent_fg"], "#181818")
        # Raw user accent slot is preserved untouched
        self.assertEqual(tokens["accent"], "#FFFF00")

    def test_near_black_border_on_black_bg_auto_heals_border(self) -> None:
        tokens = resolve_safe_theme_tokens("#000000", "#020202", "#38BDF8", "#F3F4F6")
        self.assertFalse(tokens["is_light"])
        self.assertTrue(tokens["healed"])
        self.assertIn("border", tokens["healed_fields"])
        self.assertGreaterEqual(contrast_ratio(tokens["border"], tokens["bg_canvas"]), 1.35)

    def test_all_7_builtin_presets_pass_wcag_and_semantic_checks(self) -> None:
        self.assertEqual(len(THEME_PRESET_ORDER), 7)
        for preset in THEME_PRESET_ORDER:
            palette = THEME_PRESETS[preset]
            tokens = resolve_safe_theme_tokens(
                palette["bg"],
                palette["border"],
                palette["accent"],
                palette["text"],
                preset=preset,
            )
            self.assertGreaterEqual(
                contrast_ratio(tokens["text"], tokens["bg_canvas"]), 4.5, f"{preset} text vs canvas"
            )
            self.assertGreaterEqual(
                contrast_ratio(tokens["text"], tokens["bg_card"]), 4.5, f"{preset} text vs card"
            )
            self.assertGreaterEqual(
                contrast_ratio(tokens["border"], tokens["bg_canvas"]), 1.35, f"{preset} border vs canvas"
            )
            self.assertGreaterEqual(
                contrast_ratio(tokens["accent_text"], tokens["bg_canvas"]), 3.2, f"{preset} accent_text vs canvas"
            )
            self.assertGreaterEqual(
                contrast_ratio(tokens["text_muted"], tokens["bg_canvas"]), 3.0, f"{preset} muted vs canvas"
            )
            for sem_key in ("warning_text", "info_text", "success_text", "danger_text"):
                self.assertGreaterEqual(
                    contrast_ratio(tokens[sem_key], tokens["bg_canvas"]), 3.2, f"{preset} {sem_key} vs canvas"
                )
            menu_qss = build_themed_menu_qss(palette, 12)
            self.assertIn("QMenu", menu_qss)
            self.assertIn(tokens["text"], menu_qss)

    def test_control_panel_shows_heal_hint_without_mutating_saved_hex(self) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PyQt6.QtWidgets import QApplication
        from src.control_panel import RivenControlPanel

        global _TEST_QAPP
        _TEST_QAPP = QApplication.instance() or QApplication([])
        app = _TEST_QAPP
        s = UserSettings(
            theme_preset="custom",
            theme_colors={
                "bg": "#FFFFFF",
                "border": "#FEFEFE",
                "accent": "#FFFF00",
                "text": "#FFFFFF",
            },
        )
        panel = RivenControlPanel(settings=s, initial_ui_lang="zh_CN")
        try:
            # User's saved custom HEX is never destroyed
            self.assertEqual(s.theme_colors["text"], "#FFFFFF")
            self.assertEqual(s.theme_colors["accent"], "#FFFF00")
            # Subtle heal hint is visible and informative
            self.assertFalse(panel._lbl_theme_heal_hint.isHidden())
            self.assertIn("对比度", panel._lbl_theme_heal_hint.text())
            # Switching to a healthy preset hides the heal hint
            idx_pb = panel._cmb_theme_preset.findData("paper_brutal")
            self.assertGreaterEqual(idx_pb, 0)
            panel._cmb_theme_preset.setCurrentIndex(idx_pb)
            app.processEvents()
            self.assertTrue(panel._lbl_theme_heal_hint.isHidden())
        finally:
            panel.shutdown()
            panel.deleteLater()
            app.processEvents()

    def test_overlay_windows_follow_theme_tokens(self) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PyQt6.QtWidgets import QApplication, QWidget
        from src.overlay_ui import RivenOverlayWindow

        global _TEST_QAPP
        _TEST_QAPP = QApplication.instance() or QApplication([])
        app = _TEST_QAPP

        def _all_css(win) -> str:
            parts = [win.styleSheet()]
            for w in win.findChildren(QWidget):
                parts.append(w.styleSheet())
            return "\n".join(parts)

        dark_only_bg = ("rgba(14, 22, 38", "rgba(24, 18, 42", "rgba(8, 15, 28", "rgba(30, 22, 16")
        light_unreadable = ("#FDE68A", "#FDE047", "#86EFAC", "#CBD5E1", "#F8FAFC", "#FEF9C3", "#E0F2FE")
        palettes = {
            "paper_brutal": THEME_PRESETS["paper_brutal"],
            "orokin_void": THEME_PRESETS["orokin_void"],
            "extreme": {"bg": "#FFFFFF", "border": "#FEFEFE", "accent": "#FFFF00", "text": "#FFFFFF"},
        }
        for name, colors in palettes.items():
            win = RivenOverlayWindow(click_through=True, lang="zh_CN", theme_colors=colors)
            try:
                win.show_preview_card()
                win.wm_window.show_drag_preview()
                win.synergy_window.show_drag_preview()
                win.relic_window.show_drag_preview()
                app.processEvents()
                tokens = win._tokens
                for sub in (win.wm_window, win.synergy_window, win.relic_window):
                    self.assertEqual(sub._tokens["text"], tokens["text"], name)
                for title, w in (
                    ("riven", win),
                    ("wm", win.wm_window),
                    ("synergy", win.synergy_window),
                    ("relic", win.relic_window),
                ):
                    css = _all_css(w)
                    if tokens["is_light"]:
                        for bad in dark_only_bg + light_unreadable:
                            self.assertNotIn(bad, css, f"{name}/{title}: {bad}")
                    else:
                        for bad in dark_only_bg[:1]:
                            self.assertNotIn(bad, css, f"{name}/{title}: {bad}")
                # Live theme switch propagates without error
                win.set_theme_colors(THEME_PRESETS["orokin_void"])
                self.assertFalse(win._tokens["is_light"])
                win.set_theme_colors(THEME_PRESETS["paper_brutal"])
                self.assertTrue(win._tokens["is_light"])
                self.assertIn(win._tokens["text"], win.wm_window._wm_panel.styleSheet())
            finally:
                win.hide_all_overlays()
                win.close()
                win.deleteLater()
                app.processEvents()

    def test_whisper_and_snip_popups_follow_theme_tokens(self) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from types import SimpleNamespace
        from PyQt6.QtWidgets import QApplication, QWidget
        from src.companion_overlays import SnipPricePopupWindow, WhisperPopupWindow
        from src.relic_prices import RelicRewardMatch

        global _TEST_QAPP
        _TEST_QAPP = QApplication.instance() or QApplication([])
        app = _TEST_QAPP

        def _all_css(win) -> str:
            parts = [win.styleSheet()]
            for w in win.findChildren(QWidget):
                parts.append(w.styleSheet())
            return "\n".join(parts)

        bad_light_colors = (
            "#FDE68A",
            "#CBD5E1",
            "#F8FAFC",
            "#7DD3FC",
            "#FEE2E2",
            "#A7F3D0",
            "rgba(153, 27, 27",
            "rgba(6, 78, 59",
            "rgba(51, 65, 85",
        )
        palettes = {
            "paper_brutal": THEME_PRESETS["paper_brutal"],
            "orokin_void": THEME_PRESETS["orokin_void"],
            "extreme": {"bg": "#FFFFFF", "border": "#FEFEFE", "accent": "#FFFF00", "text": "#FFFFFF"},
        }
        sample_trade = SimpleNamespace(
            direction="buy",
            item_name_zh="托里德 Prime",
            item_name_en="Torid Prime",
            requested_rank=None,
            requested_subtype="",
            quantity=1,
            offer_platinum=50,
            slang_notes=[("wtb", "求购")],
        )
        sample_mismatch = SimpleNamespace(
            status="mismatch",
            summary_zh="⚠ 报价与挂单不一致",
            summary_en="Mismatch",
            rank_reference_zh="R0: 50p",
            rank_reference_en="R0: 50p",
        )
        sample_match = SimpleNamespace(
            status="match",
            summary_zh="✓ 报价一致",
            summary_en="Match",
            rank_reference_zh="",
            rank_reference_en="",
        )
        sample_snip_items = [
            RelicRewardMatch(
                raw_text="Gauss Prime Chassis",
                matched_zh="高斯 Prime 机体",
                matched_en="Gauss Prime Chassis",
                plat_price=25,
                ducats=100,
                is_vaulted=False,
                recommend_rank=1,
                is_best_ducats=True,
            ),
            RelicRewardMatch(
                raw_text="Blind Rage",
                matched_zh="盲怒",
                matched_en="Blind Rage",
                plat_price=15,
                ducats=0,
                item_category="mod",
                wm_price_status="live",
                wm_live_price=15,
                wm_max_rank_price=45,
                max_rank=10,
                recommend_rank=2,
            ),
        ]

        for name, colors in palettes.items():
            wpop = WhisperPopupWindow(lang="zh_CN", theme_colors=colors)
            spop = SnipPricePopupWindow(lang="zh_CN", theme_colors=colors)
            try:
                # 1. WhisperPopupWindow: trade + mismatch + slang
                wpop.show_whisper(
                    "TennoTester",
                    parsed_trade=sample_trade,
                    price_check=sample_mismatch,
                )
                app.processEvents()
                if wpop._tokens["is_light"]:
                    css = _all_css(wpop)
                    for bad in bad_light_colors:
                        self.assertNotIn(bad, css, f"whisper/{name}/mismatch: {bad}")
                # Switch to match state & live-switch theme
                wpop.update_price_check(0, sample_match)
                if wpop._tokens["is_light"]:
                    css = _all_css(wpop)
                    for bad in bad_light_colors:
                        self.assertNotIn(bad, css, f"whisper/{name}/match: {bad}")
                wpop.set_theme_colors(THEME_PRESETS["orokin_void"])
                self.assertFalse(wpop._tokens["is_light"])
                wpop.set_theme_colors(THEME_PRESETS["paper_brutal"])
                self.assertTrue(wpop._tokens["is_light"])
                self.assertIn(wpop._tokens["text"], wpop._card.styleSheet())

                # 2. SnipPricePopupWindow: results, loading, error & live theme switch
                spop.show_results(sample_snip_items)
                app.processEvents()
                if spop._tokens["is_light"]:
                    css = _all_css(spop)
                    for bad in bad_light_colors:
                        self.assertNotIn(bad, css, f"snip/{name}/results: {bad}")
                spop.show_loading()
                app.processEvents()
                if spop._tokens["is_light"]:
                    css = _all_css(spop)
                    for bad in bad_light_colors:
                        self.assertNotIn(bad, css, f"snip/{name}/loading: {bad}")
                spop.show_error("测试错误")
                app.processEvents()
                if spop._tokens["is_light"]:
                    css = _all_css(spop)
                    for bad in bad_light_colors:
                        self.assertNotIn(bad, css, f"snip/{name}/error: {bad}")
                spop.set_theme_colors(THEME_PRESETS["orokin_void"])
                self.assertFalse(spop._tokens["is_light"])
                spop.set_theme_colors(THEME_PRESETS["paper_brutal"])
                self.assertTrue(spop._tokens["is_light"])
            finally:
                wpop.dismiss()
                wpop.setParent(None)
                wpop.deleteLater()
                spop.dismiss()
                spop.setParent(None)
                spop.deleteLater()
                app.processEvents()


if __name__ == "__main__":
    unittest.main()
