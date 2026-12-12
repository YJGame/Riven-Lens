"""Unit tests for the local Warframe Resource Wiki (`📖 材料图鉴`)."""

from __future__ import annotations

import json
import os
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtGui import QMouseEvent
from PyQt6.QtWidgets import QApplication, QSizePolicy

from src.resource_wiki_tab import (
    RESOURCE_CATEGORIES,
    ResourceWikiTabWidget,
    filter_resources,
    load_resources_wiki,
)
from src.settings_manager import DEFAULT_MAIN_TAB_ORDER

_APP = QApplication.instance() or QApplication([])
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_WIKI_JSON = _PROJECT_ROOT / "data" / "resources_wiki.json"


class TestResourceWikiData(unittest.TestCase):
    def test_json_schema_completeness_and_uniqueness(self) -> None:
        self.assertTrue(_WIKI_JSON.is_file(), "data/resources_wiki.json must exist")
        raw = json.loads(_WIKI_JSON.read_text(encoding="utf-8"))
        self.assertIsInstance(raw, list)
        self.assertGreaterEqual(len(raw), 40, "Should cover core Warframe resources")

        seen_ids: set[str] = set()
        seen_categories: set[str] = set()
        for item in raw:
            self.assertIsInstance(item, dict)
            rid = str(item.get("id") or "").strip()
            self.assertTrue(rid, "Resource id must be non-empty")
            self.assertNotIn(rid, seen_ids, f"Duplicate resource id: {rid}")
            seen_ids.add(rid)

            self.assertTrue(str(item.get("name_zh") or "").strip(), f"{rid}: missing name_zh")
            self.assertTrue(str(item.get("name_en") or "").strip(), f"{rid}: missing name_en")

            category = str(item.get("category") or "").strip()
            self.assertIn(category, RESOURCE_CATEGORIES, f"{rid}: invalid category '{category}'")
            seen_categories.add(category)

            wiki_url = str(item.get("wiki_url") or "").strip()
            self.assertTrue(
                wiki_url.startswith("https://wiki.warframe.com/w/"),
                f"{rid}: invalid wiki_url '{wiki_url}'",
            )

            aliases = item.get("aliases")
            self.assertIsInstance(aliases, list, f"{rid}: aliases must be a list")

            methods = item.get("top_methods")
            self.assertIsInstance(methods, list, f"{rid}: top_methods must be a list")
            self.assertEqual(len(methods), 3, f"{rid}: must have exactly 3 top_methods")
            ranks = [m.get("rank") for m in methods]
            self.assertEqual(ranks, [1, 2, 3], f"{rid}: top_methods ranks must be [1, 2, 3]")
            for m in methods:
                self.assertTrue(str(m.get("title") or "").strip(), f"{rid}: method title empty")
                self.assertTrue(str(m.get("location") or "").strip(), f"{rid}: method location empty")
                self.assertTrue(str(m.get("tips") or "").strip(), f"{rid}: method tips empty")

        # Ensure every defined category has at least one entry
        for cat in RESOURCE_CATEGORIES:
            self.assertIn(cat, seen_categories, f"Category '{cat}' has no entries")

    def test_loader_and_fuzzy_search_and_category_filter(self) -> None:
        entries = load_resources_wiki(_WIKI_JSON)
        self.assertGreaterEqual(len(entries), 40)

        # Chinese exact / partial search
        argon_hits = filter_resources(entries, query="氩结晶")
        self.assertTrue(argon_hits)
        self.assertEqual(argon_hits[0].id, "argon_crystal")

        # English case-insensitive search
        cell_hits = filter_resources(entries, query="orokin cell")
        self.assertTrue(cell_hits)
        self.assertEqual(cell_hits[0].id, "orokin_cell")

        # Alias search (community nicknames / older translations)
        for alias, expected_id in (
            ("泰卢姆", "tellurium"),
            ("奥西姆合金", "oxium"),
            ("哭泣岩", "cryotic"),
            ("哀叹", "pathos_clamp"),
            ("熵离子", "entrati_lanthorn"),
            ("虚空凝胶", "voidgel_orb"),
            ("星状体", "asterite"),
            ("电池", "orokin_cell"),
        ):
            hits = filter_resources(entries, query=alias)
            self.assertTrue(hits, f"Alias '{alias}' returned no matches")
            self.assertEqual(hits[0].id, expected_id, f"Alias '{alias}' top match mismatch")

        # Category filter alone
        rj_items = filter_resources(entries, category="航道星舰")
        self.assertTrue(rj_items)
        self.assertTrue(all(e.category == "航道星舰" for e in rj_items))

        # Combined category + query
        combined = filter_resources(entries, query="全息密钥", category="航道星舰")
        self.assertEqual([e.id for e in combined], ["corrupted_holokey"])

        # Mismatched category returns empty
        self.assertEqual(filter_resources(entries, query="全息密钥", category="稀有掉落"), [])

    def test_tab_order_places_resource_wiki_right_of_market_price(self) -> None:
        self.assertIn("resource_wiki", DEFAULT_MAIN_TAB_ORDER)
        self.assertEqual(
            DEFAULT_MAIN_TAB_ORDER.index("resource_wiki"),
            DEFAULT_MAIN_TAB_ORDER.index("market_price") + 1,
        )


class TestResourceWikiTabWidget(unittest.TestCase):
    def test_accordion_expand_collapse_and_filtering(self) -> None:
        widget = ResourceWikiTabWidget(initial_lang="zh_CN", data_path=_WIKI_JSON)
        try:
            # Top filter card must keep Fixed vertical size policy
            self.assertEqual(
                widget._top_frame.sizePolicy().verticalPolicy(),
                QSizePolicy.Policy.Fixed,
            )

            card = widget.card_for_id("argon_crystal")
            self.assertIsNotNone(card)
            assert card is not None

            # Default collapsed
            self.assertFalse(card.is_expanded())
            self.assertTrue(card._detail_box.isHidden())
            self.assertEqual(card._lbl_arrow.text(), "▶")

            # Simulate left-click on card header -> expand
            click_ev = QMouseEvent(
                QMouseEvent.Type.MouseButtonPress,
                QPointF(10.0, 10.0),
                QPointF(10.0, 10.0),
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
            )
            card._header.mousePressEvent(click_ev)
            self.assertTrue(card.is_expanded())
            self.assertFalse(card._detail_box.isHidden())
            self.assertEqual(card._lbl_arrow.text(), "▼")
            self.assertEqual(card._detail_lay.count(), 3)

            # Second click -> collapse
            card._header.mousePressEvent(click_ev)
            self.assertFalse(card.is_expanded())
            self.assertTrue(card._detail_box.isHidden())
            self.assertEqual(card._lbl_arrow.text(), "▶")

            # Wiki button emits URL without toggling expand state
            opened: list[str] = []
            widget.open_url_requested.connect(opened.append)
            card._btn_wiki.click()
            self.assertEqual(opened, ["https://wiki.warframe.com/w/Argon_Crystal"])
            self.assertFalse(card.is_expanded())

            # Search filter & relevance ordering (exact match bubbles to position 0)
            widget._inp_search.setText("钛")
            vis_ti = widget.visible_resource_ids()
            self.assertTrue(vis_ti)
            self.assertEqual(vis_ti[0], "titanium")

            widget._inp_search.setText("科腐者主板")
            self.assertEqual(widget.visible_resource_ids(), ["techrot_motherboard"])
            self.assertTrue(widget._lbl_empty.isHidden())

            widget._inp_search.setText("绝对不存在的材料XYZ123")
            self.assertEqual(widget.visible_resource_ids(), [])
            self.assertFalse(widget._lbl_empty.isHidden())

            # Reset button clears search and restores all items
            widget._btn_clear.click()
            self.assertEqual(widget._inp_search.text(), "")
            self.assertGreaterEqual(len(widget.visible_resource_ids()), 40)
            self.assertTrue(widget._lbl_empty.isHidden())

            # Language switch dynamically updates expanded method details to English with zero CJK
            import re

            cjk_re = re.compile(r"[\u4e00-\u9fff]")
            card.set_expanded(True)
            widget.set_language("en_US")
            for _m, lbl_title, lbl_loc, lbl_tips in card._method_label_refs:
                self.assertTrue(lbl_title.text())
                self.assertIsNone(cjk_re.search(lbl_title.text()))
                if lbl_loc is not None:
                    self.assertIsNone(cjk_re.search(lbl_loc.text()))
                if lbl_tips is not None:
                    self.assertIsNone(cjk_re.search(lbl_tips.text()))
        finally:
            widget.deleteLater()

    def test_all_resources_have_english_method_details(self) -> None:
        import re

        cjk_re = re.compile(r"[\u4e00-\u9fff]")
        entries = load_resources_wiki()
        self.assertGreaterEqual(len(entries), 70)
        for e in entries:
            for m in e.top_methods:
                self.assertTrue(m.title_en, f"Missing title_en for {e.id} rank {m.rank}")
                self.assertTrue(m.location_en, f"Missing location_en for {e.id} rank {m.rank}")
                self.assertTrue(m.tips_en, f"Missing tips_en for {e.id} rank {m.rank}")
                self.assertIsNone(cjk_re.search(m.title_en))
                self.assertIsNone(cjk_re.search(m.location_en))
                self.assertIsNone(cjk_re.search(m.tips_en))


if __name__ == "__main__":
    unittest.main()
