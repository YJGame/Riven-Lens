"""Unit tests for:
  1. Positive-only 6 compound elements & exact `+111.2% 病毒伤害` -> 99% S-grade math.
  2. Void Relic 4-column X-coordinate OCR splitting (fixing glued-row bug) & 4-row UI.
  3. Reroll mode `3+1-` / `2+1-` + S-grade independent compound-element synergy popup.
  4. All 4 independent draggable overlay windows (`riven`, `wm`, `synergy`, `relic`) & position persistence.
"""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication

from src.evaluator import RivenEvaluator, analyze_reroll_synergy_alert
from src.ocr_engine import OCRBox
from src.overlay_ui import EvaluatedRivenCard, RivenOverlayWindow
from src.relic_prices import PRIME_PRICE_STORE, split_ocr_boxes_into_relic_columns
from src.riven_parser import POSITIVE_ONLY_COMPOUND_ELEMENTS, RivenParser
from src.settings_manager import UserSettings, load_user_settings, save_user_settings


def _box(text: str, x1: float, y1: float, x2: float, y2: float) -> OCRBox:
    return OCRBox(
        text=text,
        confidence=0.96,
        bbox=[[x1, y1], [x2, y1], [x2, y2], [x1, y2]],
    )


class TestCompoundSynergyRelicAndWindows(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        self.parser = RivenParser()
        self.evaluator = RivenEvaluator()

    def test_compound_elements_strictly_positive_only_and_exact_viral_s_grade(self) -> None:
        """All 6 compound elements are positive-only; +111.2% 病毒伤害 (3+1-, 1.20) -> 99% S."""
        self.assertEqual(
            POSITIVE_ONLY_COMPOUND_ELEMENTS,
            frozenset({"病毒伤害", "腐蚀伤害", "辐射伤害", "磁力伤害", "毒气伤害", "爆炸伤害"}),
        )

        # Positive +111.2% Viral in 3+1- at unified 1.20 disposition -> [91.1, 111.4], 99%, S
        r_pos = self.parser.parse([
            "托里德 Visi-crita",
            "+111.2% 病毒伤害",
            "+175.0% 暴击几率",
            "+140.0% 暴击伤害",
            "-52.0% 变焦",
            "段位 16 O 7",
        ])
        self.assertTrue(r_pos.is_valid, msg=r_pos.validation_error)
        ev = self.evaluator.evaluate(r_pos)
        by_name = {se.stat_name: se for se in ev.stat_evaluations}
        viral = by_name["病毒伤害"]
        self.assertAlmostEqual(viral.min_value, 91.1, places=1)
        self.assertAlmostEqual(viral.max_value, 111.4, places=1)
        self.assertGreaterEqual(viral.roll_pct, 98.5)
        self.assertLessEqual(viral.roll_pct, 100.0)
        self.assertEqual(viral.grade, "S")

        # Negative compound element MUST be rejected by validator
        for elem in ("病毒伤害", "腐蚀伤害", "辐射伤害", "磁力伤害", "毒气伤害", "爆炸伤害"):
            r_neg = self.parser.parse([
                "托里德 Visi-crita",
                "+175.0% 暴击几率",
                "+140.0% 暴击伤害",
                f"-48.0% {elem}",
                "段位 16 O 7",
            ])
            self.assertFalse(r_neg.is_valid, msg=f"Negative {elem} should never be valid")

    def test_relic_four_column_x_split_prevents_gluing_and_matches_all_four(self) -> None:
        """Simulate exact 4-column screenshot boxes: Lavos / Caliban / Orthos / Paris -> 4 priced items."""
        boxes = [
            # Col 0 (leftmost, 2 stacked lines)
            _box("Lavos Prime", 40, 120, 210, 150),
            _box("机体 蓝图", 60, 158, 195, 186),
            # Col 1
            _box("Caliban Prime", 285, 120, 465, 150),
            _box("蓝图", 345, 158, 410, 186),
            # Col 2
            _box("欧特鲁斯 Prime", 535, 120, 725, 150),
            _box("刀刃", 600, 158, 660, 186),
            # Col 3 (rightmost)
            _box("帕里斯 Prime", 785, 120, 965, 150),
            _box("下弓臂", 840, 158, 920, 186),
        ]

        cols = split_ocr_boxes_into_relic_columns(boxes, image_width=1000)
        self.assertEqual(
            cols,
            [
                "Lavos Prime 机体 蓝图",
                "Caliban Prime 蓝图",
                "欧特鲁斯 Prime 刀刃",
                "帕里斯 Prime 下弓臂",
            ],
        )

        # Match against real cached `data/prime_prices.json`
        matches = PRIME_PRICE_STORE.match_ocr_boxes(boxes, image_width=1000)
        self.assertEqual(len(matches), 4)
        for m in matches:
            self.assertTrue(m.is_matched, msg=f"Failed to match relic item: {m.raw_text}")
            self.assertIsNotNone(m.plat_price)
            self.assertGreater(m.plat_price, 0.0)
            self.assertGreater(m.ducats, 0)
        self.assertTrue(any(m.is_best_plat for m in matches))
        self.assertTrue(any(m.is_best_ducats for m in matches))

        # Verify independent RelicRewardsOverlayWindow renders 4 separate row cards
        win = RivenOverlayWindow(click_through=True)
        try:
            win.show_relic_rewards(matches, elapsed_ms=82.0)
            self.assertTrue(win.relic_window.isVisible())
            self.assertEqual(win.relic_window.row_count, 4)
        finally:
            win.close()

        # Also test partial 2-column screenshot -> strictly 2 items
        two_col_boxes = boxes[:4]
        cols_2 = split_ocr_boxes_into_relic_columns(two_col_boxes, image_width=1000)
        self.assertEqual(len(cols_2), 2)

        # Also test glued single-line fallback safeguard
        glued_matches = PRIME_PRICE_STORE.match_ocr_lines(
            ["Caliban Prime 蓝图 欧特鲁斯 Prime 刀刃 帕里斯 Prime 下弓臂"]
        )
        self.assertEqual(len(glued_matches), 3)
        self.assertTrue(all(m.is_matched for m in glued_matches))

    def test_relic_single_cjk_wrapped_char_kompressa_receiver(self) -> None:
        """Wrapped single CJK character ('机' / '枪') on line 2 must not be dropped as noise."""
        boxes = [
            OCRBox(text="帕里斯 Prime 上弓臂", confidence=0.98, bbox=[[40, 70], [420, 70], [420, 110], [40, 110]]),
            OCRBox(text="卡帕压力枪", confidence=0.97, bbox=[[520, 30], [740, 30], [740, 75], [520, 75]]),
            OCRBox(text="Prime", confidence=0.96, bbox=[[745, 30], [860, 30], [860, 75], [745, 75]]),
            OCRBox(text="枪", confidence=0.95, bbox=[[870, 30], [920, 30], [920, 75], [870, 75]]),
            OCRBox(text="机", confidence=0.95, bbox=[[695, 75], [745, 75], [745, 115], [695, 115]]),
            OCRBox(text="红隼 Prime 刀刃", confidence=0.98, bbox=[[1470, 70], [1790, 70], [1790, 110], [1470, 110]]),
        ]
        matches = PRIME_PRICE_STORE.match_ocr_boxes(boxes, image_width=1920)
        self.assertEqual(len(matches), 3)
        kompressa = matches[1]
        self.assertEqual(kompressa.matched_zh, "卡帕压力枪 Prime 枪机")
        self.assertEqual(kompressa.ducats, 45)

    def test_relic_glued_wrapped_prime_without_part_suffix(self) -> None:
        """Adjacent cards glued right after 'Prime' (part wrapped to line 2) must split cleanly into 4 slots."""
        boxes = [
            OCRBox(text="Yareli Prime 机体 蓝", confidence=0.93, bbox=[[44, 490], [560, 490], [560, 549], [44, 549]]),
            OCRBox(
                text="海波斯库拉对剑 PrimeHydroidPrime头部神",
                confidence=0.98,
                bbox=[[1229, 489], [2406, 490], [2406, 554], [1229, 553]],
            ),
            OCRBox(text="收割者 Prime 握柄", confidence=0.96, bbox=[[676, 545], [1141, 545], [1141, 600], [676, 600]]),
            OCRBox(text="蓝图", confidence=0.99, bbox=[[1458, 547], [1570, 547], [1570, 601], [1458, 601]]),
            OCRBox(text="经光元蓝图", confidence=0.99, bbox=[[1973, 548], [2268, 548], [2268, 601], [1973, 601]]),
        ]
        matches = PRIME_PRICE_STORE.match_ocr_boxes(boxes, image_width=2422)
        self.assertEqual(len(matches), 4)
        self.assertEqual(
            [m.matched_zh for m in matches],
            [
                "Yareli Prime 机体 蓝图",
                "收割者 Prime 握柄",
                "海波斯库拉对剑 Prime 蓝图",
                "Hydroid Prime 头部神经光元 蓝图",
            ],
        )
        self.assertTrue(all(m.is_matched for m in matches))
        self.assertEqual(matches[3].ducats, 45)

    def test_reroll_s_grade_synergy_popup_triggers_and_hides_correctly(self) -> None:
        """3+1- or 2+1- with >=1 S-grade positive triggers independent synergy popup; otherwise hides."""
        left_r = self.parser.parse([
            "托里德 Sati-visicron",
            "+140.0% 伤害",
            "+90.0% 多重射击",
            "段位 16 O 6",
        ])
        right_s_viral = self.parser.parse([
            "托里德 Visi-crita",
            "+111.2% 病毒伤害",
            "+180.0% 暴击几率",
            "+145.0% 暴击伤害",
            "-52.0% 变焦",
            "段位 16 O 7",
        ])
        right_2p1n_toxin_s = self.parser.parse([
            "托里德 Toxi-crita",
            "+145.0% 毒素伤害",
            "+235.0% 暴击几率",
            "-52.0% 变焦",
            "段位 16 O 8",
        ])
        right_no_s_2p0n = self.parser.parse([
            "托里德 Sati-ata",
            "+155.0% 伤害",
            "+95.0% 多重射击",
            "段位 16 O 9",
        ])

        left_card = EvaluatedRivenCard("[当前]", left_r, self.evaluator.evaluate(left_r), 0.96)
        right_card_s = EvaluatedRivenCard("[新循环]", right_s_viral, self.evaluator.evaluate(right_s_viral), 0.97)
        right_card_tox = EvaluatedRivenCard("[新循环]", right_2p1n_toxin_s, self.evaluator.evaluate(right_2p1n_toxin_s), 0.97)
        right_card_plain = EvaluatedRivenCard("[新循环]", right_no_s_2p0n, self.evaluator.evaluate(right_no_s_2p0n), 0.95)

        alert1 = analyze_reroll_synergy_alert([left_card, right_card_s])
        self.assertIsNotNone(alert1)
        self.assertEqual(alert1.combo_label_zh, "3正1负")
        self.assertTrue(any("病毒伤害" in s for s in alert1.s_grade_stats))
        self.assertTrue(any("病毒" in t for t in alert1.synergy_tips_zh))

        alert2 = analyze_reroll_synergy_alert([left_card, right_card_tox])
        self.assertIsNotNone(alert2)
        self.assertEqual(alert2.combo_label_zh, "2正1负")
        self.assertTrue(any("病毒" in t or "腐蚀" in t for t in alert2.synergy_tips_zh))

        alert_none = analyze_reroll_synergy_alert([left_card, right_card_plain])
        self.assertIsNone(alert_none)

        win = RivenOverlayWindow(click_through=True)
        try:
            win.update_cards([left_card, right_card_s], elapsed_ms=90.0, layout_label="洗卡双卡对比")
            self.assertTrue(win.synergy_window.isVisible())
            self.assertIn("3正1负", win.synergy_window._meta_lbl.text())
            self.assertIn("病毒", win.synergy_window._tips_lbl.text())

            # Switching to non-qualifying reroll cards automatically hides the synergy popup
            win.update_cards([left_card, right_card_plain], elapsed_ms=90.0, layout_label="洗卡双卡对比")
            self.assertFalse(win.synergy_window.isVisible())
        finally:
            win.close()

    def test_all_four_independent_windows_drag_unlock_and_persist_positions(self) -> None:
        """All 4 windows unlock/lock drag together and persist independent positions in user_settings.json."""
        with tempfile.TemporaryDirectory() as tmpdir:
            cfg_path = Path(tmpdir) / "user_settings.json"
            s = UserSettings()
            s.set_window_pos("riven", 0.72, 0.05)
            s.set_window_pos("wm", 0.55, 0.58)
            s.set_window_pos("synergy", 0.04, 0.12)
            s.set_window_pos("relic", 0.30, 0.08)
            save_user_settings(s, path=cfg_path)

            loaded = load_user_settings(path=cfg_path)
            self.assertEqual(loaded.get_window_pos("riven"), (0.72, 0.05))
            self.assertEqual(loaded.get_window_pos("wm"), (0.55, 0.58))
            self.assertEqual(loaded.get_window_pos("synergy"), (0.04, 0.12))
            self.assertEqual(loaded.get_window_pos("relic"), (0.30, 0.08))

            win = RivenOverlayWindow(
                click_through=True,
                pos_x_ratio=loaded.get_window_pos("riven")[0],
                pos_y_ratio=loaded.get_window_pos("riven")[1],
                wm_pos=loaded.get_window_pos("wm"),
                synergy_pos=loaded.get_window_pos("synergy"),
                relic_pos=loaded.get_window_pos("relic"),
            )
            try:
                self.assertEqual(len(win.all_overlay_windows), 4)
                win.set_drag_unlocked(True, show_preview_if_empty=True)
                for w in win.all_overlay_windows:
                    self.assertTrue(w.is_drag_unlocked)

                win.set_drag_unlocked(False)
                for w in win.all_overlay_windows:
                    self.assertFalse(w.is_drag_unlocked)

                loaded.reset_all_positions()
                for key in ("riven", "wm", "synergy", "relic"):
                    self.assertEqual(loaded.get_window_pos(key), (None, None))
            finally:
                win.close()

    def test_relic_overlay_auto_centers_and_shrinks_for_three_or_fewer_options(self) -> None:
        """When <= 3 Void Relic choices appear, strip shrinks proportionally and stays centered."""
        from src.relic_prices import RelicRewardMatch

        win = RivenOverlayWindow(
            click_through=True,
            relic_pos=(0.20, 0.25),
            relic_size=(0.60, 0.0),
        )
        try:
            items = [
                RelicRewardMatch(raw_text="A", matched_zh="A", matched_en="A", plat_price=80, ducats=100),
                RelicRewardMatch(raw_text="B", matched_zh="B", matched_en="B", plat_price=40, ducats=45),
                RelicRewardMatch(raw_text="C", matched_zh="C", matched_en="C", plat_price=20, ducats=15),
                RelicRewardMatch(raw_text="D", matched_zh="D", matched_en="D", plat_price=10, ducats=15),
            ]
            win.show_relic_rewards(items, elapsed_ms=50.0)
            w4 = win.relic_window.width()
            c4 = win.relic_window.x() + w4 // 2

            win.show_relic_rewards(items[:3], elapsed_ms=50.0)
            w3 = win.relic_window.width()
            c3 = win.relic_window.x() + w3 // 2
            self.assertLess(w3, w4)
            self.assertLessEqual(abs(c3 - c4), 2)

            win.show_relic_rewards(items[:2], elapsed_ms=50.0)
            w2 = win.relic_window.width()
            c2 = win.relic_window.x() + w2 // 2
            self.assertLess(w2, w3)
            self.assertLessEqual(abs(c2 - c4), 2)

            win.show_relic_rewards(items[:1], elapsed_ms=50.0)
            w1 = win.relic_window.width()
            c1 = win.relic_window.x() + w1 // 2
            self.assertLess(w1, w2)
            self.assertLessEqual(abs(c1 - c4), 2)
        finally:
            win.close()


if __name__ == "__main__":
    unittest.main()
