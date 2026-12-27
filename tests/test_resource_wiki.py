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

        # Combined category + query: Corrupted Holokey belongs to 特殊/活动 (not 航道星舰)
        combined = filter_resources(entries, query="全息密钥", category="特殊/活动")
        self.assertEqual([e.id for e in combined], ["corrupted_holokey"])
        self.assertEqual(filter_resources(entries, query="全息密钥", category="航道星舰"), [])

        # Distilled Lashali & Live Heartcell remain in 特殊/活动
        by_id = {e.id: e for e in entries}
        self.assertEqual(by_id["corrupted_holokey"].category, "特殊/活动")
        self.assertEqual(by_id["distilled_lashali"].category, "特殊/活动")
        self.assertEqual(by_id["live_heartcell"].category, "特殊/活动")

        # Perita & Fornax additions are present, searchable, and marked drop_rate_pending=True
        for rid in (
            "distilled_lashali",
            "chips",
            "chimeric_distillate",
            "hive_drowned_core",
            "hydraulystic_fluid",
            "lastbloom_signet",
            "sentient_vitalizer",
            "universal_amniotika",
            "agnovidisc",
            "laudavi",
            "servoris",
            "ren_hypercore",
            "lyroic_bridge",
            "ascaris_prime",
            "marks_of_valiance",
        ):
            self.assertIn(rid, by_id, f"Missing Perita/Fornax resource: {rid}")
            self.assertTrue(by_id[rid].drop_rate_pending, f"{rid} should mark drop_rate_pending=True")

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
            self.assertEqual(card._detail_lay.count(), 4)  # 3 Top methods + bottom Wiki action row

            # Wiki button inside dropdown emits URL without toggling expand state
            opened: list[str] = []
            widget.open_url_requested.connect(opened.append)
            self.assertIsNotNone(card._btn_wiki)
            card._btn_wiki.click()
            self.assertEqual(opened, ["https://wiki.warframe.com/w/Argon_Crystal"])
            self.assertTrue(card.is_expanded())

            # Second click -> collapse
            card._header.mousePressEvent(click_ev)
            self.assertFalse(card.is_expanded())
            self.assertTrue(card._detail_box.isHidden())
            self.assertEqual(card._lbl_arrow.text(), "▶")

            # Perita/Fornax resource displays explicit "掉率待上游补全" note when expanded
            chips_card = widget.card_for_id("chips")
            self.assertIsNotNone(chips_card)
            assert chips_card is not None
            chips_card.set_expanded(True)
            self.assertIsNotNone(getattr(chips_card, "_lbl_pending_note", None))
            self.assertIn("掉率待上游补全", chips_card._lbl_pending_note.text())
            chips_card.set_language("en_US")
            self.assertIn("Drop rate pending upstream data", chips_card._lbl_pending_note.text())
            chips_card.set_language("zh_CN")
            chips_card.set_expanded(False)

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
            widget.shutdown()
            widget.deleteLater()

    def test_codex_dual_subview_and_mod_wiki_filtering_wishlist_sync(self) -> None:
        import tempfile
        from src.mod_drop_data import ModDropRepository, ModDropSource, ModRecord
        from src.mod_wiki_view import (
            ModWikiViewWidget,
            classify_mod_source_tags,
            filter_mods_for_wiki,
        )
        from src.wishlist_store import WishlistStore

        sample_mods = [
            ModRecord(
                name_en="Primed Fulmination",
                name_zh="猛烈爆发 Prime",
                slug="primed_fulmination",
                wm_slug="primed_fulmination",
                tradable=True,
                baro_candidate=True,
                wiki_url="https://wiki.warframe.com/w/Primed_Fulmination",
                sources=[
                    ModDropSource(group="shop", location_en="Baro Ki'Teer (Void Trader)", location_zh="虚空商人 Baro Ki'Teer"),
                ],
            ),
            ModRecord(
                name_en="Rolling Guard",
                name_zh="翻滚防护",
                slug="rolling_guard",
                wm_slug="rolling_guard",
                tradable=True,
                wiki_url="https://wiki.warframe.com/w/Rolling_Guard",
                sources=[
                    ModDropSource(group="shop", location_en="Arbitration Honors (Arbiters of Hexis)", location_zh="仲裁商店（均衡仲裁者）"),
                ],
            ),
            ModRecord(
                name_en="Blind Rage",
                name_zh="盲怒",
                slug="blind_rage",
                wm_slug="blind_rage",
                tradable=True,
                wiki_url="https://wiki.warframe.com/w/Blind_Rage",
                sources=[
                    ModDropSource(group="special", location_en="Deimos Orokin Vault (Dragon Keys)", location_zh="火卫二 奥罗金宝库（龙钥 4K）", chance=4.35),
                ],
            ),
            ModRecord(
                name_en="Blaze",
                name_zh="烈焰",
                slug="blaze",
                wm_slug="blaze",
                tradable=True,
                wiki_url="https://wiki.warframe.com/w/Blaze",
                sources=[
                    ModDropSource(group="special", location_en="Nightmare Mode (Tier A)", location_zh="噩梦任务（A 级）", chance=1.01),
                ],
            ),
            ModRecord(
                name_en="Augur Secrets",
                name_zh="预言 秘密",
                slug="augur_secrets",
                wm_slug="augur_secrets",
                tradable=True,
                sources=[
                    ModDropSource(group="special", location_en="Cetus Bounty Stage 4", location_zh="希图斯赏金 第 4 阶段", chance=10.5),
                ],
            ),
            ModRecord(
                name_en="Condition Overload",
                name_zh="异况超量",
                slug="condition_overload",
                wm_slug="condition_overload",
                tradable=True,
                sources=[
                    ModDropSource(group="enemy", location_en="Deimos Carnis", location_zh="火卫二 肉食者", chance=0.02),
                ],
            ),
        ]

        # 1. Pure source classification & filtering
        self.assertIn("baro", classify_mod_source_tags(sample_mods[0]))
        self.assertIn("arbitration", classify_mod_source_tags(sample_mods[1]))
        self.assertIn("vault", classify_mod_source_tags(sample_mods[2]))
        self.assertIn("nightmare", classify_mod_source_tags(sample_mods[3]))
        self.assertIn("bounty_syndicate", classify_mod_source_tags(sample_mods[4]))
        self.assertIn("mission_enemy", classify_mod_source_tags(sample_mods[5]))

        self.assertEqual([m.slug for m in filter_mods_for_wiki(sample_mods, source_filter="baro")], ["primed_fulmination"])
        self.assertEqual([m.slug for m in filter_mods_for_wiki(sample_mods, source_filter="arbitration")], ["rolling_guard"])
        self.assertEqual([m.slug for m in filter_mods_for_wiki(sample_mods, source_filter="vault")], ["blind_rage"])
        self.assertEqual([m.slug for m in filter_mods_for_wiki(sample_mods, source_filter="nightmare")], ["blaze"])
        self.assertEqual([m.slug for m in filter_mods_for_wiki(sample_mods, source_filter="bounty_syndicate")], ["augur_secrets"])
        self.assertEqual([m.slug for m in filter_mods_for_wiki(sample_mods, source_filter="mission_enemy")], ["condition_overload"])

        # 2. Dual-subview switching in ResourceWikiTabWidget
        codex = ResourceWikiTabWidget(initial_lang="zh_CN", data_path=_WIKI_JSON)
        try:
            self.assertEqual(codex._sub_stack.currentIndex(), 0)
            codex._select_subview("mods")
            self.assertEqual(codex._sub_stack.currentIndex(), 1)
            self.assertTrue(codex._btn_sub_mods.isChecked())
            codex._select_subview("resources")
            self.assertEqual(codex._sub_stack.currentIndex(), 0)
        finally:
            codex.shutdown()
            codex.deleteLater()

        # 3. ModWikiViewWidget UI filtering, accordion expand, wishlist in-place sync, market signal
        with tempfile.TemporaryDirectory() as td:
            repo = ModDropRepository(cache_path=Path(td) / "mods.json")
            repo.set_records_for_testing(sample_mods)
            store = WishlistStore(path=Path(td) / "wl.json")
            view = ModWikiViewWidget(repo=repo, store=store, initial_lang="zh_CN")
            try:
                self.assertEqual(len(view.visible_mod_slugs()), 6)
                view._select_source_filter("arbitration")
                self.assertEqual(view.visible_mod_slugs(), ["rolling_guard"])

                card = view.card_for_slug("rolling_guard")
                self.assertIsNotNone(card)
                assert card is not None
                self.assertEqual(card._btn_wishlist.focusPolicy(), Qt.FocusPolicy.NoFocus)
                self.assertEqual(card._btn_wishlist.text(), "♡")

                # Wishlist toggle updates in-place (same card widget instance!)
                card._btn_wishlist.click()
                self.assertIs(view.card_for_slug("rolling_guard"), card)
                self.assertEqual(card._btn_wishlist.text(), "♥")
                self.assertIsNotNone(store.find_item(slug="rolling_guard"))

                # Expand details and verify Market Jump button emits slug
                card.set_expanded(True)
                self.assertTrue(card.is_expanded())
                jumped: list[str] = []
                view.open_market_item_requested.connect(jumped.append)
                card.open_market_requested.emit("rolling_guard")
                self.assertEqual(jumped, ["rolling_guard"])
            finally:
                view.shutdown()
                view.deleteLater()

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

    def test_omnibox_enter_and_click_filters_all_subviews(self) -> None:
        from PyQt6.QtCore import QEvent
        from PyQt6.QtGui import QKeyEvent
        from src.gear_drop_data import GearDropRepository
        from src.mod_drop_data import ModDropRepository

        gear_repo = GearDropRepository.instance()
        if not gear_repo.list_gear():
            gear_repo.load_cache()
        mod_repo = ModDropRepository.instance()
        if not mod_repo.list_mods():
            mod_repo.load_cache()

        codex = ResourceWikiTabWidget(initial_lang="zh_CN", data_path=_WIKI_JSON)
        try:
            # 1. From Resources -> type "Khora (猫甲)" and press Enter -> jumps to Warframes & filters strictly
            codex._inp_search.setText("Khora (猫甲)")
            ev = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier)
            handled = codex.eventFilter(codex._inp_search, ev)
            self.assertTrue(handled)
            self.assertEqual(codex._active_subview, "warframes")
            self.assertFalse(codex._omni_list.isVisible())
            self.assertIsNotNone(codex._warframe_view)
            wf_slugs = codex._warframe_view.visible_gear_slugs()
            self.assertGreaterEqual(len(wf_slugs), 1)
            self.assertLessEqual(len(wf_slugs), 3, f"Expected filtered Khora entries, got {len(wf_slugs)}")
            self.assertTrue(any("khora" in s for s in wf_slugs))

            # 2. Pre-set a conflicting weapon filter ("melee"), then jump via Omnibox to a Primary weapon ("Torid")
            codex._select_subview("weapons")
            self.assertIsNotNone(codex._weapon_view)
            codex._weapon_view._apply_weapon_slot_filter("melee", "")
            codex._select_subview("resources")
            codex._inp_search.setText("Torid")
            ev2 = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier)
            codex.eventFilter(codex._inp_search, ev2)
            self.assertEqual(codex._active_subview, "weapons")
            self.assertEqual(codex._weapon_view._selected_filter, "all")
            wp_slugs = codex._weapon_view.visible_gear_slugs()
            self.assertGreaterEqual(len(wp_slugs), 1)
            self.assertLessEqual(len(wp_slugs), 5, f"Expected filtered Torid entries, got {len(wp_slugs)}")
            self.assertTrue(any("torid" in s for s in wp_slugs))

            # 3. Pre-set conflicting Mod source filter ("baro"), then jump via Omnibox to "Blind Rage"
            codex._select_subview("mods")
            self.assertIsNotNone(codex._mod_view)
            codex._mod_view._select_source_filter("baro")
            codex._select_subview("warframes")
            codex._warframe_view._inp_search.setText("Blind Rage")
            ev3 = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier)
            codex.eventFilter(codex._warframe_view._inp_search, ev3)
            self.assertEqual(codex._active_subview, "mods")
            self.assertEqual(codex._mod_view._source_filter, "all")
            mod_slugs = codex._mod_view.visible_mod_slugs()
            self.assertGreaterEqual(len(mod_slugs), 1)
            self.assertLessEqual(len(mod_slugs), 5, f"Expected filtered Blind Rage entries, got {len(mod_slugs)}")
            self.assertTrue(any("blind_rage" in s for s in mod_slugs))

            # 4. From Mods -> press Enter on a Resource ("氩结晶") -> jumps back to Resources & filters strictly
            codex._select_category("开放世界")
            codex._select_subview("mods")
            codex._mod_view._inp_search.setText("氩结晶")
            ev4 = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier)
            codex.eventFilter(codex._mod_view._inp_search, ev4)
            self.assertEqual(codex._active_subview, "resources")
            self.assertEqual(codex._selected_category, "")
            res_ids = codex.visible_resource_ids()
            self.assertEqual(res_ids, ["argon_crystal"])
            self.assertTrue(codex.card_for_id("argon_crystal").is_expanded())
        finally:
            codex.shutdown()
            codex.deleteLater()

    def test_mod_source_badge_never_shows_mod_type_and_detail_shows_polarity_and_type(self) -> None:
        from PyQt6.QtWidgets import QLabel
        from src.mod_drop_data import ModDropSource, ModRecord
        from src.mod_wiki_view import (
            ModAccordionCard,
            format_mod_type_label,
            primary_mod_source_badge,
        )
        from src.ocr_worker import QThreadRetainer
        from src.settings_manager import resolve_theme_colors
        from src.wishlist_store import WishlistStore

        # 1. Special source (Amalgam) must show 特殊获取 / Special, never Secondary Mod
        rec_amalgam = ModRecord(
            name_en="Amalgam Barrel Diffusion",
            name_zh="并合 弹头扩散",
            slug="amalgam_barrel_diffusion",
            mod_type="Secondary Mod",
            sources=[
                ModDropSource(
                    group="special",
                    location_en="Orb Vallis · Thermia Fractures Event Milestone",
                    location_zh="金星奥布山谷 · 热美亚裂缝活动（25/50/75/100 积分奖励）",
                    chance=100.0,
                )
            ],
        )
        b_zh, _ = primary_mod_source_badge(rec_amalgam, "zh_CN")
        b_en, _ = primary_mod_source_badge(rec_amalgam, "en_US")
        self.assertEqual(b_zh, "活动/裂缝")
        self.assertEqual(b_en, "Event/Fractures")
        self.assertNotIn("Mod", b_zh)

        # 2. Boss drop (Eidolon Hydrolyst) must show Boss 掉落 / Boss Drop
        rec_boss = ModRecord(
            name_en="Maim",
            name_zh="致残枪弹",
            slug="maim",
            mod_type="Secondary Mod",
            sources=[
                ModDropSource(group="special", location_en="Eidolon Hydrolyst", location_zh="夜灵水力使")
            ],
        )
        self.assertEqual(primary_mod_source_badge(rec_boss, "zh_CN")[0], "Boss 掉落")
        self.assertEqual(primary_mod_source_badge(rec_boss, "en_US")[0], "Boss Drop")

        # 3. Unknown source (empty sources) must show 未知来源 / Unknown Source, never mod_type
        rec_empty = ModRecord(
            name_en="Unknown Test Mod",
            name_zh="未知测试 Mod",
            slug="unknown_test_mod",
            mod_type="Shotgun Mod",
            sources=[],
        )
        self.assertEqual(primary_mod_source_badge(rec_empty, "zh_CN")[0], "未知来源")
        self.assertEqual(primary_mod_source_badge(rec_empty, "en_US")[0], "Unknown Source")

        # 4. Equipment type mapping
        self.assertEqual(format_mod_type_label("Secondary Mod", "zh_CN"), "次要武器")
        self.assertEqual(format_mod_type_label("Primary Mod", "zh_CN"), "主要武器")
        self.assertEqual(format_mod_type_label("Shotgun Mod", "zh_CN"), "霰弹枪")
        self.assertEqual(format_mod_type_label("Melee Mod", "zh_CN"), "近战武器")
        self.assertEqual(format_mod_type_label("Warframe Mod", "zh_CN"), "战甲")
        self.assertEqual(format_mod_type_label("Companion Mod", "zh_CN"), "同伴")

        # 5. Expanded ModAccordionCard displays polarity icon + localized equipment type under white & paper themes
        store = WishlistStore()
        retainer = QThreadRetainer()
        for theme_colors in (
            {"bg": "#FFFFFF", "text": "#1E293B", "accent": "#7C3AED", "border": "#7C3AED", "good": "#16A34A", "bad": "#DC2626"},
            resolve_theme_colors("复古纸刊"),
        ):
            card = ModAccordionCard(
                rec_amalgam,
                store=store,
                retainer=retainer,
                lang="zh_CN",
                theme_colors=theme_colors,
            )
            try:
                self.assertEqual(card._lbl_badge.text(), "活动/裂缝")
                card.set_expanded(True)
                type_lbl = card.findChild(QLabel, "ModTypeLabel")
                self.assertIsNotNone(type_lbl)
                self.assertEqual(type_lbl.text(), "次要武器")
                pol_lbl = card.findChild(QLabel, "ModPolarityIconLabel")
                self.assertIsNotNone(pol_lbl)
                self.assertFalse(pol_lbl.pixmap().isNull())
            finally:
                card.hide()
                card.setParent(None)
                card.deleteLater()

    def test_arcane_drop_locations_localized_zh(self) -> None:
        """Arcane acquisition drop locations must be localized into Simplified Chinese with zero bare English."""
        import json
        import re
        import tempfile
        from pathlib import Path
        from src.gear_drop_data import (
            GEAR_DROPS_CACHE_SCHEMA_VERSION,
            GearDropRepository,
            load_bundled_arcane_records,
            localize_arcane_drop_location,
        )

        # 1. Direct helper checks
        self.assertEqual(
            localize_arcane_drop_location("Duviri/Endless: Tier 2 (Hard)"),
            "双衍王境 · 无尽回廊 · 第 2 阶（钢铁之路）",
        )
        self.assertEqual(
            localize_arcane_drop_location("Duviri Static Undercroft Portal (Steel Path)"),
            "双衍王境 · 固定地穴传送门（钢铁之路）",
        )
        self.assertEqual(
            localize_arcane_drop_location("The Holdfasts (Cavalero), Angel"),
            "坚守者 (卡瓦莱罗) · 天使",
        )
        self.assertEqual(localize_arcane_drop_location("Void Angel"), "虚空天使")
        self.assertEqual(localize_arcane_drop_location("Ravenous Void Angel"), "贪婪虚空天使")
        self.assertEqual(localize_arcane_drop_location("Thrax Centurion"), "凶魂百夫长")
        self.assertEqual(localize_arcane_drop_location("Thrax Legatus"), "凶魂副将")

        # 2. Full bundled 180-arcane audit (Arcane Reaper & Emergence Dissipate + zero residual English)
        recs = load_bundled_arcane_records()
        self.assertGreaterEqual(len(recs), 180)
        by_en = {r.name_en: r for r in recs}

        reaper = by_en["Arcane Reaper"]
        reaper_locs = [
            s.location_zh
            for c in reaper.components if c.name_en == "Acquisition"
            for s in c.sources
        ]
        self.assertTrue(reaper_locs)
        for zh in reaper_locs:
            for forbidden in ("Duviri", "Endless", "Static Undercroft", "Hard", "Steel Path", "Tier"):
                self.assertNotIn(forbidden, zh, f"Bare English {forbidden!r} leaked in Arcane Reaper: {zh!r}")
            self.assertIn("双衍王境", zh)

        dissipate = by_en["Emergence Dissipate"]
        diss_locs = [
            s.location_zh
            for c in dissipate.components if c.name_en == "Acquisition"
            for s in c.sources
        ]
        self.assertTrue(diss_locs)
        for zh in diss_locs:
            for forbidden in ("The Holdfasts", "Cavalero", "Void Angel", "Thrax", "Centurion", "Legatus"):
                self.assertNotIn(forbidden, zh, f"Bare English {forbidden!r} leaked in Emergence Dissipate: {zh!r}")
        self.assertIn("坚守者 (卡瓦莱罗) · 天使", diss_locs)
        self.assertIn("虚空天使", diss_locs)
        self.assertIn("贪婪虚空天使", diss_locs)
        self.assertIn("凶魂百夫长", diss_locs)
        self.assertIn("凶魂副将", diss_locs)

        # Global sweep across all 180 arcanes
        ascii_re = re.compile(r"[A-Za-z]{2,}")
        allowed_latin = {"Circulus", "Tyana", "Pass", "Nokko", "Hokra", "Ruuv", "Skoth", "Sten", "Vekk", "Zef"}
        leaks = []
        for r in recs:
            for c in r.components:
                if c.name_en != "Acquisition":
                    continue
                for s in c.sources:
                    bad = [t for t in ascii_re.findall(s.location_zh) if t not in allowed_latin]
                    if bad:
                        leaks.append((r.name_en, s.location_en, s.location_zh, bad))
        self.assertEqual(leaks, [], f"Residual untranslated English in arcane drops: {leaks[:5]}")

        # 3. Stale cache auto re-localization on GearDropRepository.load_cache()
        with tempfile.TemporaryDirectory() as td:
            cache_p = Path(td) / "gear_drops_cache.json"
            stale_dict = reaper.to_dict()
            for comp in stale_dict["components"]:
                if comp["name_en"] == "Acquisition":
                    for src in comp["sources"]:
                        src["location_zh"] = src["location_en"]
            cache_p.write_text(
                json.dumps({"schema_version": GEAR_DROPS_CACHE_SCHEMA_VERSION, "fetched_at": 1.0, "gear": [stale_dict]}),
                encoding="utf-8",
            )
            repo = GearDropRepository(cache_path=cache_p)
            self.assertTrue(repo.load_cache())
            loaded = repo.get_gear("Arcane Reaper")
            self.assertIsNotNone(loaded)
            loaded_locs = [
                s.location_zh
                for c in loaded.components if c.name_en == "Acquisition"
                for s in c.sources
            ]
            self.assertTrue(all("双衍王境" in x for x in loaded_locs))

    def test_gear_mr_badge_only_in_weapon_dropdown(self) -> None:
        """Collapsed rows never render MR badges; only weapons with mastery_req > 0 show MR in Dropdown."""
        from PyQt6.QtWidgets import QLabel
        from src.gear_drop_data import GearRecord
        from src.gear_wiki_view import GearAccordionCard
        from src.settings_manager import resolve_theme_colors
        from src.wishlist_store import WishlistStore

        store = WishlistStore()
        tc = resolve_theme_colors("复古纸刊")
        cases = [
            (GearRecord(kind="warframe", name_en="Khora", name_zh="Khora", slug="khora", mastery_req=0), False),
            (GearRecord(kind="arcane", name_en="Arcane Energize", name_zh="赋能·充沛", slug="arcane_energize", mastery_req=0), False),
            (GearRecord(kind="companion", name_en="Panzer Vulpaphyla", name_zh="铁甲狐帕菲拉", slug="panzer_vulpaphyla", mastery_req=0), False),
            (GearRecord(kind="weapon", name_en="Braton", name_zh="布莱顿", slug="braton", mastery_req=0), False),
            (GearRecord(kind="weapon", name_en="Torid", name_zh="托里德", slug="torid", mastery_req=4), True),
        ]
        for rec, expect_mr in cases:
            card = GearAccordionCard(rec, store=store, lang="zh_CN", theme_colors=tc)
            try:
                self.assertIsNone(card._header.findChild(QLabel, "ResourceMrBadge"))
                card.set_expanded(True)
                if expect_mr:
                    self.assertIsNotNone(card._lbl_mr)
                    self.assertEqual(card._lbl_mr.text(), f"MR {rec.mastery_req}")
                    self.assertIs(card._detail_frame.findChild(QLabel, "ResourceMrBadge"), card._lbl_mr)
                else:
                    self.assertIsNone(card._lbl_mr)
            finally:
                card.hide()
                card.setParent(None)
                card.deleteLater()


if __name__ == "__main__":
    unittest.main()
