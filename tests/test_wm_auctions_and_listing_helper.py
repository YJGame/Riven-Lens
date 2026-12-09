"""Unit tests for WM read-only user auctions (Riven / Lich / Sister / Coda) & Riven Listing Copy Assistant."""

from __future__ import annotations

import os
import unittest
from typing import Any, List, Tuple

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication, QPushButton

from src.evaluator import RivenEvaluation, StatEvaluation
from src.my_orders_tab import MyOrdersTabWidget
from src.overlay_ui import EvaluatedRivenCard, SingleRivenCardWidget
from src.riven_listing_dialog import (
    RivenListingCopyDialog,
    build_riven_listing_copy_payload,
)
from src.riven_parser import RivenData, RivenStat
from src.trade_helper import (
    WM_AUCTION_CREATE_WEB_URL,
    WM_AUCTION_WEB_URL,
    LocalItemDictionary,
    WMItemEntry,
    WMRateLimiter,
    WMUserOrderVerifier,
    format_auction_trade_text,
    parse_wm_user_auctions_payload,
    resolve_lich_ephemera_name,
)


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def _sample_auctions_payload() -> dict[str, Any]:
    return {
        "payload": {
            "auctions": [
                {
                    "id": "auc_riven_1",
                    "visible": True,
                    "closed": False,
                    "starting_price": 400,
                    "buyout_price": 650,
                    "top_bid": 450,
                    "is_direct_sell": False,
                    "note": "PMO",
                    "item": {
                        "type": "riven",
                        "weapon_url_name": "torid",
                        "name": "crita-satiata",
                        "re_rolls": 12,
                        "mastery_level": 16,
                        "mod_rank": 8,
                        "polarity": "madurai",
                        "attributes": [
                            {"positive": True, "value": 196.4, "url_name": "critical_chance"},
                            {"positive": True, "value": 118.2, "url_name": "multishot"},
                            {"positive": False, "value": -58.6, "url_name": "zoom"},
                        ],
                    },
                },
                {
                    "id": "auc_riven_hidden",
                    "visible": False,
                    "closed": False,
                    "starting_price": 200,
                    "buyout_price": 200,
                    "is_direct_sell": True,
                    "item": {
                        "type": "riven",
                        "weapon_url_name": "torid",
                        "name": "visi-acri",
                        "re_rolls": 3,
                        "mastery_level": 12,
                        "polarity": "vazarin",
                        "attributes": [
                            {"positive": True, "value": 180.0, "url_name": "base_damage_/_melee_damage"},
                        ],
                    },
                },
                {
                    "id": "auc_lich_1",
                    "visible": True,
                    "closed": False,
                    "starting_price": 250,
                    "buyout_price": 250,
                    "is_direct_sell": True,
                    "item": {
                        "type": "lich",
                        "weapon_url_name": "kuva_bramma",
                        "element": "toxin",
                        "damage": 58,
                        "having_ephemera": True,
                    },
                },
                {
                    "id": "auc_sister_1",
                    "visible": True,
                    "closed": False,
                    "starting_price": 180,
                    "buyout_price": 300,
                    "is_direct_sell": False,
                    "item": {
                        "type": "sister",
                        "weapon_url_name": "tenet_arca_plasmor",
                        "element": "heat",
                        "damage": 52,
                        "having_ephemera": True,
                    },
                },
                {
                    "id": "auc_coda_1",
                    "visible": True,
                    "closed": False,
                    "starting_price": 120,
                    "buyout_price": 120,
                    "is_direct_sell": True,
                    "item": {
                        "type": "coda",
                        "name": "DJ Rom",
                        "having_ephemera": True,
                        "ephemera": "heart_throb",
                    },
                },
                {
                    "id": "auc_closed_skip",
                    "visible": True,
                    "closed": True,
                    "starting_price": 999,
                    "item": {
                        "type": "riven",
                        "weapon_url_name": "torid",
                        "name": "closed-one",
                    },
                },
            ]
        }
    }


def _sample_evaluated_card() -> EvaluatedRivenCard:
    riven = RivenData(
        weapon_name="托里德",
        riven_suffix="Crita-satiata",
        riven_name="托里德 Crita-satiata",
        mastery_rank=16,
        reroll_count=12,
        mod_rank=8,
        stats=[
            RivenStat("暴击几率", "暴击几率", 196.4, 196.4, "+", "%", False, "+196.4% 暴击几率"),
            RivenStat("多重射击", "多重射击", 118.0, 118.0, "+", "%", False, "+118% 多重射击"),
            RivenStat("对 Grineer 伤害", "对 Grineer 伤害", 1.45, 1.45, "x", "x", False, "x1.45 对 Grineer 伤害"),
            RivenStat("变焦", "变焦", 58.6, -58.6, "-", "%", True, "-58.6% 变焦"),
        ],
        is_valid=True,
    )
    ev = RivenEvaluation(
        weapon_name="托里德",
        weapon_name_en="Torid",
        weapon_slug="torid",
        weapon_class="rifle",
        disposition=1.30,
        disposition_source="database",
        combo_pattern="3+1-",
        overall_grade="S",
        overall_roll_pct=88.5,
        mod_rank=8,
        stat_evaluations=[
            StatEvaluation(
                stat_name="暴击几率",
                sign="+",
                value=196.4,
                unit="%",
                is_negative=False,
                is_locked=False,
                min_value=164.5,
                max_value=201.1,
                roll_pct=87.2,
                delta_pct=7.4,
                grade="S",
                range_display="+164.5% ~ +201.1%",
            ),
        ],
    )
    return EvaluatedRivenCard(label="当前紫卡", riven=riven, evaluation=ev, avg_confidence=0.98)


class TestWMAuctionsAndListingHelper(unittest.TestCase):
    def test_parse_auctions_splits_riven_and_lich_sister_coda(self) -> None:
        auctions = parse_wm_user_auctions_payload(_sample_auctions_payload(), include_hidden=True)
        # Closed auction is filtered out by default
        self.assertEqual(len(auctions), 5)

        rivens = [a for a in auctions if a.category == "riven"]
        liches = [a for a in auctions if a.category == "lich"]
        self.assertEqual(len(rivens), 2)
        self.assertEqual(len(liches), 3)
        self.assertEqual({a.item_type for a in liches}, {"lich", "sister", "coda"})

        r0 = rivens[0]
        self.assertEqual(r0.auction_id, "auc_riven_1")
        self.assertEqual(r0.weapon_url_name, "torid")
        self.assertEqual(r0.riven_name, "crita-satiata")
        self.assertEqual(r0.re_rolls, 12)
        self.assertEqual(r0.mastery_level, 16)
        self.assertEqual(r0.polarity, "madurai")
        self.assertEqual(len(r0.attributes), 3)
        self.assertFalse(r0.attributes[2].positive)

        # Ephemera resolution for Lich, Sister, and Coda
        self.assertEqual(resolve_lich_ephemera_name("lich", "toxin"), ("复仇毒素幻纹", "Vengeful Toxin Ephemera"))
        self.assertEqual(resolve_lich_ephemera_name("sister", "heat"), ("辉耀幻纹", "Zarina Ephemera"))
        self.assertEqual(resolve_lich_ephemera_name("coda", "", "heart_throb"), ("心动幻纹", "Heart-Throb Ephemera"))

        # Formatted trade texts
        r_txt = format_auction_trade_text(r0, weapon_en="Torid", weapon_zh="托里德", lang="zh_CN")
        self.assertIn("托里德", r_txt)
        self.assertIn("Crita-Satiata", r_txt)
        self.assertIn("12洗", r_txt)
        self.assertIn("起拍 400p / 一口价 650p", r_txt)

        l_txt = format_auction_trade_text(liches[0], weapon_en="Kuva Bramma", weapon_zh="赤毒·布拉玛", lang="zh_CN")
        self.assertIn("赤毒·布拉玛", l_txt)
        self.assertIn("58% 毒素", l_txt)
        self.assertIn("带复仇毒素幻纹", l_txt)
        self.assertIn("250p", l_txt)

    def test_fetch_user_auctions_429_stale_fallback(self) -> None:
        calls: List[str] = []
        mode = {"code": 200}

        def fake_get(url: str, _timeout: int) -> Tuple[int, Any]:
            calls.append(url)
            if mode["code"] == 429:
                return 429, None
            return 200, _sample_auctions_payload()

        lim = WMRateLimiter(min_interval_sec=0.0, cooldown_429_sec=0.05)
        verifier = WMUserOrderVerifier(rate_limiter=lim, http_getter=fake_get, cache_ttl_sec=30.0)
        st1, aucs1, cached1 = verifier.fetch_user_auctions("TennoTester", force_refresh=True)
        self.assertEqual(st1, "ok")
        self.assertFalse(cached1)
        self.assertEqual(len(aucs1), 5)
        self.assertTrue(any("/v1/profile/tennotester/auctions" in u for u in calls))

        # Trigger 429 on forced refresh -> falls back to stale cache cleanly
        mode["code"] = 429
        st2, aucs2, cached2 = verifier.fetch_user_auctions("TennoTester", force_refresh=True)
        self.assertEqual(st2, "ok")
        self.assertTrue(cached2)
        self.assertEqual(len(aucs2), 5)

    def test_my_orders_tab_riven_and_lich_subtabs_ui(self) -> None:
        _ensure_qapp()
        d = LocalItemDictionary()
        d.hydrate_for_tests(
            [
                WMItemEntry("1", "torid", "Torid", "托里德"),
                WMItemEntry("2", "kuva_bramma", "Kuva Bramma", "赤毒·布拉玛"),
                WMItemEntry("3", "tenet_arca_plasmor", "Tenet Arca Plasmor", "信条·弧电离子枪"),
            ]
        )
        tab = MyOrdersTabWidget(initial_lang="zh_CN", initial_ign="TennoTester", dictionary=d, auto_fetch=False)
        try:
            auctions = parse_wm_user_auctions_payload(_sample_auctions_payload(), include_hidden=True)
            tab.set_auctions_for_display(auctions)

            # Visible-only default: 1 visible riven, 3 visible liches (lich + sister + coda)
            self.assertIn("紫卡拍卖 (1)", tab._btn_side_riven.text())
            self.assertIn("玄骸拍卖 (3)", tab._btn_side_lich.text())

            # Switch to Riven Auctions tab
            tab.set_order_type_filter("riven")
            self.assertEqual(tab._table.rowCount(), 1)
            opened_urls: List[str] = []
            tab.open_url_requested.connect(opened_urls.append)
            tab._open_wm_auction_page(tab._rendered_auctions[0].auction.auction_id)
            self.assertEqual(opened_urls, [WM_AUCTION_WEB_URL.format(auction_id="auc_riven_1")])

            # Uncheck Visible Only -> shows hidden riven too
            tab.set_visible_only(False)
            self.assertIn("紫卡拍卖 (2)", tab._btn_side_riven.text())
            self.assertEqual(tab._table.rowCount(), 2)

            # Switch to Lich Auctions tab & test search
            tab.set_order_type_filter("lich")
            self.assertEqual(tab._table.rowCount(), 3)
            tab.set_search_text("辉耀幻纹")
            self.assertEqual(tab._table.rowCount(), 1)
            self.assertEqual(tab._rendered_auctions[0].auction.item_type, "sister")

            # Switching IGN clears auctions cleanly (prevents cross-IGN leak)
            tab.set_ign("AnotherTenno")
            self.assertEqual(len(tab.auctions), 0)
            self.assertEqual(tab._table.rowCount(), 0)
        finally:
            tab.shutdown()
            tab.close()

    def test_riven_listing_copy_payload_and_dialog_lifecycle(self) -> None:
        _ensure_qapp()
        card = _sample_evaluated_card()
        payload = build_riven_listing_copy_payload(card, lang="zh_CN")

        self.assertEqual(payload.weapon_en, "Torid")
        self.assertEqual(payload.weapon_zh, "托里德")
        self.assertEqual(payload.riven_suffix, "Crita-satiata")
        self.assertEqual(payload.mastery_rank, 16)
        self.assertEqual(payload.reroll_count, 12)
        self.assertEqual(payload.mod_rank, 8)
        self.assertEqual(len(payload.stats), 4)
        self.assertEqual(payload.stats[0].en_name, "Critical Chance")
        self.assertEqual(payload.stats[0].copy_value, "196.4")
        self.assertEqual(payload.stats[1].copy_value, "118")
        # x1.45 faction damage converts cleanly to 45 for WM numeric input
        self.assertEqual(payload.stats[2].copy_value, "45")
        self.assertTrue(payload.stats[3].is_negative)
        self.assertEqual(payload.stats[3].copy_value, "-58.6")
        self.assertIn("托里德 Crita-satiata", payload.full_text)
        self.assertIn("12洗", payload.full_text)

        # Dialog creation, stay-on-top, WA_DeleteOnClose, and open WM create URL
        dlg = RivenListingCopyDialog(card, lang="zh_CN")
        self.assertTrue(dlg.testAttribute(Qt.WidgetAttribute.WA_DeleteOnClose))
        self.assertTrue(bool(dlg.windowFlags() & Qt.WindowType.WindowStaysOnTopHint))
        urls: List[str] = []
        dlg.open_url_requested.connect(urls.append)
        dlg._btn_open_create.click()
        self.assertEqual(urls, [WM_AUCTION_CREATE_WEB_URL])
        dlg.close()

        # SingleRivenCardWidget exposes compact `📤 上架复制` button wired to signal
        cw = SingleRivenCardWidget(card, lang="zh_CN")
        emitted: List[Any] = []
        cw.listing_copy_requested.connect(emitted.append)
        btns = [b for b in cw.findChildren(QPushButton) if "上架复制" in b.text()]
        self.assertEqual(len(btns), 1)
        btns[0].click()
        self.assertEqual(len(emitted), 1)
        self.assertIs(emitted[0], card)
        cw.close()


if __name__ == "__main__":
    unittest.main()
