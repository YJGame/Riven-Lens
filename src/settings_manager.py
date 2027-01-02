"""Persistent user settings stored in `data/user_settings.json`."""

from __future__ import annotations

import json
import os
import re
import tempfile
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from src.data_updater import get_data_dir
from src.io_utils import resolve_user_config_path
from src.theme_tokens import (
    adjust_lightness,
    blend_hex,
    contrast_ratio,
    relative_luminance,
    resolve_safe_theme_tokens,
    resolve_safe_theme_tokens_from_colors,
)

DEFAULT_SETTINGS_FILENAME = "user_settings.json"
MIN_OVERLAY_FONT_PX = 10
MAX_OVERLAY_FONT_PX = 24
DEFAULT_OVERLAY_FONT_PX = 13
WINDOW_POS_KEYS = ("riven", "wm", "synergy", "relic")
VALID_COLLAPSE_SECONDS = (0, 3, 5, 10)
VALID_EE_LOG_DELAYS_MS = (600, 1000, 1400)
DEFAULT_EE_LOG_DELAY_MS = 1000
DEFAULT_WORLDSTATE_ALERTS: Dict[str, bool] = {
    "enabled": False,
    "cetus_night": True,
    "potato_invasion": True,
    "forma_alert": True,
    "baro_arrived": True,
}
DEFAULT_MAIN_TAB_ORDER: Tuple[str, ...] = ("settings", "worldstate", "arbitration", "my_orders", "market_price", "resource_wiki", "wishlist", "relic", "manual")
DEFAULT_WORLDSTATE_SUBVIEW_ORDER: Tuple[str, ...] = (
    "overview",
    "fissures",
    "sortie",
    "invasions",
    "nightwave",
    "baro_news",
)
DEFAULT_WORLDSTATE_INVASIONS_SECTION_ORDER: Tuple[str, ...] = (
    "sec_events",
    "sec_invasions",
    "sec_alerts",
)
DEFAULT_WORLDSTATE_NIGHTWAVE_SECTION_ORDER: Tuple[str, ...] = (
    "sec_nightwave",
    "sec_syndicates",
)
DEFAULT_PANEL_WIDTH = 600
DEFAULT_PANEL_HEIGHT = 800
MIN_PANEL_WIDTH = 600
MIN_PANEL_HEIGHT = 480
DEFAULT_MISS_COLLAPSE_COUNT = 4
MIN_MISS_COLLAPSE_COUNT = 2
MAX_MISS_COLLAPSE_COUNT = 20


def clamp_miss_collapse_count(value: Any) -> int:
    try:
        n = int(value)
    except Exception:
        return DEFAULT_MISS_COLLAPSE_COUNT
    return max(MIN_MISS_COLLAPSE_COUNT, min(MAX_MISS_COLLAPSE_COUNT, n))

# Curated Warframe-inspired overlay color palettes + free custom color support
THEME_COLOR_KEYS = ("bg", "border", "accent", "text")
DEFAULT_THEME_PRESET = "paper_brutal"
THEME_PRESET_ORDER = (
    "orokin_void",
    "orokin_prime",
    "corpus_cyber",
    "kuva_crimson",
    "jade_emerald",
    "obsidian_minimal",
    "paper_brutal",
)
THEME_PRESETS: Dict[str, Dict[str, str]] = {
    "orokin_void": {
        "bg": "#120C20",
        "border": "#A876FF",
        "accent": "#FFD166",
        "text": "#EFE4FF",
    },
    "orokin_prime": {
        "bg": "#17140D",
        "border": "#F5C542",
        "accent": "#FFE58F",
        "text": "#FFFBEB",
    },
    "corpus_cyber": {
        "bg": "#0B1726",
        "border": "#38BDF8",
        "accent": "#22D3EE",
        "text": "#E0F2FE",
    },
    "kuva_crimson": {
        "bg": "#1D0B12",
        "border": "#F43F5E",
        "accent": "#FB7185",
        "text": "#FFE4E6",
    },
    "jade_emerald": {
        "bg": "#0A1A16",
        "border": "#34D399",
        "accent": "#6EE7B7",
        "text": "#ECFDF5",
    },
    "obsidian_minimal": {
        "bg": "#111318",
        "border": "#64748B",
        "accent": "#F8FAFC",
        "text": "#F1F5F9",
    },
    "paper_brutal": {
        "bg": "#F7F3EC",
        "border": "#181818",
        "accent": "#D62828",
        "text": "#181818",
    },
}

_HEX_COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")


def normalize_hex_color(value: Any, fallback: str) -> str:
    s = str(value or "").strip()
    if s and not s.startswith("#") and len(s) == 6:
        s = "#" + s
    if _HEX_COLOR_RE.match(s):
        return s.upper()
    return fallback.upper()


def resolve_theme_colors(
    preset: str = DEFAULT_THEME_PRESET,
    custom_colors: Optional[Dict[str, Any]] = None,
) -> Dict[str, str]:
    """Return a clean `{bg, border, accent, text}` hex color dict for a preset or custom override."""
    base = THEME_PRESETS.get(preset) or THEME_PRESETS[DEFAULT_THEME_PRESET]
    if preset != "custom" and not custom_colors:
        return dict(base)
    src = custom_colors if isinstance(custom_colors, dict) else {}
    return {k: normalize_hex_color(src.get(k), base[k]) for k in THEME_COLOR_KEYS}


def is_paper_brutal_theme(
    colors: Optional[Dict[str, Any]] = None,
    preset: Optional[str] = None,
) -> bool:
    """Return True when the active theme is the Neo-Brutalist `paper_brutal` preset."""
    if str(preset or "").strip() == "paper_brutal":
        return True
    if not isinstance(colors, dict):
        return False
    bg = str(colors.get("bg") or "").strip().upper()
    accent = str(colors.get("accent") or "").strip().upper()
    text = str(colors.get("text") or "").strip().upper()
    return bg == "#F7F3EC" and accent == "#D62828" and text == "#181818"


def hex_to_rgba(hex_color: str, alpha: int = 232) -> str:
    """Convert `#RRGGBB` + alpha (0..255) into a Qt stylesheet `rgba(r, g, b, a)` string."""
    h = normalize_hex_color(hex_color, "#120C20")
    r = int(h[1:3], 16)
    g = int(h[3:5], 16)
    b = int(h[5:7], 16)
    a = max(0, min(255, int(alpha)))
    return f"rgba({r}, {g}, {b}, {a})"


def _parse_panel_geometry(value: Any) -> Optional[List[int]]:
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        return None
    try:
        x, y, w, h = (int(round(float(v))) for v in value)
    except Exception:
        return None
    if w < 300 or h < 300 or w > 10000 or h > 10000:
        return None
    return [x, y, max(MIN_PANEL_WIDTH, w), max(MIN_PANEL_HEIGHT, h)]


def normalize_collapse_seconds(value: Any) -> int:
    try:
        sec = int(value)
    except Exception:
        return 5
    return sec if sec in VALID_COLLAPSE_SECONDS else 5


def clamp_overlay_font_size(value: Any) -> int:
    try:
        px = int(round(float(value)))
    except Exception:
        return DEFAULT_OVERLAY_FONT_PX
    return max(MIN_OVERLAY_FONT_PX, min(MAX_OVERLAY_FONT_PX, px))


def scale_ui_font_px(base_px: int, font_px: int, *, min_px: int = 9, max_px: int = 28) -> int:
    """Scale any UI element's pixel size proportionally to the user's global font setting (base 13px)."""
    delta = clamp_overlay_font_size(font_px) - DEFAULT_OVERLAY_FONT_PX
    return max(min_px, min(max_px, int(base_px) + delta))


def _parse_ratio(value: Any) -> Optional[float]:
    if value is None:
        return None
    try:
        f = float(value)
    except Exception:
        return None
    if not (f == f):  # NaN guard
        return None
    return max(0.0, min(1.0, round(f, 5)))


def _parse_pos_pair(value: Any) -> Optional[List[float]]:
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        return None
    rx = _parse_ratio(value[0])
    ry = _parse_ratio(value[1])
    if rx is None or ry is None:
        return None
    return [rx, ry]


def _parse_size_pair(value: Any) -> Optional[List[float]]:
    """Parse persisted `[width_ratio, height_ratio]` (`height_ratio == 0.0` means auto-height)."""
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        return None
    rw = _parse_ratio(value[0])
    rh = _parse_ratio(value[1])
    if rw is None or rh is None or rw < 0.08 or rw > 0.98:
        return None
    if rh > 0.95:
        rh = 0.95
    return [rw, rh]


def _parse_favorite_weapon_stats(value: Any) -> Dict[str, Dict[str, List[str]]]:
    """Sanitize persisted per-weapon user favorite stats `{weapon_key: {positives: [...], negatives: [...]}}`."""
    if not isinstance(value, dict):
        return {}
    cleaned: Dict[str, Dict[str, List[str]]] = {}
    for raw_weapon, entry in value.items():
        w_key = str(raw_weapon or "").strip()
        if not w_key or not isinstance(entry, dict):
            continue
        pos_list: List[str] = []
        seen_pos: set[str] = set()
        for item in entry.get("positives") or []:
            s = str(item or "").strip()
            if s and s not in seen_pos:
                seen_pos.add(s)
                pos_list.append(s)
        neg_list: List[str] = []
        seen_neg: set[str] = set()
        for item in entry.get("negatives") or []:
            s = str(item or "").strip()
            if s and s not in seen_neg:
                seen_neg.add(s)
                neg_list.append(s)
        if pos_list or neg_list:
            cleaned[w_key] = {"positives": pos_list, "negatives": neg_list}
    return cleaned


def _parse_worldstate_mirror_url(value: Any) -> str:
    s = str(value or "").strip()
    if s.startswith(("http://", "https://")) and len(s) <= 300:
        return s
    return ""


def _parse_baro_owned_items(value: Any) -> List[str]:
    """Sanitize persisted Baro Ki'Teer owned item IDs (deduplicated non-empty strings)."""
    if not isinstance(value, (list, tuple, set)):
        return []
    seen: set[str] = set()
    out: List[str] = []
    for raw in value:
        s = str(raw or "").strip()
        if s and s not in seen:
            seen.add(s)
            out.append(s)
    return out


def _parse_worldstate_fissure_filters(value: Any) -> Dict[str, Any]:
    default = {
        "mode": "all",
        "tier": "all",
        "fast_only": False,
        "planets": [],
        "missions": [],
    }
    if not isinstance(value, dict):
        return default
    mode = str(value.get("mode") or "all").strip()
    if mode not in ("all", "normal", "sp", "storm", "tau"):
        mode = "all"
    tier = str(value.get("tier") or "all").strip()
    if tier not in ("all", "Lith", "Meso", "Neo", "Axi", "Requiem", "Omnia"):
        tier = "all"
    fast_only = bool(value.get("fast_only", False))
    planets = list(dict.fromkeys(str(x).strip() for x in (value.get("planets") or []) if str(x).strip()))
    missions = list(dict.fromkeys(str(x).strip() for x in (value.get("missions") or []) if str(x).strip()))
    return {
        "mode": mode,
        "tier": tier,
        "fast_only": fast_only,
        "planets": planets,
        "missions": missions,
    }


def normalize_ee_log_delay_ms(value: Any) -> int:
    try:
        ms = int(round(float(value)))
    except Exception:
        return DEFAULT_EE_LOG_DELAY_MS
    if ms in VALID_EE_LOG_DELAYS_MS:
        return ms
    return max(300, min(3000, ms))


def _parse_worldstate_collapsed_sections(value: Any) -> List[str]:
    if not isinstance(value, (list, tuple, set)):
        return []
    return list(
        dict.fromkeys(
            str(x).strip()
            for x in value
            if str(x).strip() and str(x).strip() != "sec_kuva"
        )
    )


def _parse_worldstate_invasions_section_order(value: Any) -> List[str]:
    """Empty list means automatic smart order (non-empty on top, empty at bottom)."""
    if not isinstance(value, (list, tuple)) or not value:
        return []
    allowed = set(DEFAULT_WORLDSTATE_INVASIONS_SECTION_ORDER)
    valid = [str(x).strip() for x in value if str(x).strip() in allowed]
    if not valid:
        return []
    return normalize_tab_order(valid, DEFAULT_WORLDSTATE_INVASIONS_SECTION_ORDER)


def _parse_worldstate_nightwave_section_order(value: Any) -> List[str]:
    """Empty list means default order (`sec_nightwave`, `sec_syndicates`)."""
    if not isinstance(value, (list, tuple)) or not value:
        return []
    allowed = set(DEFAULT_WORLDSTATE_NIGHTWAVE_SECTION_ORDER)
    valid = [str(x).strip() for x in value if str(x).strip() in allowed]
    if not valid:
        return []
    return normalize_tab_order(valid, DEFAULT_WORLDSTATE_NIGHTWAVE_SECTION_ORDER)


def _parse_worldstate_bounty_syndicate_order(value: Any) -> List[str]:
    """Sanitize persisted open-world/hub syndicate key order (forward-compatible with new hubs)."""
    if not isinstance(value, (list, tuple)):
        return []
    return list(dict.fromkeys(str(x).strip() for x in value if str(x).strip()))


def _parse_fissure_node_list(value: Any) -> List[str]:
    """Sanitize persisted Void Fissure node key lists (deduplicated, order-preserving)."""
    if not isinstance(value, (list, tuple, set)):
        return []
    return list(dict.fromkeys(str(x).strip() for x in value if str(x).strip()))


def _parse_worldstate_alerts(value: Any) -> Dict[str, bool]:
    base = dict(DEFAULT_WORLDSTATE_ALERTS)
    if not isinstance(value, dict):
        return base
    for k in base:
        if k in value:
            base[k] = bool(value[k])
    return base


def normalize_tab_order(value: Any, allowed: Tuple[str, ...]) -> List[str]:
    """Sanitize a persisted tab order list so every allowed key appears exactly once."""
    out: List[str] = []
    seen: set[str] = set()
    allowed_set = set(allowed)
    if isinstance(value, (list, tuple)):
        for item in value:
            key = str(item or "").strip()
            if key in allowed_set and key not in seen:
                out.append(key)
                seen.add(key)
    for key in allowed:
        if key not in seen:
            out.append(key)
            seen.add(key)
    return out


def get_settings_path() -> Path:
    return resolve_user_config_path(DEFAULT_SETTINGS_FILENAME)


@dataclass
class UserSettings:
    """Persisted user preferences, custom global hotkeys, and independent overlay window positions."""

    hotkey_toggle_monitor: str = "F8"
    hotkey_fetch_wm: str = "F9"
    hotkey_hide_overlay: str = "ESC"
    hotkey_open_panel: str = "Ctrl+Alt+D"
    hotkey_snip_price: str = "Alt+X"
    language_mode: str = "auto"  # "auto" | any of 15 SUPPORTED_LANGS
    start_monitoring_on_launch: bool = False
    overlay_pos_x_ratio: Optional[float] = None
    overlay_pos_y_ratio: Optional[float] = None
    riven_pos: Optional[List[float]] = None
    wm_pos: Optional[List[float]] = None
    synergy_pos: Optional[List[float]] = None
    relic_pos: Optional[List[float]] = None
    riven_size: Optional[List[float]] = None
    wm_size: Optional[List[float]] = None
    synergy_size: Optional[List[float]] = None
    relic_size: Optional[List[float]] = None
    overlay_font_size: int = DEFAULT_OVERLAY_FONT_PX
    auto_collapse_seconds: int = 0
    miss_collapse_count: int = DEFAULT_MISS_COLLAPSE_COUNT
    auto_hide_on_focus_loss: bool = True
    audio_cue_enabled: bool = True
    rare_sound_volume: int = 100
    ee_log_relic_auto_enabled: bool = False
    ee_log_capture_delay_ms: int = DEFAULT_EE_LOG_DELAY_MS
    ee_log_custom_path: str = ""
    whisper_popup_enabled: bool = True
    whisper_sound_enabled: bool = True
    custom_whisper_sound_path: str = ""
    whisper_sound_volume: int = 100
    squad_popup_enabled: bool = True
    wm_ign: str = ""
    custom_rare_sound_path: str = ""
    panel_geometry: Optional[List[int]] = None  # [x, y, width, height]
    theme_preset: str = DEFAULT_THEME_PRESET
    theme_colors: Dict[str, str] = field(
        default_factory=lambda: dict(THEME_PRESETS[DEFAULT_THEME_PRESET])
    )
    first_run_guide_shown: bool = False
    tray_minimize_tip_shown: bool = False
    favorite_weapon_stats: Dict[str, Dict[str, List[str]]] = field(default_factory=dict)
    worldstate_mirror_url: str = ""
    worldstate_fissure_filters: Dict[str, Any] = field(
        default_factory=lambda: {
            "mode": "all",
            "tier": "all",
            "fast_only": False,
            "planets": [],
            "missions": [],
        }
    )
    worldstate_collapsed_sections: List[str] = field(default_factory=list)
    worldstate_alerts: Dict[str, bool] = field(default_factory=lambda: dict(DEFAULT_WORLDSTATE_ALERTS))
    main_tab_order: List[str] = field(default_factory=lambda: list(DEFAULT_MAIN_TAB_ORDER))
    worldstate_subview_order: List[str] = field(default_factory=lambda: list(DEFAULT_WORLDSTATE_SUBVIEW_ORDER))
    worldstate_invasions_section_order: List[str] = field(default_factory=list)
    worldstate_nightwave_section_order: List[str] = field(default_factory=list)
    worldstate_bounty_syndicate_order: List[str] = field(default_factory=list)
    fissure_favorite_nodes: List[str] = field(default_factory=list)
    fissure_disliked_nodes: List[str] = field(default_factory=list)
    arbitration_favorite_nodes: List[str] = field(default_factory=list)
    arbitration_fav_popup_enabled: bool = False
    sp_incursion_mission_types: Optional[List[str]] = None
    baro_owned_items: List[str] = field(default_factory=list)
    baro_hide_owned: bool = True
    market_watchlist_splitter_sizes: Optional[List[int]] = None
    last_main_tab_key: str = ""
    last_subview_keys: Dict[str, str] = field(default_factory=dict)
    market_watchlist_collapsed: bool = True
    relic_sort_mode: str = "default"
    relic_status_filter: str = "all"
    relic_tier_filter: str = "all"
    my_orders_side_filter: str = "sell"
    my_orders_sort_key: str = "name"
    my_orders_sort_asc: bool = True
    webhook_enabled: bool = False
    webhook_provider: str = "none"
    webhook_url: str = ""
    webhook_notify_worldstate: bool = True
    webhook_notify_arbitration: bool = True
    webhook_notify_wishlist: bool = False
    webhook_notify_market: bool = False
    webhook_notify_whisper: bool = False

    def __post_init__(self) -> None:
        self.favorite_weapon_stats = _parse_favorite_weapon_stats(self.favorite_weapon_stats)
        self.ee_log_capture_delay_ms = normalize_ee_log_delay_ms(self.ee_log_capture_delay_ms)
        self.ee_log_custom_path = str(self.ee_log_custom_path or "").strip()
        self.wm_ign = str(self.wm_ign or "").strip()
        self.worldstate_mirror_url = _parse_worldstate_mirror_url(self.worldstate_mirror_url)
        self.worldstate_fissure_filters = _parse_worldstate_fissure_filters(self.worldstate_fissure_filters)
        self.worldstate_collapsed_sections = _parse_worldstate_collapsed_sections(self.worldstate_collapsed_sections)
        self.worldstate_alerts = _parse_worldstate_alerts(self.worldstate_alerts)
        self.main_tab_order = normalize_tab_order(self.main_tab_order, DEFAULT_MAIN_TAB_ORDER)
        self.worldstate_subview_order = normalize_tab_order(
            self.worldstate_subview_order, DEFAULT_WORLDSTATE_SUBVIEW_ORDER
        )
        self.worldstate_invasions_section_order = _parse_worldstate_invasions_section_order(
            self.worldstate_invasions_section_order
        )
        self.worldstate_nightwave_section_order = _parse_worldstate_nightwave_section_order(
            self.worldstate_nightwave_section_order
        )
        self.worldstate_bounty_syndicate_order = _parse_worldstate_bounty_syndicate_order(
            self.worldstate_bounty_syndicate_order
        )
        self.fissure_favorite_nodes = _parse_fissure_node_list(self.fissure_favorite_nodes)
        fav_set = set(self.fissure_favorite_nodes)
        self.fissure_disliked_nodes = [
            n for n in _parse_fissure_node_list(self.fissure_disliked_nodes) if n not in fav_set
        ]
        self.arbitration_favorite_nodes = _parse_fissure_node_list(self.arbitration_favorite_nodes)
        self.arbitration_fav_popup_enabled = bool(self.arbitration_fav_popup_enabled)
        if self.sp_incursion_mission_types is not None:
            if isinstance(self.sp_incursion_mission_types, (list, tuple, set)):
                seen_sp: set[str] = set()
                cleaned_sp: List[str] = []
                for x in self.sp_incursion_mission_types:
                    s = str(x or "").strip()
                    if s and s not in seen_sp:
                        seen_sp.add(s)
                        cleaned_sp.append(s)
                self.sp_incursion_mission_types = cleaned_sp
            else:
                self.sp_incursion_mission_types = None
        self.baro_owned_items = _parse_baro_owned_items(self.baro_owned_items)
        self.baro_hide_owned = bool(self.baro_hide_owned)
        if isinstance(self.market_watchlist_splitter_sizes, (list, tuple)) and len(self.market_watchlist_splitter_sizes) == 2:
            try:
                s0, s1 = int(self.market_watchlist_splitter_sizes[0]), int(self.market_watchlist_splitter_sizes[1])
                self.market_watchlist_splitter_sizes = [max(80, s0), max(120, s1)] if (s0 > 0 and s1 > 0) else None
            except Exception:
                self.market_watchlist_splitter_sizes = None
        else:
            self.market_watchlist_splitter_sizes = None
        self.last_main_tab_key = str(self.last_main_tab_key or "").strip()
        if isinstance(self.last_subview_keys, dict):
            self.last_subview_keys = {
                str(k).strip(): str(v).strip()
                for k, v in self.last_subview_keys.items()
                if str(k).strip() and str(v).strip()
            }
        else:
            self.last_subview_keys = {}
        self.market_watchlist_collapsed = bool(self.market_watchlist_collapsed)
        if self.relic_sort_mode not in ("default", "ev_rad", "ev_intact", "ev_gain", "ev_ducats"):
            self.relic_sort_mode = "default"
        if self.relic_status_filter not in ("all", "active", "resurgence", "tau_legends", "railjack", "baro", "vaulted"):
            self.relic_status_filter = "all"
        if self.relic_tier_filter not in ("all", "Lith", "Meso", "Neo", "Axi", "Requiem", "Vanguard"):
            self.relic_tier_filter = "all"
        if self.my_orders_side_filter not in ("sell", "buy", "riven", "lich"):
            self.my_orders_side_filter = "sell"
        if self.my_orders_sort_key not in ("name", "price", "quantity", "diff", "volume_48h"):
            self.my_orders_sort_key = "name"
        self.my_orders_sort_asc = bool(self.my_orders_sort_asc)
        self.webhook_enabled = bool(self.webhook_enabled)
        _wp = str(self.webhook_provider or "none").strip().lower()
        self.webhook_provider = _wp if _wp in ("none", "bark", "ntfy", "serverchan", "pushplus", "custom_json") else "none"
        self.webhook_url = str(self.webhook_url or "").strip()
        self.webhook_notify_worldstate = bool(self.webhook_notify_worldstate)
        self.webhook_notify_arbitration = bool(self.webhook_notify_arbitration)
        self.webhook_notify_wishlist = bool(self.webhook_notify_wishlist)
        self.webhook_notify_market = bool(self.webhook_notify_market)
        self.webhook_notify_whisper = bool(self.webhook_notify_whisper)
        # Keep legacy `overlay_pos_x_ratio`/`overlay_pos_y_ratio` synchronized with `riven_pos`
        if self.riven_pos is None and self.overlay_pos_x_ratio is not None and self.overlay_pos_y_ratio is not None:
            self.riven_pos = [round(float(self.overlay_pos_x_ratio), 5), round(float(self.overlay_pos_y_ratio), 5)]
        elif self.riven_pos is not None and (self.overlay_pos_x_ratio is None or self.overlay_pos_y_ratio is None):
            self.overlay_pos_x_ratio = round(float(self.riven_pos[0]), 5)
            self.overlay_pos_y_ratio = round(float(self.riven_pos[1]), 5)
        if self.theme_preset not in THEME_PRESETS and self.theme_preset != "custom":
            self.theme_preset = DEFAULT_THEME_PRESET
        if self.theme_preset in THEME_PRESETS:
            self.theme_colors = dict(THEME_PRESETS[self.theme_preset])
        else:
            self.theme_colors = resolve_theme_colors(self.theme_preset, self.theme_colors)

    def get_window_pos(self, key: str) -> Tuple[Optional[float], Optional[float]]:
        pair = getattr(self, f"{key}_pos", None)
        if isinstance(pair, (list, tuple)) and len(pair) == 2:
            return float(pair[0]), float(pair[1])
        if key == "riven" and self.overlay_pos_x_ratio is not None and self.overlay_pos_y_ratio is not None:
            return float(self.overlay_pos_x_ratio), float(self.overlay_pos_y_ratio)
        return None, None

    def set_window_pos(self, key: str, rx: Optional[float], ry: Optional[float]) -> None:
        if key not in WINDOW_POS_KEYS:
            return
        if rx is None or ry is None:
            setattr(self, f"{key}_pos", None)
            if key == "riven":
                self.overlay_pos_x_ratio = None
                self.overlay_pos_y_ratio = None
        else:
            cx = max(0.0, min(1.0, round(float(rx), 5)))
            cy = max(0.0, min(1.0, round(float(ry), 5)))
            setattr(self, f"{key}_pos", [cx, cy])
            if key == "riven":
                self.overlay_pos_x_ratio = cx
                self.overlay_pos_y_ratio = cy

    def get_window_size(self, key: str) -> Tuple[Optional[float], Optional[float]]:
        pair = getattr(self, f"{key}_size", None)
        if isinstance(pair, (list, tuple)) and len(pair) == 2:
            return float(pair[0]), float(pair[1])
        return None, None

    def set_window_size(self, key: str, rw: Optional[float], rh: Optional[float]) -> None:
        if key not in WINDOW_POS_KEYS:
            return
        if rw is None:
            setattr(self, f"{key}_size", None)
            return
        cw = max(0.08, min(0.98, round(float(rw), 5)))
        ch = 0.0 if rh is None else max(0.0, min(0.95, round(float(rh), 5)))
        setattr(self, f"{key}_size", [cw, ch])

    def reset_all_positions(self) -> None:
        self.overlay_pos_x_ratio = None
        self.overlay_pos_y_ratio = None
        self.riven_pos = None
        self.wm_pos = None
        self.synergy_pos = None
        self.relic_pos = None
        self.riven_size = None
        self.wm_size = None
        self.synergy_size = None
        self.relic_size = None

    def get_weapon_favorite_stats(self, weapon_name: str) -> Optional[Dict[str, List[str]]]:
        key = (weapon_name or "").strip()
        entry = self.favorite_weapon_stats.get(key)
        if not entry:
            return None
        return {
            "positives": list(entry.get("positives") or []),
            "negatives": list(entry.get("negatives") or []),
        }

    def set_weapon_favorite_stats(
        self,
        weapon_name: str,
        positives: List[str],
        negatives: List[str],
    ) -> None:
        key = (weapon_name or "").strip()
        if not key:
            return
        pos_clean = list(dict.fromkeys(str(s).strip() for s in positives if str(s).strip()))
        neg_clean = list(dict.fromkeys(str(s).strip() for s in negatives if str(s).strip()))
        if not pos_clean and not neg_clean:
            self.favorite_weapon_stats.pop(key, None)
        else:
            self.favorite_weapon_stats[key] = {
                "positives": pos_clean,
                "negatives": neg_clean,
            }

    def remove_weapon_favorite_stats(self, weapon_name: str) -> None:
        key = (weapon_name or "").strip()
        if key:
            self.favorite_weapon_stats.pop(key, None)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: Dict[str, Any]) -> "UserSettings":
        from src.i18n import LANG_MODES

        lang = str(raw.get("language_mode", "auto"))
        if lang not in LANG_MODES:
            lang = "auto"
        rx = _parse_ratio(raw.get("overlay_pos_x_ratio"))
        ry = _parse_ratio(raw.get("overlay_pos_y_ratio"))
        if rx is None or ry is None:
            rx, ry = None, None
        riven_pos = _parse_pos_pair(raw.get("riven_pos"))
        if riven_pos is None and rx is not None and ry is not None:
            riven_pos = [rx, ry]
        elif riven_pos is not None:
            rx, ry = riven_pos[0], riven_pos[1]
        raw_preset = str(raw.get("theme_preset") or DEFAULT_THEME_PRESET).strip()
        if raw_preset not in THEME_PRESETS and raw_preset != "custom":
            raw_preset = DEFAULT_THEME_PRESET
        raw_colors = raw.get("theme_colors")
        resolved_colors = (
            dict(THEME_PRESETS[raw_preset])
            if raw_preset in THEME_PRESETS
            else resolve_theme_colors(raw_preset, raw_colors if isinstance(raw_colors, dict) else None)
        )
        return cls(
            hotkey_toggle_monitor=str(raw.get("hotkey_toggle_monitor") or "F8").strip(),
            hotkey_fetch_wm=str(raw.get("hotkey_fetch_wm") or "F9").strip(),
            hotkey_hide_overlay=str(raw.get("hotkey_hide_overlay") or "ESC").strip(),
            hotkey_open_panel=str(raw.get("hotkey_open_panel") or "Ctrl+Alt+D").strip(),
            hotkey_snip_price=str(raw.get("hotkey_snip_price") or "Alt+X").strip(),
            language_mode=lang,
            start_monitoring_on_launch=bool(raw.get("start_monitoring_on_launch", False)),
            overlay_pos_x_ratio=rx,
            overlay_pos_y_ratio=ry,
            riven_pos=riven_pos,
            wm_pos=_parse_pos_pair(raw.get("wm_pos")),
            synergy_pos=_parse_pos_pair(raw.get("synergy_pos")),
            relic_pos=_parse_pos_pair(raw.get("relic_pos")),
            riven_size=_parse_size_pair(raw.get("riven_size")),
            wm_size=_parse_size_pair(raw.get("wm_size")),
            synergy_size=_parse_size_pair(raw.get("synergy_size")),
            relic_size=_parse_size_pair(raw.get("relic_size")),
            overlay_font_size=clamp_overlay_font_size(
                raw.get("overlay_font_size", DEFAULT_OVERLAY_FONT_PX)
            ),
            auto_collapse_seconds=normalize_collapse_seconds(raw.get("auto_collapse_seconds", 0)),
            miss_collapse_count=clamp_miss_collapse_count(
                raw.get("miss_collapse_count", DEFAULT_MISS_COLLAPSE_COUNT)
            ),
            auto_hide_on_focus_loss=bool(raw.get("auto_hide_on_focus_loss", True)),
            audio_cue_enabled=bool(raw.get("audio_cue_enabled", True)),
            rare_sound_volume=max(0, min(100, int(raw.get("rare_sound_volume", 100)))) if isinstance(raw.get("rare_sound_volume", 100), (int, float)) else 100,
            ee_log_relic_auto_enabled=bool(raw.get("ee_log_relic_auto_enabled", False)),
            ee_log_capture_delay_ms=normalize_ee_log_delay_ms(
                raw.get("ee_log_capture_delay_ms", DEFAULT_EE_LOG_DELAY_MS)
            ),
            ee_log_custom_path=str(raw.get("ee_log_custom_path") or "").strip(),
            whisper_popup_enabled=bool(raw.get("whisper_popup_enabled", True)),
            whisper_sound_enabled=bool(raw.get("whisper_sound_enabled", True)),
            custom_whisper_sound_path=str(raw.get("custom_whisper_sound_path") or "").strip(),
            whisper_sound_volume=max(0, min(100, int(raw.get("whisper_sound_volume", 100)))) if isinstance(raw.get("whisper_sound_volume", 100), (int, float)) else 100,
            squad_popup_enabled=bool(raw.get("squad_popup_enabled", True)),
            wm_ign=str(raw.get("wm_ign") or "").strip(),
            custom_rare_sound_path=str(raw.get("custom_rare_sound_path") or "").strip(),
            panel_geometry=_parse_panel_geometry(raw.get("panel_geometry")),
            theme_preset=raw_preset,
            theme_colors=resolved_colors,
            first_run_guide_shown=bool(raw.get("first_run_guide_shown", False)),
            tray_minimize_tip_shown=bool(raw.get("tray_minimize_tip_shown", False)),
            favorite_weapon_stats=_parse_favorite_weapon_stats(raw.get("favorite_weapon_stats")),
            worldstate_mirror_url=_parse_worldstate_mirror_url(raw.get("worldstate_mirror_url")),
            worldstate_fissure_filters=_parse_worldstate_fissure_filters(raw.get("worldstate_fissure_filters")),
            worldstate_collapsed_sections=_parse_worldstate_collapsed_sections(
                raw.get("worldstate_collapsed_sections")
            ),
            worldstate_alerts=_parse_worldstate_alerts(raw.get("worldstate_alerts")),
            main_tab_order=normalize_tab_order(raw.get("main_tab_order"), DEFAULT_MAIN_TAB_ORDER),
            worldstate_subview_order=normalize_tab_order(
                raw.get("worldstate_subview_order"), DEFAULT_WORLDSTATE_SUBVIEW_ORDER
            ),
            worldstate_invasions_section_order=_parse_worldstate_invasions_section_order(
                raw.get("worldstate_invasions_section_order")
            ),
            worldstate_nightwave_section_order=_parse_worldstate_nightwave_section_order(
                raw.get("worldstate_nightwave_section_order")
            ),
            worldstate_bounty_syndicate_order=_parse_worldstate_bounty_syndicate_order(
                raw.get("worldstate_bounty_syndicate_order")
            ),
            fissure_favorite_nodes=_parse_fissure_node_list(raw.get("fissure_favorite_nodes")),
            fissure_disliked_nodes=_parse_fissure_node_list(raw.get("fissure_disliked_nodes")),
            arbitration_favorite_nodes=_parse_fissure_node_list(raw.get("arbitration_favorite_nodes")),
            arbitration_fav_popup_enabled=bool(raw.get("arbitration_fav_popup_enabled", False)),
            sp_incursion_mission_types=(
                [str(x).strip() for x in raw["sp_incursion_mission_types"] if str(x).strip()]
                if isinstance(raw.get("sp_incursion_mission_types"), list)
                else None
            ),
            baro_owned_items=_parse_baro_owned_items(raw.get("baro_owned_items")),
            baro_hide_owned=bool(raw.get("baro_hide_owned", True)),
            market_watchlist_splitter_sizes=raw.get("market_watchlist_splitter_sizes"),
            last_main_tab_key=str(raw.get("last_main_tab_key", "") or "").strip(),
            last_subview_keys=(
                dict(raw.get("last_subview_keys"))
                if isinstance(raw.get("last_subview_keys"), dict)
                else {}
            ),
            market_watchlist_collapsed=bool(raw.get("market_watchlist_collapsed", True)),
            relic_sort_mode=str(raw.get("relic_sort_mode", "default") or "default"),
            relic_status_filter=str(raw.get("relic_status_filter", "all") or "all"),
            relic_tier_filter=str(raw.get("relic_tier_filter", "all") or "all"),
            my_orders_side_filter=str(raw.get("my_orders_side_filter", "sell") or "sell"),
            my_orders_sort_key=str(raw.get("my_orders_sort_key", "name") or "name"),
            my_orders_sort_asc=bool(raw.get("my_orders_sort_asc", True)),
            webhook_enabled=bool(raw.get("webhook_enabled", False)),
            webhook_provider=str(raw.get("webhook_provider", "none") or "none"),
            webhook_url=str(raw.get("webhook_url", "") or "").strip(),
            webhook_notify_worldstate=bool(raw.get("webhook_notify_worldstate", True)),
            webhook_notify_arbitration=bool(raw.get("webhook_notify_arbitration", True)),
            webhook_notify_wishlist=bool(raw.get("webhook_notify_wishlist", False)),
            webhook_notify_market=bool(raw.get("webhook_notify_market", False)),
            webhook_notify_whisper=bool(raw.get("webhook_notify_whisper", False)),
        )


def load_user_settings(path: Optional[str | Path] = None) -> UserSettings:
    target = Path(path) if path else get_settings_path()
    if not target.is_file():
        return UserSettings()
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("settings root is not a JSON object")
        return UserSettings.from_dict(data)
    except Exception:
        # Preserve corrupted settings as `.corrupt.bak` before falling back to safe defaults!
        try:
            bak = target.with_name(target.name + ".corrupt.bak")
            bak.write_bytes(target.read_bytes())
        except Exception:
            pass
    return UserSettings()


def save_user_settings(settings: UserSettings, path: Optional[str | Path] = None) -> Path:
    target = Path(path) if path else get_settings_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(settings.to_dict(), ensure_ascii=False, indent=2) + "\n"
    tmp_name = ""
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=str(target.parent), suffix=".tmp", delete=False
        ) as fh:
            tmp_name = fh.name
            fh.write(payload)
            fh.flush()
            try:
                os.fsync(fh.fileno())
            except OSError:
                pass
        last_err: Optional[OSError] = None
        for attempt in range(4):
            try:
                os.replace(tmp_name, str(target))
                tmp_name = ""
                last_err = None
                break
            except PermissionError as exc:
                last_err = exc
                time.sleep(0.03 * (attempt + 1))
        if last_err is not None:
            raise last_err
    finally:
        if tmp_name:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
    return target


def update_ui_habit_fields(path: Optional[str | Path] = None, **kwargs: Any) -> None:
    """Best-effort atomic patch of lightweight UI habit fields in `user_settings.json`."""
    try:
        s = load_user_settings(path=path)
        changed = False
        for k, v in kwargs.items():
            if k == "subview_pair" and isinstance(v, tuple) and len(v) == 2:
                scope, sv = str(v[0]).strip(), str(v[1]).strip()
                if scope and sv and s.last_subview_keys.get(scope) != sv:
                    s.last_subview_keys[scope] = sv
                    changed = True
            elif hasattr(s, k) and getattr(s, k) != v:
                setattr(s, k, v)
                changed = True
        if changed:
            save_user_settings(s, path=path)
    except Exception:
        pass


def build_themed_menu_qss(
    theme_colors: Optional[Dict[str, str]] = None,
    font_px: int = 12,
) -> str:
    """Build consistent 5-state QMenu QSS (dark/light adaptive, explicit item text color).

    Explicitly sets `color` and `background-color: transparent` on `QMenu::item` so
    Windows Qt6 native styles never render invisible black-on-dark menu text.
    """
    colors = theme_colors or resolve_theme_colors(DEFAULT_THEME_PRESET)
    tokens = resolve_safe_theme_tokens_from_colors(colors)
    bg = tokens["bg"]
    accent = tokens["accent"]
    text = tokens["text"]
    is_light = tokens["is_light"]
    is_brutal = tokens["is_paper_brutal"]

    def _hex_to_rgb(h: str, fallback: Tuple[int, int, int] = (18, 12, 32)) -> Tuple[int, int, int]:
        s = str(h or "").strip().lstrip("#")
        if len(s) == 3:
            s = "".join(ch * 2 for ch in s)
        if len(s) != 6:
            return fallback
        try:
            return int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)
        except ValueError:
            return fallback

    ar, ag, ab = _hex_to_rgb(accent, (168, 118, 255))
    tr, tg, tb = _hex_to_rgb(text, (243, 236, 255))

    menu_bg = tokens["bg_card"] if is_brutal else tokens["bg_elevated"]
    menu_border = "#181818" if is_brutal else tokens["border_card"]
    sep_color = "rgba(0, 0, 0, 0.10)" if is_light else "rgba(255, 255, 255, 0.10)"
    hover_bg = f"rgba({ar}, {ag}, {ab}, 0.22)"
    pressed_bg = f"rgba({ar}, {ag}, {ab}, 0.34)"
    disabled_fg = f"rgba({tr}, {tg}, {tb}, 0.40)"
    fpx = max(10, min(22, int(font_px or 12)))
    menu_rad = "2px" if is_brutal else "8px"

    return (
        f"QMenu {{"
        f" background-color: {menu_bg}; color: {text};"
        f" border: {'2px' if is_brutal else '1px'} solid {menu_border}; border-radius: {menu_rad};"
        f" padding: 4px; font-size: {fpx}px;"
        f" }}"
        f"QMenu::item {{"
        f" color: {text}; background-color: transparent;"
        f" padding: 6px 14px; border-radius: 4px;"
        f" }}"
        f"QMenu::item:selected {{"
        f" background-color: {hover_bg}; color: {text};"
        f" }}"
        f"QMenu::item:pressed {{"
        f" background-color: {pressed_bg}; color: {text};"
        f" }}"
        f"QMenu::item:disabled {{"
        f" color: {disabled_fg}; background-color: transparent;"
        f" }}"
        f"QMenu::separator {{"
        f" height: 1px; background-color: {sep_color}; margin: 4px 8px;"
        f" }}"
    )


def resolve_inverted_tooltip_colors(
    theme_colors: Optional[Dict[str, str]] = None,
) -> Tuple[str, str, str, str]:
    """Return `(bg_hex, fg_hex, border_hex, radius_css)` for an adaptive background-inverted QToolTip.

    Light backgrounds get a crisp dark tooltip with light text; dark backgrounds get a crisp
    light tooltip with dark text so tooltips always stand out cleanly from the underlying surface.
    """
    colors = theme_colors or resolve_theme_colors(DEFAULT_THEME_PRESET)
    tokens = resolve_safe_theme_tokens_from_colors(colors)
    is_light = bool(tokens["is_light"])
    is_brutal = bool(tokens["is_paper_brutal"])
    if is_light:
        tt_bg = "#181818" if is_brutal else "#1E293B"
        tt_fg = "#F9FAFB"
        tt_bd = "#181818" if is_brutal else "#334155"
    else:
        tt_bg = "#F8FAFC"
        tt_fg = "#111827"
        tt_bd = "#CBD5E1"
    tt_rad = "2px" if is_brutal else "6px"
    return tt_bg, tt_fg, tt_bd, tt_rad


def build_themed_tooltip_qss(
    theme_colors: Optional[Dict[str, str]] = None,
    font_px: int = 11,
) -> str:
    """Build adaptive background-inverted QToolTip QSS that overrides parent QLabel transparency."""
    tt_bg, tt_fg, tt_bd, tt_rad = resolve_inverted_tooltip_colors(theme_colors)
    fpx = max(10, min(20, int(font_px or 11)))
    return (
        f"QToolTip {{\n"
        f"    background-color: {tt_bg};\n"
        f"    color: {tt_fg};\n"
        f"    border: 1px solid {tt_bd};\n"
        f"    border-radius: {tt_rad};\n"
        f"    padding: 4px 8px;\n"
        f"    font-size: {fpx}px;\n"
        f"}}"
    )
