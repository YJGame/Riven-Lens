"""Unit tests for Steel Path Daily Incursions (`browse.wf/sp-incursions.txt`) parsing, filtering, persistence & UI."""

from __future__ import annotations

import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication, QLabel

from src.settings_manager import UserSettings, load_user_settings, save_user_settings
from src.worldstate_client import (
    SteelPathIncursionInfo,
    WorldstateSnapshot,
    fetch_sp_incursions,
    filter_sp_incursions,
    normalize_sp_incursion_mission_type,
    parse_sp_incursions_text,
)
from src.worldstate_tab import WorldstateTabWidget

_APP = QApplication.instance() or QApplication([])

# 2026-12-10 00:00:00 UTC = 1796860800
_DAY1_UTC = datetime(2026, 12, 10, 0, 0, 0, tzinfo=timezone.utc)
_DAY1_TS = int(_DAY1_UTC.timestamp())
_DAY2_UTC = _DAY1_UTC + timedelta(days=1)
_DAY2_TS = int(_DAY2_UTC.timestamp())

_SAMPLE_INCURSIONS_TXT = "\n".join(
    [
        "",
        "malformed_line_without_semicolon",
        "not_a_timestamp;SolNode27,SolNode94",
        f"{_DAY1_TS};SolNode27,SolNode94,SolNode723,SolNode451,UnknownNode999",
        f"{_DAY2_TS};SolNode15,SolNode20",
    ]
)


class TestSteelPathIncursionsParsingAndFilter(unittest.TestCase):
    def test_parse_by_utc_date_and_boundary_fault_tolerance(self) -> None:
        # Mid-day UTC matches DAY1 and computes next reset at DAY2 00:00 UTC
        mid_day1 = datetime(2026, 12, 10, 17, 30, 0, tzinfo=timezone.utc)
        items, reset_utc = parse_sp_incursions_text(_SAMPLE_INCURSIONS_TXT, now_utc=mid_day1)
        self.assertEqual(reset_utc, _DAY2_UTC)
        self.assertEqual(len(items), 5)

        by_id = {it.node_id: it for it in items}
        self.assertIn("E Prime", by_id["SolNode27"].node)
        self.assertEqual(by_id["SolNode27"].filter_type, "Extermination")
        self.assertIn("Apollodorus", by_id["SolNode94"].node)
        self.assertEqual(by_id["SolNode94"].filter_type, "Survival")
        self.assertIn("Brutus", by_id["SolNode723"].node)
        self.assertEqual(by_id["SolNode723"].mission_type, "Ascension")
        self.assertEqual(by_id["SolNode723"].filter_type, "Other")
        self.assertEqual(by_id["SolNode451"].filter_type, "Defense")
        # Unknown node falls back gracefully
        self.assertEqual(by_id["UnknownNode999"].node, "UnknownNode999")
        self.assertEqual(by_id["UnknownNode999"].filter_type, "Other")

        # Exact rollover to DAY2 matches DAY2
        items2, reset2 = parse_sp_incursions_text(_SAMPLE_INCURSIONS_TXT, now_utc=_DAY2_UTC)
        self.assertEqual(reset2, _DAY2_UTC + timedelta(days=1))
        self.assertEqual([it.node_id for it in items2], ["SolNode15", "SolNode20"])

        # Date not in schedule returns empty list safely
        missing_day = datetime(2035, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
        items_none, reset_none = parse_sp_incursions_text(_SAMPLE_INCURSIONS_TXT, now_utc=missing_day)
        self.assertEqual(items_none, [])
        self.assertEqual(reset_none, datetime(2035, 1, 2, 0, 0, 0, tzinfo=timezone.utc))

    def test_fetch_cache_and_stale_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cpath = Path(td) / "sp_incursions_cache.json"
            items, _ = fetch_sp_incursions(
                now_utc=_DAY1_UTC,
                cache_path=cpath,
                fetcher=lambda _url, _t: _SAMPLE_INCURSIONS_TXT,
            )
            self.assertEqual(len(items), 5)
            self.assertTrue(cpath.is_file())

            # Network failure falls back to cached text seamlessly
            def _fail(_url: str, _t: int) -> str:
                raise OSError("network down")

            fallback_items, _ = fetch_sp_incursions(
                now_utc=_DAY1_UTC,
                cache_path=cpath,
                fetcher=_fail,
            )
            self.assertEqual(len(fallback_items), 5)

    def test_mission_type_normalization_and_filtering(self) -> None:
        self.assertEqual(normalize_sp_incursion_mission_type("Dark Sector Survival"), "Survival")
        self.assertEqual(normalize_sp_incursion_mission_type("Mirror Defense"), "Defense")
        self.assertEqual(normalize_sp_incursion_mission_type("Orokin Sabotage"), "Sabotage")
        self.assertEqual(normalize_sp_incursion_mission_type("Mobile Defense (Archwing)"), "Mobile Defense")
        self.assertEqual(normalize_sp_incursion_mission_type("Ascension"), "Other")

        from src.worldstate_client import localize_mission_type

        self.assertEqual(localize_mission_type("Mobile Defense (Archwing)", "zh_CN"), "移动防御（空战）")
        self.assertEqual(localize_mission_type("Extermination (Archwing)", "zh_CN"), "歼灭（空战）")
        self.assertEqual(localize_mission_type("Ascension", "zh_CN"), "扬升")

        items, _ = parse_sp_incursions_text(_SAMPLE_INCURSIONS_TXT, now_utc=_DAY1_UTC)
        # None = all selected
        self.assertEqual(len(filter_sp_incursions(items, None)), 5)
        # Partial selection
        partial = filter_sp_incursions(items, ["Extermination", "Defense"])
        self.assertEqual([it.node_id for it in partial], ["SolNode27", "SolNode451"])
        # Empty selection = filter out everything
        self.assertEqual(filter_sp_incursions(items, []), [])

    def test_settings_persistence_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "user_settings.json"

            # Default None (all selected)
            s_default = UserSettings()
            self.assertIsNone(s_default.sp_incursion_mission_types)
            save_user_settings(s_default, p)
            self.assertIsNone(load_user_settings(p).sp_incursion_mission_types)

            # Partial list
            s_partial = UserSettings(sp_incursion_mission_types=["Capture", "Extermination", "Capture"])
            self.assertEqual(s_partial.sp_incursion_mission_types, ["Capture", "Extermination"])
            save_user_settings(s_partial, p)
            self.assertEqual(load_user_settings(p).sp_incursion_mission_types, ["Capture", "Extermination"])

            # Explicit empty list (all unchecked)
            s_empty = UserSettings(sp_incursion_mission_types=[])
            save_user_settings(s_empty, p)
            self.assertEqual(load_user_settings(p).sp_incursion_mission_types, [])


class TestSteelPathIncursionsUI(unittest.TestCase):
    def test_worldstate_tab_renders_and_filters_incursions_locally(self) -> None:
        items, reset_utc = parse_sp_incursions_text(_SAMPLE_INCURSIONS_TXT, now_utc=_DAY1_UTC)
        snap = WorldstateSnapshot(
            fetched_at_utc=_DAY1_UTC,
            sp_incursions=items,
            sp_incursions_reset_utc=reset_utc,
        )
        tab = WorldstateTabWidget(
            initial_lang="zh_CN",
            initial_collapsed_sections=["expanded:sec_sp_incursions"],
            auto_fetch=False,
        )
        try:
            emitted: list[object] = []
            tab.sp_incursion_types_changed.connect(emitted.append)
            tab._snapshot = snap
            tab._active_subview = "sortie"
            tab._render_current_view()

            labels_all = [lbl.text() for lbl in tab.findChildren(QLabel)]
            self.assertTrue(any("钢铁之路每日侵袭" in t for t in labels_all))
            self.assertFalse(any("browse.wf" in t for t in labels_all))
            self.assertEqual(sum(1 for t in labels_all if "+5 钢铁精华" in t), 5)

            # Data sources & credits should be consolidated inside User Manual
            from src.user_manual_dialog import render_user_manual_html

            zh_manual = render_user_manual_html(lang="zh_CN", theme_colors={})
            en_manual = render_user_manual_html(lang="en_US", theme_colors={})
            for html_doc in (zh_manual, en_manual):
                self.assertIn("browse.wf/sp-incursions.txt", html_doc)
                self.assertIn("api.warframe.com/cdn/worldState.php", html_doc)
                self.assertIn("api.warframestat.us/pc", html_doc)
                self.assertIn("api.warframe.market", html_doc)
                self.assertIn("wiki.warframe.com", html_doc)

            # Filter down to Capture only (none in DAY1 sample -> empty message with hidden count)
            tab.set_sp_incursion_types(["Capture"], emit_change=True)
            self.assertEqual(emitted[-1], ["Capture"])
            labels_empty = [lbl.text() for lbl in tab.findChildren(QLabel)]
            self.assertTrue(any("今日无符合筛选条件的侵袭任务（已隐藏 5 项）" in t for t in labels_empty))

            # Filter to Extermination + Defense -> 2 rows
            tab.set_sp_incursion_types(["Extermination", "Defense"], emit_change=True)
            labels_two = [lbl.text() for lbl in tab.findChildren(QLabel)]
            self.assertEqual(sum(1 for t in labels_two if "+5 钢铁精华" in t), 2)
            self.assertTrue(any("已隐藏 3 项" in t for t in labels_two))
        finally:
            tab.shutdown()
            tab.deleteLater()


if __name__ == "__main__":
    unittest.main()
