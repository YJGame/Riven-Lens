"""Live Warframe Worldstate Tab Widget package for RivenControlPanel.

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
"""

from __future__ import annotations

import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from PyQt6.QtCore import QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QIcon
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from src.companion_overlays import WorkingSpinnerWidget
from src.icon_manager import IconManager, resolve_theme_icon_tint
from src.settings_manager import (
    DEFAULT_OVERLAY_FONT_PX,
    DEFAULT_THEME_PRESET,
    DEFAULT_WORLDSTATE_ALERTS,
    DEFAULT_WORLDSTATE_INVASIONS_SECTION_ORDER,
    DEFAULT_WORLDSTATE_NIGHTWAVE_SECTION_ORDER,
    clamp_overlay_font_size,
    is_paper_brutal_theme,
    normalize_tab_order,
    resolve_safe_theme_tokens_from_colors,
    resolve_theme_colors,
    scale_ui_font_px,
)
from src.weekly_vendors import (
    WeeklyVendorClaimStore,
    WorldstateTaskCompletionStore,
    get_task_completions_path,
    get_weekly_claims_path,
)
from src.worldstate_client import (
    CycleInfo,
    SP_INCURSION_FILTER_TYPES,
    WorldstateAlertEvaluator,
    WorldstateSnapshot,
    advance_cycle_to_now,
    compute_cycle_progress,
    format_countdown,
    get_source_health_report,
    is_expired,
    load_cached_worldstate,
    localize_cycle_state,
    parse_worldstate_payload,
)
from src.worldstate.baro_vendors import WorldstateBaroVendorsMixin
from src.worldstate.daily_weekly import WorldstateDailyWeeklyMixin
from src.worldstate.fissures import WorldstateFissuresMixin
from src.worldstate.helpers import (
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
    WorldstateFetchWorker,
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
from src.worldstate.invasions_nightwave import WorldstateInvasionsNightwaveMixin
from src.worldstate.overview import WorldstateOverviewMixin


class WorldstateTabWidget(
    WorldstateWidgetHelpersMixin,
    WorldstateOverviewMixin,
    WorldstateFissuresMixin,
    WorldstateDailyWeeklyMixin,
    WorldstateInvasionsNightwaveMixin,
    WorldstateBaroVendorsMixin,
    QWidget,
):
    """Interactive Live Worldstate tab embedded inside `RivenControlPanel`."""

    open_url_requested = pyqtSignal(str)
    preferences_changed = pyqtSignal(str, dict)  # (mirror_url, fissure_filters_dict)
    state_changed = pyqtSignal(list, dict)       # (collapsed_sections_list, alerts_dict)
    subview_order_changed = pyqtSignal(list)     # ordered list of SUBVIEW_ORDER keys
    invasions_section_order_changed = pyqtSignal(list)  # [] = smart order, else custom section order
    nightwave_section_order_changed = pyqtSignal(list)  # custom order for Nightwave/Bounties sections
    bounty_syndicate_order_changed = pyqtSignal(list)   # custom order for Bounty hub syndicates
    fissure_node_prefs_changed = pyqtSignal(list, list)  # (favorite_nodes, disliked_nodes)
    sp_incursion_types_changed = pyqtSignal(object)     # Optional[List[str]] (None = all)
    baro_owned_prefs_changed = pyqtSignal(list, bool)   # (baro_owned_items, baro_hide_owned)
    tray_alert_requested = pyqtSignal(str, str)  # (title, body)
    snapshot_updated = pyqtSignal(object)        # WorldstateSnapshot

    def __init__(
        self,
        initial_lang: str = "zh_CN",
        theme_colors: Optional[Dict[str, str]] = None,
        *,
        mirror_url: str = "",
        initial_fissure_filters: Optional[Dict[str, Any]] = None,
        initial_collapsed_sections: Optional[List[str]] = None,
        initial_alerts: Optional[Dict[str, bool]] = None,
        initial_subview_order: Optional[List[str]] = None,
        initial_invasions_section_order: Optional[List[str]] = None,
        initial_nightwave_section_order: Optional[List[str]] = None,
        initial_bounty_syndicate_order: Optional[List[str]] = None,
        initial_fissure_favorite_nodes: Optional[List[str]] = None,
        initial_fissure_disliked_nodes: Optional[List[str]] = None,
        initial_sp_incursion_types: Optional[List[str]] = None,
        initial_baro_owned_items: Optional[List[str]] = None,
        initial_baro_hide_owned: bool = True,
        font_px: int = DEFAULT_OVERLAY_FONT_PX,
        cache_path: Optional[str | Path] = None,
        fetcher: Optional[Callable[[str, int], Dict[str, Any]]] = None,
        auto_fetch: bool = True,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._lang = initial_lang
        self._theme_colors = dict(theme_colors or resolve_theme_colors(DEFAULT_THEME_PRESET))
        self._font_px: int = clamp_overlay_font_size(font_px)
        self._mirror_url: str = str(mirror_url or "").strip()
        self._cache_path = cache_path
        self._fetcher = fetcher
        self._auto_fetch = bool(auto_fetch)

        self._snapshot: Optional[WorldstateSnapshot] = None
        self._subview_order: List[str] = normalize_tab_order(initial_subview_order, SUBVIEW_ORDER)
        self._invasions_section_order: List[str] = self._normalize_invasions_section_order(
            initial_invasions_section_order
        )
        self._nightwave_section_order: List[str] = self._normalize_nightwave_section_order(
            initial_nightwave_section_order
        )
        self._bounty_syndicate_order: List[str] = self._normalize_bounty_syndicate_order(
            initial_bounty_syndicate_order
        )
        self._fissure_favorite_nodes: Set[str] = {
            str(x).strip() for x in (initial_fissure_favorite_nodes or []) if str(x).strip()
        }
        self._fissure_disliked_nodes: Set[str] = {
            str(x).strip()
            for x in (initial_fissure_disliked_nodes or [])
            if str(x).strip() and str(x).strip() not in self._fissure_favorite_nodes
        }
        self._sp_incursion_types: Optional[List[str]] = (
            [str(x).strip() for x in initial_sp_incursion_types if str(x).strip()]
            if isinstance(initial_sp_incursion_types, list)
            else None
        )
        self._show_hidden_fissures: bool = False
        self._active_subview: str = "overview"
        self._tab_active: bool = False
        self._is_fetching: bool = False
        self._last_fetch_monotonic: float = 0.0
        self._last_error: str = ""
        self._cooldown_remaining_sec: int = 0
        self._mirror_panel_open: bool = False
        self._deals_narrow_layout: Optional[bool] = None

        # Persisted collapsible sections tracking (default-all-collapsed whitelist).
        # Persisted entries use `expanded:<section_key>` inside `worldstate_collapsed_sections`
        # so fresh installs and legacy configs start with every collapsible section collapsed.
        self._expanded_sections: Set[str] = self._parse_expanded_sections(initial_collapsed_sections)
        self._empty_section_keys: Set[str] = set()
        self._user_expanded_empty_sections: Set[str] = set()
        self._current_view_section_keys: List[str] = []

        # Persisted optional high-value tray alert preferences (default OFF)
        self._alerts_prefs: Dict[str, bool] = dict(DEFAULT_WORLDSTATE_ALERTS)
        if isinstance(initial_alerts, dict):
            for k in self._alerts_prefs:
                if k in initial_alerts:
                    self._alerts_prefs[k] = bool(initial_alerts[k])
        alert_state_path: Optional[Path] = None
        weekly_claims_path: Optional[Path] = None
        task_completions_path: Optional[Path] = None
        if self._auto_fetch:
            from src.data_updater import get_data_dir

            alert_state_path = get_data_dir() / "worldstate_notified_alerts.json"
            weekly_claims_path = get_weekly_claims_path()
            task_completions_path = get_task_completions_path()
        self._alert_evaluator = WorldstateAlertEvaluator(state_path=alert_state_path)
        self._weekly_claims = WeeklyVendorClaimStore(path=weekly_claims_path)
        self._task_completions = WorldstateTaskCompletionStore(path=task_completions_path)
        self._show_claimed_vendors: bool = False
        self._show_completed_groups: Set[str] = set()
        self._pending_scroll_restore: Optional[int] = None

        # Fissure filters (multi-select sets for mode / tier / missions; empty set = All)
        ff = initial_fissure_filters if isinstance(initial_fissure_filters, dict) else {}
        self._fissure_modes: Set[str] = self._parse_fissure_modes(ff)
        self._fissure_tiers: Set[str] = self._parse_fissure_tiers(ff)
        self._fissure_planets: Set[str] = set()
        self._fissure_missions: Set[str] = {str(x).strip() for x in (ff.get("missions") or []) if str(x).strip()}
        self._fissure_search: str = ""
        self._baro_search: str = ""
        self._baro_owned_items: Set[str] = {
            str(x).strip() for x in (initial_baro_owned_items or []) if str(x).strip()
        }
        self._notified_wishlist_keys: Set[str] = set()
        self._baro_hide_owned: bool = bool(initial_baro_hide_owned)
        self._baro_collapsed_groups: Set[str] = set()
        self._baro_expanded_hidden_groups: Set[str] = set()
        self._baro_hidden_summary_lbl: Optional[QLabel] = None
        self._baro_hide_owned_chk: Optional[QCheckBox] = None

        # Live countdown tracking: [QLabel, target_utc, zh_prefix, en_prefix, was_positive]
        self._countdown_entries: List[List[Any]] = []
        # Live cycle filling progress bars: (QProgressBar, CycleInfo)
        self._cycle_progress_entries: List[Tuple[QProgressBar, CycleInfo]] = []
        self._active_workers: List[WorldstateFetchWorker] = []

        # Timers (ONLY active when `self._tab_active` is True)
        self._countdown_timer = QTimer(self)
        self._countdown_timer.setInterval(1000)
        self._countdown_timer.timeout.connect(self._tick_countdowns)

        self._auto_refresh_timer = QTimer(self)
        self._auto_refresh_timer.setInterval(AUTO_REFRESH_INTERVAL_MS)
        self._auto_refresh_timer.timeout.connect(self._on_auto_refresh_timeout)

        # Low-frequency background alert timer (ONLY runs when user enables tray alerts!)
        self._bg_alert_timer = QTimer(self)
        self._bg_alert_timer.setInterval(BG_ALERT_POLL_INTERVAL_MS)
        self._bg_alert_timer.timeout.connect(self._on_bg_alert_timeout)

        self._cooldown_tick_timer = QTimer(self)
        self._cooldown_tick_timer.setInterval(1000)
        self._cooldown_tick_timer.timeout.connect(self._on_cooldown_tick)

        self._zero_refetch_timer = QTimer(self)
        self._zero_refetch_timer.setSingleShot(True)
        self._zero_refetch_timer.setInterval(ZERO_CROSS_REFETCH_DEBOUNCE_MS)
        self._zero_refetch_timer.timeout.connect(self._on_zero_refetch_timeout)

        self._scroll_restore_timer = QTimer(self)
        self._scroll_restore_timer.setSingleShot(True)
        self._scroll_restore_timer.setInterval(50)
        self._scroll_restore_timer.timeout.connect(self._on_scroll_restore_timeout)
        self._scroll_restore_target: Optional[int] = None

        self._baro_scroll_restore_timer = QTimer(self)
        self._baro_scroll_restore_timer.setSingleShot(True)
        self._baro_scroll_restore_timer.setInterval(0)
        self._baro_scroll_restore_timer.timeout.connect(self._on_baro_scroll_restore_timeout)
        self._baro_scroll_restore_target: Optional[int] = None

        self._build_ui()
        self._apply_theme()
        self._retranslate_chrome()
        self._sync_bg_alert_timer()
        self._render_current_view()

    # ---- Public lifecycle & integration API ----

    @property
    def current_subview(self) -> str:
        return self._active_subview

    @property
    def snapshot(self) -> Optional[WorldstateSnapshot]:
        return self._snapshot

    @property
    def is_tab_active(self) -> bool:
        return self._tab_active

    @property
    def mirror_url(self) -> str:
        return self._mirror_url

    _EXPANDED_SECTION_PREFIX = "expanded:"

    @classmethod
    def _parse_expanded_sections(cls, raw_sections: Optional[List[str]]) -> Set[str]:
        prefix = cls._EXPANDED_SECTION_PREFIX
        out: Set[str] = set()
        for x in raw_sections or []:
            s = str(x).strip()
            if s.startswith(prefix):
                key = s[len(prefix) :].strip()
                if key and key != "sec_kuva":
                    out.add(key)
        return out

    def _export_section_state(self) -> List[str]:
        prefix = self._EXPANDED_SECTION_PREFIX
        return [f"{prefix}{k}" for k in sorted(self._expanded_sections)]

    def is_section_collapsed(self, section_key: str) -> bool:
        if section_key in self._empty_section_keys:
            return section_key not in self._user_expanded_empty_sections
        return section_key not in self._expanded_sections

    def _emit_state_changed(self) -> None:
        self.state_changed.emit(self._export_section_state(), dict(self._alerts_prefs))

    def toggle_section(self, section_key: str) -> None:
        if section_key in self._empty_section_keys:
            if section_key in self._user_expanded_empty_sections:
                self._user_expanded_empty_sections.discard(section_key)
                self._just_expanded_ws_section = False
            else:
                self._user_expanded_empty_sections.add(section_key)
                self._just_expanded_ws_section = True
            self._render_current_view()
            return
        if section_key in self._expanded_sections:
            self._expanded_sections.discard(section_key)
            self._just_expanded_ws_section = False
        else:
            self._expanded_sections.add(section_key)
            self._just_expanded_ws_section = True
        self._emit_state_changed()
        self._render_current_view()

    def toggle_all_sections(self) -> None:
        """One-click collapse all or expand all sections visible in the current sub-view."""
        keys = list(dict.fromkeys(self._current_view_section_keys))
        if not keys:
            return
        all_collapsed = all(self.is_section_collapsed(k) for k in keys)
        if all_collapsed:
            for k in keys:
                if k in self._empty_section_keys:
                    self._user_expanded_empty_sections.add(k)
                else:
                    self._expanded_sections.add(k)
            if "fissure_filter_box" in keys:
                self._expanded_sections.add("fissure_planets")
                self._expanded_sections.add("fissure_missions")
            if "sec_syndicates" in keys and self._snapshot is not None:
                for syn in self._snapshot.syndicates or []:
                    if syn.syndicate:
                        self._expanded_sections.add(f"bounty_hub_{syn.syndicate}")
        else:
            for k in keys:
                if k in self._empty_section_keys:
                    self._user_expanded_empty_sections.discard(k)
                else:
                    self._expanded_sections.discard(k)
            if "fissure_filter_box" in keys:
                self._expanded_sections.discard("fissure_planets")
                self._expanded_sections.discard("fissure_missions")
            if "sec_syndicates" in keys:
                for k in list(self._expanded_sections):
                    if k.startswith("bounty_hub_"):
                        self._expanded_sections.discard(k)
        self._emit_state_changed()
        self._render_current_view()

    def set_alerts_prefs(self, prefs: Dict[str, bool], *, emit_change: bool = True) -> None:
        cleaned = dict(DEFAULT_WORLDSTATE_ALERTS)
        if isinstance(prefs, dict):
            for k in cleaned:
                if k in prefs:
                    cleaned[k] = bool(prefs[k])
        self._alerts_prefs = cleaned
        self._sync_bg_alert_timer()
        self._update_alerts_btn()
        if emit_change:
            self._emit_state_changed()

    def _sync_bg_alert_timer(self) -> None:
        if self._alerts_prefs.get("enabled", False) and self._auto_fetch:
            if not self._bg_alert_timer.isActive():
                self._bg_alert_timer.start()
        else:
            if self._bg_alert_timer.isActive():
                self._bg_alert_timer.stop()

    def apply_saved_preferences(
        self,
        *,
        mirror_url: str = "",
        fissure_filters: Optional[Dict[str, Any]] = None,
        collapsed_sections: Optional[List[str]] = None,
        alerts: Optional[Dict[str, bool]] = None,
        subview_order: Optional[List[str]] = None,
        invasions_section_order: Optional[List[str]] = None,
        nightwave_section_order: Optional[List[str]] = None,
        bounty_syndicate_order: Optional[List[str]] = None,
        fissure_favorite_nodes: Optional[List[str]] = None,
        fissure_disliked_nodes: Optional[List[str]] = None,
    ) -> None:
        self._mirror_url = str(mirror_url or "").strip()
        if hasattr(self, "_inp_mirror"):
            self._inp_mirror.setText(self._mirror_url)
        if isinstance(fissure_filters, dict):
            self._fissure_modes = self._parse_fissure_modes(fissure_filters)
            self._fissure_tiers = self._parse_fissure_tiers(fissure_filters)
            self._fissure_planets = set()
            self._fissure_missions = {
                str(x).strip() for x in (fissure_filters.get("missions") or []) if str(x).strip()
            }
        if collapsed_sections is not None:
            self._expanded_sections = self._parse_expanded_sections(collapsed_sections)
        if alerts is not None:
            self.set_alerts_prefs(alerts, emit_change=False)
        if subview_order is not None:
            self.apply_subview_order(subview_order)
        if invasions_section_order is not None:
            self._invasions_section_order = self._normalize_invasions_section_order(invasions_section_order)
        if nightwave_section_order is not None:
            self._nightwave_section_order = self._normalize_nightwave_section_order(nightwave_section_order)
        if bounty_syndicate_order is not None:
            self._bounty_syndicate_order = self._normalize_bounty_syndicate_order(bounty_syndicate_order)
        if fissure_favorite_nodes is not None:
            self._fissure_favorite_nodes = {
                str(x).strip() for x in fissure_favorite_nodes if str(x).strip()
            }
        if fissure_disliked_nodes is not None:
            self._fissure_disliked_nodes = {
                str(x).strip()
                for x in fissure_disliked_nodes
                if str(x).strip() and str(x).strip() not in self._fissure_favorite_nodes
            }
        self._render_current_view()

    @property
    def subview_order(self) -> List[str]:
        return list(self._subview_order)

    def apply_subview_order(self, order: Optional[List[str]]) -> None:
        norm = normalize_tab_order(order, SUBVIEW_ORDER)
        if norm == self._subview_order:
            return
        self._subview_order = norm
        self._rebuild_nav_grid()

    def reorder_subview(self, src_key: str, dst_key: str) -> bool:
        """Move `src_key` to `dst_key`'s position in the 3x2 sub-tab grid and persist."""
        if src_key == dst_key or src_key not in self._subview_order or dst_key not in self._subview_order:
            return False
        new_order = list(self._subview_order)
        src_idx = new_order.index(src_key)
        dst_idx = new_order.index(dst_key)
        moved = new_order.pop(src_idx)
        new_order.insert(dst_idx, moved)
        if new_order == self._subview_order:
            return False
        self._subview_order = new_order
        self._rebuild_nav_grid()
        self.subview_order_changed.emit(list(self._subview_order))
        return True

    def _rebuild_nav_grid(self) -> None:
        if not hasattr(self, "_nav_grid"):
            return
        for btn in self._subview_btns.values():
            self._nav_grid.removeWidget(btn)
        cols = 6 if self._layout_tier() == "wide" else 3
        self._last_nav_cols = cols
        for _nc in range(6):
            self._nav_grid.setColumnStretch(_nc, 1 if _nc < cols else 0)
        for idx, key in enumerate(self._subview_order):
            btn = self._subview_btns.get(key)
            if btn is not None:
                self._nav_grid.addWidget(btn, idx // cols, idx % cols)

    def activate_tab(self) -> None:
        """Called when the Worldstate tab becomes visible; starts timers & loads data."""
        self._tab_active = True
        if not self._countdown_timer.isActive():
            self._countdown_timer.start()
        if not self._auto_refresh_timer.isActive():
            self._auto_refresh_timer.start()

        if self._snapshot is None:
            cached = load_cached_worldstate(lang=self._lang, cache_path=self._cache_path)
            if cached is not None:
                self._snapshot = cached
                self._render_current_view()
                self._update_status_bar()

        if self._auto_fetch:
            age = time.monotonic() - self._last_fetch_monotonic
            if self._snapshot is None or self._snapshot.from_cache or age >= STALE_AUTO_FETCH_SEC:
                self.refresh_now(force=True)

    def deactivate_tab(self) -> None:
        """Called when switching away or hiding Control Panel; stops all timers (0% idle CPU)."""
        self._tab_active = False
        if self._countdown_timer.isActive():
            self._countdown_timer.stop()
        if self._auto_refresh_timer.isActive():
            self._auto_refresh_timer.stop()
        if self._zero_refetch_timer.isActive():
            self._zero_refetch_timer.stop()

    def shutdown(self) -> None:
        """Safely stop timers and detach/join in-flight fetch workers before application exit."""
        self.deactivate_tab()
        if self._bg_alert_timer.isActive():
            self._bg_alert_timer.stop()
        if self._cooldown_tick_timer.isActive():
            self._cooldown_tick_timer.stop()
        if self._scroll_restore_timer.isActive():
            self._scroll_restore_timer.stop()
        if self._baro_scroll_restore_timer.isActive():
            self._baro_scroll_restore_timer.stop()
        self._spinner.stop()
        for w in list(self._active_workers):
            for sig in (w.fetched, w.failed, w.finished):
                try:
                    sig.disconnect()
                except Exception:
                    pass
            if w.isRunning():
                w.setParent(None)
                if not w.wait(1500) and w.isRunning():
                    _retain_orphan_worker(w)
        self._active_workers.clear()

    def set_language(self, lang: str) -> None:
        if not lang:
            return
        self._lang = lang
        if self._snapshot is not None and self._snapshot.raw_payload is not None:
            prev = self._snapshot
            re_snap = parse_worldstate_payload(
                prev.raw_payload,
                lang=lang,
                from_cache=prev.from_cache,
                fetched_at_utc=prev.fetched_at_utc,
                source_label=prev.source_label,
                clock_offset_sec=prev.clock_offset_sec,
            )
            re_snap.used_fallback_source = prev.used_fallback_source
            re_snap.source_display_zh = prev.source_display_zh
            re_snap.source_display_en = prev.source_display_en
            re_snap.sp_incursions = list(prev.sp_incursions or [])
            re_snap.sp_incursions_reset_utc = prev.sp_incursions_reset_utc
            self._snapshot = re_snap
        self._retranslate_chrome()
        self._update_status_bar()
        self._render_current_view()

    def _is_light_theme(self) -> bool:
        if is_paper_brutal_theme(self._theme_colors):
            return True
        c = QColor((self._theme_colors or {}).get("bg", "#120C20"))
        return (0.299 * c.red() + 0.587 * c.green() + 0.114 * c.blue()) / 255.0 >= 0.55

    def _is_deals_narrow(self) -> bool:
        avail_w = 0
        if hasattr(self, "_scroll_area") and self._scroll_area.viewport() is not None:
            avail_w = int(self._scroll_area.viewport().width() or 0)
        if avail_w <= 0:
            avail_w = int(self.width() or 0)
        return 0 < avail_w < 560

    def _layout_tier(self) -> str:
        avail_w = 0
        if hasattr(self, "_scroll_area") and self._scroll_area is not None:
            avail_w = int(self._scroll_area.viewport().width() or 0)
        if avail_w <= 0:
            avail_w = int(self.width() or 0)
        if avail_w <= 0:
            return "medium"
        if avail_w < 680:
            return "narrow"
        if avail_w >= 1050:
            return "wide"
        return "medium"

    def _responsive_reflow_needed(self) -> bool:
        if self._snapshot is None:
            return False
        deals_changed = (
            self._active_subview == "overview"
            and "ov_deals" in self._expanded_sections
            and self._deals_narrow_layout is not None
            and self._is_deals_narrow() != self._deals_narrow_layout
        )
        last_tier = getattr(self, "_last_layout_tier", None)
        tier_changed = (
            last_tier is not None
            and self._layout_tier() != last_tier
            and self._active_subview in ("sortie", "baro_news")
        )
        return bool(deals_changed or tier_changed)

    def _schedule_resize_reflow(self) -> None:
        if getattr(self, "_resize_reflow_timer", None) is None:
            self._resize_reflow_timer = QTimer(self)
            self._resize_reflow_timer.setSingleShot(True)
            self._resize_reflow_timer.setInterval(45)
            self._resize_reflow_timer.timeout.connect(self._on_resize_reflow_timeout)
        self._resize_reflow_timer.start()

    def _on_resize_reflow_timeout(self) -> None:
        if self._responsive_reflow_needed():
            self._render_current_view(preserve_scroll=True)

    def _sync_nav_grid_cols(self) -> None:
        want = 6 if self._layout_tier() == "wide" else 3
        if want != getattr(self, "_last_nav_cols", 3):
            self._rebuild_nav_grid()

    def showEvent(self, event: Any) -> None:  # noqa: N802
        super().showEvent(event)
        self._sync_nav_grid_cols()
        if self._responsive_reflow_needed():
            self._schedule_resize_reflow()

    def resizeEvent(self, event: Any) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._sync_nav_grid_cols()
        if self._responsive_reflow_needed():
            self._schedule_resize_reflow()

    def set_theme_colors(self, colors: Dict[str, str]) -> None:
        if isinstance(colors, dict) and colors:
            self._theme_colors = dict(colors)
            self._apply_theme()
            self._update_status_bar()
            self._render_current_view()

    def _fpx(self, base_px: int) -> int:
        return scale_ui_font_px(base_px, self._font_px)

    def set_font_size(self, px: int) -> None:
        self._font_px = clamp_overlay_font_size(px)
        self._apply_theme()
        self._sync_nav_button_icons()
        self._update_status_bar()
        self._render_current_view()

    def set_snapshot(self, snapshot: Optional[WorldstateSnapshot]) -> None:
        """Inject a snapshot directly (used after network fetch or in deterministic tests)."""
        self._snapshot = snapshot
        self._last_error = ""
        if snapshot is not None and not snapshot.from_cache:
            self._last_fetch_monotonic = time.monotonic()
        self._update_status_bar()
        self._render_current_view()

    def set_subview(self, subview_key: str) -> None:
        if subview_key not in SUBVIEW_ORDER:
            return
        self._active_subview = subview_key
        for key, btn in self._subview_btns.items():
            btn.blockSignals(True)
            btn.setChecked(key == subview_key)
            btn.blockSignals(False)
        self._sync_nav_button_icons()
        self._render_current_view(preserve_scroll=False)
        self._scroll_area.verticalScrollBar().setValue(0)
        if getattr(self, "_habits_settings", None) is not None:
            self._habits_settings.last_subview_keys["worldstate"] = subview_key
            try:
                from src.settings_manager import update_ui_habit_fields

                update_ui_habit_fields(subview_pair=("worldstate", subview_key))
            except Exception:
                pass

    def apply_saved_habits(self, settings: Any) -> None:
        self._habits_settings = settings
        saved = (getattr(settings, "last_subview_keys", None) or {}).get("worldstate", "")
        if saved in SUBVIEW_ORDER and saved != self._active_subview:
            self.set_subview(saved)

    def refresh_now(self, force: bool = False, *, force_probe: bool = False) -> None:
        """Trigger an asynchronous WorldState fetch with built-in multi-source failover & anti-spam cooldown."""
        if self._is_fetching:
            return
        if not force and self._cooldown_remaining_sec > 0:
            return
        self._is_fetching = True
        self._last_error = ""
        self._btn_refresh.setEnabled(False)
        self._spinner.show()
        self._spinner.start()
        self._update_status_bar()

        worker = WorldstateFetchWorker(
            lang=self._lang,
            cache_path=self._cache_path,
            mirror_url=self._mirror_url,
            fetcher=self._fetcher,
            force_probe=bool(force_probe),
            parent=self,
        )
        self._active_workers.append(worker)
        worker.fetched.connect(self._on_fetch_succeeded)
        worker.failed.connect(self._on_fetch_failed)
        worker.finished.connect(lambda w=worker: self._cleanup_worker(w))
        worker.start()

    # ---- UI Construction ----

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(8)

        # Top status & compact single-row action toolbar
        self._toolbar_frame = QFrame()
        self._toolbar_frame.setObjectName("WsToolbar")
        tb_row = QHBoxLayout(self._toolbar_frame)
        tb_row.setContentsMargins(8, 5, 8, 5)
        tb_row.setSpacing(4)

        self._spinner = WorkingSpinnerWidget(size_px=15, parent=self._toolbar_frame)
        self._spinner.hide()
        tb_row.addWidget(self._spinner)

        self._lbl_status = QLabel("")
        self._lbl_status.setObjectName("WsStatusLabel")
        self._lbl_status.setWordWrap(False)
        self._lbl_status.setMinimumWidth(100)
        self._lbl_status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        tb_row.addWidget(self._lbl_status, stretch=1)

        self._btn_toggle_all = QPushButton("")
        self._btn_toggle_all.setObjectName("WsUtilBtn")
        self._btn_toggle_all.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_toggle_all.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_toggle_all.clicked.connect(self.toggle_all_sections)
        tb_row.addWidget(self._btn_toggle_all)

        self._btn_alerts_cfg = QPushButton("")
        self._btn_alerts_cfg.setObjectName("WsUtilBtn")
        self._btn_alerts_cfg.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_alerts_cfg.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_alerts_cfg.clicked.connect(self._on_open_alerts_dialog)
        tb_row.addWidget(self._btn_alerts_cfg)

        self._btn_mirror_cfg = QPushButton("")
        self._btn_mirror_cfg.setObjectName("WsUtilBtn")
        self._btn_mirror_cfg.setCheckable(True)
        self._btn_mirror_cfg.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_mirror_cfg.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_mirror_cfg.toggled.connect(self._on_toggle_mirror_bar)
        tb_row.addWidget(self._btn_mirror_cfg)

        self._btn_refresh = QPushButton("")
        self._btn_refresh.setObjectName("WsRefreshBtn")
        self._btn_refresh.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_refresh.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_refresh.clicked.connect(lambda: self.refresh_now(force=False, force_probe=True))
        tb_row.addWidget(self._btn_refresh)
        root.addWidget(self._toolbar_frame)

        # Collapsible Backup/Mirror API URL bar + Built-in Source Health Monitor
        self._mirror_bar = QFrame()
        self._mirror_bar.setObjectName("WsToolbar")
        m_outer = QVBoxLayout(self._mirror_bar)
        m_outer.setContentsMargins(12, 8, 12, 8)
        m_outer.setSpacing(6)
        m_lay = QHBoxLayout()
        m_lay.setContentsMargins(0, 0, 0, 0)
        m_lay.setSpacing(8)
        self._inp_mirror = QLineEdit(self._mirror_url)
        m_lay.addWidget(self._inp_mirror, stretch=1)
        self._btn_mirror_save = QPushButton("")
        self._btn_mirror_save.setObjectName("AccentBtn")
        self._btn_mirror_save.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_mirror_save.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_mirror_save.clicked.connect(self._on_save_mirror_clicked)
        m_lay.addWidget(self._btn_mirror_save)
        self._btn_mirror_clear = QPushButton("")
        self._btn_mirror_clear.setObjectName("SecondaryBtn")
        self._btn_mirror_clear.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_mirror_clear.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_mirror_clear.clicked.connect(self._on_clear_mirror_clicked)
        m_lay.addWidget(self._btn_mirror_clear)
        m_outer.addLayout(m_lay)

        self._lbl_source_health = QLabel("")
        self._lbl_source_health.setObjectName("WsCardMeta")
        self._lbl_source_health.setWordWrap(True)
        m_outer.addWidget(self._lbl_source_health)
        self._mirror_bar.hide()
        root.addWidget(self._mirror_bar)

        # Sub-view navigation pills (compact 3x2 capsule grid; mouse press-and-drag to reorder)
        self._nav_grid = QGridLayout()
        self._nav_grid.setContentsMargins(0, 0, 0, 0)
        self._nav_grid.setHorizontalSpacing(8)
        self._nav_grid.setVerticalSpacing(6)
        self._subview_btns: Dict[str, QPushButton] = {}
        for idx, key in enumerate(self._subview_order):
            btn = _DraggableSubTabButton(key, "")
            btn.setObjectName("WsSubTabBtn")
            btn.setCheckable(True)
            btn.setChecked(key == self._active_subview)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _checked=False, k=key: self.set_subview(k))
            btn.reorder_requested.connect(self.reorder_subview)
            btn.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            self._subview_btns[key] = btn
            self._nav_grid.addWidget(btn, idx // 3, idx % 3)
        for _nc in range(6):
            self._nav_grid.setColumnStretch(_nc, 1 if _nc < 3 else 0)
        self._last_nav_cols = 3
        root.addLayout(self._nav_grid)

        # Main scrollable card container
        self._scroll_area = QScrollArea()
        self._scroll_area.setWidgetResizable(True)
        self._scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll_area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)

        self._scroll_body = QWidget()
        self._scroll_body.setObjectName("WsScrollBody")
        self._body_lay = QVBoxLayout(self._scroll_body)
        self._body_lay.setContentsMargins(4, 4, 12, 12)
        self._body_lay.setSpacing(12)
        self._scroll_area.setWidget(self._scroll_body)
        self._scroll_area.verticalScrollBar().rangeChanged.connect(self._on_scroll_range_changed)
        root.addWidget(self._scroll_area, stretch=1)

    def _apply_theme(self) -> None:
        c = self._theme_colors
        tokens = resolve_safe_theme_tokens_from_colors(c)
        bg = str(tokens["bg"])
        border = str(tokens["border"])
        accent = str(tokens["accent"])
        accent_text = str(tokens["accent_text"])
        text = str(tokens["text"])

        is_light = bool(tokens["is_light"])
        is_brutal = bool(tokens["is_paper_brutal"])
        elev = "#000000" if is_light else "#FFFFFF"
        surface = str(tokens["bg_card"])
        surface_alt = str(tokens["bg_elevated"])
        surface_pressed = "#EDE6DA" if is_brutal else self._blend_hex(bg, elev, 0.025 if is_light else 0.03)
        surface_inner = "#F7F3EC" if is_brutal else self._blend_hex(bg, elev, 0.035 if is_light else 0.048)
        border_soft = accent_text if is_brutal else self._rgba_str(accent_text, 0.65)
        border_dim = "#181818" if is_brutal else str(tokens["border_card"])
        # 3-tier text hierarchy derived from WCAG-healed tokens
        text_tier2 = "#181818" if is_brutal else text
        muted = str(tokens["text_muted"])
        disabled_fg = self._rgba_str(text, 0.38)
        disabled_bg = self._blend_hex(bg, elev, 0.02)
        checked_fg = str(tokens["accent_fg"])
        highlight_bg = "#FFF5F5" if is_brutal else self._blend_hex(bg, accent, 0.12)
        brutal_card_css = (
            "border: 2px solid #181818; border-right: 4px solid #181818; "
            "border-bottom: 4px solid #181818; border-radius: 2px;"
            if is_brutal
            else f"border: 1px solid {border_dim}; border-radius: 8px;"
        )
        brutal_btn_css = (
            "border: 2px solid #181818; border-right: 4px solid #181818; "
            "border-bottom: 4px solid #181818; border-radius: 2px;"
            if is_brutal
            else f"border: 1px solid {border_dim}; border-radius: 6px;"
        )
        brutal_pill_rad = "2px" if is_brutal else "10px"
        brutal_pill_chk_bg = accent if is_brutal else self._rgba_str(accent, 0.18)
        brutal_pill_chk_fg = "#FFFFFF" if is_brutal else accent
        brutal_pill_chk_bd = "#181818" if is_brutal else border_soft
        f10 = self._fpx(10)
        f11 = self._fpx(11)
        f12 = self._fpx(12)
        f13 = self._fpx(13)

        self.setStyleSheet(
            f"""
            QWidget#WsScrollBody {{
                background-color: {bg};
                color: {text_tier2};
                font-size: {f12}px;
            }}
            QWidget#WsScrollBody QLabel {{
                background-color: transparent;
                border: none;
            }}
            QFrame#WsToolbar {{
                background-color: {surface if is_brutal else surface_alt};
                border: {"1.5px solid #181818" if is_brutal else f"1px solid {border_dim}"};
                border-radius: {"2px" if is_brutal else "8px"};
            }}
            QLabel#WsStatusLabel {{
                color: {muted};
                font-size: {f11}px;
                background: transparent;
                border: none;
            }}
            QPushButton#WsUtilBtn {{
                background-color: transparent;
                color: {text_tier2};
                border: 1px solid {"rgba(24, 24, 24, 0.26)" if is_brutal else border_dim};
                border-radius: {"2px" if is_brutal else "5px"};
                padding: 3px 5px;
                font-size: {f11}px;
                font-weight: 600;
                outline: none;
            }}
            QPushButton#WsUtilBtn:hover {{
                background-color: {surface_alt};
                color: {accent_text};
                border-color: {accent_text if is_brutal else border_soft};
            }}
            QPushButton#WsUtilBtn:pressed {{
                background-color: {surface_pressed};
            }}
            QPushButton#WsUtilBtn:checked {{
                background-color: {surface_alt};
                color: {accent_text};
                border-color: {accent_text};
            }}
            QPushButton#WsUtilBtn:disabled {{
                background-color: transparent;
                color: {disabled_fg};
                border-color: {"rgba(24, 24, 24, 0.14)" if is_brutal else border_dim};
            }}
            QPushButton#WsUtilBtnActive {{
                background-color: {self._rgba_str(accent, 0.14)};
                color: {accent_text};
                border: 1px solid {accent_text};
                border-radius: {"2px" if is_brutal else "5px"};
                padding: 3px 5px;
                font-size: {f11}px;
                font-weight: bold;
                outline: none;
            }}
            QPushButton#WsUtilBtnActive:hover {{
                background-color: {accent};
                color: {checked_fg};
                border-color: {"#181818" if is_brutal else accent};
            }}
            QPushButton#WsRefreshBtn {{
                background-color: {surface};
                color: {text};
                border: {"1.5px solid #181818" if is_brutal else f"1px solid {border_soft}"};
                border-radius: {"2px" if is_brutal else "5px"};
                padding: 3px 6px;
                font-size: {f11}px;
                font-weight: bold;
                outline: none;
            }}
            QPushButton#WsRefreshBtn:hover {{
                background-color: {accent if is_brutal else surface_alt};
                color: {checked_fg if is_brutal else accent_text};
                border-color: {"#181818" if is_brutal else accent_text};
            }}
            QPushButton#WsRefreshBtn:pressed {{
                background-color: {surface_pressed};
            }}
            QPushButton#WsRefreshBtn:disabled {{
                background-color: {disabled_bg};
                color: {disabled_fg};
                border-color: {border_dim};
            }}
            QPushButton#WsSubTabBtn {{
                background-color: {surface};
                color: {text if is_brutal else muted};
                {brutal_btn_css}
                padding: 4px 8px;
                font-size: {f11}px;
                font-weight: 600;
                outline: none;
            }}
            QPushButton#WsSubTabBtn:hover {{
                background-color: {surface_alt};
                color: {accent if is_brutal else text};
                border-color: {"#181818" if is_brutal else border_soft};
            }}
            QPushButton#WsSubTabBtn:pressed {{
                background-color: {surface_pressed};
                border-color: {accent};
            }}
            QPushButton#WsSubTabBtn:checked {{
                background-color: {accent};
                color: {checked_fg};
                border: {"2px solid #181818" if is_brutal else f"1px solid {accent}"};
                font-weight: bold;
            }}
            QPushButton#WsSubTabBtn:disabled {{
                background-color: {disabled_bg};
                color: {disabled_fg};
                border-color: {border_dim};
            }}
            QPushButton#WsSubTabBtn[dropTarget="true"] {{
                border: 2px dashed {accent};
                background-color: {surface_alt};
            }}
            QPushButton#WsFilterPill {{
                background-color: {surface};
                color: {text_tier2};
                border: 1px solid {border_dim};
                border-radius: {brutal_pill_rad};
                padding: 3px 9px;
                font-size: {f11}px;
                font-weight: 600;
                outline: none;
            }}
            QPushButton#WsFilterPill:hover {{
                background-color: {surface_alt};
                color: {text};
                border-color: {border_soft};
            }}
            QPushButton#WsFilterPill:pressed {{
                background-color: {surface_pressed};
            }}
            QPushButton#WsFilterPill:checked {{
                background-color: {brutal_pill_chk_bg};
                color: {brutal_pill_chk_fg};
                border: 1px solid {brutal_pill_chk_bd};
                font-weight: bold;
            }}
            QPushButton#WsFilterPill:disabled {{
                background-color: {disabled_bg};
                color: {disabled_fg};
                border-color: {border_dim};
            }}
            QPushButton#WsSectionToggle {{
                background-color: transparent;
                color: {accent};
                border: none;
                border-bottom: 1px solid {border_dim};
                border-radius: 0px;
                padding: 4px 2px;
                font-size: {f13}px;
                font-weight: bold;
                text-align: left;
                outline: none;
            }}
            QPushButton#WsSectionToggle:hover {{
                color: {text};
                border-bottom: 1px solid {accent};
            }}
            QPushButton#WsSectionToggle:pressed {{
                color: {muted};
                border-bottom: 1px solid {border};
            }}
            QPushButton#WsMiniResetBtn {{
                background-color: {surface_alt};
                color: {accent};
                border: 1px solid {border_dim};
                border-radius: 4px;
                padding: 2px 8px;
                font-size: {f10}px;
                font-weight: 600;
                outline: none;
            }}
            QPushButton#WsMiniResetBtn:hover {{
                background-color: {border_soft};
                color: {text};
                border-color: {accent};
            }}
            QPushButton#WsSectionOrderBtn {{
                background-color: {surface_alt};
                color: {accent};
                border: 1px solid {border_dim};
                border-radius: 4px;
                padding: 1px 6px;
                font-size: {f11}px;
                font-weight: bold;
                outline: none;
            }}
            QPushButton#WsSectionOrderBtn:hover {{
                background-color: {border_soft};
                color: {text};
                border-color: {accent};
            }}
            QPushButton#WsSectionOrderBtn:disabled {{
                background-color: transparent;
                color: {muted};
                border-color: {border_dim};
            }}
            QPushButton#WsMiniResetBtn:pressed {{
                background-color: {surface_pressed};
            }}
            QPushButton#WsMiniResetBtn:disabled {{
                background-color: {disabled_bg};
                color: {disabled_fg};
                border-color: {border_dim};
            }}
            QLabel#WsActiveFilterTags {{
                color: {accent};
                font-size: {f11}px;
                font-weight: 600;
                background: transparent;
                border: none;
            }}
            QPushButton#WsJumpRow {{
                background-color: {surface};
                color: {text};
                {brutal_btn_css}
                padding: 6px 10px;
                font-size: {f12}px;
                font-weight: 600;
                text-align: left;
                outline: none;
            }}
            QPushButton#WsJumpRow:hover {{
                background-color: {surface_alt};
                border-color: {accent};
            }}
            QPushButton#WsJumpRow:pressed {{
                background-color: {surface_pressed};
            }}
            QPushButton#WsMiniLink {{
                background-color: transparent;
                color: {accent};
                border: none;
                border-radius: 4px;
                padding: 2px 6px;
                font-size: {f11}px;
                font-weight: 600;
                outline: none;
            }}
            QPushButton#WsMiniLink:hover {{
                text-decoration: underline;
                color: {text};
            }}
            QPushButton#WsMiniLink:pressed {{
                color: {muted};
            }}
            QCheckBox#WsFilterChk {{
                font-size: {f11}px;
                spacing: 6px;
                color: {text_tier2};
                outline: none;
            }}
            QCheckBox#WsFilterChk:hover {{
                color: {text};
            }}
            QCheckBox#WsFilterChk::indicator {{
                width: 14px;
                height: 14px;
                border-radius: 4px;
            }}
            QCheckBox#WsBaroHideOwnedChk {{
                font-size: {f11}px;
                spacing: 6px;
                color: {text_tier2};
                outline: none;
            }}
            QCheckBox#WsBaroHideOwnedChk:hover {{
                color: {text};
            }}
            QCheckBox#WsBaroHideOwnedChk::indicator {{
                width: 14px;
                height: 14px;
                border-radius: 4px;
            }}
            QFrame#WsCard {{
                background-color: {surface};
                {brutal_card_css}
            }}
            QFrame#WsCardHighlight {{
                background-color: {highlight_bg};
                border: {"2px solid #D62828; border-right: 4px solid #181818; border-bottom: 4px solid #181818; border-radius: 2px;" if is_brutal else f"1px solid {accent}; border-radius: 8px;"}
            }}
            QFrame#WsBountyBox {{
                background-color: {surface_inner};
                border: none;
                border-radius: 6px;
            }}
            QFrame#WsRewardBox {{
                background-color: {surface_inner};
                border: 1px solid {border_dim};
                border-radius: 6px;
            }}
            QLabel#WsSectionTitle {{
                color: {accent};
                font-size: {f13}px;
                font-weight: bold;
                background: transparent;
                border: none;
            }}
            QLabel#WsCardTitle {{
                color: {text};
                font-size: {f12}px;
                font-weight: bold;
                background: transparent;
                border: none;
            }}
            QLabel#WsCardTitle[fissureMission="true"] {{
                font-size: {f13}px;
                font-weight: bold;
            }}
            QLabel#WsCardMeta {{
                color: {muted};
                font-size: {f11}px;
                background: transparent;
                border: none;
            }}
            QLabel#WsCardMeta[fissureMission="true"] {{
                font-size: {f13}px;
                font-weight: 600;
            }}
            QLabel#WsCountdown {{
                color: {accent};
                font-size: {f12}px;
                font-weight: bold;
                font-family: "Consolas", "Cascadia Mono", "Courier New", "Segoe UI", monospace;
                background: transparent;
                border: none;
            }}
            """
        )

    def _sync_nav_button_icons(self) -> None:
        """Apply theme-adapted monochrome PNG icons to Worldstate sub-view nav buttons (zero disk cache)."""
        icon_mgr = IconManager.instance()
        c = self._theme_colors
        text_col = str(c.get("text", "#F3ECFF"))
        accent_col = str(c.get("accent", "#FFD166"))
        checked_fg = self._contrast_fg(accent_col)
        px = max(16, self._fpx(16))

        nav_icon_map = (
            ("overview", "world_time"),
            ("fissures", "void_fissure"),
            ("sortie", "ws_weekly"),
            ("invasions", "ws_invasions"),
            ("baro_news", "vendor_news"),
        )
        for nav_key, icon_key in nav_icon_map:
            btn = self._subview_btns.get(nav_key)
            if btn is None:
                continue
            if icon_mgr.get_static_icon_path(icon_key) is not None:
                col = checked_fg if btn.isChecked() else text_col
                qicon = icon_mgr.get_tinted_qicon(icon_key, size=px, color_hex=col)
                if not qicon.isNull():
                    btn.setIcon(qicon)
                    btn.setIconSize(QSize(px, px))
                else:
                    btn.setIcon(QIcon())
            else:
                btn.setIcon(QIcon())

    def _retranslate_chrome(self) -> None:
        lang = self._lang
        icon_mgr = IconManager.instance()
        has_world_time_icon = icon_mgr.get_static_icon_path("world_time") is not None
        has_fissure_icon = icon_mgr.get_static_icon_path("void_fissure") is not None
        has_weekly_icon = icon_mgr.get_static_icon_path("ws_weekly") is not None
        has_invasions_icon = icon_mgr.get_static_icon_path("ws_invasions") is not None
        has_vendor_news_icon = icon_mgr.get_static_icon_path("vendor_news") is not None
        labels = {
            "overview": _t(lang, "总览 · 时间循环", "Overview / Cycles")
            if has_world_time_icon
            else _t(lang, "⏳ 总览 · 时间循环", "⏳ Overview / Cycles"),
            "fissures": _t(lang, "虚空裂缝", "Void Fissures")
            if has_fissure_icon
            else _t(lang, "✦ 虚空裂缝", "✦ Void Fissures"),
            "sortie": _t(lang, "日常 / 周常", "Daily / Weekly")
            if has_weekly_icon
            else _t(lang, "日常 / 周常", "Daily / Weekly"),
            "invasions": _t(lang, "入侵 · 警报 · 活动", "Invasions / Alerts")
            if has_invasions_icon
            else _t(lang, "入侵 · 警报 · 活动", "Invasions / Alerts"),
            "nightwave": _t(lang, "电波 · 赏金", "Nightwave / Bounties"),
            "baro_news": _t(lang, "奸商 · 兑换 · 新闻", "Baro / Vendors")
            if has_vendor_news_icon
            else _t(lang, "📡 奸商 · 兑换 · 新闻", "📡 Baro / Vendors"),
        }
        drag_tip = _t(lang, "按住鼠标左键拖动可调整标签位置", "Hold and drag to reorder tabs")
        for k, btn in self._subview_btns.items():
            btn.setText(labels[k])
            btn.setToolTip(drag_tip)
        self._sync_nav_button_icons()
        self._btn_mirror_cfg.setText(_t(lang, "⚙ 备用源", "⚙ Mirror"))
        self._inp_mirror.setPlaceholderText(
            _t(
                lang,
                "可选备用镜像地址（如自建 warframebot-essapi，主源超时自动切换）",
                "Optional backup mirror URL (auto-fallback if primary times out)",
            )
        )
        self._btn_mirror_save.setText(_t(lang, "保存", "Save"))
        self._btn_mirror_clear.setText(_t(lang, "清空", "Clear"))
        self._update_alerts_btn()
        self._update_toggle_all_btn()
        self._update_refresh_btn_label()
        self._update_status_bar()

    def _update_alerts_btn(self) -> None:
        if not hasattr(self, "_btn_alerts_cfg"):
            return
        on = bool(self._alerts_prefs.get("enabled", False))
        self._btn_alerts_cfg.setText(
            _t(self._lang, "提醒:开" if on else "提醒", "Alerts: ON" if on else "Alerts")
        )
        t = resolve_safe_theme_tokens_from_colors(self._theme_colors or resolve_theme_colors(DEFAULT_THEME_PRESET))
        icon_col = str(t["accent_fg"] if on else t["text"])
        px = max(13, self._fpx(13))
        self._btn_alerts_cfg.setIcon(IconManager.instance().get_mono_glyph_icon("bell", size=px, color_hex=icon_col))
        self._btn_alerts_cfg.setIconSize(QSize(px, px))
        self._btn_alerts_cfg.setObjectName("WsUtilBtnActive" if on else "WsUtilBtn")
        self._btn_alerts_cfg.style().unpolish(self._btn_alerts_cfg)
        self._btn_alerts_cfg.style().polish(self._btn_alerts_cfg)

    def _update_toggle_all_btn(self) -> None:
        if not hasattr(self, "_btn_toggle_all"):
            return
        keys = self._current_view_section_keys
        all_collapsed = bool(keys) and all(self.is_section_collapsed(k) for k in keys)
        self._btn_toggle_all.setText(
            _t(
                self._lang,
                "▸ 全部展开" if all_collapsed else "▾ 全部收起",
                "▸ Expand All" if all_collapsed else "▾ Collapse All",
            )
        )
        self._btn_toggle_all.setEnabled(bool(keys))

    def _on_open_alerts_dialog(self) -> None:
        dlg = WorldstateAlertDialog(
            self._alerts_prefs,
            lang=self._lang,
            theme_colors=self._theme_colors,
            font_px=self._font_px,
            parent=self,
        )
        try:
            if dlg.exec() == QDialog.DialogCode.Accepted:
                self.set_alerts_prefs(dlg.result_prefs(), emit_change=True)
                if self._alerts_prefs.get("enabled") and self._snapshot is not None:
                    self._evaluate_and_emit_alerts(self._snapshot)
        finally:
            dlg.deleteLater()

    def _update_refresh_btn_label(self) -> None:
        base = _t(self._lang, "刷新", "Refresh")
        t = resolve_safe_theme_tokens_from_colors(self._theme_colors or resolve_theme_colors(DEFAULT_THEME_PRESET))
        px = max(13, self._fpx(13))
        self._btn_refresh.setIcon(
            IconManager.instance().get_mono_glyph_icon("refresh", size=px, color_hex=str(t["accent_fg"]))
        )
        self._btn_refresh.setIconSize(QSize(px, px))
        if self._cooldown_remaining_sec > 0 and not self._is_fetching:
            self._btn_refresh.setText(f"{base} ({self._cooldown_remaining_sec}s)")
        else:
            self._btn_refresh.setText(base)

    def _update_status_bar(self) -> None:
        lang = self._lang
        f11 = self._fpx(11)
        if self._is_fetching:
            self._lbl_status.setText(
                _t(lang, "正在拉取 PC 实时世界状态…", "Fetching live PC Worldstate...")
            )
            self._lbl_status.setStyleSheet(f"color: #38BDF8; font-size: {f11}px; background: transparent; border: none;")
            return
        if self._last_error:
            stale_note = ""
            if self._snapshot is not None:
                mins = int(round(self._snapshot.age_minutes()))
                if self._snapshot.is_cache_stale():
                    stale_note = _t(
                        lang,
                        f"（当前为 {mins} 分钟前缓存，数据可能已过期）",
                        f" (cached {mins}m ago, data may be stale)",
                    )
                else:
                    stale_note = _t(lang, "（当前显示上次缓存）", " (showing cached snapshot)")
            self._lbl_status.setText(f"⚠ {self._last_error}{stale_note}")
            self._lbl_status.setStyleSheet(f"color: #F59E0B; font-size: {f11}px; background: transparent; border: none;")
            self._refresh_source_health_label()
            return
        if self._snapshot is None:
            self._lbl_status.setText(
                _t(lang, "尚未拉取世界状态，点击右侧「刷新」获取最新轮换。", "No Worldstate loaded yet. Click Refresh to fetch live rotations.")
            )
            self._lbl_status.setStyleSheet("")
            self._refresh_source_health_label()
            return

        local_ts = self._snapshot.fetched_at_utc.astimezone().strftime("%H:%M:%S")
        if self._snapshot.from_cache and self._snapshot.is_cache_stale():
            mins = int(round(self._snapshot.age_minutes()))
            self._lbl_status.setText(
                _t(
                    lang,
                    f"⚠ 缓存数据可能已过期（已缓存 {mins} 分钟 · {local_ts}），建议点击刷新",
                    f"⚠ Cached data may be stale ({mins}m old · {local_ts}). Click Refresh.",
                )
            )
            _st_warn = "#C2410C" if self._is_light_theme() else "#FB923C"
            self._lbl_status.setStyleSheet(f"color: {_st_warn}; font-size: {f11}px; font-weight: bold; background: transparent; border: none;")
        elif self._snapshot.from_cache:
            self._lbl_status.setText(
                _t(
                    lang,
                    f"📦 本地缓存快照（{local_ts}）· 正在等待最新同步",
                    f"📦 Local cache ({local_ts}) · Waiting for live sync",
                )
            )
            _st_cache = "#B45309" if self._is_light_theme() else "#FDE68A"
            self._lbl_status.setStyleSheet(f"color: {_st_cache}; font-size: {f11}px; background: transparent; border: none;")
        else:
            is_fallback = bool(
                getattr(self._snapshot, "used_fallback_source", False)
                or self._snapshot.source_label not in ("WarframeStatus", "")
            )
            if is_fallback:
                disp_zh = getattr(self._snapshot, "source_display_zh", "") or (
                    "自定义备用源" if self._snapshot.source_label == "Mirror" else self._snapshot.source_label
                )
                disp_en = getattr(self._snapshot, "source_display_en", "") or (
                    "Custom Mirror" if self._snapshot.source_label == "Mirror" else self._snapshot.source_label
                )
                self._lbl_status.setText(
                    _t(
                        lang,
                        f"● 已自动切换至备用源（{disp_zh}）· 更新于 {local_ts}",
                        f"● Auto-switched to backup ({disp_en}) · Updated {local_ts}",
                    )
                )
                _st_fb = "#0369A1" if self._is_light_theme() else "#38BDF8"
                self._lbl_status.setStyleSheet(
                    f"color: {_st_fb}; font-size: {f11}px; background: transparent; border: none;"
                )
            else:
                src_tag = _t(lang, "PC 国际服实时同步", "PC Live Sync")
                sync_badges: List[str] = []
                if self._snapshot.official_synced:
                    sync_badges.append(_t(lang, "官方源校准", "Official Sync"))
                if abs(self._snapshot.clock_offset_sec) >= 10.0:
                    off_s = int(round(self._snapshot.clock_offset_sec))
                    sign = "+" if off_s > 0 else ""
                    sync_badges.append(
                        _t(lang, f"时钟自动校准 {sign}{off_s}s", f"Clock {sign}{off_s}s")
                    )
                sync_suffix = (
                    f"（{' · '.join(sync_badges)}）" if (_is_zh_lang(lang) and sync_badges)
                    else (f" ({' · '.join(sync_badges)})" if sync_badges else "")
                )
                full_tip = _t(
                    lang,
                    f"{src_tag}{sync_suffix} · 更新于 {local_ts}（倒计时与进度每秒推进）",
                    f"{src_tag}{sync_suffix} · Updated {local_ts} (live local countdown)",
                )
                self._lbl_status.setText(
                    _t(
                        lang,
                        f"● 实时同步 · {local_ts}",
                        f"● Live Sync · {local_ts}",
                    )
                )
                self._lbl_status.setToolTip(full_tip)
                _st_ok = "#047857" if self._is_light_theme() else "#6EE7B7"
                self._lbl_status.setStyleSheet(
                    f"color: {_st_ok}; font-size: {f11}px; font-weight: 600; background: transparent; border: none;"
                )
        self._refresh_source_health_label()

    def _refresh_source_health_label(self) -> None:
        if not hasattr(self, "_lbl_source_health"):
            return
        if not self._mirror_panel_open:
            self._lbl_source_health.clear()
            return
        lang = self._lang
        rows = get_source_health_report(self._mirror_url)
        parts: List[str] = []
        for r in rows:
            name = r["label_zh"] if _is_zh_lang(lang) else r["label_en"]
            st = r["state"]
            if st == "healthy":
                badge = _t(lang, "🟢 正常", "🟢 Healthy")
            elif st == "cooling":
                mins = max(1, int(round(r["cooldown_sec"] / 60.0)))
                badge = _t(lang, f"🟡 冷却中({mins}分)", f"🟡 Cooldown({mins}m)")
            else:
                badge = _t(lang, "⚪ 待探测", "⚪ Idle")
            parts.append(f"{name}: {badge}")
        prefix = _t(lang, "内置多源健康状态（失败自动切换，冷却15分钟）：", "Built-in sources (auto-failover, 15m cooldown): ")
        self._lbl_source_health.setText(prefix + "  |  ".join(parts))

    # ---- Mirror URL & Filter Persistence Slots ----

    def _emit_preferences(self) -> None:
        self.preferences_changed.emit(self._mirror_url, self.export_fissure_filters())

    def _on_toggle_mirror_bar(self, checked: bool) -> None:
        from src.ui_animations import animate_widget_reveal, stop_widget_reveal

        self._mirror_panel_open = bool(checked)
        if self._mirror_panel_open:
            self._refresh_source_health_label()
        else:
            stop_widget_reveal(self._mirror_bar)
        self._mirror_bar.setVisible(self._mirror_panel_open)
        if self._mirror_panel_open:
            animate_widget_reveal(self._mirror_bar)

    def _on_save_mirror_clicked(self) -> None:
        raw = self._inp_mirror.text().strip()
        if raw and not raw.startswith(("http://", "https://")):
            self._last_error = _t(self._lang, "备用源地址必须以 http:// 或 https:// 开头", "Mirror URL must start with http:// or https://")
            self._update_status_bar()
            return
        self._mirror_url = raw
        self._last_error = ""
        self._emit_preferences()
        self._btn_mirror_cfg.setChecked(False)
        self._update_status_bar()

    def _on_clear_mirror_clicked(self) -> None:
        self._mirror_url = ""
        self._inp_mirror.clear()
        self._emit_preferences()
        self._update_status_bar()

    # ---- Worker & Timer Slots ----

    def _on_fetch_succeeded(self, snap: WorldstateSnapshot) -> None:
        self._is_fetching = False
        self._spinner.stop()
        self._spinner.hide()
        self._snapshot = snap
        self._last_error = ""
        self._last_fetch_monotonic = time.monotonic()
        self._cooldown_remaining_sec = REFRESH_COOLDOWN_SEC
        self._btn_refresh.setEnabled(False)
        self._update_refresh_btn_label()
        self._cooldown_tick_timer.start()
        self._update_status_bar()
        self._render_current_view()
        self._evaluate_and_emit_alerts(snap)
        self._evaluate_wishlist_notifications(snap)
        self.snapshot_updated.emit(snap)

    def _aligned_now_utc(self) -> datetime:
        if self._snapshot is not None:
            return self._snapshot.aligned_now_utc()
        return datetime.now(tz=timezone.utc)

    def _evaluate_and_emit_alerts(self, snap: WorldstateSnapshot) -> None:
        if not self._alerts_prefs.get("enabled", False):
            return
        events = self._alert_evaluator.evaluate(
            snap,
            self._alerts_prefs,
            lang=self._lang,
            now=snap.aligned_now_utc(),
        )
        if not events:
            return
        if len(events) == 1:
            self.tray_alert_requested.emit(events[0].title, events[0].body)
            return
        # Coalesce multiple simultaneous new alerts into ONE single concise tray popup (never spams!)
        title = _t(
            self._lang,
            f"🔔 发现 {len(events)} 项高价值世界状态提醒",
            f"🔔 {len(events)} High-Value Worldstate Alerts",
        )
        lines = [f"• {ev.title}：{ev.body}" if _is_zh_lang(self._lang) else f"• {ev.title}: {ev.body}" for ev in events[:4]]
        if len(events) > 4:
            lines.append(
                _t(
                    self._lang,
                    f"… 另有 {len(events) - 4} 项，请在「实时世界状态」查看",
                    f"... and {len(events) - 4} more in Live Worldstate",
                )
            )
        self.tray_alert_requested.emit(title, "\n".join(lines))

    def _on_bg_alert_timeout(self) -> None:
        if self._alerts_prefs.get("enabled", False) and not self._is_fetching and not self._tab_active:
            self.refresh_now(force=True)

    def _evaluate_wishlist_notifications(self, snap: WorldstateSnapshot) -> None:
        """Emit a deduplicated desktop notification when Baro or Coda/Tenet hits active Wishlist targets."""
        try:
            from src.wishlist_store import WishlistStore
            wl = WishlistStore.instance()
            hits = wl.evaluate_actionable_items(snap)
        except Exception:
            return
        new_msgs: List[str] = []
        for h in hits:
            it = h.item
            is_baro_hit = (h.source_kind == "baro") or (
                it.item_type == "rotation_item" and it.rotation_source == "baro"
            )
            is_valence_hit = it.item_type == "rotation_item" and it.rotation_source in ("coda", "tenet")
            if is_baro_hit:
                if not getattr(it, "baro_notify_enabled", True):
                    continue
                dedup_key = f"baro:{it.id}:{h.reason_en}"
            elif is_valence_hit:
                dedup_key = f"{it.rotation_source}:{it.id}:{h.reason_en}"
            else:
                continue
            if dedup_key in self._notified_wishlist_keys:
                continue
            self._notified_wishlist_keys.add(dedup_key)
            new_msgs.append(
                f"• {it.display_name(self._lang)}：{h.reason_zh}"
                if _is_zh_lang(self._lang)
                else f"• {it.display_name(self._lang)}: {h.reason_en}"
            )
        if new_msgs:
            title = _t(
                self._lang,
                f"💝 愿望单命中提醒 ({len(new_msgs)})",
                f"💝 Wishlist Target Available ({len(new_msgs)})",
            )
            self.tray_alert_requested.emit(title, "\n".join(new_msgs[:5]))

    def _on_fetch_failed(self, err_msg: str) -> None:
        self._is_fetching = False
        self._spinner.stop()
        self._spinner.hide()
        self._last_error = err_msg or _t(self._lang, "网络请求失败", "Network error")
        self._cooldown_remaining_sec = 0
        self._cooldown_tick_timer.stop()
        self._btn_refresh.setEnabled(True)
        self._update_refresh_btn_label()
        self._update_status_bar()
        if self._snapshot is None:
            self._render_current_view()

    def _on_cooldown_tick(self) -> None:
        self._cooldown_remaining_sec = max(0, self._cooldown_remaining_sec - 1)
        if self._cooldown_remaining_sec <= 0:
            self._cooldown_tick_timer.stop()
            if not self._is_fetching:
                self._btn_refresh.setEnabled(True)
        self._update_refresh_btn_label()

    def _cleanup_worker(self, worker: WorldstateFetchWorker) -> None:
        if worker in self._active_workers:
            self._active_workers.remove(worker)
        worker.deleteLater()

    def _on_auto_refresh_timeout(self) -> None:
        if self._tab_active and not self._is_fetching:
            self.refresh_now(force=True)

    def _on_zero_refetch_timeout(self) -> None:
        if self._tab_active and not self._is_fetching and self._auto_fetch:
            self.refresh_now(force=True)

    def _tick_countdowns(self) -> None:
        now_utc = self._aligned_now_utc()
        any_just_expired = False

        # Immediately roll over any expired open-world/planet cycle so UI switches phase in 0ms (never shows "已结束")
        if self._snapshot is not None and self._cycle_progress_entries:
            cycle_rolled = False
            for _bar, cyc in self._cycle_progress_entries:
                if cyc.expiry_utc is not None and cyc.expiry_utc <= now_utc:
                    cycle_rolled = True
                    break
            if cycle_rolled:
                self._snapshot.cycles = [advance_cycle_to_now(c, now=now_utc) for c in self._snapshot.cycles]
                self._render_current_view()
                if (
                    self._tab_active
                    and self._auto_fetch
                    and not self._is_fetching
                    and not self._zero_refetch_timer.isActive()
                    and (time.monotonic() - self._last_fetch_monotonic) >= ZERO_CROSS_MIN_FETCH_GAP_SEC
                ):
                    self._zero_refetch_timer.start()
                return

        alive_cd: List[List[Any]] = []
        for entry in self._countdown_entries:
            lbl, target_utc, zh_pre, en_pre, was_positive = entry
            pre = zh_pre if _is_zh_lang(self._lang) else en_pre
            rem_sec = (target_utc - now_utc).total_seconds()
            cd = format_countdown(target_utc, now=now_utc, lang=self._lang)
            try:
                lbl.setText(f"{pre}{cd}")
            except RuntimeError:
                continue
            if was_positive and rem_sec <= 0:
                entry[4] = False
                any_just_expired = True
            alive_cd.append(entry)
        self._countdown_entries = alive_cd

        alive_bars: List[Tuple[QProgressBar, CycleInfo]] = []
        for bar, cyc in self._cycle_progress_entries:
            frac = compute_cycle_progress(cyc, now=now_utc)
            try:
                bar.setValue(int(round(frac * 1000.0)))
                bar.setToolTip(
                    _t(
                        self._lang,
                        f"当前阶段进度：{frac * 100.0:.1f}%",
                        f"Phase progress: {frac * 100.0:.1f}%",
                    )
                )
            except RuntimeError:
                continue
            alive_bars.append((bar, cyc))
        self._cycle_progress_entries = alive_bars

        if self._snapshot is not None and self._snapshot.from_cache and now_utc.second % 30 == 0:
            self._update_status_bar()

        if (
            any_just_expired
            and self._tab_active
            and self._auto_fetch
            and not self._is_fetching
            and not self._zero_refetch_timer.isActive()
            and (time.monotonic() - self._last_fetch_monotonic) >= ZERO_CROSS_MIN_FETCH_GAP_SEC
        ):
            self._zero_refetch_timer.start()

    # ---- Sub-View Rendering ----

    def _render_current_view(self, *, preserve_scroll: bool = True) -> None:
        saved_scroll = (
            self._scroll_area.verticalScrollBar().value()
            if preserve_scroll and hasattr(self, "_scroll_area")
            else 0
        )
        self._pending_scroll_restore = saved_scroll if (preserve_scroll and saved_scroll > 0) else None
        if not preserve_scroll:
            self._scroll_restore_target = None
            self._baro_scroll_restore_target = None
            if self._scroll_restore_timer.isActive():
                self._scroll_restore_timer.stop()
            if self._baro_scroll_restore_timer.isActive():
                self._baro_scroll_restore_timer.stop()
        # Clear focus inside scroll body before deleting widgets so Qt never
        # auto-focuses a bottom button (e.g. News Open) and jumps to the bottom!
        fw = QApplication.focusWidget()
        if fw is not None and hasattr(self, "_scroll_body") and self._scroll_body.isAncestorOf(fw):
            fw.clearFocus()

        if hasattr(self, "_scroll_body"):
            self._scroll_body.setUpdatesEnabled(False)
        try:
            self._clear_body()
            self._last_layout_tier = self._layout_tier()
            lang = self._lang

            if self._snapshot is None:
                card, lay = self._make_card()
                if self._is_fetching:
                    msg = _t(lang, "正在获取实时世界状态数据…", "Fetching live Worldstate data...")
                elif self._last_error:
                    msg = _t(
                        lang,
                        f"拉取失败：{self._last_error}\n请检查网络连接（或点击右上角「⚙ 备用源」配置镜像地址），然后重试。",
                        f"Fetch failed: {self._last_error}\nCheck your connection or configure a backup Mirror URL, then retry.",
                    )
                else:
                    msg = _t(lang, "点击右上角「刷新」加载实时世界状态。", "Click Refresh above to load live Worldstate.")
                lbl = QLabel(msg)
                lbl.setWordWrap(True)
                lbl.setObjectName("WsCardMeta")
                lay.addWidget(lbl)
                if self._last_error and not self._is_fetching:
                    btn_row = QHBoxLayout()
                    btn_retry = QPushButton(_t(lang, "🔄 立即重试", "🔄 Retry Now"))
                    btn_retry.setObjectName("AccentBtn")
                    btn_retry.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                    btn_retry.clicked.connect(lambda: self.refresh_now(force=True))
                    btn_row.addWidget(btn_retry)
                    btn_row.addStretch(1)
                    lay.addLayout(btn_row)
                self._body_lay.addWidget(card)
                self._body_lay.addStretch(1)
                self._update_toggle_all_btn()
                return

            if self._active_subview == "overview":
                self._render_overview(self._snapshot)
            elif self._active_subview == "fissures":
                self._render_fissures(self._snapshot)
            elif self._active_subview == "sortie":
                self._render_sortie_and_archon(self._snapshot)
            elif self._active_subview == "invasions":
                self._render_invasions_alerts_events(self._snapshot)
            elif self._active_subview == "nightwave":
                self._render_nightwave_and_syndicates(self._snapshot)
            elif self._active_subview == "baro_news":
                self._render_baro_deals_news(self._snapshot)

            self._body_lay.addStretch(1)
            self._update_toggle_all_btn()
        finally:
            if hasattr(self, "_scroll_body"):
                self._scroll_body.setUpdatesEnabled(True)
                self._scroll_body.updateGeometry()
                if getattr(self, "_just_expanded_ws_section", False):
                    self._just_expanded_ws_section = False
                    from src.ui_animations import animate_widget_reveal

                    animate_widget_reveal(self._scroll_body, slide_px=8)

        if preserve_scroll and saved_scroll > 0:
            sb = self._scroll_area.verticalScrollBar()
            if sb is not None and sb.maximum() > 0:
                self._restore_scroll_value(saved_scroll)
            self._scroll_restore_target = saved_scroll
            self._scroll_restore_timer.start()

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
