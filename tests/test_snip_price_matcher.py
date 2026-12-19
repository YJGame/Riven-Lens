"""Unit tests for unified snip scanner (Prime / Relic / Mod / Arcane + WM live prices)."""

from __future__ import annotations

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from src.relic_prices import PrimeItemPrice, PrimePriceStore, RelicRewardMatch
from src.snip_price_matcher import (
    SnipCatalogMatcher,
    enrich_snip_match_with_wm_live,
    recompute_snip_highlights,
)
from src.trade_helper import (
    LocalItemDictionary,
    WMItemEntry,
    WMMarketPriceCache,
    WMPublicItemOrder,
)
from src.wm_rate_limit import WMRateLimiter


def _make_box(text: str, x0: float, y0: float, x1: float, y1: float) -> dict:
    return {
        "text": text,
        "bbox": [[x0, y0], [x1, y0], [x1, y1], [x0, y1]],
        "score": 0.98,
    }


class _StubWMCache(WMMarketPriceCache):
    """In-memory WM order cache stub for deterministic offline unit tests."""

    def __init__(self, orders_by_slug: dict[str, list[WMPublicItemOrder]]) -> None:
        super().__init__(rate_limiter=WMRateLimiter(min_interval_sec=0.0))
        self._orders_by_slug = orders_by_slug
        self.calls: list[str] = []

    def fetch_slug_orders(self, item_slug: str, *, force_refresh: bool = False, cancel_event=None):
        slug = str(item_slug or "").strip().lower()
        self.calls.append(slug)
        if slug in self._orders_by_slug:
            return "ok", list(self._orders_by_slug[slug]), 1700000000.0, False
        return "ok", [], 1700000000.0, False


class TestSnipPriceMatcher(unittest.TestCase):
    def setUp(self) -> None:
        self.prime_store = PrimePriceStore()
        self.prime_store.load_records_in_memory(
            [
                PrimeItemPrice(
                    item_id="p1",
                    slug="wisp_prime_blueprint",
                    zh_name="Wisp Prime 蓝图",
                    en_name="Wisp Prime Blueprint",
                    plat_price=28.0,
                    ducats=100,
                ),
                PrimeItemPrice(
                    item_id="p2",
                    slug="glaive_prime_blade",
                    zh_name="Glaive Prime 刀刃",
                    en_name="Glaive Prime Blade",
                    plat_price=65.0,
                    ducats=45,
                    vaulted=True,
                ),
            ]
        )

        self.item_dict = LocalItemDictionary()
        self.item_dict.hydrate_for_tests(
            [
                WMItemEntry("r1", "axi_a10_relic", "Axi A10 Relic", "后纪 A10 遗物", None, "", "relic_axi"),
                WMItemEntry("r2", "lith_c7_relic", "Lith C7 Relic", "古纪 C7 遗物", None, "", "relic_lith"),
                WMItemEntry("r3", "requiem_eterna_relic", "Requiem Eterna Relic", "安魂 永恒 遗物", None, "", "relic_requiem"),
                WMItemEntry("m1", "primed_flow", "Primed Flow", "川流不息 Prime", 10, "", "mod"),
                WMItemEntry("m2", "adaptation", "Adaptation", "适应", 10, "", "mod"),
                WMItemEntry("m3", "blind_rage", "Blind Rage", "盲怒", 10, "", "mod"),
                WMItemEntry("a1", "arcane_energize", "Arcane Energize", "赋能·充沛", 5, "", "arcane"),
                WMItemEntry("a2", "melee_influence", "Melee Influence", "近战·影响", 5, "", "arcane"),
                WMItemEntry("c1", "arcane_aura_helmet", "Arcane Aura Helmet", "预言 秘奥头盔", None, "", "cosmetic"),
            ]
        )
        self.matcher = SnipCatalogMatcher(self.prime_store, item_dict=self.item_dict)

    def test_relic_zh_en_and_subtype_parsing(self) -> None:
        m_zh = self.matcher.lookup_wm_item("后纪 A10 遗物 [光辉]")
        self.assertIsNotNone(m_zh)
        assert m_zh is not None
        self.assertEqual(m_zh.item_category, "relic")
        self.assertEqual(m_zh.item_slug, "axi_a10_relic")
        self.assertEqual(m_zh.relic_subtype, "radiant")

        m_en = self.matcher.lookup_wm_item("LITH C7 RELIC")
        self.assertIsNotNone(m_en)
        assert m_en is not None
        self.assertEqual(m_en.item_slug, "lith_c7_relic")
        self.assertEqual(m_en.relic_subtype, "")

        m_req = self.matcher.lookup_wm_item("安魂 Eterna 遗物")
        self.assertIsNotNone(m_req)
        assert m_req is not None
        self.assertEqual(m_req.item_slug, "requiem_eterna_relic")

        # No-space OCR output ("中纪A2遗物 [光辉]") must still parse radiant subtype
        m_nospace = self.matcher.lookup_wm_item("后纪A10遗物 [光辉]")
        self.assertIsNotNone(m_nospace)
        assert m_nospace is not None
        self.assertEqual(m_nospace.item_slug, "axi_a10_relic")
        self.assertEqual(m_nospace.relic_subtype, "radiant")

        # Vertically overlapping wrapped "[光辉]" box (v_gap < -0.25 * h) must still merge
        boxes = [
            _make_box("后纪A10遗物", 65, 150, 218, 185),
            _make_box("[光辉]", 106, 171, 176, 212),
            _make_box("古纪C7遗物", 314, 150, 465, 185),
        ]
        hits = self.matcher.match_snip_ocr(boxes, [b["text"] for b in boxes], image_width=600, image_height=400)
        by_slug = {h.item_slug: h for h in hits}
        self.assertEqual(by_slug["axi_a10_relic"].relic_subtype, "radiant")
        # Both cards in the same grid row share an aligned bottom baseline
        self.assertEqual(by_slug["axi_a10_relic"].box_norm_rect[3], by_slug["lith_c7_relic"].box_norm_rect[3])

    def test_mod_arcane_and_noise_rejection(self) -> None:
        # Primed Mod
        m_pm = self.matcher.lookup_wm_item("川流不息 Prime")
        self.assertIsNotNone(m_pm)
        assert m_pm is not None
        self.assertEqual(m_pm.item_category, "mod")
        self.assertEqual(m_pm.item_slug, "primed_flow")
        self.assertEqual(m_pm.max_rank, 10)

        # Short 2-char ZH mod exact match
        m_short = self.matcher.lookup_wm_item("适应")
        self.assertIsNotNone(m_short)
        assert m_short is not None
        self.assertEqual(m_short.item_slug, "adaptation")

        # Arcane without middle dot (OCR drop)
        m_arc = self.matcher.lookup_wm_item("赋能充沛")
        self.assertIsNotNone(m_arc)
        assert m_arc is not None
        self.assertEqual(m_arc.item_category, "arcane")
        self.assertEqual(m_arc.item_slug, "arcane_energize")
        self.assertEqual(m_arc.max_rank, 5)

        # Cosmetic Arcane Helmet must not be matched as an Arcane
        self.assertIsNone(self.matcher.lookup_wm_item("Arcane Aura Helmet"))

        # Mod stat description & UI chrome must be rejected
        self.assertIsNone(self.matcher.lookup_wm_item("+165% 伤害"))
        self.assertIsNone(self.matcher.lookup_wm_item("全部"))
        self.assertIsNone(self.matcher.lookup_wm_item("已拥有"))

    def test_mixed_grid_preserves_prime_relic_mod_arcane(self) -> None:
        boxes = [
            _make_box("Wisp Prime 蓝图", 20, 40, 180, 65),
            _make_box("后纪 A10 遗物", 260, 40, 400, 65),
            _make_box("川流不息 Prime", 20, 180, 180, 205),
            _make_box("赋能·充沛", 260, 180, 390, 205),
            _make_box("+150% 能量上限", 20, 212, 175, 232),
        ]
        lines = [b["text"] for b in boxes]
        hits = self.matcher.match_snip_ocr(boxes, lines, image_width=500, image_height=300)
        slugs = [h.item_slug for h in hits]
        self.assertIn("wisp_prime_blueprint", slugs)
        self.assertIn("axi_a10_relic", slugs)
        self.assertIn("primed_flow", slugs)
        self.assertIn("arcane_energize", slugs)
        self.assertEqual(len(hits), 4)
        for h in hits:
            self.assertIsNotNone(h.box_norm_rect)

    def test_wm_live_enrichment_single_call_r0_and_max_rank(self) -> None:
        cache = _StubWMCache(
            {
                "arcane_energize": [
                    WMPublicItemOrder("sell", 32, 1, True, "ingame", mod_rank=0, user_ingame_name="u1"),
                    WMPublicItemOrder("sell", 35, 2, True, "ingame", mod_rank=0, user_ingame_name="u2"),
                    WMPublicItemOrder("sell", 680, 1, True, "ingame", mod_rank=5, user_ingame_name="u3"),
                    WMPublicItemOrder("sell", 700, 1, True, "ingame", mod_rank=5, user_ingame_name="u4"),
                    WMPublicItemOrder("sell", 20, 1, True, "offline", mod_rank=0, user_ingame_name="u5"),
                ],
                "axi_a10_relic": [
                    WMPublicItemOrder("sell", 6, 3, True, "ingame", subtype="intact", user_ingame_name="u1"),
                    WMPublicItemOrder("sell", 14, 1, True, "ingame", subtype="radiant", user_ingame_name="u2"),
                ],
            }
        )

        m_arc = self.matcher.lookup_wm_item("赋能·充沛")
        assert m_arc is not None
        ok = enrich_snip_match_with_wm_live(m_arc, cache)
        self.assertTrue(ok)
        self.assertEqual(cache.calls.count("arcane_energize"), 1)
        self.assertEqual(m_arc.wm_price_status, "live")
        # Top-5 ingame sell average: (32 + 35) / 2 = 33.5; (680 + 700) / 2 = 690.0
        self.assertEqual(m_arc.wm_live_price, 33.5)
        self.assertEqual(m_arc.wm_max_rank_price, 690.0)

        m_rel = self.matcher.lookup_wm_item("后纪 A10 遗物 [光辉]")
        assert m_rel is not None
        ok2 = enrich_snip_match_with_wm_live(m_rel, cache)
        self.assertTrue(ok2)
        self.assertEqual(m_rel.wm_price_status, "live")
        self.assertEqual(m_rel.wm_live_price, 14.0)

        recompute_snip_highlights([m_arc, m_rel])
        self.assertEqual(m_arc.recommend_rank, 1)
        self.assertEqual(m_rel.recommend_rank, 2)

    def test_wm_v2_per_trade_bundle_normalizes_to_unit_price(self) -> None:
        from src.trade_helper import parse_wm_item_orders_payload

        payload = {
            "data": [
                {
                    "type": "sell",
                    "platinum": 180,
                    "quantity": 12,
                    "perTrade": 6,
                    "visible": True,
                    "subtype": "radiant",
                    "user": {"status": "ingame", "ingameName": "Nvgibator"},
                },
                {
                    "type": "sell",
                    "platinum": 120,
                    "quantity": 390,
                    "perTrade": 6,
                    "visible": True,
                    "subtype": "intact",
                    "user": {"status": "ingame", "ingameName": "Nvgibator"},
                },
            ]
        }
        orders = parse_wm_item_orders_payload(payload)
        self.assertEqual(len(orders), 2)
        self.assertEqual(orders[0].platinum, 30)
        self.assertEqual(orders[0].per_trade, 6)
        self.assertEqual(orders[1].platinum, 20)
        self.assertEqual(orders[1].per_trade, 6)

    def test_snip_popup_renders_relic_mod_arcane_badges(self) -> None:
        from PyQt6.QtCore import QRect
        from PyQt6.QtWidgets import QApplication, QLabel

        from src.companion_overlays import SnipPricePopupWindow

        _app = QApplication.instance() or QApplication([])
        popup = SnipPricePopupWindow(lang="zh_CN", hide_hotkey="ESC")
        matches = [
            RelicRewardMatch(
                raw_text="赋能·充沛",
                matched_zh="赋能·充沛",
                matched_en="Arcane Energize",
                plat_price=32.0,
                ducats=0,
                is_matched=True,
                item_slug="arcane_energize",
                item_category="arcane",
                max_rank=5,
                wm_live_price=32.0,
                wm_max_rank_price=680.0,
                wm_price_status="live",
                box_norm_rect=(0.1, 0.2, 0.4, 0.3),
            ),
            RelicRewardMatch(
                raw_text="后纪 A10 遗物 [光辉]",
                matched_zh="后纪 A10 遗物",
                matched_en="Axi A10 Relic",
                plat_price=14.0,
                ducats=0,
                is_matched=True,
                item_slug="axi_a10_relic",
                item_category="relic",
                relic_subtype="radiant",
                wm_live_price=14.0,
                wm_price_status="live",
                box_norm_rect=(0.5, 0.2, 0.8, 0.3),
            ),
        ]
        popup.show_results(matches, anchor_rect=QRect(100, 100, 500, 300), elapsed_ms=120.0)
        texts = [lbl.text() for lbl in popup.findChildren(QLabel)]
        joined = " | ".join(texts)
        self.assertIn("赋能", joined)
        self.assertIn("0级32", joined)
        self.assertIn("满680", joined)
        self.assertIn("光辉", joined)
        self.assertIn("WM前5均价", joined)
        popup.dismiss()


if __name__ == "__main__":
    unittest.main()
