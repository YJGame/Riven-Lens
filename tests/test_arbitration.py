"""Unit tests for Warframe Arbitration client, S/A/B/C/D efficiency tiers, clock alignment & UI Tab."""

from __future__ import annotations

import os
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QEventLoop, QTimer
from PyQt6.QtWidgets import QApplication, QLabel, QPushButton

from src.arbitration_client import (
    ARBITRATION_NODE_DB,
    TIER_ORDER,
    fetch_arbitration_schedule,
    load_cached_arbitration,
    parse_arbys_text,
    resolve_arbitration_node,
    resolve_arbitration_window,
)
from src.arbitration_tab import ArbitrationTabWidget
from src.control_panel import RivenControlPanel
from src.settings_manager import UserSettings


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def _build_sample_arbys_text(base_hour_ts: int) -> str:
    # Deterministic sequence spanning all 5 tiers (S, A, B, C, D)
    seq = [
        "SolNode122",  # D: Stephano (Uranus)
        "SolNode409",  # C: Mot (Void)
        "SolNode149",  # S: Casta (Ceres)
        "SolNode308",  # A: Apollo (Lua)
        "SolNode305",  # B: Stöfler (Lua)
        "ClanNode10",  # D: Memphis (Phobos)
        "SolNode224",  # S: Odin (Mercury)
        "SolNode232",  # S: Tuvul Commons (Zariman)
    ]
    lines = []
    for i in range(60):
        ts = base_hour_ts + i * 3600
        lines.append(f"{ts},{seq[i % len(seq)]}")
    return "\n".join(lines) + "\n"


class TestArbitrationClient(unittest.TestCase):
    def test_builtin_88_node_tier_dictionary_integrity(self) -> None:
        self.assertEqual(len(ARBITRATION_NODE_DB), 88)
        trad_forbidden = ("穀", "歐", "賽", "鬩", "衛")
        tiers_seen = set()
        for code, meta in ARBITRATION_NODE_DB.items():
            self.assertEqual(meta.node_code, code)
            self.assertIn(meta.tier, TIER_ORDER)
            tiers_seen.add(meta.tier)
            self.assertTrue(meta.node_en and meta.planet_en and meta.planet_zh)
            self.assertTrue(meta.reason_zh and meta.reason_en)
            for ch in trad_forbidden:
                self.assertNotIn(ch, meta.planet_zh, f"Traditional char {ch!r} in {code}: {meta.planet_zh}")
        self.assertEqual(tiers_seen, set(TIER_ORDER))

        # Spot-check canonical S / A / B / C / D classifications
        self.assertEqual(resolve_arbitration_node("SolNode149").tier, "S")  # Casta
        self.assertEqual(resolve_arbitration_node("SolNode224").tier, "S")  # Odin
        self.assertEqual(resolve_arbitration_node("SolNode308").tier, "A")  # Apollo
        self.assertEqual(resolve_arbitration_node("SolNode305").tier, "B")  # Stöfler
        self.assertEqual(resolve_arbitration_node("SolNode409").tier, "C")  # Mot
        self.assertEqual(resolve_arbitration_node("SolNode122").tier, "D")  # Stephano
        self.assertEqual(resolve_arbitration_node("ClanNode10").tier, "D")  # Memphis

        # Unknown future DE node gracefully falls back to B tier without crashing
        unk = resolve_arbitration_node("SolNode99999")
        self.assertEqual(unk.tier, "B")
        self.assertEqual(unk.node_code, "SolNode99999")

    def test_parse_server_time_alignment_clock_skew_and_disk_cache(self) -> None:
        now = datetime.now(tz=timezone.utc)
        base_hour = int(now.timestamp()) // 3600 * 3600
        raw_text = "bad_line\n\n" + _build_sample_arbys_text(base_hour) + f"{base_hour},SolNode122\n"

        parsed = parse_arbys_text(raw_text)
        self.assertEqual(len(parsed), 60)
        self.assertEqual(parsed[0], (base_hour, "SolNode122"))

        with tempfile.TemporaryDirectory() as td:
            cpath = Path(td) / "arbitration_cache.json"
            # Simulate server clock 30 seconds ahead of local clock
            fake_server_now = datetime.now(tz=timezone.utc) + timedelta(seconds=30)

            def _mock_fetch(url: str, timeout: int):
                return raw_text, fake_server_now

            sched = fetch_arbitration_schedule(cache_path=cpath, fetcher=_mock_fetch)
            self.assertTrue(sched.server_time_verified)
            self.assertFalse(sched.from_cache)
            self.assertGreater(sched.clock_offset_sec, 25.0)
            self.assertTrue(cpath.is_file())

            # Disk cache round-trip preserves slots & clock offset
            cached = load_cached_arbitration(cache_path=cpath)
            self.assertIsNotNone(cached)
            self.assertTrue(cached.from_cache)
            self.assertEqual(len(cached.slots), 60)
            self.assertGreater(cached.clock_offset_sec, 25.0)

            # Real-time boundary alignment: 10s BEFORE hour boundary locally + 30s server offset
            # => aligned time is 20s INTO the next hour (index 1: SolNode409 / Mot / C tier)!
            near_boundary = datetime.fromtimestamp(base_hour + 3590, tz=timezone.utc)
            win = resolve_arbitration_window(sched, now_utc=near_boundary, upcoming_hours=24)
            self.assertTrue(win.alignment_ok)
            self.assertIn("偏差", win.alignment_warning_zh)
            self.assertIsNotNone(win.current)
            self.assertEqual(win.current.node_code, "SolNode409")
            self.assertEqual(win.current.tier, "C")
            self.assertEqual(len(win.upcoming), 24)
            # Next S-tier must be Casta (index 2, immediately next hour!)
            self.assertIsNotNone(win.next_s_tier)
            self.assertEqual(win.next_s_tier.node_code, "SolNode149")
            self.assertEqual(win.next_s_tier.tier, "S")

            # Out-of-range clock triggers alignment_ok=False warning
            far_future = datetime.fromtimestamp(base_hour + 999 * 3600, tz=timezone.utc)
            win_oor = resolve_arbitration_window(sched, now_utc=far_future)
            self.assertFalse(win_oor.alignment_ok)
            self.assertIsNone(win_oor.current)
            self.assertTrue(win_oor.alignment_warning_zh)


class TestArbitrationTabUI(unittest.TestCase):
    def test_background_thread_fetch_filters_font_scaling_and_control_panel_tab(self) -> None:
        app = _ensure_qapp()
        now = datetime.now(tz=timezone.utc)
        base_hour = int(now.timestamp()) // 3600 * 3600
        raw_text = _build_sample_arbys_text(base_hour)

        worker_threads = []

        def _bg_fetcher(url: str, timeout: int):
            worker_threads.append(threading.current_thread())
            return raw_text, datetime.now(tz=timezone.utc)

        with tempfile.TemporaryDirectory() as td:
            cpath = Path(td) / "arb_cache.json"
            tab = ArbitrationTabWidget(
                initial_lang="zh_CN",
                cache_path=cpath,
                fetcher=_bg_fetcher,
                auto_fetch=True,
            )
            tab.activate_tab()
            self.assertTrue(tab.is_tab_active)
            self.assertTrue(tab._tick_timer.isActive())

            # Wait briefly for QThread background fetch to complete
            loop = QEventLoop()
            QTimer.singleShot(350, loop.quit)
            loop.exec()
            app.processEvents()

            # Strictly verified: network fetch ran on a background QThread, NOT main GUI thread!
            self.assertEqual(len(worker_threads), 1)
            self.assertIsNot(worker_threads[0], threading.main_thread())
            self.assertIsNotNone(tab.schedule)
            self.assertIsNotNone(tab.current_window)
            self.assertIsNotNone(tab.current_window.current)

            # Tier filter pills work cleanly
            tab.set_tier_filter("S")
            filtered_s = tab._filter_entries(tab.current_window.upcoming)
            self.assertTrue(filtered_s)
            self.assertTrue(all(e.tier == "S" for e in filtered_s))

            tab.set_tier_filter("SA")
            filtered_sa = tab._filter_entries(tab.current_window.upcoming)
            self.assertTrue(all(e.tier in ("S", "A") for e in filtered_sa))

            tab.set_upcoming_hours(48)
            self.assertEqual(len(tab.current_window.upcoming), 48)

            # Global font size scaling updates stylesheet
            tab.set_font_size(18)
            self.assertIn("font-size: 17px;", tab.styleSheet())

            # Non-Chinese UI (ja_JP) must leak ZERO Simplified Chinese characters
            tab.set_language("ja_JP")
            for lbl in tab.findChildren(QLabel):
                txt = lbl.text()
                self.assertFalse(any("\u4e00" <= ch <= "\u9fff" for ch in txt), f"ZH leak in label: {txt}")
            for btn in tab.findChildren(QPushButton):
                txt = btn.text()
                self.assertFalse(any("\u4e00" <= ch <= "\u9fff" for ch in txt), f"ZH leak in button: {txt}")

            tab.shutdown()
            self.assertFalse(tab.is_tab_active)
            self.assertFalse(tab._tick_timer.isActive())

        # Control Panel Tab 2 integration (0% idle CPU when inactive, activates on tab index 2)
        panel = RivenControlPanel(UserSettings(), initial_ui_lang="zh_CN")
        panel._worldstate_tab._auto_fetch = False
        panel._arbitration_tab._auto_fetch = False
        panel._my_orders_tab._auto_fetch = False
        self.assertEqual(panel._main_tabs.count(), 5)
        self.assertIn("仲裁", panel._main_tabs.tabText(2))
        self.assertIn("挂单", panel._main_tabs.tabText(3))
        self.assertIn("手册", panel._main_tabs.tabText(4))
        self.assertFalse(panel._arbitration_tab.is_tab_active)

        panel._main_tabs.setCurrentIndex(2)
        self.assertTrue(panel._arbitration_tab.is_tab_active)
        self.assertFalse(panel._worldstate_tab.is_tab_active)

        panel._main_tabs.setCurrentIndex(0)
        self.assertFalse(panel._arbitration_tab.is_tab_active)

        panel.retranslate_ui("ja_JP")
        self.assertFalse(any("\u4e00" <= ch <= "\u9fff" for ch in panel._main_tabs.tabText(2)))
        panel.shutdown()
        panel.close()

    def test_fetch_error_formats_friendly_runtime_error_without_type_error(self) -> None:
        def _boom(_url: str, _timeout: int):
            raise TimeoutError("timed out")

        with self.assertRaises(RuntimeError) as ctx:
            fetch_arbitration_schedule(fetcher=_boom, lang="zh_CN")
        self.assertIn("仲裁排期源", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
