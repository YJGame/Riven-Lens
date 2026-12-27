"""Unit tests for Ducanator hints, Relic EV sorting/badges, and Whisper quick replies."""

from __future__ import annotations

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QRect
from PyQt6.QtWidgets import QApplication, QLabel

from src.companion_overlays import (
    RelicRewardsOverlayWindow,
    SnipPricePopupWindow,
    WhisperPopupWindow,
)
from src.relic_data import RelicRecord, RelicRepository
from src.relic_prices import PRIME_PRICE_STORE, PrimeItemPrice, RelicRewardMatch
from src.relic_tab import RelicTabWidget
from src.wishlist_store import WishlistStore


class TestQoLDucanatorEvQuickReply(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])

    def test_whisper_popup_quick_reply_buttons_copy_to_clipboard(self) -> None:
        popup = WhisperPopupWindow(lang="zh_CN")
        popup.show_whisper("BuyerTenno", raw_message="WTB Glaive Prime Blade 65p")
        self.assertFalse(popup._quick_reply_row.isHidden())

        popup._btn_qr_busy.click()
        self.assertEqual(QApplication.clipboard().text(), "/w BuyerTenno in mission, 2 min pls")

        popup._btn_qr_inv.click()
        self.assertEqual(QApplication.clipboard().text(), "/w BuyerTenno invited, dojo")

        popup._btn_qr_ty.click()
        self.assertEqual(QApplication.clipboard().text(), "/w BuyerTenno ty, have a great day!")

        # Squad join toast hides quick-reply row
        popup.show_squad_event("player_joined", "AllyTenno")
        self.assertTrue(popup._quick_reply_row.isHidden())
        popup.dismiss()

    def test_ducanator_pill_in_relic_and_snip_overlays(self) -> None:
        high_ratio = RelicRewardMatch(
            raw_text="Braton Prime Receiver",
            matched_zh="布莱顿 Prime 枪机",
            matched_en="Braton Prime Receiver",
            plat_price=3.0,
            ducats=45,  # 15 D/P >= 10 -> show "换杜卡"
            is_matched=True,
            box_norm_rect=(0.1, 0.2, 0.4, 0.3),
        )
        low_ratio = RelicRewardMatch(
            raw_text="Glaive Prime Blade",
            matched_zh="战刃 Prime 刀刃",
            matched_en="Glaive Prime Blade",
            plat_price=65.0,
            ducats=45,  # 0.69 D/P < 10 -> no "换杜卡"
            is_matched=True,
            box_norm_rect=(0.5, 0.2, 0.8, 0.3),
        )

        # 1. RelicRewardsOverlayWindow highlights high Ducat/Plat ratio in amber while keeping strict 4-slot layout
        relic_ov = RelicRewardsOverlayWindow(lang="zh_CN")
        relic_ov.show_relic_rewards([high_ratio, low_ratio])
        duc_lbls = relic_ov.findChildren(QLabel, "RelicDucatLabel")
        warn_col = relic_ov._tokens["warning_text"]
        self.assertIn(warn_col, duc_lbls[0].styleSheet())
        self.assertNotIn(warn_col, duc_lbls[1].styleSheet())
        relic_ov.hide()

        # 2. SnipPricePopupWindow
        evergreen = RelicRewardMatch(
            raw_text="野马 Prime 蓝图",
            matched_zh="野马 Prime 蓝图",
            matched_en="Bronco Prime Blueprint",
            plat_price=2.0,
            ducats=15,
            is_matched=True,
            is_evergreen_junk=True,
            box_norm_rect=(0.1, 0.5, 0.4, 0.6),
        )
        snip_ov = SnipPricePopupWindow(lang="zh_CN")
        snip_ov.show_results([high_ratio, low_ratio, evergreen], anchor_rect=QRect(100, 100, 500, 300))
        snip_pills = [w.text() for w in snip_ov.findChildren(QLabel, "SnipDucanatorPill")]
        self.assertEqual(snip_pills, ["换杜卡", "垃圾"])
        snip_ov.dismiss()

    def test_evergreen_prime_junk_helper(self) -> None:
        from src.relic_prices import is_evergreen_prime_junk, should_convert_to_ducats

        self.assertTrue(is_evergreen_prime_junk("Bronco Prime Barrel", "野马 Prime 枪管", "bronco_prime_barrel"))
        self.assertTrue(is_evergreen_prime_junk("Akbronco Prime Link", "双持野马 Prime 连接器", "akbronco_prime_link"))
        self.assertTrue(is_evergreen_prime_junk("Braton Prime Stock", "布莱顿 Prime 枪托", "braton_prime_stock"))
        self.assertFalse(is_evergreen_prime_junk("Glaive Prime Blade", "战刃 Prime 刀刃", "glaive_prime_blade"))

        # Real Prime Junk economics: 15d <= 3p, 45d <= 5p (unvaulted), 100d <= 10p
        self.assertTrue(should_convert_to_ducats(15, 2.0, is_vaulted=False))
        self.assertTrue(should_convert_to_ducats(45, 5.0, is_vaulted=False))
        self.assertTrue(should_convert_to_ducats(100, 10.0, is_vaulted=False))
        self.assertFalse(should_convert_to_ducats(45, 18.0, is_vaulted=False))
        self.assertFalse(should_convert_to_ducats(45, 5.0, is_vaulted=True))
        self.assertTrue(should_convert_to_ducats(15, 6.0, is_evergreen=True))

    def test_codex_omnibox_cross_category_search_and_jump(self) -> None:
        from src.mod_drop_data import ModDropRepository, ModRecord
        from src.resource_wiki_tab import ResourceWikiTabWidget, search_codex_all

        mod_repo = ModDropRepository.instance()
        orig_mods = list(mod_repo.list_mods())
        seeded_mods = False
        if not any("川流不息" in (m.name_zh or "") for m in orig_mods):
            mod_repo.set_records_for_testing(
                orig_mods + [ModRecord(name_en="Flow", name_zh="川流不息", slug="flow", tradable=True)]
            )
            seeded_mods = True

        tab = ResourceWikiTabWidget(initial_lang="zh_CN")
        try:
            # Searching "氩结晶" returns resource hit
            res_hits = search_codex_all("氩结晶", tab._entries, lang="zh_CN", limit=12)
            self.assertTrue(any(h["subview"] == "resources" and "氩结晶" in h["title"] for h in res_hits))

            # Searching "川流不息" while on Resources tab still finds Mod and jumps to Mods subview
            mod_hits = search_codex_all("川流不息", tab._entries, lang="zh_CN", limit=12)
            self.assertTrue(any(h["subview"] == "mods" for h in mod_hits))

            tab._select_subview("mods")
            self.assertEqual(tab._active_subview, "mods")
            # Activating a Resource suggestion from Mods subview switches back to Resources and filters it
            from PyQt6.QtCore import Qt
            from PyQt6.QtWidgets import QListWidgetItem

            it = QListWidgetItem("[材料] 氩结晶")
            it.setData(Qt.ItemDataRole.UserRole, res_hits[0])
            tab._on_codex_omni_item_activated(it)
            self.assertEqual(tab._active_subview, "resources")
            self.assertIn("氩结晶", tab._inp_search.text())
        finally:
            tab.shutdown()
            if seeded_mods:
                mod_repo.set_records_for_testing(orig_mods)

    def test_relic_tab_ev_sort_refinement_badge_and_ducanator_view(self) -> None:
        import pathlib
        import tempfile

        with tempfile.TemporaryDirectory() as td:
            repo = RelicRepository(cache_path=pathlib.Path(td) / "relic_cache.json")
            r_rad = RelicRecord(
                unique_name="/Lotus/Types/Game/Projections/T4VoidProjectionK1",
                slug="axi_k1_relic",
                tier="Axi",
                code="K1",
                name_en="Axi K1 Relic",
                name_zh="后纪 K1 遗物",
                status="Active",
                ev_intact_plat=10.0,
                ev_radiant_plat=28.0,
                ev_gain_per_100_traces=18.0,
                ev_intact_ducats=25.0,
                ev_radiant_ducats=45.0,
            )
            r_intact = RelicRecord(
                unique_name="/Lotus/Types/Game/Projections/T1VoidProjectionA1",
                slug="lith_a1_relic",
                tier="Lith",
                code="A1",
                name_en="Lith A1 Relic",
                name_zh="古纪 A1 遗物",
                status="Active",
                ev_intact_plat=14.0,
                ev_radiant_plat=16.0,
                ev_gain_per_100_traces=2.0,
                ev_intact_ducats=30.0,
                ev_radiant_ducats=35.0,
            )
            store = WishlistStore(path=pathlib.Path(td) / "wl.json")
            tab = RelicTabWidget(repo=repo, store=store, initial_lang="zh_CN")
            repo._records = [r_intact, r_rad]
            repo._by_slug = {r.slug: r for r in repo._records}

            # Sort by ev_gain descending -> Axi K1 (+18.0) must come first
            idx_gain = tab._cmb_sort.findData("ev_gain")
            self.assertGreaterEqual(idx_gain, 0)
            tab._cmb_sort.setCurrentIndex(idx_gain)
            self.assertEqual(tab._rendered_cards[0]["rec"].slug, "axi_k1_relic")

            # Verify refinement recommendation pills
            lbl_texts = [lbl.text() for lbl in tab._list_container.findChildren(QLabel)]
            self.assertIn("✨ 建议光辉", lbl_texts)
            self.assertIn("完整即可", lbl_texts)

            # Toggle Ducanator Top-40 view
            orig_items = list(PRIME_PRICE_STORE.items)
            try:
                PRIME_PRICE_STORE.load_records_in_memory(
                    [
                        PrimeItemPrice("1", "cheap_100d", "便宜金件", "Cheap Gold", 8.0, 100),  # 12.5 D/P
                        PrimeItemPrice("2", "expensive_45d", "昂贵银件", "Expensive Silver", 50.0, 45),  # 0.9 D/P
                    ]
                )
                emitted: list[str] = []
                tab.open_market_item_requested.connect(emitted.append)
                tab._btn_ducanator.setChecked(True)
                duc_texts = " | ".join(lbl.text() for lbl in tab._list_container.findChildren(QLabel))
                self.assertIn("12.5 杜/白", duc_texts)
                self.assertIn("便宜金件", duc_texts)

                # Verify right-click context menu on Ducanator cards copies CN / EN names & opens Market
                from PyQt6.QtCore import Qt
                from PyQt6.QtWidgets import QFrame

                cards = tab._list_container.findChildren(QFrame, "RelicCard")
                self.assertGreaterEqual(len(cards), 2)
                self.assertEqual(cards[0].contextMenuPolicy(), Qt.ContextMenuPolicy.CustomContextMenu)
                menu = tab.build_ducanator_context_menu("便宜金件", "Cheap Gold", "cheap_100d")
                try:
                    actions = [a for a in menu.actions() if not a.isSeparator()]
                    self.assertEqual(len(actions), 3)
                    actions[0].trigger()
                    self.assertEqual(QApplication.clipboard().text(), "便宜金件")
                    actions[1].trigger()
                    self.assertEqual(QApplication.clipboard().text(), "Cheap Gold")
                    actions[2].trigger()
                    self.assertEqual(emitted, ["cheap_100d"])
                finally:
                    menu.deleteLater()
            finally:
                PRIME_PRICE_STORE.load_records_in_memory(orig_items)
                tab.shutdown()


if __name__ == "__main__":
    unittest.main()
