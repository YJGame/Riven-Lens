"""Unit tests for the `🔍 市场查价` feature (bilingual whisper, rank filter, Prime links, watchlist & UI)."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication, QLabel, QSizePolicy

from src.market_price_tab import MarketPriceTabWidget
from src.wishlist_store import (
    MAX_MARKET_SEARCH_HISTORY,
    WishlistItem,
    WishlistStore,
    evaluate_target_price_hit,
)
from src.trade_helper import (
    LocalItemDictionary,
    WMItemEntry,
    WMItemVolumeCache,
    WMMarketPriceCache,
    build_wm_whisper_message,
    extract_48h_stats_from_statistics,
    filter_top_ingame_orders,
    find_prime_related_items,
    format_wm_locale_badge,
    is_wm_locale_matching_app_lang,
    parse_wm_item_orders_payload,
)


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app  # type: ignore[return-value]


class TestMarketWhisperAndLocale(unittest.TestCase):
    """Tests for WM `user.locale` badges and bilingual `/w` whisper matching."""

    def test_locale_badge_formatting(self) -> None:
        self.assertEqual(format_wm_locale_badge("zh-hans"), "简中")
        self.assertEqual(format_wm_locale_badge("zh_CN"), "简中")
        self.assertEqual(format_wm_locale_badge("zh-hant"), "繁中")
        self.assertEqual(format_wm_locale_badge("zh_TW"), "繁中")
        self.assertEqual(format_wm_locale_badge("en"), "EN")
        self.assertEqual(format_wm_locale_badge("ru"), "RU")
        self.assertEqual(format_wm_locale_badge(""), "")

    def test_whisper_both_simplified_chinese(self) -> None:
        msg_buy = build_wm_whisper_message(
            player_ign="TennoCN",
            order_type="sell",
            item_en="Arcane Energize",
            item_zh="赋能·充沛",
            platinum=480,
            app_lang="zh_CN",
            seller_locale="zh-hans",
            mod_rank=5,
        )
        self.assertEqual(
            msg_buy,
            "/w TennoCN 你好，我想购买：赋能·充沛（等级 5），价格 480 白金。(warframe.market)",
        )
        msg_sell = build_wm_whisper_message(
            player_ign="TennoCN",
            order_type="buy",
            item_en="Wisp Prime Set",
            item_zh="Wisp Prime 一套",
            platinum=85,
            app_lang="zh_CN",
            seller_locale="zh-hans",
            mod_rank=None,
        )
        self.assertEqual(
            msg_sell,
            "/w TennoCN 你好，我想出售：Wisp Prime 一套，价格 85 白金。(warframe.market)",
        )

    def test_whisper_mismatched_languages_fallback_to_english(self) -> None:
        # App EN + seller zh-hans -> EN
        msg1 = build_wm_whisper_message(
            player_ign="SellerCN",
            order_type="sell",
            item_en="Arcane Energize",
            item_zh="赋能·充沛",
            platinum=480,
            app_lang="en_US",
            seller_locale="zh-hans",
            mod_rank=5,
        )
        self.assertEqual(
            msg1,
            '/w SellerCN Hi! I want to buy: "Arcane Energize (rank 5)" for 480 platinum. (warframe.market)',
        )
        # App zh_CN + seller en -> EN
        msg2 = build_wm_whisper_message(
            player_ign="SellerEN",
            order_type="buy",
            item_en="Wisp Prime Set",
            item_zh="Wisp Prime 一套",
            platinum=80,
            app_lang="zh_CN",
            seller_locale="en",
            mod_rank=None,
        )
        self.assertEqual(
            msg2,
            '/w SellerEN Hi! I want to sell: "Wisp Prime Set" for 80 platinum. (warframe.market)',
        )

    def test_whisper_both_traditional_chinese(self) -> None:
        msg_tw = build_wm_whisper_message(
            player_ign="TennoTW",
            order_type="sell",
            item_en="Serration",
            item_zh="膛线",
            platinum=35,
            app_lang="zh_TW",
            seller_locale="zh-hant",
            mod_rank=10,
        )
        self.assertEqual(
            msg_tw,
            "/w TennoTW 你好，我想購買：膛线（等級 10），價格 35 白金。(warframe.market)",
        )


class TestMarketOrdersRankAndPrimeLinks(unittest.TestCase):
    """Tests for v2/v1 order parsing, mod_rank filtering, 48h stats, and Prime family links."""

    def test_parse_v2_and_v1_user_locale_and_rank_filter(self) -> None:
        v2_payload = {
            "data": [
                {
                    "type": "sell",
                    "platinum": 500,
                    "quantity": 1,
                    "visible": True,
                    "rank": 5,
                    "user": {"ingameName": "MaxSeller", "status": "ingame", "locale": "zh-hans"},
                },
                {
                    "type": "sell",
                    "platinum": 25,
                    "quantity": 2,
                    "visible": True,
                    "rank": 0,
                    "user": {"ingameName": "R0Seller", "status": "ingame", "locale": "en"},
                },
                {
                    "type": "sell",
                    "platinum": 10,
                    "quantity": 1,
                    "visible": True,
                    "rank": 0,
                    "user": {"ingameName": "OfflineGuy", "status": "offline", "locale": "en"},
                },
            ]
        }
        orders = parse_wm_item_orders_payload(v2_payload)
        self.assertEqual(len(orders), 3)
        self.assertEqual(orders[0].user_ingame_name, "MaxSeller")
        self.assertEqual(orders[0].user_locale, "zh-hans")

        # Filter all ranks (ingame only)
        all_sell = filter_top_ingame_orders(orders, order_type="sell", mod_rank=None)
        self.assertEqual([o.platinum for o in all_sell], [25, 500])
        # Filter rank 0
        r0_sell = filter_top_ingame_orders(orders, order_type="sell", mod_rank=0)
        self.assertEqual([o.user_ingame_name for o in r0_sell], ["R0Seller"])
        # Filter rank 5
        r5_sell = filter_top_ingame_orders(orders, order_type="sell", mod_rank=5)
        self.assertEqual([o.user_ingame_name for o in r5_sell], ["MaxSeller"])

        # v1 compatibility check
        v1_payload = {
            "payload": {
                "orders": [
                    {
                        "order_type": "buy",
                        "platinum": 420,
                        "quantity": 1,
                        "visible": True,
                        "mod_rank": 5,
                        "user": {"ingame_name": "V1Buyer", "status": "ingame", "region": "zh-hant"},
                    }
                ]
            }
        }
        v1_orders = parse_wm_item_orders_payload(v1_payload)
        self.assertEqual(len(v1_orders), 1)
        self.assertEqual(v1_orders[0].user_ingame_name, "V1Buyer")
        self.assertEqual(v1_orders[0].user_locale, "zh-hant")

    def test_extract_48h_stats_weighted_avg_and_rank(self) -> None:
        stats_payload = {
            "payload": {
                "statistics_closed": {
                    "48hours": [
                        {"volume": 10, "wa_price": 20.0, "mod_rank": 0},
                        {"volume": 10, "wa_price": 30.0, "mod_rank": 0},
                        {"volume": 5, "wa_price": 500.0, "mod_rank": 5},
                    ]
                }
            }
        }
        total_vol, total_avg, by_rank, has_rank = extract_48h_stats_from_statistics(stats_payload)
        self.assertTrue(has_rank)
        self.assertEqual(total_vol, 25)
        self.assertEqual(total_avg, 120.0)
        self.assertEqual(by_rank[0], (20, 25.0))
        self.assertEqual(by_rank[5], (5, 500.0))

    def test_legacy_2tuple_48h_cache_refetches_avg_price(self) -> None:
        import json
        import time

        with tempfile.TemporaryDirectory() as td:
            cache_path = Path(td) / "wm_48h_volume_cache.json"
            now = time.time()
            # Simulate legacy 2-tuple cache written before `avg_price` was introduced
            cache_path.write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "entries": {
                            "primed_fulmination::base": [now, 108],
                            "primed_fulmination::r10": [now, 44],
                            "primed_fulmination::r0": [now, 64],
                        },
                    }
                ),
                encoding="utf-8",
            )
            calls: list[str] = []

            def fake_http(url: str, _timeout: int):
                calls.append(url)
                return 200, {
                    "payload": {
                        "statistics_closed": {
                            "48hours": [
                                {"volume": 44, "wa_price": 145.5, "mod_rank": 10},
                                {"volume": 64, "wa_price": 45.0, "mod_rank": 0},
                            ]
                        }
                    }
                }

            vc = WMItemVolumeCache(cache_path=cache_path, http_getter=fake_http)
            status, vol, avg, from_cache = vc.fetch_48h_stats("primed_fulmination", mod_rank=10, force_refresh=False)
            self.assertEqual(status, "ok")
            self.assertEqual(vol, 44)
            self.assertEqual(avg, 145.5)
            self.assertFalse(from_cache)
            self.assertEqual(len(calls), 1)

            # Subsequent lookup hits upgraded 3-tuple cache without another HTTP call
            status2, vol2, avg2, from_cache2 = vc.fetch_48h_stats("primed_fulmination", mod_rank=10, force_refresh=False)
            self.assertEqual(status2, "ok")
            self.assertEqual(vol2, 44)
            self.assertEqual(avg2, 145.5)
            self.assertTrue(from_cache2)
            self.assertEqual(len(calls), 1)

            # Reloading from disk preserves 3-tuple avg_price
            vc_reloaded = WMItemVolumeCache(cache_path=cache_path, http_getter=fake_http)
            self.assertEqual(vc_reloaded.get_cached_48h_stats("primed_fulmination", mod_rank=10), (44, 145.5))
            self.assertEqual(vc_reloaded.get_cached_48h_stats("primed_fulmination", mod_rank=0), (64, 45.0))

    def test_find_prime_related_items(self) -> None:
        d = LocalItemDictionary()
        d.hydrate_for_tests(
            [
                WMItemEntry("1", "wisp_prime_set", "Wisp Prime Set", "Wisp Prime 一套"),
                WMItemEntry("2", "wisp_prime_blueprint", "Wisp Prime Blueprint", "Wisp Prime 蓝图"),
                WMItemEntry(
                    "3",
                    "wisp_prime_chassis_blueprint",
                    "Wisp Prime Chassis Blueprint",
                    "Wisp Prime 机体 蓝图",
                ),
                WMItemEntry(
                    "4",
                    "wisp_prime_neuroptics_blueprint",
                    "Wisp Prime Neuroptics Blueprint",
                    "Wisp Prime 头部神经光元 蓝图",
                ),
                WMItemEntry(
                    "5",
                    "wisp_prime_systems_blueprint",
                    "Wisp Prime Systems Blueprint",
                    "Wisp Prime 系统 蓝图",
                ),
                WMItemEntry("6", "primed_continuity", "Primed Continuity", "持久力 Prime", max_rank=10),
            ]
        )
        rel = find_prime_related_items("wisp_prime_chassis_blueprint", dictionary=d)
        self.assertEqual(len(rel), 5)
        self.assertEqual(rel[0][0], "整套")
        self.assertEqual(rel[0][2].slug, "wisp_prime_set")
        self.assertEqual(rel[1][0], "总图")
        labels_zh = [r[0] for r in rel]
        self.assertIn("机体", labels_zh)
        self.assertIn("头部神经光元", labels_zh)
        self.assertIn("系统", labels_zh)

        # Primed mod should not match Prime set/parts
        self.assertEqual(find_prime_related_items("primed_continuity", dictionary=d), [])


class TestMarketWatchlistPersistenceAndTargets(unittest.TestCase):
    """Tests for watchlist persistence, search history cap, price deltas, and target hits."""

    def test_persistence_history_cap_delta_and_target_hit(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "wishlist.json"
            store = WishlistStore(path=path)

            # History caps at 10 and moves re-queried item to front
            for i in range(12):
                store.add_history(f"item_{i}", f"Item {i}", f"物品 {i}")
            hist = store.get_history()
            self.assertEqual(len(hist), MAX_MARKET_SEARCH_HISTORY)
            self.assertEqual(hist[0].slug, "item_11")

            # Add market item + set buy_below target
            wisp = store.add_market_item("wisp_prime_set", "Wisp Prime Set", "Wisp Prime 一套", last_sell_price=50)
            store.update_market_target(wisp.id, 45, "buy_below")

            # Price drops from 50 -> 45: delta = -5, target hit = True
            updated, hit = store.record_market_price_update("wisp_prime_set", 45, 38)
            self.assertIsNotNone(updated)
            assert updated is not None
            self.assertEqual(updated.price_delta, -5)
            self.assertTrue(hit)

            # Reload from disk to verify atomic persistence
            reloaded = WishlistStore(path=path)
            fav = reloaded.find_item(slug="wisp_prime_set")
            self.assertIsNotNone(fav)
            assert fav is not None
            self.assertEqual(fav.last_sell_price, 45)
            self.assertEqual(fav.prev_sell_price, 50)
            self.assertEqual(fav.target_direction, "buy_below")
            self.assertEqual(fav.target_price, 45)

            # Test sell_above target evaluation
            sell_item = WishlistItem(
                id="test_sell_1",
                item_type="market_item",
                slug="arcane_energize",
                name_en="Arcane Energize",
                target_direction="sell_above",
                target_price=500,
            )
            self.assertFalse(evaluate_target_price_hit(sell_item, 480, 450))
            self.assertTrue(evaluate_target_price_hit(sell_item, 500, 460))

    def test_order_display_limit_persistence_and_slicing(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "wishlist.json"
            store = WishlistStore(path=path)
            self.assertEqual(store.get_order_display_limit(), 10)

            # Invalid value falls back to 10
            self.assertEqual(store.set_order_display_limit(99), 10)
            # Valid values persist across reload
            self.assertEqual(store.set_order_display_limit(30), 30)
            reloaded = WishlistStore(path=path)
            self.assertEqual(reloaded.get_order_display_limit(), 30)

            # 0 means All
            self.assertEqual(reloaded.set_order_display_limit(0), 0)
            reloaded2 = WishlistStore(path=path)
            self.assertEqual(reloaded2.get_order_display_limit(), 0)

        # Slicing test with 35 ingame orders
        raw_orders = [
            {
                "type": "sell",
                "platinum": 10 + i,
                "quantity": 1,
                "visible": True,
                "user": {"ingameName": f"Seller{i}", "status": "ingame", "locale": "en"},
            }
            for i in range(35)
        ]
        parsed = parse_wm_item_orders_payload({"data": raw_orders})
        self.assertEqual(len(filter_top_ingame_orders(parsed, order_type="sell", top_n=10)), 10)
        self.assertEqual(len(filter_top_ingame_orders(parsed, order_type="sell", top_n=20)), 20)
        self.assertEqual(len(filter_top_ingame_orders(parsed, order_type="sell", top_n=0)), 35)
        self.assertEqual(len(filter_top_ingame_orders(parsed, order_type="sell", top_n=None)), 35)


class TestMarketPriceTabWidgetSmoke(unittest.TestCase):
    """Offscreen PyQt6 smoke test for `MarketPriceTabWidget`."""

    def test_widget_layout_and_render(self) -> None:
        _ensure_qapp()
        with tempfile.TemporaryDirectory() as td:
            d = LocalItemDictionary()
            d.hydrate_for_tests(
                [
                    WMItemEntry("1", "wisp_prime_set", "Wisp Prime Set", "Wisp Prime 一套"),
                    WMItemEntry("2", "wisp_prime_blueprint", "Wisp Prime Blueprint", "Wisp Prime 蓝图"),
                    WMItemEntry("3", "arcane_energize", "Arcane Energize", "赋能·充沛", max_rank=5),
                ]
            )
            wl_store = WishlistStore(path=Path(td) / "wishlist.json")
            m_cache = WMMarketPriceCache(http_getter=lambda _u, _t: (200, {"data": []}))
            v_cache = WMItemVolumeCache(
                cache_path=Path(td) / "vol.json",
                http_getter=lambda _u, _t: (200, {"payload": {"statistics_closed": {"48hours": []}}}),
            )
            tab = MarketPriceTabWidget(
                initial_lang="zh_CN",
                dictionary=d,
                market_cache=m_cache,
                volume_cache=v_cache,
                wishlist_store=wl_store,
            )
            try:
                # Top search bar must not stretch vertically in empty state
                self.assertEqual(
                    tab._search_frame.sizePolicy().verticalPolicy(),
                    QSizePolicy.Policy.Fixed,
                )
                self.assertTrue(tab._empty_container.isVisibleTo(tab))

                # Simulate finished query result for Arcane Energize
                tab._current_entry = d.lookup_by_slug("arcane_energize")
                tab._current_max_rank = 5
                tab._empty_container.setVisible(False)
                tab._active_result_widget.setVisible(True)
                tab._current_orders = parse_wm_item_orders_payload(
                    {
                        "data": [
                            {
                                "type": "sell",
                                "platinum": 480,
                                "quantity": 1,
                                "visible": True,
                                "rank": 5,
                                "user": {"ingameName": "SellerCN", "status": "ingame", "locale": "zh-hans"},
                            },
                            {
                                "type": "sell",
                                "platinum": 490,
                                "quantity": 1,
                                "visible": True,
                                "rank": 5,
                                "user": {"ingameName": "SellerEN", "status": "ingame", "locale": "en"},
                            },
                            *[
                                {
                                    "type": "sell",
                                    "platinum": 500 + i,
                                    "quantity": 1,
                                    "visible": True,
                                    "rank": 5,
                                    "user": {"ingameName": f"Other{i}", "status": "ingame", "locale": "ru"},
                                }
                                for i in range(15)
                            ],
                        ]
                    }
                )
                tab._current_vol_48h = 64
                tab._current_avg_48h = 475.5
                tab._sync_rank_buttons()
                tab._render_current_result()
                self.assertTrue(tab._rank_filter_widget.isVisibleTo(tab))
                # Default limit = 10
                self.assertEqual(tab._table.rowCount(), 10)

                # Header label check (zh_CN)
                self.assertEqual(tab._table.horizontalHeaderItem(0).text(), "语言 / 玩家 ID")

                # Row 0 (zh-hans in zh_CN app) -> highlighted pill badge placed BEFORE IGN with fixed width 36
                w0 = tab._table.cellWidget(0, 0)
                self.assertIsNotNone(w0)
                lay0 = w0.layout()
                self.assertIsNotNone(lay0)
                self.assertEqual(lay0.itemAt(0).widget().objectName(), "MarketLocalePillMatch")
                self.assertEqual(lay0.itemAt(0).widget().text(), "简中")
                self.assertEqual(lay0.itemAt(0).widget().minimumWidth(), 36)
                self.assertEqual(lay0.itemAt(0).widget().maximumWidth(), 36)
                self.assertEqual(lay0.itemAt(1).widget().objectName(), "MarketPlayerNameLbl")
                self.assertEqual(lay0.itemAt(1).widget().text(), "SellerCN")

                # Row 1 (en in zh_CN app) -> muted pill badge placed BEFORE IGN with fixed width 36
                w1 = tab._table.cellWidget(1, 0)
                self.assertIsNotNone(w1)
                lay1 = w1.layout()
                self.assertIsNotNone(lay1)
                self.assertEqual(lay1.itemAt(0).widget().objectName(), "MarketLocalePillOther")
                self.assertEqual(lay1.itemAt(0).widget().text(), "EN")
                self.assertEqual(lay1.itemAt(0).widget().minimumWidth(), 36)
                self.assertEqual(lay1.itemAt(0).widget().maximumWidth(), 36)
                self.assertEqual(lay1.itemAt(1).widget().objectName(), "MarketPlayerNameLbl")

                # Switching to English updates header label
                tab.set_language("en_US")
                self.assertEqual(tab._table.horizontalHeaderItem(0).text(), "Lang / Player")
                tab.set_language("zh_CN")

                # Switching display limit to 20 re-renders all 17 cached orders immediately & persists
                idx20 = tab._cmb_limit.findData(20)
                self.assertGreaterEqual(idx20, 0)
                tab._cmb_limit.setCurrentIndex(idx20)
                self.assertEqual(tab._table.rowCount(), 17)
                self.assertEqual(wl_store.get_order_display_limit(), 20)

                # Locale matching helper check
                self.assertTrue(is_wm_locale_matching_app_lang("zh_CN", "zh-hans"))
                self.assertTrue(is_wm_locale_matching_app_lang("zh_TW", "zh-hant"))
                self.assertFalse(is_wm_locale_matching_app_lang("zh_CN", "en"))
                self.assertFalse(is_wm_locale_matching_app_lang("en_US", "zh-hans"))
            finally:
                tab.shutdown()
                tab.deleteLater()

    def test_market_watchlist_syncs_with_wishlist_store(self) -> None:
        app = _ensure_qapp()
        from PyQt6.QtWidgets import QSizePolicy
        from src.wishlist_store import WishlistStore

        with tempfile.TemporaryDirectory() as td:
            d = LocalItemDictionary()
            d.hydrate_for_tests(
                [
                    WMItemEntry("1", "caustic_reach", "Caustic Span", "腐蚀剑风", max_rank=3),
                    WMItemEntry("2", "arcane_energize", "Arcane Energize", "赋能·充沛", max_rank=5),
                ]
            )
            wl_store = WishlistStore(path=Path(td) / "wishlist.json")
            m_cache = WMMarketPriceCache(http_getter=lambda _u, _t: (200, {"data": []}))
            v_cache = WMItemVolumeCache(
                cache_path=Path(td) / "vol.json",
                http_getter=lambda _u, _t: (200, {"payload": {"statistics_closed": {"48hours": []}}}),
            )
            tab = MarketPriceTabWidget(
                initial_lang="zh_CN",
                dictionary=d,
                market_cache=m_cache,
                volume_cache=v_cache,
                wishlist_store=wl_store,
            )
            try:
                # Initially 0 tracked items
                self.assertIn("(0)", tab._lbl_watchlist_title.text())
                self.assertEqual(tab._watchlist_cards_lay.count(), 0)

                # Load item and click track button
                tab._current_entry = d.lookup_by_slug("caustic_reach")
                tab._render_current_result()
                self.assertEqual(tab._btn_wishlist.text(), "♡ 加入追踪")

                tab._on_toggle_current_wishlist()
                self.assertEqual(tab._btn_wishlist.text(), "♥ 已追踪")
                self.assertEqual(len(wl_store.list_market_tracked_items()), 1)
                self.assertIn("(1)", tab._lbl_watchlist_title.text())
                self.assertEqual(tab._watchlist_cards_lay.count(), 1)

                # Expand watchlist + simulate vertical QSplitter resize: cards & price labels stay compact & transparent
                tab.resize(760, 620)
                tab._on_toggle_watchlist_expanded()
                tab._main_splitter.setSizes([260, 280])
                app.processEvents()
                card = tab._watchlist_cards_lay.itemAt(0).widget()
                self.assertIsNotNone(card)
                self.assertEqual(card.sizePolicy().verticalPolicy(), QSizePolicy.Policy.Fixed)
                self.assertLessEqual(card.height(), 48)
                qss = tab.styleSheet()
                for sel in ("QLabel#MarketPriceLabel", "QLabel#MarketDeltaDown", "QLabel#MarketDeltaUp"):
                    idx = qss.index(sel)
                    block = qss[idx : qss.index("}", idx)]
                    self.assertIn("background: transparent", block)
                tab._on_toggle_watchlist_expanded()

                # Removing from WishlistStore updates MarketPriceTab immediately
                tracked = wl_store.list_market_tracked_items()[0]
                wl_store.remove_item(tracked.id)
                self.assertEqual(len(wl_store.list_market_tracked_items()), 0)
                self.assertIn("(0)", tab._lbl_watchlist_title.text())
                self.assertEqual(tab._watchlist_cards_lay.count(), 0)
                self.assertEqual(tab._btn_wishlist.text(), "♡ 加入追踪")
            finally:
                tab.shutdown()
                tab.deleteLater()


if __name__ == "__main__":
    unittest.main()
