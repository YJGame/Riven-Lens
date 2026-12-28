"""Unit tests for multi-screen overlay positioning, clamping, and capture monitor resolution."""

from __future__ import annotations

import os
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QPoint, QRect
from PyQt6.QtWidgets import QApplication

from src.focus_watcher import (
    clamp_window_to_screen,
    get_target_screen,
    resolve_mss_monitor_index,
)


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app  # type: ignore[return-value]


class _FakeScreen:
    """Minimal QScreen duck-type for multi-monitor geometry tests."""

    def __init__(
        self,
        name: str,
        geo: QRect,
        avail: QRect | None = None,
        dpr: float = 1.0,
    ) -> None:
        self._name = name
        self._geo = QRect(geo)
        self._avail = QRect(avail) if avail is not None else QRect(geo)
        self._dpr = float(dpr)

    def name(self) -> str:
        return self._name

    def geometry(self) -> QRect:
        return QRect(self._geo)

    def availableGeometry(self) -> QRect:  # noqa: N802
        return QRect(self._avail)

    def devicePixelRatio(self) -> float:  # noqa: N802
        return self._dpr


class TestMultiScreenSupport(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = _ensure_qapp()

    def setUp(self) -> None:
        self.left_screen = _FakeScreen(
            "LEFT",
            QRect(-1920, 0, 1920, 1080),
            QRect(-1920, 0, 1920, 1040),
            dpr=1.0,
        )
        self.primary_screen = _FakeScreen(
            "PRIMARY",
            QRect(0, 0, 1920, 1080),
            QRect(0, 0, 1920, 1040),
            dpr=1.0,
        )
        self.right_screen = _FakeScreen(
            "RIGHT",
            QRect(1920, 0, 2560, 1440),
            QRect(1920, 0, 2560, 1400),
            dpr=1.25,
        )
        self.all_screens = [self.primary_screen, self.left_screen, self.right_screen]

    def test_get_target_screen_priority_game_then_cursor_then_primary(self) -> None:
        # 1. Warframe on left secondary (negative x)
        sc = get_target_screen(
            game_rect=(-1920, 0, 1920, 1080),
            screens=self.all_screens,
            cursor_pos=QPoint(500, 500),
            primary_screen=self.primary_screen,
        )
        self.assertIs(sc, self.left_screen)

        # 2. Warframe on right secondary (x >= 1920)
        sc = get_target_screen(
            game_rect=QRect(1920, 0, 2560, 1440),
            screens=self.all_screens,
            cursor_pos=QPoint(-500, 500),
            primary_screen=self.primary_screen,
        )
        self.assertIs(sc, self.right_screen)

        # 3. Warframe on primary
        sc = get_target_screen(
            game_rect=(0, 0, 1920, 1080),
            screens=self.all_screens,
            cursor_pos=QPoint(2500, 500),
            primary_screen=self.primary_screen,
        )
        self.assertIs(sc, self.primary_screen)

        # 4. No Warframe window -> falls back to cursor screen (left secondary)
        sc = get_target_screen(
            game_rect=None,
            screens=self.all_screens,
            cursor_pos=QPoint(-800, 400),
            primary_screen=self.primary_screen,
            allow_live_game_lookup=False,
        )
        self.assertIs(sc, self.left_screen)

        # 5. No Warframe window & cursor out of bounds -> primary screen fallback
        sc = get_target_screen(
            game_rect=None,
            screens=self.all_screens,
            cursor_pos=QPoint(99999, 99999),
            primary_screen=self.primary_screen,
            allow_live_game_lookup=False,
        )
        self.assertIs(sc, self.primary_screen)

    def test_clamp_window_to_screen_handles_negative_and_positive_monitors(self) -> None:
        # Left secondary: availableGeometry is [-1920..-1, 0..1039], window is 400x300
        cx, cy = clamp_window_to_screen((400, 300), self.left_screen, -2500, -100)
        self.assertEqual((cx, cy), (-1920, 0))

        cx, cy = clamp_window_to_screen((400, 300), self.left_screen, -100, 950)
        self.assertEqual((cx, cy), (-400, 740))

        # Right secondary: availableGeometry is [1920..4479, 0..1399], window is 500x200
        cx, cy = clamp_window_to_screen((500, 200), self.right_screen, 1500, 1350)
        self.assertEqual((cx, cy), (1920, 1200))

        cx, cy = clamp_window_to_screen((500, 200), self.right_screen, 4300, 50)
        self.assertEqual((cx, cy), (3980, 50))

    def test_resolve_mss_monitor_index_matches_all_three_monitors(self) -> None:
        monitors = [
            {"left": -1920, "top": 0, "width": 7040, "height": 1800},  # 0 = virtual desktop
            {"left": 0, "top": 0, "width": 1920, "height": 1080},      # 1 = primary
            {"left": -1920, "top": 0, "width": 1920, "height": 1080},  # 2 = left secondary
            {"left": 1920, "top": 0, "width": 3200, "height": 1800},   # 3 = right 2560*1.25 x 1440*1.25
        ]
        self.assertEqual(resolve_mss_monitor_index(self.primary_screen, monitors), 1)
        self.assertEqual(resolve_mss_monitor_index(self.left_screen, monitors), 2)
        self.assertEqual(resolve_mss_monitor_index(self.right_screen, monitors), 3)

    def test_overlays_follow_target_secondary_screen_with_relative_ratios(self) -> None:
        from src.companion_overlays import (
            RelicRewardsOverlayWindow,
            RerollSynergyPopupWindow,
            SnipPricePopupWindow,
            WMPriceOverlayWindow,
            WhisperPopupWindow,
        )
        from src.overlay_ui import RivenOverlayWindow

        for target_sc in (self.left_screen, self.right_screen):
            geo = target_sc.availableGeometry()
            with (
                mock.patch("src.overlay_ui.get_target_screen", return_value=target_sc),
                mock.patch("src.companion_overlays.get_target_screen", return_value=target_sc),
            ):
                # 1. Riven overlay (saved relative ratio 0.10, 0.15)
                riven_win = RivenOverlayWindow(pos_x_ratio=0.10, pos_y_ratio=0.15)
                try:
                    riven_win.resize(360, 220)
                    riven_win.apply_position()
                    self.assertGreaterEqual(riven_win.x(), geo.left())
                    self.assertLessEqual(riven_win.x() + riven_win.width() - 1, geo.right())
                    self.assertGreaterEqual(riven_win.y(), geo.top())
                    self.assertLessEqual(riven_win.y() + riven_win.height() - 1, geo.bottom())
                finally:
                    riven_win.close()
                    riven_win.deleteLater()

                # 2. WM price overlay
                wm_win = WMPriceOverlayWindow(pos_x_ratio=0.75, pos_y_ratio=0.05)
                try:
                    wm_win.resize(340, 200)
                    wm_win.apply_position()
                    self.assertGreaterEqual(wm_win.x(), geo.left())
                    self.assertLessEqual(wm_win.x() + wm_win.width() - 1, geo.right())
                    self.assertGreaterEqual(wm_win.y(), geo.top())
                    self.assertLessEqual(wm_win.y() + wm_win.height() - 1, geo.bottom())
                finally:
                    wm_win.close()
                    wm_win.deleteLater()

                # 3. Relic rewards overlay
                relic_win = RelicRewardsOverlayWindow(pos_x_ratio=0.20, pos_y_ratio=0.25)
                try:
                    relic_win.resize(520, 120)
                    relic_win.apply_position()
                    self.assertGreaterEqual(relic_win.x(), geo.left())
                    self.assertLessEqual(relic_win.x() + relic_win.width() - 1, geo.right())
                    self.assertGreaterEqual(relic_win.y(), geo.top())
                    self.assertLessEqual(relic_win.y() + relic_win.height() - 1, geo.bottom())
                finally:
                    relic_win.close()
                    relic_win.deleteLater()

                # 4. Combo/Synergy overlay
                syn_win = RerollSynergyPopupWindow(pos_x_ratio=0.05, pos_y_ratio=0.70)
                try:
                    syn_win.resize(320, 160)
                    syn_win.apply_position()
                    self.assertGreaterEqual(syn_win.x(), geo.left())
                    self.assertLessEqual(syn_win.x() + syn_win.width() - 1, geo.right())
                    self.assertGreaterEqual(syn_win.y(), geo.top())
                    self.assertLessEqual(syn_win.y() + syn_win.height() - 1, geo.bottom())
                finally:
                    syn_win.close()
                    syn_win.deleteLater()

                # 5. Whisper/Notification popup
                wh_win = WhisperPopupWindow()
                try:
                    wh_win.resize(360, 110)
                    wh_win._position_bottom_right()
                    self.assertGreaterEqual(wh_win.x(), geo.left())
                    self.assertLessEqual(wh_win.x() + wh_win.width() - 1, geo.right())
                    self.assertGreaterEqual(wh_win.y(), geo.top())
                    self.assertLessEqual(wh_win.y() + wh_win.height() - 1, geo.bottom())
                finally:
                    wh_win.close()
                    wh_win.deleteLater()

                # 6. SnipPricePopupWindow fallback canvas stays inside target screen
                snip_win = SnipPricePopupWindow()
                try:
                    ar, _, _ = snip_win._setup_canvas_for_anchor(None)
                    self.assertTrue(geo.contains(ar.center()))
                    self.assertGreaterEqual(snip_win.geometry().left(), geo.left())
                    self.assertLessEqual(snip_win.geometry().right(), geo.right())
                finally:
                    snip_win.close()
                    snip_win.deleteLater()


if __name__ == "__main__":
    unittest.main()
