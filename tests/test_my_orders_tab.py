"""Unit tests for the My Orders tab (`MyOrdersTabWidget`), 48h volume cache, & global WM rate limiter."""

from __future__ import annotations

import os
import tempfile
import threading
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Tuple

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication, QPushButton

from src.control_panel import RivenControlPanel
from src.my_orders_tab import MyOrdersTabWidget
from src.settings_manager import UserSettings
from src.trade_helper import (
    WM_GLOBAL_RATE_LIMITER,
    WM_MARKET_CACHE,
    WM_ORDER_VERIFIER,
    WM_USER_AGENT,
    WM_VOLUME_CACHE,
    LocalItemDictionary,
    WMItemEntry,
    WMItemVolumeCache,
    WMMarketPriceCache,
    WMRateLimiter,
    WMUserOrder,
    WMUserOrderVerifier,
    chinese_pinyin_sort_key,
    compute_market_top10,
    compute_price_deviation,
    extract_7d_avg_from_statistics,
    is_meaningful_subtype,
    parse_wm_48h_volume_from_statistics,
    parse_wm_user_orders_payload,
)
from src.wm_rate_limit import build_wm_headers, is_warframe_market_url


_QAPP_REF: Optional[QApplication] = None


def _ensure_qapp() -> QApplication:
    global _QAPP_REF
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    _QAPP_REF = app
    return app


class TestWMMarketTop10AndMyOrdersTab(unittest.TestCase):
    def test_global_wm_rate_limiter_and_headers_etiquette(self) -> None:
        # Process-wide limiter strictly enforces >= 350ms..400ms (<= 2.5 req/s)
        self.assertGreaterEqual(WM_GLOBAL_RATE_LIMITER.min_interval_sec, 0.35)
        self.assertLessEqual(1.0 / WM_GLOBAL_RATE_LIMITER.min_interval_sec, 2.6)
        # All singletons share the exact same global limiter instance
        self.assertIs(WM_ORDER_VERIFIER._rate_limiter, WM_GLOBAL_RATE_LIMITER)
        self.assertIs(WM_MARKET_CACHE._rate_limiter, WM_GLOBAL_RATE_LIMITER)
        self.assertIs(WM_VOLUME_CACHE._rate_limiter, WM_GLOBAL_RATE_LIMITER)
        # Standard polite User-Agent & URL host matcher
        hdrs = build_wm_headers()
        self.assertEqual(hdrs["User-Agent"], WM_USER_AGENT)
        self.assertIn("RivenLens/3.0", hdrs["User-Agent"])
        self.assertEqual(hdrs["Platform"], "pc")
        self.assertTrue(is_warframe_market_url("https://api.warframe.market/v2/items"))
        self.assertTrue(is_warframe_market_url("https://warframe.market/items/wisp_prime_set"))
        self.assertFalse(is_warframe_market_url("https://raw.githubusercontent.com/WFCD/warframe-items"))

    def test_subtype_filter_and_48h_statistics_parser_and_6h_disk_cache(self) -> None:
        # Subtype filtering ignores 'regular' case-insensitively, keeps real subtypes
        self.assertFalse(is_meaningful_subtype(""))
        self.assertFalse(is_meaningful_subtype("regular"))
        self.assertFalse(is_meaningful_subtype("Regular"))
        self.assertTrue(is_meaningful_subtype("blueprint"))
        self.assertTrue(is_meaningful_subtype("crafted"))
        self.assertTrue(is_meaningful_subtype("radiant"))

        # Statistics payload with mod_rank (Arcane Energize R0 vs R5)
        stats_ranked = {
            "payload": {
                "statistics_closed": {
                    "48hours": [
                        {"volume": 4, "mod_rank": 5},
                        {"volume": 10, "mod_rank": 5},
                        {"volume": 20, "mod_rank": 0},
                        {"volume": 7, "mod_rank": 0},
                    ]
                }
            }
        }
        self.assertEqual(parse_wm_48h_volume_from_statistics(stats_ranked, mod_rank=5), 14)
        self.assertEqual(parse_wm_48h_volume_from_statistics(stats_ranked, mod_rank=0), 27)
        self.assertEqual(parse_wm_48h_volume_from_statistics(stats_ranked, mod_rank=3), 0)
        self.assertEqual(parse_wm_48h_volume_from_statistics(stats_ranked, mod_rank=None), 41)

        # Statistics payload WITHOUT mod_rank falls back to summing all 48hours entries
        stats_unranked = {
            "payload": {
                "statistics_closed": {
                    "48hours": [{"volume": 5}, {"volume": 8}, {"volume": 3}]
                }
            }
        }
        self.assertEqual(parse_wm_48h_volume_from_statistics(stats_unranked, mod_rank=0), 16)
        self.assertEqual(parse_wm_48h_volume_from_statistics(stats_unranked, mod_rank=None), 16)
        self.assertEqual(parse_wm_48h_volume_from_statistics({"payload": {"statistics_closed": {"48hours": []}}}), 0)

        # 6-hour local disk + memory cache persistence & single-call multi-rank population
        with tempfile.TemporaryDirectory() as td:
            cache_file = Path(td) / "wm_48h_volume_cache.json"
            calls: List[str] = []

            def fake_stats_get(url: str, _timeout: int) -> Tuple[int, Any]:
                calls.append(url)
                if "missing_item" in url:
                    return 404, None
                return 200, stats_ranked

            lim = WMRateLimiter(min_interval_sec=0.0)
            vcache = WMItemVolumeCache(cache_path=cache_file, rate_limiter=lim, http_getter=fake_stats_get)
            st, vol5, from_c = vcache.fetch_48h_volume("arcane_energize", mod_rank=5)
            self.assertEqual(st, "ok")
            self.assertEqual(vol5, 14)
            self.assertFalse(from_c)
            # Rank 0 was cached by the exact same single HTTP call!
            st0, vol0, from_c0 = vcache.fetch_48h_volume("arcane_energize", mod_rank=0)
            self.assertEqual(st0, "ok")
            self.assertEqual(vol0, 27)
            self.assertTrue(from_c0)
            self.assertEqual(len(calls), 1)
            self.assertTrue(cache_file.is_file())

            # Fresh instance reloads 6h disk cache with ZERO HTTP calls
            vcache2 = WMItemVolumeCache(cache_path=cache_file, rate_limiter=lim, http_getter=fake_stats_get)
            self.assertEqual(vcache2.get_cached_48h_volume("arcane_energize", mod_rank=5), 14)
            self.assertEqual(vcache2.get_cached_48h_volume("arcane_energize", mod_rank=0), 27)
            self.assertEqual(len(calls), 1)

            # 404 silently returns error/None without raising
            st_err, vol_err, _ = vcache2.fetch_48h_volume("missing_item", mod_rank=None)
            self.assertEqual(st_err, "error")
            self.assertIsNone(vol_err)

    def test_compute_market_top10_v2_and_v1_ingame_and_rank_filtering(self) -> None:
        v2_rows: List[Dict[str, Any]] = [
            {"type": "sell", "platinum": 10, "quantity": 1, "visible": True, "rank": 5, "user": {"status": "offline"}},
            {"type": "sell", "platinum": 15, "quantity": 1, "visible": True, "rank": 5, "user": {"status": "online"}},
            {"type": "sell", "platinum": 25, "quantity": 1, "visible": True, "rank": 0, "user": {"status": "ingame"}},
            {"type": "sell", "platinum": 35, "quantity": 1, "visible": True, "rank": 0, "user": {"status": "ingame"}},
            {"type": "sell", "platinum": 99, "quantity": 1, "visible": False, "rank": 5, "user": {"status": "ingame"}},
        ]
        for p in range(500, 620, 10):
            v2_rows.append(
                {"type": "sell", "platinum": p, "quantity": 1, "visible": True, "rank": 5, "user": {"status": "ingame"}}
            )
        for p in (400, 420, 450):
            v2_rows.append(
                {"type": "buy", "platinum": p, "quantity": 1, "visible": True, "rank": 5, "user": {"status": "ingame"}}
            )

        payload_v2 = {"data": v2_rows}
        r5_sell = compute_market_top10(payload_v2, item_slug="arcane_energize", order_type="sell", mod_rank=5)
        self.assertEqual(r5_sell.status, "ok")
        self.assertEqual(r5_sell.sample_count, 10)
        self.assertEqual(r5_sell.best_price, 500)
        self.assertAlmostEqual(r5_sell.avg_price or 0.0, 545.0, places=1)

        r0_sell = compute_market_top10(payload_v2, item_slug="arcane_energize", order_type="sell", mod_rank=0)
        self.assertEqual(r0_sell.status, "ok")
        self.assertEqual(r0_sell.sample_count, 2)
        self.assertEqual(r0_sell.best_price, 25)
        self.assertAlmostEqual(r0_sell.avg_price or 0.0, 30.0, places=1)

        r5_buy = compute_market_top10(payload_v2, item_slug="arcane_energize", order_type="buy", mod_rank=5)
        self.assertEqual(r5_buy.status, "ok")
        self.assertEqual(r5_buy.sample_count, 3)
        self.assertEqual(r5_buy.best_price, 450)
        self.assertAlmostEqual(r5_buy.avg_price or 0.0, 423.3, places=1)

        r3_missing = compute_market_top10(payload_v2, item_slug="arcane_energize", order_type="sell", mod_rank=3)
        self.assertEqual(r3_missing.status, "no_data")
        self.assertIsNone(r3_missing.avg_price)

        payload_v1 = {
            "payload": {
                "orders": [
                    {"order_type": "sell", "platinum": 40, "visible": True, "user": {"status": "ingame"}},
                    {"order_type": "sell", "platinum": 50, "visible": True, "user": {"status": "ingame"}},
                    {"order_type": "sell", "platinum": 10, "visible": True, "user": {"status": "offline"}},
                ]
            }
        }
        v1_sum = compute_market_top10(payload_v1, item_slug="wisp_prime_set", order_type="sell")
        self.assertEqual(v1_sum.status, "ok")
        self.assertEqual(v1_sum.sample_count, 2)
        self.assertEqual(v1_sum.best_price, 40)
        self.assertAlmostEqual(v1_sum.avg_price or 0.0, 45.0, places=1)

    def test_price_deviation_and_pinyin_sort(self) -> None:
        d_norm = compute_price_deviation(45, 45.0)
        self.assertIsNotNone(d_norm)
        self.assertEqual(d_norm.level, "normal")

        d_high = compute_price_deviation(50, 40.0)
        self.assertIsNotNone(d_high)
        self.assertEqual(d_high.level, "high")
        self.assertAlmostEqual(d_high.diff_pct, 25.0, places=1)

        d_low = compute_price_deviation(35, 50.0)
        self.assertIsNotNone(d_low)
        self.assertEqual(d_low.level, "low")
        self.assertAlmostEqual(d_low.diff_pct, -30.0, places=1)

        d_slight = compute_price_deviation(45, 40.0)
        self.assertIsNotNone(d_slight)
        self.assertEqual(d_slight.level, "slightly_high")

        zh_names = ["中枢", "赋能·充沛", "持久力 Prime", "白金", "暗影聚精"]
        sorted_zh = sorted(zh_names, key=chinese_pinyin_sort_key)
        self.assertEqual(sorted_zh, ["暗影聚精", "白金", "持久力 Prime", "赋能·充沛", "中枢"])

    def test_market_cache_dedup_rate_limit_and_429_fallback(self) -> None:
        calls: List[Tuple[str, float]] = []

        def fake_get(url: str, _timeout: int) -> Tuple[int, Any]:
            calls.append((url, time.monotonic()))
            if "rate_limit_item" in url:
                return 429, None
            if "fallback_v1_item" in url:
                if "/v2/" in url:
                    return 404, None
                return 200, {
                    "payload": {
                        "orders": [
                            {"order_type": "sell", "platinum": 30, "visible": True, "user": {"status": "ingame"}},
                        ]
                    }
                }
            return 200, {
                "data": [
                    {"type": "sell", "platinum": 500, "visible": True, "rank": 5, "user": {"status": "ingame"}},
                    {"type": "sell", "platinum": 30, "visible": True, "rank": 0, "user": {"status": "ingame"}},
                    {"type": "buy", "platinum": 420, "visible": True, "rank": 5, "user": {"status": "ingame"}},
                ]
            }

        limiter = WMRateLimiter(min_interval_sec=0.04, cooldown_429_sec=5.0)
        cache = WMMarketPriceCache(cache_ttl_sec=720.0, rate_limiter=limiter, http_getter=fake_get)

        s1 = cache.fetch_item_top10("arcane_energize", order_type="sell", mod_rank=5)
        self.assertEqual(s1.status, "ok")
        self.assertFalse(s1.from_cache)
        self.assertEqual(s1.best_price, 500)

        s2 = cache.fetch_item_top10("arcane_energize", order_type="sell", mod_rank=0)
        s3 = cache.fetch_item_top10("arcane_energize", order_type="buy", mod_rank=5)
        self.assertTrue(s2.from_cache)
        self.assertEqual(s2.best_price, 30)
        self.assertTrue(s3.from_cache)
        self.assertEqual(s3.best_price, 420)
        self.assertEqual(len(calls), 1)

        s4 = cache.fetch_item_top10("fallback_v1_item", order_type="sell")
        self.assertEqual(s4.status, "ok")
        self.assertEqual(s4.best_price, 30)
        self.assertGreaterEqual(calls[-1][1] - calls[-2][1], 0.03)

        s5 = cache.fetch_item_top10("rate_limit_item", order_type="sell")
        self.assertEqual(s5.status, "rate_limited")
        self.assertTrue(limiter.is_in_cooldown())

        raw_user_v2 = {
            "data": [
                {"id": "1", "type": "sell", "platinum": 40, "quantity": 2, "visible": True, "itemSlug": "wisp_prime_set"},
                {"id": "2", "type": "sell", "platinum": 55, "quantity": 1, "visible": False, "itemSlug": "wisp_prime_set"},
            ]
        }
        vis_only = parse_wm_user_orders_payload(raw_user_v2, include_hidden=False)
        all_ord = parse_wm_user_orders_payload(raw_user_v2, include_hidden=True)
        self.assertEqual(len(vis_only), 1)
        self.assertEqual(len(all_ord), 2)
        self.assertFalse(all_ord[1].visible)

    def test_my_orders_tab_filter_pills_volume_sort_target_price_copy_and_lifecycle(self) -> None:
        app = _ensure_qapp()

        d = LocalItemDictionary()
        d.hydrate_for_tests(
            [
                WMItemEntry("id_wisp", "wisp_prime_set", "Wisp Prime Set", "Wisp Prime 一套", max_rank=None),
                WMItemEntry("id_ener", "arcane_energize", "Arcane Energize", "赋能·充沛", max_rank=5),
                WMItemEntry("id_cont", "primed_continuity", "Primed Continuity", "持久力 Prime", max_rank=10),
            ]
        )

        http_log: List[str] = []

        def fake_market_get(url: str, _timeout: int) -> Tuple[int, Any]:
            http_log.append(f"price:{url}")
            if "arcane_energize" in url:
                return 200, {
                    "data": [
                        {"type": "sell", "platinum": 500, "visible": True, "rank": 5, "user": {"status": "ingame"}},
                        {"type": "sell", "platinum": 520, "visible": True, "rank": 5, "user": {"status": "ingame"}},
                    ]
                }
            if "primed_continuity" in url:
                return 200, {
                    "data": [
                        {"type": "sell", "platinum": 100, "visible": True, "rank": 10, "user": {"status": "ingame"}},
                        {"type": "sell", "platinum": 100, "visible": True, "rank": 10, "user": {"status": "ingame"}},
                    ]
                }
            return 200, {
                "data": [
                    {"type": "sell", "platinum": 40, "visible": True, "user": {"status": "ingame"}},
                    {"type": "sell", "platinum": 40, "visible": True, "user": {"status": "ingame"}},
                ]
            }

        def fake_stats_get(url: str, _timeout: int) -> Tuple[int, Any]:
            http_log.append(f"vol:{url}")
            if "arcane_energize" in url:
                return 200, {
                    "payload": {
                        "statistics_closed": {
                            "48hours": [{"volume": 12, "wa_price": 510.0, "mod_rank": 5}],
                            "90days": [{"volume": 40, "wa_price": 510.0, "mod_rank": 5}],
                        }
                    }
                }
            if "primed_continuity" in url:
                return 200, {
                    "payload": {
                        "statistics_closed": {
                            "48hours": [],
                            "90days": [{"volume": 8, "wa_price": 100.0, "mod_rank": 10}],
                        }
                    }
                }  # 0 sold in 48h, 100p avg in 7d
            return 200, {
                "payload": {
                    "statistics_closed": {
                        "48hours": [{"volume": 34, "wa_price": 40.0}],
                        "90days": [{"volume": 120, "wa_price": 40.0}],
                    }
                }
            }

        with tempfile.TemporaryDirectory() as td:
            limiter = WMRateLimiter(min_interval_sec=0.03)
            m_cache = WMMarketPriceCache(cache_ttl_sec=720.0, rate_limiter=limiter, http_getter=fake_market_get)
            v_cache = WMItemVolumeCache(
                cache_path=Path(td) / "vol_cache.json",
                rate_limiter=limiter,
                http_getter=fake_stats_get,
            )
            verifier = WMUserOrderVerifier(dictionary=d, rate_limiter=limiter, http_getter=lambda _u, _t: (200, {"data": []}))

            tab = MyOrdersTabWidget(
                initial_lang="zh_CN",
                initial_ign="TestTenno",
                dictionary=d,
                order_verifier=verifier,
                market_cache=m_cache,
                volume_cache=v_cache,
                auto_fetch=False,
            )

            # Compact fixed IGN width (160~200px)
            self.assertGreaterEqual(tab._inp_ign.width(), 160)
            self.assertLessEqual(tab._inp_ign.width(), 200)

            sample_orders = [
                WMUserOrder("o1", "sell", 55, 2, True, "id_wisp", "wisp_prime_set", None, subtype="regular"),
                WMUserOrder("o2", "sell", 350, 1, True, "id_ener", "arcane_energize", 5, subtype=""),
                WMUserOrder("o3", "sell", 100, 4, False, "id_cont", "primed_continuity", 10, subtype="blueprint"),
                WMUserOrder("o4", "buy", 30, 3, True, "id_wisp", "wisp_prime_set", None),
            ]
            tab.set_orders_for_display(sample_orders, fetched_wall_ts=time.time())
            tab.set_visible_only(False)
            self.assertEqual(tab._table.rowCount(), 3)

            # [Regular] subtype is suppressed, while [Blueprint] is kept
            wisp_v = next(v for v in tab._rendered_rows if v.slug == "wisp_prime_set")
            cont_v = next(v for v in tab._rendered_rows if v.slug == "primed_continuity")
            self.assertEqual(tab._format_subtype_badge(wisp_v), "")
            self.assertEqual(tab._format_subtype_badge(cont_v), "[Blueprint]")

            # Two-phase queue: pauses cleanly while inactive, resumes on activate, runs Phase 1 prices BEFORE Phase 2 volumes
            tab.deactivate_tab()
            tab._start_market_queue(force_refresh_prices=True, only_if_missing=False)
            time.sleep(0.06)
            self.assertTrue(tab.is_market_sync_paused)
            self.assertEqual(len(http_log), 0)

            tab.activate_tab()
            deadline = time.monotonic() + 5.0
            while tab.is_market_sync_running and time.monotonic() < deadline:
                app.processEvents()
                time.sleep(0.02)
            app.processEvents()
            self.assertFalse(tab.is_market_sync_running)

            # Verify Phase 1 (3 price calls) strictly completed before Phase 2 (3 volume calls)
            self.assertEqual(len(http_log), 6)
            self.assertTrue(all(x.startswith("price:") for x in http_log[:3]))
            self.assertTrue(all(x.startswith("vol:") for x in http_log[3:]))

            # Verify redundant sort combobox/button are removed and 48h volume sort works
            self.assertFalse(hasattr(tab, "_cmb_sort"))
            self.assertFalse(hasattr(tab, "_btn_sort_dir"))
            tab.set_sort("volume_48h", descending=True)
            self.assertTrue(tab._sort_desc)
            self.assertEqual(
                [v.slug for v in tab._rendered_rows],
                ["wisp_prime_set", "arcane_energize", "primed_continuity"],
            )
            self.assertEqual([v.volume_48h for v in tab._rendered_rows], [34, 12, 0])

            # Column header click toggles sort & updates header indicator
            tab._on_header_clicked(tab._COL_MY_PRICE)
            self.assertEqual(tab._sort_key, "price")
            self.assertEqual([v.order.platinum for v in tab._rendered_rows], [350, 100, 55])

            # Interactive Summary Bar High / Low filter pills
            self.assertIn("偏高 1", tab._btn_filter_high.text())
            self.assertIn("偏低 1", tab._btn_filter_low.text())
            tab._btn_filter_high.click()
            self.assertEqual(tab.deviation_filter, "high")
            self.assertEqual([v.slug for v in tab._rendered_rows], ["wisp_prime_set"])
            # Clicking Low pill switches directly to low-priced items
            tab._btn_filter_low.click()
            self.assertEqual(tab.deviation_filter, "low")
            self.assertEqual([v.slug for v in tab._rendered_rows], ["arcane_energize"])
            # Clicking Low pill again restores all items
            tab._btn_filter_low.click()
            self.assertEqual(tab.deviation_filter, "all")
            self.assertEqual(tab._table.rowCount(), 3)

            # One-click copy best price from market cell button (-1 undercut chip removed)
            tab.set_sort("diff", descending=True)
            market_w = tab._table.cellWidget(0, tab._COL_MARKET)
            self.assertIsNotNone(market_w)
            chips = market_w.findChildren(QPushButton)
            best_btn = next(b for b in chips if b.objectName() == "MarketPriceChip")
            self.assertFalse(any(b.objectName() == "MarketUndercutChip" for b in chips))
            best_btn.click()
            self.assertEqual(app.clipboard().text(), "40")

            # Inline Copy/WM action column removed — consolidated into right-click context menu
            tab.set_font_size(24)
            self.assertEqual(tab._table.columnCount(), 4)
            self.assertFalse(hasattr(tab, "_COL_ACTIONS"))
            ctx_menu = tab._build_table_context_menu(0)
            self.assertIsNotNone(ctx_menu)
            try:
                act_texts = [a.text() for a in ctx_menu.actions() if not a.isSeparator()]
                self.assertTrue(any("复制英文名" in t for t in act_texts), act_texts)
                self.assertTrue(any("warframe.market" in t for t in act_texts), act_texts)
                opened_urls: List[str] = []
                tab.open_url_requested.connect(opened_urls.append)
                next(a for a in ctx_menu.actions() if "复制英文名" in a.text()).trigger()
                self.assertTrue(app.clipboard().text())
                next(a for a in ctx_menu.actions() if "warframe.market" in a.text()).trigger()
                self.assertEqual(len(opened_urls), 1)
                self.assertIn("warframe.market/items/", opened_urls[0])
            finally:
                ctx_menu.deleteLater()

            # English locale zero-Chinese-leak check
            tab.set_language("en_US")
            for w_txt in (
                tab._btn_refresh_orders.text(),
                tab._btn_refresh_prices.text(),
                tab._lbl_summary.text(),
                tab._btn_filter_high.text(),
                tab._btn_filter_low.text(),
            ):
                self.assertFalse(any("\u4e00" <= ch <= "\u9fff" for ch in w_txt), f"ZH leak: {w_txt}")
            tab.shutdown()

        # Verify IGN sync & tab wiring inside RivenControlPanel
        ign_events: List[str] = []
        panel = RivenControlPanel(UserSettings(wm_ign="InitialIGN"), initial_ui_lang="zh_CN")
        panel._worldstate_tab._auto_fetch = False
        panel._arbitration_tab._auto_fetch = False
        panel._my_orders_tab._auto_fetch = False
        panel.wm_ign_changed.connect(ign_events.append)

        self.assertEqual(panel._my_orders_tab.current_ign, "InitialIGN")
        panel._my_orders_tab._inp_ign.setText("UpdatedIGN")
        panel._my_orders_tab._commit_ign_from_input()
        self.assertEqual(panel._inp_wm_ign.text(), "UpdatedIGN")
        self.assertEqual(ign_events[-1], "UpdatedIGN")

        idx_orders = panel._main_tabs.indexOf(panel._my_orders_tab)
        self.assertGreaterEqual(idx_orders, 0)
        panel._main_tabs.setCurrentIndex(idx_orders)
        self.assertTrue(panel._my_orders_tab.is_tab_active)
        panel._main_tabs.setCurrentIndex(0)
        self.assertFalse(panel._my_orders_tab.is_tab_active)
        panel.shutdown()
        panel.close()

    def test_wm_429_stale_cache_fallback_and_ign_switch_prevents_stale_overwrite(self) -> None:
        from src.trade_helper import WMUserOrder, WMUserOrderVerifier
        from src.wm_rate_limit import WMRateLimiter

        # 1. Expired cache must still be returned as stale fallback on 429
        limiter = WMRateLimiter(min_interval_sec=0.0, cooldown_429_sec=0.05)
        sample_v2 = {
            "data": [
                {
                    "id": "ord1",
                    "type": "sell",
                    "platinum": 25,
                    "quantity": 1,
                    "visible": True,
                    "item": {"slug": "mirage_prime_set", "i18n": {"en": {"name": "Mirage Prime Set"}}},
                }
            ]
        }
        calls = {"n": 0}

        def _fake_get(_url: str, _timeout: float):
            calls["n"] += 1
            if calls["n"] == 1:
                return 200, sample_v2
            return 429, None

        verifier = WMUserOrderVerifier(cache_ttl_sec=0.0, rate_limiter=limiter, http_getter=_fake_get)
        st1, orders1, fc1 = verifier.fetch_user_orders("TennoA", force_refresh=True)
        self.assertEqual(st1, "ok")
        self.assertFalse(fc1)
        self.assertEqual(len(orders1), 1)

        # Force cache expiry via TTL=0 and trigger 429 -> must fall back to stale cache instead of failing
        st2, orders2, fc2 = verifier.fetch_user_orders("TennoA", force_refresh=True)
        self.assertEqual(st2, "ok")
        self.assertTrue(fc2)
        self.assertEqual(len(orders2), 1)

        # 2. Switching IGN mid-fetch increments _orders_gen & resets _orders_fetching so old results are ignored
        tab = MyOrdersTabWidget(initial_ign="OldTenno", initial_lang="zh_CN", auto_fetch=False)
        tab._orders_fetching = True
        old_gen = tab._orders_gen
        tab.set_ign("NewTenno")
        self.assertFalse(tab._orders_fetching)
        self.assertGreater(tab._orders_gen, old_gen)

        tab._on_orders_fetched(old_gen, "ok", [orders1[0]], False, time.time())
        self.assertEqual(tab._orders, [], "Stale orders from previous IGN must be discarded")
        tab.shutdown()

    def test_switch_from_riven_auction_back_to_sell_clears_cell_widgets(self) -> None:
        from src.trade_helper import WMAuctionAttribute, WMUserAuction, WMUserOrder

        _ensure_qapp()
        tab = MyOrdersTabWidget(initial_ign="TennoTest", initial_lang="zh_CN", auto_fetch=False)
        try:
            tab._orders = [
                WMUserOrder(
                    order_id="o1",
                    order_type="sell",
                    platinum=65,
                    quantity=6,
                    visible=True,
                    item_slug="mirage_prime_set",
                )
            ]
            tab._auctions = [
                WMUserAuction(
                    auction_id="a1",
                    item_type="riven",
                    visible=True,
                    closed=False,
                    starting_price=500,
                    buyout_price=699,
                    weapon_url_name="torid",
                    riven_name="Visi-critacan",
                    attributes=(
                        WMAuctionAttribute(url_name="critical_chance", value=185.0, positive=True),
                    ),
                    re_rolls=117,
                    mastery_level=14,
                    mod_rank=8,
                    polarity="madurai",
                )
            ]

            # 1. Switch to Riven Auction mode: spanned multi-line card at col 0, header hidden
            tab.set_order_type_filter("riven")
            self.assertEqual(tab._table.rowCount(), 1)
            self.assertEqual(tab._table.columnSpan(0, 0), 4)
            self.assertTrue(tab._table.horizontalHeader().isHidden())
            card = tab._table.cellWidget(0, 0)
            self.assertIsNotNone(card)
            self.assertIsNone(tab._table.cellWidget(0, 1))
            self.assertIsNone(tab._table.cellWidget(0, 2))
            from PyQt6.QtWidgets import QLabel
            card_txt = " ".join(lbl.text() for lbl in card.findChildren(QLabel))
            self.assertIn("117 洗", card_txt)
            self.assertIn("MR14", card_txt)
            self.assertIn("R8", card_txt)
            self.assertIn("699", card_txt)

            # 2. Switch back to Sell mode: span cleared, header visible, NO residual cellWidget
            tab.set_order_type_filter("sell")
            self.assertEqual(tab._table.rowCount(), 1)
            self.assertEqual(tab._table.columnSpan(0, 0), 1)
            self.assertFalse(tab._table.horizontalHeader().isHidden())
            self.assertIsNone(tab._table.cellWidget(0, 1))
            self.assertIsNone(tab._table.cellWidget(0, 2))
            self.assertEqual(tab._table.item(0, 1).text(), "×6")
            self.assertEqual(tab._table.item(0, 2).text(), "65")
        finally:
            tab.shutdown()
            tab.deleteLater()

    def test_7d_sold_avg_extraction_and_my_orders_deviation_uses_7d_not_live_top10(self) -> None:
        now = datetime(2026, 12, 9, 12, 0, 0, tzinfo=timezone.utc)
        payload = {
            "payload": {
                "statistics_closed": {
                    "48hours": [
                        {"volume": 5, "wa_price": 200.0, "mod_rank": 5},
                        {"volume": 10, "wa_price": 20.0, "mod_rank": 0},
                    ],
                    "90days": [
                        # Older than 7 days -> must be excluded!
                        {"datetime": "2026-11-20T00:00:00.000+00:00", "volume": 999, "wa_price": 999.0, "mod_rank": 5},
                        # Within last 7 days (Dec 2 .. Dec 8)
                        {"datetime": "2026-12-02T00:00:00.000+00:00", "volume": 10, "wa_price": 100.0, "mod_rank": 5},
                        {"datetime": "2026-12-08T00:00:00.000+00:00", "volume": 30, "wa_price": 140.0, "mod_rank": 5},
                        {"datetime": "2026-12-08T00:00:00.000+00:00", "volume": 20, "wa_price": 10.0, "mod_rank": 0},
                    ],
                }
            }
        }
        total_7d, by_rank_7d, has_rank = extract_7d_avg_from_statistics(payload, now_utc=now)
        self.assertTrue(has_rank)
        # Rank 5: (10*100 + 30*140) / 40 = 5200 / 40 = 130.0
        self.assertAlmostEqual(by_rank_7d[5] or 0.0, 130.0, places=1)
        # Rank 0: 10.0
        self.assertAlmostEqual(by_rank_7d[0] or 0.0, 10.0, places=1)
        # Total: (10*100 + 30*140 + 20*10) / 60 = 5400 / 60 = 90.0
        self.assertAlmostEqual(total_7d or 0.0, 90.0, places=1)

        # Verify MyOrdersTabWidget computes deviation strictly from 7d sold avg (100p),
        # NOT current live Top-10 avg (500p).
        app = _ensure_qapp()
        d = LocalItemDictionary()
        d.hydrate_for_tests([WMItemEntry("id_ener", "arcane_energize", "Arcane Energize", "赋能·充沛", max_rank=5)])
        with tempfile.TemporaryDirectory() as td:
            lim = WMRateLimiter(min_interval_sec=0.0)
            m_cache = WMMarketPriceCache(
                cache_ttl_sec=720.0,
                rate_limiter=lim,
                http_getter=lambda _u, _t: (
                    200,
                    {
                        "data": [
                            {"type": "sell", "platinum": 500, "visible": True, "rank": 5, "user": {"status": "ingame"}},
                            {"type": "sell", "platinum": 500, "visible": True, "rank": 5, "user": {"status": "ingame"}},
                        ]
                    },
                ),
            )
            v_cache = WMItemVolumeCache(
                cache_path=Path(td) / "vol7d.json",
                rate_limiter=lim,
                http_getter=lambda _u, _t: (
                    200,
                    {
                        "payload": {
                            "statistics_closed": {
                                "48hours": [{"volume": 20, "wa_price": 100.0, "mod_rank": 5}],
                                "90days": [{"volume": 80, "wa_price": 100.0, "mod_rank": 5}],
                            }
                        }
                    },
                ),
            )
            # Pre-populate both caches
            m_cache.fetch_slug_orders("arcane_energize")
            st, vol, avg7d, fc = v_cache.fetch_item_stats("arcane_energize", mod_rank=5)
            self.assertEqual(st, "ok")
            self.assertEqual(vol, 20)
            self.assertAlmostEqual(avg7d or 0.0, 100.0, places=1)
            self.assertFalse(fc)

            # Reload from disk -> 7d avg persists with zero HTTP calls
            v_cache2 = WMItemVolumeCache(
                cache_path=Path(td) / "vol7d.json",
                rate_limiter=lim,
                http_getter=lambda _u, _t: self.fail("Should not call HTTP on fresh 4-tuple disk cache"),
            )
            self.assertAlmostEqual(v_cache2.get_cached_7d_avg("arcane_energize", mod_rank=5) or 0.0, 100.0, places=1)

            tab = MyOrdersTabWidget(
                initial_lang="zh_CN",
                initial_ign="TestTenno",
                dictionary=d,
                market_cache=m_cache,
                volume_cache=v_cache2,
                auto_fetch=False,
            )
            try:
                # My price = 130p; live Top-10 avg = 500p; 7d sold avg = 100p -> must be +30% (high), NOT -74% (low)!
                tab.set_orders_for_display(
                    [WMUserOrder("o1", "sell", 130, 1, True, "id_ener", "arcane_energize", 5)],
                    fetched_wall_ts=time.time(),
                )
                app.processEvents()
                self.assertEqual(len(tab._rendered_rows), 1)
                row_v = tab._rendered_rows[0]
                self.assertAlmostEqual(row_v.avg_7d or 0.0, 100.0, places=1)
                self.assertIsNotNone(row_v.deviation)
                self.assertEqual(row_v.deviation.level, "high")
                self.assertAlmostEqual(row_v.deviation.diff_pct, 30.0, places=1)
                self.assertIn("偏高 1", tab._btn_filter_high.text())
                self.assertIn("偏低 0", tab._btn_filter_low.text())
            finally:
                tab.shutdown()
                tab.deleteLater()

    def test_queue_callbacks_do_not_overwrite_auction_tab_and_stale_7d_fallback_visible(self) -> None:
        from PyQt6.QtWidgets import QLabel
        from src.my_orders_tab import MyOrdersTabWidget
        from src.trade_helper import (
            LocalItemDictionary,
            WMItemEntry,
            WMMarketPriceCache,
            WMItemVolumeCache,
            WMRateLimiter,
            WMUserAuction,
            WMUserOrder,
        )

        app = _ensure_qapp()
        with tempfile.TemporaryDirectory() as td:
            d = LocalItemDictionary()
            d.hydrate_for_tests([WMItemEntry("id_ener", "arcane_energize", "Arcane Energize", "赋能·充沛", max_rank=5)])

            lim = WMRateLimiter(min_interval_sec=0.0)
            m_cache = WMMarketPriceCache(
                cache_ttl_sec=720.0,
                rate_limiter=lim,
                http_getter=lambda _u, _t: (429, None),
            )
            v_cache = WMItemVolumeCache(
                cache_path=Path(td) / "vol7d.json",
                rate_limiter=lim,
                cache_ttl_sec=60.0,
                http_getter=lambda _u, _t: (429, None),
            )
            # Inject an expired 7d entry (simulating 429 stale fallback)
            v_cache._loaded_disk = True
            v_cache._entries["arcane_energize::r5"] = (time.time() - 3600.0, 25, 110.0, True, 120.0, True)

            tab = MyOrdersTabWidget(
                initial_lang="zh_CN",
                initial_ign="TestTenno",
                dictionary=d,
                market_cache=m_cache,
                volume_cache=v_cache,
                auto_fetch=False,
            )
            try:
                tab.set_orders_for_display(
                    [WMUserOrder("o1", "sell", 150, 1, True, "id_ener", "arcane_energize", 5)],
                    fetched_wall_ts=time.time(),
                )
                app.processEvents()
                # 1. Stale 7d avg & 48h vol are still surfaced on 429 fallback
                self.assertEqual(len(tab._rendered_rows), 1)
                self.assertAlmostEqual(tab._rendered_rows[0].avg_7d or 0.0, 120.0, places=1)
                self.assertEqual(tab._rendered_rows[0].volume_48h, 25)

                # 2. Switch to Riven Auctions tab; stale queue callbacks must NOT overwrite auction table col 3/4
                tab._auctions = [
                    WMUserAuction(
                        auction_id="auc1",
                        item_type="riven",
                        visible=True,
                        closed=False,
                        starting_price=500,
                        buyout_price=800,
                        weapon_url_name="torid",
                        riven_name="Visican",
                    )
                ]
                tab.set_order_type_filter("riven")
                app.processEvents()
                before_widget = tab._table.cellWidget(0, tab._COL_MARKET)
                tab._on_queue_slug_synced(tab._queue_gen, "arcane_energize", "ok")
                tab._on_queue_volume_synced(tab._queue_gen, "arcane_energize", "ok")
                tab._on_queue_finished(tab._queue_gen, False, False)
                app.processEvents()
                # Col 3 in auction tab must NOT be replaced by a normal order MarketWidget ("7天均价")
                after_widget = tab._table.cellWidget(0, tab._COL_MARKET)
                self.assertIs(after_widget, before_widget)
                if after_widget is not None:
                    txt = " ".join(l.text() for l in after_widget.findChildren(QLabel))
                    self.assertNotIn("7天均价", txt)
            finally:
                tab.shutdown()
                tab.deleteLater()

    def test_whisper_push_quick_toggle_and_control_panel_sync(self) -> None:
        from PyQt6.QtCore import Qt
        from PyQt6.QtWidgets import QApplication
        from src.control_panel import RivenControlPanel
        from src.settings_manager import UserSettings

        app = QApplication.instance() or QApplication([])
        s = UserSettings(
            webhook_enabled=False,
            webhook_provider="none",
            webhook_url="",
            webhook_notify_whisper=False,
        )
        panel = RivenControlPanel(s, initial_ui_lang="zh_CN")
        emitted_payloads = []
        panel.webhook_settings_changed.connect(lambda d: emitted_payloads.append(dict(d)))
        try:
            # 1. Unconfigured Webhook: button is disabled, unchecked, inside More drawer, no yellow warning label
            orders = panel._ensure_tab_loaded("my_orders")
            btn = orders._btn_toggle_whisper_push
            self.assertTrue(btn.isCheckable())
            self.assertEqual(btn.focusPolicy(), Qt.FocusPolicy.NoFocus)
            self.assertFalse(btn.isEnabled())
            self.assertFalse(btn.isChecked())
            self.assertEqual(btn.text(), "手机私聊提醒: 未配置")
            self.assertIn("手机通知推送", btn.toolTip())
            self.assertGreaterEqual(orders._drawer_row1.indexOf(btn), 0)
            self.assertEqual(orders._row_search.indexOf(btn), -1)
            self.assertFalse(hasattr(orders, "_lbl_whisper_push_hint"))

            # Clicking while disabled does not turn it ON
            btn.click()
            app.processEvents()
            self.assertFalse(btn.isChecked())
            self.assertFalse(panel._settings.webhook_notify_whisper)

            # 2. Configure valid Webhook in Settings panel -> button moves to top bar & becomes clickable
            idx_ntfy = panel._webhook_panel._cmb_provider.findData("ntfy")
            panel._webhook_panel._cmb_provider.setCurrentIndex(idx_ntfy)
            panel._webhook_panel._inp_url.setText("https://ntfy.sh/test-whisper")
            panel._webhook_panel._chk_enabled.setChecked(True)
            panel._webhook_panel._on_field_changed()
            app.processEvents()

            self.assertTrue(btn.isEnabled())
            self.assertFalse(btn.isChecked())
            self.assertEqual(btn.text(), "手机私聊提醒: 关")
            self.assertGreaterEqual(orders._row_search.indexOf(btn), 0)
            self.assertEqual(orders._drawer_row1.indexOf(btn), -1)

            # 3. Click ON from My Orders -> syncs to Settings panel & emits webhook_settings_changed
            btn.click()
            app.processEvents()
            self.assertTrue(btn.isChecked())
            self.assertEqual(btn.text(), "手机私聊提醒: 开")
            self.assertTrue(panel._settings.webhook_notify_whisper)
            self.assertTrue(panel._webhook_panel._chk_whisper.isChecked())
            self.assertTrue(emitted_payloads and emitted_payloads[-1]["webhook_notify_whisper"] is True)

            # 4. Toggle OFF from Settings Webhook panel -> syncs back to My Orders button
            panel._webhook_panel._chk_whisper.setChecked(False)
            app.processEvents()
            self.assertFalse(btn.isChecked())
            self.assertEqual(btn.text(), "手机私聊提醒: 关")
            self.assertFalse(panel._settings.webhook_notify_whisper)

            # 5. English retranslation check
            orders.set_language("en_US")
            self.assertEqual(btn.text(), "Whisper Push: Off")
            btn.click()
            app.processEvents()
            self.assertEqual(btn.text(), "Whisper Push: On")
        finally:
            panel.shutdown()
            panel.close()


if __name__ == "__main__":
    unittest.main()
