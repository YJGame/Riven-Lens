"""Independent draggable, click-through PyQt6 companion overlay windows.

Provides reusable `DraggableOverlayBase` and three dedicated independent HUD windows
that each maintain their own saved relative screen position in `data/user_settings.json`:
  1. `WMPriceOverlayWindow` (`window_key="wm"`): F9 Warframe.market exact-stat price & top-5 listings.
  2. `RerollSynergyPopupWindow` (`window_key="synergy"`): High-potential reroll (`3+1-` / `2+1-` + S-grade)
     & compound-element synergy popup.
  3. `RelicRewardsOverlayWindow` (`window_key="relic"`): Void Relic 1~4 independent row-cards pricing.

Compatibility shim re-exporting all public and helper symbols from `src.overlays`.
"""

from __future__ import annotations

from src.overlays import (
    _CURRENCY_PIXMAP_CACHE,
    _WORKING_GIF_CACHE,
    RESIZE_MARGIN_PX,
    SNAP_SCREEN_MARGIN_PX,
    SNAP_SIBLING_GAP_PX,
    SNAP_THRESHOLD_PX,
    DraggableOverlayBase,
    RelicRewardsOverlayWindow,
    RerollSynergyPopupWindow,
    SnipPricePopupWindow,
    WhisperPopupManager,
    WhisperPopupWindow,
    WMPriceOverlayWindow,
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
