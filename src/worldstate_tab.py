"""Live Warframe Worldstate Tab Widget for RivenControlPanel.

Displays real-time PC Warframe dynamic rotations fetched from WarframeStatus API
(with optional custom mirror fallback and local disk cache):
  - Overview: Open-World Time Cycles with official/uploaded icons (Fass, Vome,
    Orb Vallis Warm/Cold, Grineer, Corpus) & slowly-filling real-time progress bars,
    pinned high-value rewards, Void Trader quick status, Steel Path weekly reward,
    Darvo Daily Deal, and clickable quick-jump summary — all collapsible/expandable.
  - Void Fissures: Mode, Tier, live keyword search, and collapsible multi-select
    Planet & Mission-Type checkboxes (persisted in `user_settings.json`), with
    faction icons (including crossed twin swords for Crossfire).
  - Sortie & Archon Hunt: Daily Sortie + Weekly Archon Hunt with Shard & faction icons.
  - Invasions, Alerts & Timed Events: Auto-filtered expired items, faction icons,
    progress bars, localized descriptions/rewards & high-value golden highlights.
  - Nightwave & Syndicates: Localized challenges (7000/4500/1000 rep) + bounties.
  - Baro Ki'Teer, Daily Deals & Official News: Live inventory search + clickable links.

Zero-idle guarantee:
  - 1-second local countdown/progress timer & 120-second auto-refresh timer ONLY run
    while this tab is actively visible (`activate_tab()`), stopping on `deactivate_tab()`.

Compatibility shim: the implementation now lives in the `src.worldstate` package.
"""

from __future__ import annotations

from src.worldstate import (
    AUTO_REFRESH_INTERVAL_MS,
    BG_ALERT_POLL_INTERVAL_MS,
    REFRESH_COOLDOWN_SEC,
    STALE_AUTO_FETCH_SEC,
    SUBVIEW_ORDER,
    ZERO_CROSS_MIN_FETCH_GAP_SEC,
    ZERO_CROSS_REFETCH_DEBOUNCE_MS,
    CycleStateIconWidget,
    FactionIconWidget,
    RainbowBorderFrame,
    WorldstateAlertDialog,
    WorldstateBaroVendorsMixin,
    WorldstateDailyWeeklyMixin,
    WorldstateFetchWorker,
    WorldstateFissuresMixin,
    WorldstateInvasionsNightwaveMixin,
    WorldstateOverviewMixin,
    WorldstateTabWidget,
    WorldstateWidgetHelpersMixin,
    _AdaptiveWrapLabel,
    _DraggableSubTabButton,
    _ORPHAN_WORKERS,
    _WS_ICON_CACHE,
    _is_zh_lang,
    _normalize_faction_key,
    _retain_orphan_worker,
    _t,
    get_worldstate_icon_path,
    infer_worldstate_alert_target,
    load_worldstate_icon_pixmap,
)

__all__ = [
    "SUBVIEW_ORDER",
    "_ORPHAN_WORKERS",
    "_retain_orphan_worker",
    "AUTO_REFRESH_INTERVAL_MS",
    "BG_ALERT_POLL_INTERVAL_MS",
    "REFRESH_COOLDOWN_SEC",
    "STALE_AUTO_FETCH_SEC",
    "ZERO_CROSS_REFETCH_DEBOUNCE_MS",
    "ZERO_CROSS_MIN_FETCH_GAP_SEC",
    "_WS_ICON_CACHE",
    "_is_zh_lang",
    "_t",
    "_AdaptiveWrapLabel",
    "get_worldstate_icon_path",
    "load_worldstate_icon_pixmap",
    "_normalize_faction_key",
    "FactionIconWidget",
    "CycleStateIconWidget",
    "WorldstateFetchWorker",
    "WorldstateAlertDialog",
    "RainbowBorderFrame",
    "_DraggableSubTabButton",
    "infer_worldstate_alert_target",
    "WorldstateWidgetHelpersMixin",
    "WorldstateOverviewMixin",
    "WorldstateFissuresMixin",
    "WorldstateDailyWeeklyMixin",
    "WorldstateInvasionsNightwaveMixin",
    "WorldstateBaroVendorsMixin",
    "WorldstateTabWidget",
]
