"""Modular PyQt6 companion overlay package.

Re-exports all overlay base utilities, constants, and window classes:
  - `src.overlays.base`: shared helpers, icon/spinner loaders, snapping/resize helpers, `DraggableOverlayBase`
  - `src.overlays.wm_price_overlay`: `WMPriceOverlayWindow`, `RerollSynergyPopupWindow`
  - `src.overlays.relic_overlay`: `RelicRewardsOverlayWindow`
  - `src.overlays.whisper_popup`: `WhisperPopupWindow`, `WhisperPopupManager`
  - `src.overlays.snip_price_popup`: `SnipPricePopupWindow`
"""

from __future__ import annotations

from src.overlays.base import (
    _CURRENCY_PIXMAP_CACHE,
    _WORKING_GIF_CACHE,
    RESIZE_MARGIN_PX,
    SNAP_SCREEN_MARGIN_PX,
    SNAP_SIBLING_GAP_PX,
    SNAP_THRESHOLD_PX,
    DraggableOverlayBase,
    WorkingSpinnerWidget,
    _load_working_gif_frames,
    _make_px_font,
    _ui_font_family,
    clamp_window_to_screen,
    cursor_for_resize_edges,
    detect_resize_edges,
    draw_resize_corner_grips,
    get_currency_icon_path,
    get_relic_rank_icon_path,
    get_target_screen,
    get_vaulted_chest_icon_path,
    get_working_spinner_gif_path,
    load_currency_pixmap,
    load_relic_rank_pixmap,
    load_vaulted_chest_pixmap,
    make_currency_icon_label,
    make_relic_rank_icon_label,
    make_vaulted_chest_label,
    snap_window_position,
)
from src.overlays.relic_overlay import RelicRewardsOverlayWindow
from src.overlays.snip_price_popup import SnipPricePopupWindow
from src.overlays.whisper_popup import WhisperPopupManager, WhisperPopupWindow
from src.overlays.wm_price_overlay import RerollSynergyPopupWindow, WMPriceOverlayWindow

__all__ = [
    "get_target_screen",
    "clamp_window_to_screen",
    "_ui_font_family",
    "_make_px_font",
    "_CURRENCY_PIXMAP_CACHE",
    "get_currency_icon_path",
    "get_relic_rank_icon_path",
    "load_relic_rank_pixmap",
    "make_relic_rank_icon_label",
    "get_vaulted_chest_icon_path",
    "load_vaulted_chest_pixmap",
    "make_vaulted_chest_label",
    "load_currency_pixmap",
    "make_currency_icon_label",
    "SNAP_THRESHOLD_PX",
    "SNAP_SCREEN_MARGIN_PX",
    "SNAP_SIBLING_GAP_PX",
    "RESIZE_MARGIN_PX",
    "detect_resize_edges",
    "cursor_for_resize_edges",
    "draw_resize_corner_grips",
    "_WORKING_GIF_CACHE",
    "get_working_spinner_gif_path",
    "_load_working_gif_frames",
    "WorkingSpinnerWidget",
    "snap_window_position",
    "DraggableOverlayBase",
    "WMPriceOverlayWindow",
    "RerollSynergyPopupWindow",
    "RelicRewardsOverlayWindow",
    "WhisperPopupWindow",
    "WhisperPopupManager",
    "SnipPricePopupWindow",
]
