"""Local Warframe trade whisper translator & read-only Warframe.market anti-tamper price verifier.

Strict Design Guarantees:
  - Zero authentication / zero tokens: uses ONLY public read-only Warframe.market endpoints.
  - Local dictionary first: resolves English item names to official Simplified Chinese names
    in <1ms from bundled `data/wm_items_dict.json` (plus fallbacks to `prime_prices.json`,
    `optimizer_catalog.json`, and `weapons_riven.json`).
  - Rate-limit safe: enforces <= 3 req/s globally, caches user orders in memory (TTL 4 min),
    handles HTTP 429 & network timeouts silently without ever blocking the GUI thread.
"""

from __future__ import annotations

import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from src.data_updater import get_data_dir
from src.wm_rate_limit import (
    DEFAULT_WM_429_COOLDOWN_SEC,
    DEFAULT_WM_RATE_LIMIT_INTERVAL_SEC,
    WM_GLOBAL_RATE_LIMITER,
    WM_USER_AGENT,
    WMRateLimiter,
    build_wm_headers,
)

WM_V2_USER_ORDERS_URL = "https://api.warframe.market/v2/orders/user/{slug}"
WM_V1_USER_ORDERS_URL = "https://api.warframe.market/v1/profile/{slug}/orders"
WM_V1_USER_AUCTIONS_URL = "https://api.warframe.market/v1/profile/{slug}/auctions"
WM_V2_ITEM_ORDERS_URL = "https://api.warframe.market/v2/orders/item/{slug}"
WM_V1_ITEM_ORDERS_URL = "https://api.warframe.market/v1/items/{slug}/orders"
WM_V1_ITEM_STATS_URL = "https://api.warframe.market/v1/items/{slug}/statistics"
WM_ITEM_WEB_URL = "https://warframe.market/items/{slug}"
WM_AUCTION_WEB_URL = "https://warframe.market/auction/{auction_id}"
WM_AUCTION_CREATE_WEB_URL = "https://warframe.market/auctions/create"
DEFAULT_ORDER_CACHE_TTL_SEC = 240.0       # 4 minutes memory cache for user orders
DEFAULT_MARKET_CACHE_TTL_SEC = 720.0      # 12 minutes memory cache for item Top-10 market prices
DEFAULT_STATS_48H_CACHE_TTL_SEC = 6 * 3600.0  # 6 hours local disk+memory cache for 48h closed volume
DEFAULT_STATS_48H_CACHE_FILENAME = "wm_48h_volume_cache.json"
DEFAULT_MIN_REFRESH_GAP_SEC = 10.0        # Prevent burst re-fetches within 10s
DEFAULT_RATE_LIMIT_INTERVAL_SEC = DEFAULT_WM_RATE_LIMIT_INTERVAL_SEC  # >= 400ms (<= 2.5 req/s)
DEFAULT_429_COOLDOWN_SEC = DEFAULT_WM_429_COOLDOWN_SEC
DEFAULT_HTTP_TIMEOUT_SEC = 8

_PLATFORM_GLYPH_RE = re.compile(r"[\ue000-\uf8ff]+")

# Standard Warframe.market whisper templates (EN + ZH variants, with optional rank/qty/suffix)
_WM_EN_TRADE_RE = re.compile(
    r"(?:Hi!?\s*)?I\s+want\s+to\s+(?P<dir>buy|sell)\s*:\s*"
    r"(?:[\"\u201c\u201d\[]\s*(?P<item_q>[^\"\u201c\u201d\[\]\r\n]+?)\s*[\"\u201c\u201d\]]|(?P<item_u>[^\r\n]+?))"
    r"\s+for\s+(?P<price>\d{1,6})\s*(?:platinum|plat|p)\b"
    r"(?:\s*(?:x|\*)\s*(?P<qty>\d{1,3}))?",
    re.IGNORECASE,
)

_WM_ZH_TRADE_RE = re.compile(
    r"(?:你好[!！]?\s*)?我想(?P<dir>购买|出售|买|卖)\s*[:：]\s*"
    r"(?:[\"\u201c\u201d\[【]\s*(?P<item_q>[^\"\u201c\u201d\[\]【】\r\n]+?)\s*[\"\u201c\u201d\]】]|(?P<item_u>[^\r\n]+?))"
    r"\s*(?:价格为|出价|为)?\s*(?P<price>\d{1,6})\s*(?:白金|p|platinum)\b",
    re.IGNORECASE,
)

_ITEM_RANK_PAREN_RE = re.compile(
    r"\s*\(\s*(?:rank|r|等级)\s*(?P<rank>\d{1,2})\s*\)\s*$",
    re.IGNORECASE,
)
_ITEM_SUBTYPE_PAREN_RE = re.compile(
    r"\s*\(\s*(?P<subtext>intact|exceptional|flawless|radiant|blueprint|crafted|unranked|max(?:ed)?)\s*\)\s*$",
    re.IGNORECASE,
)

# Local high-frequency Warframe trade slang dictionary (ordered longest/most-specific first)
TRADE_SLANG_RULES: Tuple[Tuple[re.Pattern[str], str, str], ...] = (
    (re.compile(r"\bcan\s+(?:u|you)\s+inv(?:ite)?\b", re.IGNORECASE), "can u inv", "请求组队邀请"),
    (re.compile(r"\b(?:plz|pls|please)\s+inv(?:ite)?\b", re.IGNORECASE), "pls inv", "请求组队邀请"),
    (re.compile(r"\binv\s+me\b", re.IGNORECASE), "inv me", "请求组队邀请"),
    (re.compile(r"\binv(?:ite)?\b", re.IGNORECASE), "inv", "请求组队邀请"),
    (re.compile(r"\bon\s+my\s+way\b", re.IGNORECASE), "on my way", "正在路上"),
    (re.compile(r"\bomw\b", re.IGNORECASE), "omw", "正在路上"),
    (re.compile(r"\b(?:1\s*min|one\s+min|1m)\b", re.IGNORECASE), "1m", "稍等片刻"),
    (re.compile(r"\b(?:1\s*sec|one\s+sec|1s|sec|moment|brb)\b", re.IGNORECASE), "sec", "稍等片刻"),
    (re.compile(r"\b(?:squad|party)\s+full\b", re.IGNORECASE), "full", "队伍已满"),
    (re.compile(r"\bfull\b", re.IGNORECASE), "full", "队伍已满"),
    (re.compile(r"\b(?:tyvm|tysm|thank\s+you|thanks|thx|ty)\b", re.IGNORECASE), "ty", "谢谢"),
    (re.compile(r"\bwts\b", re.IGNORECASE), "wts", "出售"),
    (re.compile(r"\bwtb\b", re.IGNORECASE), "wtb", "求购"),
    (re.compile(r"\bwtt\b", re.IGNORECASE), "wtt", "交换"),
    (re.compile(r"\bin\s+(?:a\s+)?mission\b", re.IGNORECASE), "in mission", "任务中"),
    (re.compile(r"\bsold\b", re.IGNORECASE), "sold", "已售出"),
    (re.compile(r"\b(?:sorry|sry)\b", re.IGNORECASE), "sry", "抱歉"),
)


def _norm_lookup_key(text: str) -> str:
    """Normalize an English/Chinese item name into a compact case-insensitive lookup key."""
    return re.sub(r"[\s·•\-_'’:：()（）\[\]【】]+", "", (text or "").strip().lower())


def derive_wm_item_slug(name_en: str) -> str:
    """Best-effort conversion from an English item name to a WM `url_name` / `slug`."""
    cleaned = (name_en or "").strip().lower()
    cleaned = cleaned.replace("&", "and")
    cleaned = re.sub(r"['’`]", "", cleaned)
    cleaned = re.sub(r"[^a-z0-9]+", "_", cleaned)
    return cleaned.strip("_")


def normalize_wm_user_slug(ign: str) -> str:
    """Convert a Warframe IGN into a safe Warframe.market user slug."""
    cleaned = _PLATFORM_GLYPH_RE.sub("", str(ign or "")).strip()
    if not cleaned:
        return ""
    # Strip trailing platform discriminator like `#123` if user pasted cross-play suffix
    cleaned = re.sub(r"#\d+$", "", cleaned).strip()
    return re.sub(r"\s+", "_", cleaned).lower()


@dataclass(frozen=True)
class WMItemEntry:
    """One tradable Warframe item entry in the local ZH/EN dictionary."""

    item_id: str
    slug: str
    en_name: str
    zh_name: str
    max_rank: Optional[int] = None
    thumb: str = ""
    icon_category: str = ""


@dataclass
class ParsedTradeWhisper:
    """Structured result parsed from an incoming Warframe trade whisper."""

    direction: str                  # "buy" (other wants to buy -> match our sell) | "sell" (other wants to sell -> match our buy)
    item_name_raw: str
    item_name_en: str
    item_name_zh: str
    item_slug: str
    item_id: str
    offer_platinum: int
    requested_rank: Optional[int] = None
    requested_subtype: str = ""
    quantity: int = 1
    slang_notes: List[Tuple[str, str]] = field(default_factory=list)
    raw_message: str = ""

    @property
    def expected_my_order_type(self) -> str:
        """Return which of OUR WM order types matches the counterparty's whisper."""
        return "sell" if self.direction == "buy" else "buy"


@dataclass(frozen=True)
class WMUserOrder:
    """One active public Warframe.market order belonging to the local player."""

    order_id: str
    order_type: str                 # "sell" | "buy"
    platinum: int
    quantity: int
    visible: bool
    item_id: str = ""
    item_slug: str = ""
    mod_rank: Optional[int] = None
    subtype: str = ""


@dataclass(frozen=True)
class WMAuctionAttribute:
    """One Riven attribute returned by WM `/v1/profile/{ign}/auctions`."""

    url_name: str
    value: float
    positive: bool


@dataclass(frozen=True)
class WMUserAuction:
    """One public Warframe.market auction belonging to the local player (Riven / Lich / Sister / Coda)."""

    auction_id: str
    item_type: str                  # "riven" | "lich" | "sister" | "coda"
    visible: bool
    closed: bool
    starting_price: int
    buyout_price: Optional[int] = None
    top_bid: Optional[int] = None
    is_direct_sell: bool = False
    weapon_url_name: str = ""
    note: str = ""
    # Riven-specific fields
    riven_name: str = ""
    attributes: Tuple[WMAuctionAttribute, ...] = ()
    re_rolls: Optional[int] = None
    mastery_level: Optional[int] = None
    mod_rank: Optional[int] = None
    polarity: str = ""
    # Lich / Sister / Coda fields
    element: str = ""
    damage: Optional[int] = None
    having_ephemera: bool = False
    ephemera_slug: str = ""
    quirk: str = ""
    adversary_name: str = ""

    @property
    def category(self) -> str:
        """Return `'riven'` for Riven auctions, `'lich'` for Lich/Sister/Coda auctions."""
        return "riven" if self.item_type == "riven" else "lich"

    @property
    def effective_price(self) -> int:
        """Primary sorting price: buyout if set, else starting price."""
        if self.buyout_price is not None and self.buyout_price > 0:
            return int(self.buyout_price)
        return max(0, int(self.starting_price))


# Official Lich / Sister / Coda element, polarity, and ephemera localization tables
WM_ELEMENT_DISPLAY: Dict[str, Tuple[str, str]] = {
    "impact": ("冲击", "Impact"),
    "heat": ("火焰", "Heat"),
    "cold": ("冰冻", "Cold"),
    "electricity": ("电击", "Electricity"),
    "electric": ("电击", "Electricity"),
    "toxin": ("毒素", "Toxin"),
    "magnetic": ("磁力", "Magnetic"),
    "radiation": ("辐射", "Radiation"),
}

WM_POLARITY_DISPLAY: Dict[str, Tuple[str, str]] = {
    "madurai": ("Madurai (V)", "Madurai (V)"),
    "vazarin": ("Vazarin (D)", "Vazarin (D)"),
    "naramon": ("Naramon (—)", "Naramon (-)"),
    "zenurik": ("Zenurik (=)", "Zenurik (=)"),
}

WM_LICH_EPHEMERA_BY_ELEMENT: Dict[str, Tuple[str, str]] = {
    "impact": ("复仇冲击波幻纹", "Vengeful Shockwave Ephemera"),
    "heat": ("复仇烈焰幻纹", "Vengeful Flame Ephemera"),
    "cold": ("复仇寒流幻纹", "Vengeful Chill Ephemera"),
    "electricity": ("复仇电荷幻纹", "Vengeful Charge Ephemera"),
    "electric": ("复仇电荷幻纹", "Vengeful Charge Ephemera"),
    "toxin": ("复仇毒素幻纹", "Vengeful Toxin Ephemera"),
    "magnetic": ("复仇吸引幻纹", "Vengeful Pull Ephemera"),
    "radiation": ("复仇欺谋幻纹", "Vengeful Trickster Ephemera"),
}

WM_SISTER_EPHEMERA_BY_ELEMENT: Dict[str, Tuple[str, str]] = {
    "impact": ("秘击幻纹", "Kyruna Ephemera"),
    "heat": ("辉耀幻纹", "Zarina Ephemera"),
    "cold": ("傲骨幻纹", "Gloriana Ephemera"),
    "electricity": ("先知幻纹", "Sybillina Ephemera"),
    "electric": ("先知幻纹", "Sybillina Ephemera"),
    "toxin": ("毒谋幻纹", "Lucretia Ephemera"),
    "magnetic": ("磁吸幻纹", "Solena Ephemera"),
    "radiation": ("睿哲幻纹", "Hypatia Ephemera"),
}

WM_CODA_EPHEMERA_BY_SLUG: Dict[str, Tuple[str, str]] = {
    "tail_feather": ("尾羽幻纹", "Tail Feather Ephemera"),
    "heart_throb": ("心动幻纹", "Heart-Throb Ephemera"),
    "lovestruck": ("情迷幻纹", "Lovestruck Ephemera"),
    "pins_and_needles": ("如坐针毡幻纹", "Pins and Needles Ephemera"),
    "lullaby": ("摇篮曲幻纹", "Lullaby Ephemera"),
    "soul_eye": ("灵魂之眼幻纹", "Soul Eye Ephemera"),
    "hype_drop": ("狂热空投幻纹", "Hype Drop Ephemera"),
    "embracer": ("拥抱者幻纹", "Embracer Ephemera"),
}

_RIVEN_ATTR_META_LOCK = threading.Lock()
_RIVEN_ATTR_META_CACHE: Optional[Dict[str, Tuple[str, str, str]]] = None


def _load_riven_attr_meta_table() -> Dict[str, Tuple[str, str, str]]:
    """Lazy-load `slug -> (zh_name, en_name, unit_suffix)` from bundled `data/riven_attributes.json`."""
    global _RIVEN_ATTR_META_CACHE
    with _RIVEN_ATTR_META_LOCK:
        if _RIVEN_ATTR_META_CACHE is not None:
            return _RIVEN_ATTR_META_CACHE
        table: Dict[str, Tuple[str, str, str]] = {}
        attr_path = get_data_dir() / "riven_attributes.json"
        if attr_path.is_file():
            try:
                raw = json.loads(attr_path.read_text(encoding="utf-8"))
                attrs = raw.get("attributes") if isinstance(raw, dict) else None
                if isinstance(attrs, dict):
                    for slug_k, meta in attrs.items():
                        if not isinstance(meta, dict):
                            continue
                        slug = str(meta.get("slug") or slug_k or "").strip().lower()
                        if not slug:
                            continue
                        zh = str(meta.get("zh_name") or meta.get("wfm_zh_name") or "").strip()
                        en = str(meta.get("en_name") or slug.replace("_", " ").title()).strip()
                        unit_raw = str(meta.get("unit") or "").strip().lower()
                        unit = "%" if unit_raw == "percent" else ("s" if unit_raw == "seconds" else "")
                        table[slug] = (zh or en, en, unit)
            except Exception:
                pass
        _RIVEN_ATTR_META_CACHE = table
        return table


def resolve_riven_attr_display(url_name: str) -> Tuple[str, str, str]:
    """Resolve a WM Riven attribute `url_name` into `(zh_name, en_name, unit_suffix)`."""
    slug = str(url_name or "").strip().lower()
    if not slug:
        return "", "", ""
    table = _load_riven_attr_meta_table()
    hit = table.get(slug)
    if hit is not None:
        return hit
    fallback_en = slug.replace("_", " ").replace(" / ", " / ").title()
    return fallback_en, fallback_en, "%"


def resolve_element_display(element: str) -> Tuple[str, str]:
    """Return `(zh_name, en_name)` for a Lich/Sister/Coda progenitor element."""
    key = str(element or "").strip().lower()
    if not key:
        return "", ""
    hit = WM_ELEMENT_DISPLAY.get(key)
    if hit is not None:
        return hit
    title = key.replace("_", " ").title()
    return title, title


def resolve_polarity_display(polarity: str) -> Tuple[str, str]:
    """Return `(zh_label, en_label)` for a Riven polarity string."""
    key = str(polarity or "").strip().lower()
    if not key:
        return "-", "-"
    hit = WM_POLARITY_DISPLAY.get(key)
    if hit is not None:
        return hit
    title = key.title()
    return title, title


def resolve_lich_ephemera_name(
    item_type: str,
    element: str,
    ephemera_slug: str = "",
) -> Tuple[str, str]:
    """Resolve `(zh_name, en_name)` for a Lich / Sister / Coda ephemera."""
    itype = str(item_type or "").strip().lower()
    elem = str(element or "").strip().lower()
    eslug = str(ephemera_slug or "").strip().lower()
    if eslug:
        # Strip trailing `_ephemera` if present
        base_slug = eslug[:-9] if eslug.endswith("_ephemera") else eslug
        if base_slug in WM_CODA_EPHEMERA_BY_SLUG:
            return WM_CODA_EPHEMERA_BY_SLUG[base_slug]
        for mapping in (WM_LICH_EPHEMERA_BY_ELEMENT, WM_SISTER_EPHEMERA_BY_ELEMENT):
            for zh_n, en_n in mapping.values():
                if derive_wm_item_slug(en_n) == eslug or derive_wm_item_slug(en_n).startswith(base_slug + "_"):
                    return zh_n, en_n
        pretty = eslug.replace("_", " ").title()
        return pretty, pretty
    if itype == "lich" and elem in WM_LICH_EPHEMERA_BY_ELEMENT:
        return WM_LICH_EPHEMERA_BY_ELEMENT[elem]
    if itype == "sister" and elem in WM_SISTER_EPHEMERA_BY_ELEMENT:
        return WM_SISTER_EPHEMERA_BY_ELEMENT[elem]
    return "携带幻纹", "Ephemera"


def parse_wm_user_auctions_payload(
    payload: Any,
    *,
    include_hidden: bool = True,
    include_closed: bool = False,
) -> List[WMUserAuction]:
    """Parse WM v1 `/v1/profile/{ign}/auctions` JSON into structured `WMUserAuction` objects."""
    if not isinstance(payload, dict):
        return []
    raw_list = None
    inner = payload.get("payload")
    if isinstance(inner, dict) and isinstance(inner.get("auctions"), list):
        raw_list = inner["auctions"]
    elif isinstance(payload.get("auctions"), list):
        raw_list = payload["auctions"]
    elif isinstance(payload.get("data"), list):
        raw_list = payload["data"]
    if not isinstance(raw_list, list):
        return []

    def _opt_int(val: Any) -> Optional[int]:
        if val is None or isinstance(val, bool):
            return None
        try:
            return int(round(float(val)))
        except (TypeError, ValueError):
            return None

    out: List[WMUserAuction] = []
    for row in raw_list:
        if not isinstance(row, dict):
            continue
        item = row.get("item")
        if not isinstance(item, dict):
            continue
        itype = str(item.get("type") or "").strip().lower()
        if itype not in ("riven", "lich", "sister", "coda"):
            continue
        visible = bool(row.get("visible", True))
        if not include_hidden and not visible:
            continue
        closed = bool(row.get("closed", False))
        if not include_closed and closed:
            continue

        aid = str(row.get("id") or "").strip()
        start_p = max(0, _opt_int(row.get("starting_price")) or 0)
        buyout_p = _opt_int(row.get("buyout_price"))
        if buyout_p is not None and buyout_p <= 0:
            buyout_p = None
        top_bid = _opt_int(row.get("top_bid"))
        if top_bid is not None and top_bid <= 0:
            top_bid = None
        is_direct = bool(row.get("is_direct_sell", False))
        weapon_slug = str(item.get("weapon_url_name") or "").strip().lower()
        note = str(row.get("note_raw") or row.get("note") or "").strip()

        if itype == "riven":
            attrs: List[WMAuctionAttribute] = []
            raw_attrs = item.get("attributes")
            if isinstance(raw_attrs, list):
                for a in raw_attrs:
                    if not isinstance(a, dict):
                        continue
                    aname = str(a.get("url_name") or "").strip().lower()
                    if not aname:
                        continue
                    raw_val = a.get("value")
                    try:
                        fval = float(raw_val)
                    except (TypeError, ValueError):
                        continue
                    pos = bool(a.get("positive", fval >= 0))
                    attrs.append(WMAuctionAttribute(url_name=aname, value=fval, positive=pos))
            out.append(
                WMUserAuction(
                    auction_id=aid,
                    item_type="riven",
                    visible=visible,
                    closed=closed,
                    starting_price=start_p,
                    buyout_price=buyout_p,
                    top_bid=top_bid,
                    is_direct_sell=is_direct,
                    weapon_url_name=weapon_slug,
                    note=note,
                    riven_name=str(item.get("name") or "").strip(),
                    attributes=tuple(attrs),
                    re_rolls=_opt_int(item.get("re_rolls")),
                    mastery_level=_opt_int(item.get("mastery_level")),
                    mod_rank=_opt_int(item.get("mod_rank")),
                    polarity=str(item.get("polarity") or "").strip().lower(),
                )
            )
        else:
            elem = str(item.get("element") or "").strip().lower()
            dmg = _opt_int(item.get("damage"))
            ephem_raw = item.get("ephemera")
            ephem_slug = str(ephem_raw or "").strip().lower() if isinstance(ephem_raw, str) else ""
            has_ephem = bool(item.get("having_ephemera", False)) or bool(ephem_slug)
            quirk = str(item.get("quirk") or "").strip()
            adv_name = str(item.get("name") or "").strip()
            out.append(
                WMUserAuction(
                    auction_id=aid,
                    item_type=itype,
                    visible=visible,
                    closed=closed,
                    starting_price=start_p,
                    buyout_price=buyout_p,
                    top_bid=top_bid,
                    is_direct_sell=is_direct,
                    weapon_url_name=weapon_slug,
                    note=note,
                    element=elem,
                    damage=dmg,
                    having_ephemera=has_ephem,
                    ephemera_slug=ephem_slug,
                    quirk=quirk,
                    adversary_name=adv_name,
                )
            )
    return out


def format_auction_trade_text(
    auction: WMUserAuction,
    *,
    weapon_en: str,
    weapon_zh: str,
    lang: str = "zh_CN",
) -> str:
    """Format a clean copyable trade string for a Riven or Lich/Sister/Coda auction."""
    use_zh = lang in ("zh_CN", "zh_TW")
    price_part = ""
    if auction.is_direct_sell or (auction.buyout_price is not None and auction.buyout_price == auction.starting_price):
        p = auction.buyout_price or auction.starting_price
        price_part = f"{p}p" if p > 0 else ""
    elif auction.buyout_price is not None and auction.starting_price > 0:
        price_part = (
            f"起拍 {auction.starting_price}p / 一口价 {auction.buyout_price}p"
            if use_zh
            else f"Start {auction.starting_price}p / BO {auction.buyout_price}p"
        )
    elif auction.starting_price > 0:
        price_part = f"起拍 {auction.starting_price}p" if use_zh else f"Start {auction.starting_price}p"

    if auction.item_type == "riven":
        w_label = weapon_zh if (use_zh and weapon_zh) else (weapon_en or auction.weapon_url_name)
        suffix = auction.riven_name.strip().title() if auction.riven_name else ""
        title = f"[{w_label} {suffix}]" if suffix else f"[{w_label}]"
        stat_chunks: List[str] = []
        for a in auction.attributes:
            zh_n, en_n, unit = resolve_riven_attr_display(a.url_name)
            label = zh_n if use_zh else en_n
            val_abs = abs(a.value)
            val_str = f"{int(round(val_abs))}" if abs(val_abs - round(val_abs)) < 0.05 else f"{val_abs:.1f}"
            sign = "+" if a.positive else "-"
            stat_chunks.append(f"{sign}{val_str}{unit} {label}")
        meta: List[str] = []
        if auction.re_rolls is not None:
            meta.append(f"{auction.re_rolls}洗" if use_zh else f"{auction.re_rolls}r")
        if auction.mastery_level is not None:
            meta.append(f"MR{auction.mastery_level}")
        prefix = "WTS" if not use_zh else "出紫卡"
        parts = [prefix, title]
        if stat_chunks:
            parts.append(" | ".join(stat_chunks))
        if meta:
            parts.append("(" + " ".join(meta) + ")")
        if price_part:
            parts.append(price_part)
        return " ".join(parts)

    # Lich / Sister / Coda
    type_tag = {
        "lich": ("赤毒玄骸", "Kuva Lich"),
        "sister": ("帕尔沃斯的姐妹", "Sister of Parvos"),
        "coda": ("1999 终幕体", "Technocyte Coda"),
    }.get(auction.item_type, ("玄骸", "Adversary"))[0 if use_zh else 1]
    w_label = (
        (weapon_zh if (use_zh and weapon_zh) else weapon_en)
        or auction.adversary_name
        or auction.weapon_url_name
        or type_tag
    )
    parts = ["出" if use_zh else "WTS", f"[{w_label}]"]
    elem_zh, elem_en = resolve_element_display(auction.element)
    elem_txt = elem_zh if use_zh else elem_en
    if auction.damage is not None and elem_txt:
        parts.append(f"{auction.damage}% {elem_txt}")
    elif auction.damage is not None:
        parts.append(f"{auction.damage}%")
    elif elem_txt:
        parts.append(elem_txt)
    if auction.having_ephemera:
        eph_zh, eph_en = resolve_lich_ephemera_name(auction.item_type, auction.element, auction.ephemera_slug)
        parts.append(f"带{eph_zh}" if use_zh else f"+ {eph_en}")
    if price_part:
        parts.append(price_part)
    return " ".join(parts)


@dataclass
class PriceCheckResult:
    """Anti-tamper comparison result between incoming whisper price and player's WM order."""

    status: str                     # "match" | "mismatch" | "favorable" | "no_order" | "no_ign" | "loading" | "rate_limited" | "error"
    offer_platinum: int
    listed_platinum: Optional[int] = None
    diff_platinum: int = 0          # offer - listed
    summary_zh: str = ""
    summary_en: str = ""
    rank_reference_zh: str = ""
    rank_reference_en: str = ""
    from_cache: bool = False


class LocalItemDictionary:
    """Zero-latency local EN<->ZH Warframe item dictionary backed by bundled JSON databases."""

    def __init__(self, data_dir: Optional[str | Path] = None) -> None:
        self._data_dir = Path(data_dir) if data_dir else get_data_dir()
        self._lock = threading.RLock()
        self._by_norm_en: Dict[str, WMItemEntry] = {}
        self._by_norm_zh: Dict[str, WMItemEntry] = {}
        self._by_slug: Dict[str, WMItemEntry] = {}
        self._by_id: Dict[str, WMItemEntry] = {}
        self._loaded: bool = False

    @property
    def item_count(self) -> int:
        self._ensure_loaded()
        return len(self._by_slug)

    def _register(self, entry: WMItemEntry, *, overwrite: bool = False) -> None:
        if not entry.slug and not entry.en_name:
            return
        slug = entry.slug or derive_wm_item_slug(entry.en_name)
        norm_entry = WMItemEntry(
            item_id=entry.item_id,
            slug=slug,
            en_name=entry.en_name,
            zh_name=entry.zh_name,
            max_rank=entry.max_rank,
            thumb=entry.thumb,
            icon_category=entry.icon_category,
        )
        if slug and (overwrite or slug not in self._by_slug):
            self._by_slug[slug] = norm_entry
        if norm_entry.item_id and (overwrite or norm_entry.item_id not in self._by_id):
            self._by_id[norm_entry.item_id] = norm_entry
        if norm_entry.en_name:
            k_en = _norm_lookup_key(norm_entry.en_name)
            if k_en and (overwrite or k_en not in self._by_norm_en):
                self._by_norm_en[k_en] = norm_entry
        if norm_entry.zh_name:
            k_zh = _norm_lookup_key(norm_entry.zh_name)
            if k_zh and (overwrite or k_zh not in self._by_norm_zh):
                self._by_norm_zh[k_zh] = norm_entry

    def reload(self) -> int:
        """Load & merge local item dictionaries (non-fatal if any file is absent)."""
        with self._lock:
            self._by_norm_en.clear()
            self._by_norm_zh.clear()
            self._by_slug.clear()
            self._by_id.clear()
            self._loaded = True

            from src.data_updater import resolve_data_file

            # 1. Primary: full Warframe.market v2 items dictionary (~3,893 tradable items)
            wm_dict_path = resolve_data_file("wm_items_dict.json", runtime_dir=self._data_dir)
            if wm_dict_path is not None and wm_dict_path.is_file():
                try:
                    raw = json.loads(wm_dict_path.read_text(encoding="utf-8"))
                    for row in raw.get("items") or []:
                        if isinstance(row, list) and len(row) >= 4:
                            mr_raw = row[4] if len(row) >= 5 else None
                            mr_val = (
                                int(mr_raw)
                                if isinstance(mr_raw, (int, float))
                                and not isinstance(mr_raw, bool)
                                and int(mr_raw) > 0
                                else None
                            )
                            thumb_val = str(row[5] or "").strip().lstrip("/") if len(row) >= 6 else ""
                            cat_val = str(row[6] or "").strip().lower() if len(row) >= 7 else ""
                            self._register(
                                WMItemEntry(
                                    item_id=str(row[0] or "").strip(),
                                    slug=str(row[1] or "").strip().lower(),
                                    en_name=str(row[2] or "").strip(),
                                    zh_name=str(row[3] or "").strip(),
                                    max_rank=mr_val,
                                    thumb=thumb_val,
                                    icon_category=cat_val,
                                ),
                                overwrite=True,
                            )
                        elif isinstance(row, dict):
                            mr_raw = row.get("max_rank") if "max_rank" in row else row.get("maxRank")
                            mr_val = (
                                int(mr_raw)
                                if isinstance(mr_raw, (int, float))
                                and not isinstance(mr_raw, bool)
                                and int(mr_raw) > 0
                                else None
                            )
                            thumb_val = str(row.get("thumb") or "").strip().lstrip("/")
                            cat_val = str(row.get("icon_category") or "").strip().lower()
                            self._register(
                                WMItemEntry(
                                    item_id=str(row.get("id") or row.get("item_id") or "").strip(),
                                    slug=str(row.get("slug") or "").strip().lower(),
                                    en_name=str(row.get("en") or row.get("en_name") or "").strip(),
                                    zh_name=str(row.get("zh") or row.get("zh_name") or "").strip(),
                                    max_rank=mr_val,
                                    thumb=thumb_val,
                                    icon_category=cat_val,
                                ),
                                overwrite=True,
                            )
                except Exception:
                    pass

            # 2. Fallback/supplement: `prime_prices.json` (runtime override first)
            prime_path = resolve_data_file("prime_prices.json", runtime_dir=self._data_dir)
            if prime_path is not None and prime_path.is_file():
                try:
                    raw = json.loads(prime_path.read_text(encoding="utf-8"))
                    for it in raw.get("items") or []:
                        if not isinstance(it, dict):
                            continue
                        self._register(
                            WMItemEntry(
                                item_id=str(it.get("item_id") or "").strip(),
                                slug=str(it.get("slug") or "").strip().lower(),
                                en_name=str(it.get("en_name") or "").strip(),
                                zh_name=str(it.get("zh_name") or "").strip(),
                                thumb=str(it.get("thumb") or "").strip().lstrip("/"),
                            ),
                            overwrite=False,
                        )
                except Exception:
                    pass

            # 3. Fallback/supplement: bundled `optimizer_catalog.json` (Mods / Arcanes / Weapons)
            opt_path = self._data_dir / "optimizer_catalog.json"
            if opt_path.is_file():
                try:
                    raw = json.loads(opt_path.read_text(encoding="utf-8"))
                    for section in ("mods", "arcanes"):
                        bucket = raw.get(section)
                        if isinstance(bucket, dict):
                            for entries in bucket.values():
                                if not isinstance(entries, list):
                                    continue
                                for it in entries:
                                    if not isinstance(it, dict):
                                        continue
                                    en = str(it.get("name_en") or "").strip()
                                    zh = str(it.get("name_zh") or "").strip()
                                    if en and zh:
                                        self._register(
                                            WMItemEntry(
                                                item_id="",
                                                slug=derive_wm_item_slug(en),
                                                en_name=en,
                                                zh_name=zh,
                                            ),
                                            overwrite=False,
                                        )
                    weapons = raw.get("weapons")
                    if isinstance(weapons, dict):
                        for it in weapons.values():
                            if not isinstance(it, dict):
                                continue
                            en = str(it.get("name_en") or "").strip()
                            zh = str(it.get("name_zh") or "").strip()
                            if en and zh:
                                self._register(
                                    WMItemEntry(
                                        item_id="",
                                        slug=derive_wm_item_slug(en),
                                        en_name=en,
                                        zh_name=zh,
                                    ),
                                    overwrite=False,
                                )
                except Exception:
                    pass

            # 4. Fallback/supplement: bundled `weapons_riven.json`
            riven_path = self._data_dir / "weapons_riven.json"
            if riven_path.is_file():
                try:
                    raw = json.loads(riven_path.read_text(encoding="utf-8"))
                    weapons = raw.get("weapons")
                    if isinstance(weapons, dict):
                        for zh_k, meta in weapons.items():
                            if not isinstance(meta, dict):
                                continue
                            en = str(meta.get("en_name") or "").strip()
                            zh = str(zh_k or "").strip()
                            if en and zh:
                                self._register(
                                    WMItemEntry(
                                        item_id="",
                                        slug=derive_wm_item_slug(en),
                                        en_name=en,
                                        zh_name=zh,
                                    ),
                                    overwrite=False,
                                )
                except Exception:
                    pass

            return len(self._by_slug)

    def _ensure_loaded(self) -> None:
        if not self._loaded:
            self.reload()

    def hydrate_for_tests(self, entries: Sequence[WMItemEntry]) -> None:
        """Load entries directly into memory (used by unit tests)."""
        with self._lock:
            self._by_norm_en.clear()
            self._by_norm_zh.clear()
            self._by_slug.clear()
            self._by_id.clear()
            self._loaded = True
            for e in entries:
                self._register(e, overwrite=True)

    def lookup_by_id(self, item_id: str) -> Optional[WMItemEntry]:
        self._ensure_loaded()
        key = str(item_id or "").strip()
        if not key:
            return None
        with self._lock:
            return self._by_id.get(key)

    def lookup_by_slug(self, slug: str) -> Optional[WMItemEntry]:
        self._ensure_loaded()
        key = str(slug or "").strip().lower()
        if not key:
            return None
        with self._lock:
            return self._by_slug.get(key)

    def lookup_by_name(self, name: str) -> Optional[WMItemEntry]:
        """Lookup item by English name, Chinese name, or WM slug (<1ms)."""
        self._ensure_loaded()
        cleaned = (name or "").strip()
        if not cleaned:
            return None
        nk = _norm_lookup_key(cleaned)
        slug_cand = derive_wm_item_slug(cleaned)
        with self._lock:
            hit = (
                self._by_norm_en.get(nk)
                or self._by_norm_zh.get(nk)
                or self._by_slug.get(slug_cand)
            )
            if hit is not None:
                return hit
            # Handle common WM blueprint/set suffix variants (e.g. "Wisp Prime Chassis Blueprint")
            if cleaned.lower().endswith(" blueprint"):
                base = cleaned[: -len(" blueprint")].strip()
                hit = self._by_norm_en.get(_norm_lookup_key(base)) or self._by_slug.get(derive_wm_item_slug(base))
                if hit is not None:
                    return hit
            if cleaned.lower().endswith(" set"):
                base = cleaned[: -len(" set")].strip()
                base_hit = self._by_norm_en.get(_norm_lookup_key(base))
                if base_hit is not None:
                    return WMItemEntry(
                        item_id="",
                        slug=derive_wm_item_slug(cleaned),
                        en_name=cleaned,
                        zh_name=f"{base_hit.zh_name} 套装",
                    )
        return None

    def all_entries(self) -> List[WMItemEntry]:
        """Return all unique item entries registered in the dictionary."""
        self._ensure_loaded()
        with self._lock:
            return list(self._by_slug.values())

    def search_items(self, query: str, *, limit: int = 30) -> List[WMItemEntry]:
        """Fuzzy/substring search across Chinese name, English name, and WM slug."""
        self._ensure_loaded()
        q_raw = str(query or "").strip().lower()
        if not q_raw:
            return []
        q_norm = _norm_lookup_key(q_raw)
        lim = max(1, int(limit))
        scored: List[Tuple[int, int, str, WMItemEntry]] = []
        with self._lock:
            entries = list(self._by_slug.values())
        for e in entries:
            zh_l = e.zh_name.lower()
            en_l = e.en_name.lower()
            sl_l = e.slug.lower()
            if zh_l == q_raw or en_l == q_raw or sl_l == q_raw:
                rank = 0
            elif zh_l.startswith(q_raw) or en_l.startswith(q_raw) or sl_l.startswith(q_raw):
                rank = 1
            elif q_raw in zh_l or q_raw in en_l or q_raw in sl_l:
                rank = 2
            elif q_norm and (
                q_norm in _norm_lookup_key(e.zh_name)
                or q_norm in _norm_lookup_key(e.en_name)
            ):
                rank = 3
            else:
                continue
            scored.append((rank, len(e.en_name), en_l, e))
        scored.sort(key=lambda x: (x[0], x[1], x[2]))
        return [x[3] for x in scored[:lim]]


def _extract_prime_part_labels(family_prefix: str, entry: WMItemEntry) -> Tuple[int, str, str]:
    """Return `(sort_order, zh_label, en_label)` for one item inside a Prime family."""
    slug = entry.slug.lower()
    suffix = slug[len(family_prefix) :] if slug.startswith(family_prefix) else slug
    if suffix == "set" or suffix.endswith("_set"):
        return 0, "整套", "Set"
    if suffix == "blueprint":
        return 1, "总图", "Blueprint"

    # Derive clean part name in English
    en_name = entry.en_name.strip()
    en_low = en_name.lower()
    p_idx = en_low.find(" prime ")
    en_part = en_name[p_idx + len(" prime ") :].strip() if p_idx >= 0 else suffix.replace("_", " ").title()
    if en_part.lower().endswith(" blueprint") and en_part.lower() != "blueprint":
        en_part = en_part[: -len(" blueprint")].strip()

    # Derive clean part name in Chinese
    zh_name = entry.zh_name.strip()
    zh_p_idx = zh_name.lower().find(" prime ")
    if zh_p_idx >= 0:
        zh_part = zh_name[zh_p_idx + len(" prime ") :].strip()
    else:
        zh_part = zh_name
    if zh_part.endswith(" 蓝图") and zh_part != "蓝图":
        zh_part = zh_part[: -len(" 蓝图")].strip()
    elif zh_part.endswith("蓝图") and len(zh_part) > 2:
        zh_part = zh_part[:-2].strip()
    if not zh_part:
        zh_part = en_part

    return 2, zh_part, en_part


def find_prime_related_items(
    item_or_slug: WMItemEntry | str,
    dictionary: Optional[LocalItemDictionary] = None,
) -> List[Tuple[str, str, WMItemEntry]]:
    """Find Prime set + all parts belonging to the same Prime family.

    Returns ordered list of `(zh_label, en_label, WMItemEntry)` if >= 2 items exist,
    otherwise an empty list.
    """
    d = dictionary if dictionary is not None else LOCAL_ITEM_DICT
    slug = (
        item_or_slug.slug.lower()
        if isinstance(item_or_slug, WMItemEntry)
        else str(item_or_slug or "").strip().lower()
    )
    if not slug or "_prime_" not in slug:
        return []
    idx = slug.find("_prime_")
    family_prefix = slug[: idx + len("_prime_")]
    if not family_prefix or family_prefix.startswith("primed_"):
        return []

    matches: List[Tuple[int, str, str, WMItemEntry]] = []
    for entry in d.all_entries():
        es = entry.slug.lower()
        if not es.startswith(family_prefix):
            continue
        order, zh_lbl, en_lbl = _extract_prime_part_labels(family_prefix, entry)
        matches.append((order, zh_lbl, en_lbl, entry))

    if len(matches) < 2:
        return []
    matches.sort(key=lambda x: (x[0], x[3].slug))
    return [(zh_lbl, en_lbl, entry) for _ord, zh_lbl, en_lbl, entry in matches]


def translate_trade_slang(message: str) -> List[Tuple[str, str]]:
    """Detect high-frequency English Warframe trade slang and return ordered `(token, zh_meaning)` pairs."""
    text = (message or "").strip()
    if not text:
        return []
    found: List[Tuple[str, str]] = []
    seen_meanings: set[str] = set()
    for pat, label, zh_meaning in TRADE_SLANG_RULES:
        if zh_meaning in seen_meanings:
            continue
        if pat.search(text):
            seen_meanings.add(zh_meaning)
            found.append((label, zh_meaning))
    return found


def _extract_item_modifiers(raw_item: str) -> Tuple[str, Optional[int], str]:
    """Strip trailing `(rank N)` or `(Radiant)` modifiers from a WM item string."""
    item = (raw_item or "").strip()
    rank: Optional[int] = None
    subtype = ""

    for _ in range(2):
        m_rank = _ITEM_RANK_PAREN_RE.search(item)
        if m_rank:
            try:
                rank = int(m_rank.group("rank"))
            except ValueError:
                rank = None
            item = item[: m_rank.start()].strip()
            continue
        m_sub = _ITEM_SUBTYPE_PAREN_RE.search(item)
        if m_sub:
            sub = m_sub.group("subtext").strip().lower()
            if sub == "unranked":
                rank = 0
            elif sub in ("intact", "exceptional", "flawless", "radiant", "blueprint", "crafted"):
                subtype = sub
            item = item[: m_sub.start()].strip()
            continue
        break

    return item, rank, subtype


def parse_trade_whisper(
    message: str,
    dictionary: Optional[LocalItemDictionary] = None,
) -> Optional[ParsedTradeWhisper]:
    """Parse a Warframe.market whisper template and translate item name via local dictionary."""
    raw = (message or "").strip()
    if not raw:
        return None

    m = _WM_EN_TRADE_RE.search(raw)
    is_zh_tpl = False
    if m is None:
        m = _WM_ZH_TRADE_RE.search(raw)
        is_zh_tpl = m is not None
    if m is None:
        return None

    raw_dir = (m.group("dir") or "").strip().lower()
    if raw_dir in ("buy", "购买", "买"):
        direction = "buy"
    elif raw_dir in ("sell", "出售", "卖"):
        direction = "sell"
    else:
        return None

    raw_item = (m.group("item_q") or m.group("item_u") or "").strip().strip("\"'[]【】“”")
    if not raw_item:
        return None

    try:
        price = int(m.group("price"))
    except (TypeError, ValueError):
        return None
    if price <= 0:
        return None

    qty = 1
    if not is_zh_tpl:
        raw_qty = m.groupdict().get("qty")
        if raw_qty:
            try:
                qty = max(1, int(raw_qty))
            except ValueError:
                qty = 1

    clean_item, req_rank, req_subtype = _extract_item_modifiers(raw_item)
    dict_obj = dictionary if dictionary is not None else LOCAL_ITEM_DICT
    entry = dict_obj.lookup_by_name(clean_item)

    if entry is not None:
        en_name = entry.en_name or clean_item
        zh_name = entry.zh_name or ""
        item_slug = entry.slug or derive_wm_item_slug(en_name)
        item_id = entry.item_id
    else:
        en_name = clean_item
        zh_name = ""
        item_slug = derive_wm_item_slug(clean_item)
        item_id = ""

    # Scan only text outside the matched WM template for extra player slang (e.g. "omw", "inv")
    remainder = (raw[: m.start()] + " " + raw[m.end() :]).strip()
    remainder = re.sub(r"\(\s*warframe\.market\s*\)", "", remainder, flags=re.IGNORECASE).strip()
    slang = translate_trade_slang(remainder)

    return ParsedTradeWhisper(
        direction=direction,
        item_name_raw=raw_item,
        item_name_en=en_name,
        item_name_zh=zh_name,
        item_slug=item_slug,
        item_id=item_id,
        offer_platinum=price,
        requested_rank=req_rank,
        requested_subtype=req_subtype,
        quantity=qty,
        slang_notes=slang,
        raw_message=raw,
    )


def parse_wm_user_orders_payload(
    payload: Any,
    *,
    dictionary: Optional[LocalItemDictionary] = None,
    include_hidden: bool = False,
) -> List[WMUserOrder]:
    """Parse either WM v2 `/v2/orders/user/{slug}` or v1 `/v1/profile/{slug}/orders` JSON payload."""
    if not isinstance(payload, dict):
        return []
    dict_obj = dictionary if dictionary is not None else LOCAL_ITEM_DICT
    out: List[WMUserOrder] = []

    # Format 1: WM v2 `{ "data": [ { "id", "type", "platinum", "quantity", "visible", "itemId", "rank"? } ] }`
    v2_rows = payload.get("data")
    if isinstance(v2_rows, list):
        for row in v2_rows:
            if not isinstance(row, dict):
                continue
            visible = bool(row.get("visible", True))
            if not visible and not include_hidden:
                continue
            otype = str(row.get("type") or "").strip().lower()
            if otype not in ("sell", "buy"):
                continue
            raw_plat = row.get("platinum")
            if not isinstance(raw_plat, (int, float)) or raw_plat <= 0:
                continue
            iid = str(row.get("itemId") or "").strip()
            slug = str(row.get("itemSlug") or "").strip().lower()
            if not slug and iid:
                entry = dict_obj.lookup_by_id(iid)
                if entry is not None:
                    slug = entry.slug
            raw_rank = row.get("rank")
            rank_int = int(raw_rank) if isinstance(raw_rank, (int, float)) and not isinstance(raw_rank, bool) else None
            qty_raw = row.get("quantity", 1)
            qty_int = int(qty_raw) if isinstance(qty_raw, (int, float)) else 1
            out.append(
                WMUserOrder(
                    order_id=str(row.get("id") or ""),
                    order_type=otype,
                    platinum=int(round(raw_plat)),
                    quantity=max(1, qty_int),
                    visible=visible,
                    item_id=iid,
                    item_slug=slug,
                    mod_rank=rank_int,
                    subtype=str(row.get("subtype") or "").strip().lower(),
                )
            )
        return out

    # Format 2: WM v1 `{ "payload": { "sell_orders": [...], "buy_orders": [...] } }`
    v1_payload = payload.get("payload")
    if isinstance(v1_payload, dict):
        for list_key, fallback_type in (("sell_orders", "sell"), ("buy_orders", "buy")):
            rows = v1_payload.get(list_key)
            if not isinstance(rows, list):
                continue
            for row in rows:
                if not isinstance(row, dict):
                    continue
                visible = bool(row.get("visible", True))
                if not visible and not include_hidden:
                    continue
                otype = str(row.get("order_type") or fallback_type).strip().lower()
                if otype not in ("sell", "buy"):
                    continue
                raw_plat = row.get("platinum")
                if not isinstance(raw_plat, (int, float)) or raw_plat <= 0:
                    continue
                item_obj = row.get("item") if isinstance(row.get("item"), dict) else {}
                slug = str(item_obj.get("url_name") or "").strip().lower()
                iid = str(item_obj.get("id") or "").strip()
                if not iid and slug:
                    entry = dict_obj.lookup_by_slug(slug)
                    if entry is not None:
                        iid = entry.item_id
                raw_rank = row.get("mod_rank")
                rank_int = (
                    int(raw_rank)
                    if isinstance(raw_rank, (int, float)) and not isinstance(raw_rank, bool)
                    else None
                )
                qty_raw = row.get("quantity", 1)
                qty_int = int(qty_raw) if isinstance(qty_raw, (int, float)) else 1
                out.append(
                    WMUserOrder(
                        order_id=str(row.get("id") or ""),
                        order_type=otype,
                        platinum=int(round(raw_plat)),
                        quantity=max(1, qty_int),
                        visible=visible,
                        item_id=iid,
                        item_slug=slug,
                        mod_rank=rank_int,
                        subtype=str(row.get("subtype") or "").strip().lower(),
                    )
                )
    return out


def _format_rank_references(orders: Sequence[WMUserOrder]) -> Tuple[str, str]:
    """Build compact multi-rank reference lines when player has orders at multiple ranks/prices."""
    ranked = [o for o in orders if o.mod_rank is not None]
    unique_pairs = sorted(
        {(o.mod_rank, o.platinum) for o in orders},
        key=lambda p: (-1 if p[0] is None else p[0], p[1]),
    )
    if len(unique_pairs) <= 1 and not ranked:
        return "", ""
    if len(unique_pairs) <= 1:
        r_val, p_val = unique_pairs[0]
        if r_val is None:
            return "", ""
        return f"挂单等级：R{r_val} ({p_val}p)", f"Listed rank: R{r_val} ({p_val}p)"

    zh_parts: List[str] = []
    en_parts: List[str] = []
    for r_val, p_val in unique_pairs[:5]:
        if r_val is None:
            zh_parts.append(f"默认 {p_val}p")
            en_parts.append(f"Base {p_val}p")
        else:
            zh_parts.append(f"R{r_val}: {p_val}p")
            en_parts.append(f"R{r_val}: {p_val}p")
    return (
        "不同等级挂单参考：" + " · ".join(zh_parts),
        "Your listed ranks: " + " · ".join(en_parts),
    )


def verify_trade_offer(
    trade: ParsedTradeWhisper,
    orders: Sequence[WMUserOrder],
    *,
    from_cache: bool = False,
) -> PriceCheckResult:
    """Compare incoming whisper offer against the player's active public WM orders."""
    wanted_type = trade.expected_my_order_type  # "sell" when buyer wants to buy, "buy" when seller wants to sell
    offer = int(trade.offer_platinum)

    # Filter matching visible orders by item_id or item_slug
    matched: List[WMUserOrder] = []
    for o in orders:
        if not o.visible or o.order_type != wanted_type:
            continue
        id_hit = bool(trade.item_id and o.item_id and o.item_id == trade.item_id)
        slug_hit = bool(trade.item_slug and o.item_slug and o.item_slug == trade.item_slug)
        if id_hit or slug_hit:
            matched.append(o)

    if not matched:
        return PriceCheckResult(
            status="no_order",
            offer_platinum=offer,
            summary_zh="⚠️ 未找到该物品有效挂单",
            summary_en="⚠️ No active WM order found for this item",
            from_cache=from_cache,
        )

    rank_ref_zh, rank_ref_en = _format_rank_references(matched)

    # Prefer orders matching requested rank / subtype if specified in whisper
    candidates = list(matched)
    if trade.requested_rank is not None:
        rank_hits = [o for o in candidates if o.mod_rank == trade.requested_rank]
        if rank_hits:
            candidates = rank_hits
    if trade.requested_subtype:
        sub_hits = [o for o in candidates if o.subtype == trade.requested_subtype]
        if sub_hits:
            candidates = sub_hits

    # Exact match check against any candidate order
    exact_hit = next((o for o in candidates if o.platinum == offer), None)
    if exact_hit is not None:
        rank_tag = f"R{exact_hit.mod_rank} " if exact_hit.mod_rank is not None else ""
        return PriceCheckResult(
            status="match",
            offer_platinum=offer,
            listed_platinum=exact_hit.platinum,
            diff_platinum=0,
            summary_zh=f"✓ 价格一致 ({rank_tag}{exact_hit.platinum}p)",
            summary_en=f"✓ Price matches ({rank_tag}{exact_hit.platinum}p)",
            rank_reference_zh=rank_ref_zh if len(matched) > 1 else "",
            rank_reference_en=rank_ref_en if len(matched) > 1 else "",
            from_cache=from_cache,
        )

    # Otherwise compare against our baseline order price
    if wanted_type == "sell":
        # Buyer wants to buy our listed item -> baseline is our lowest matching sell price
        baseline = min(candidates, key=lambda o: o.platinum)
        diff = offer - baseline.platinum
        if diff < 0:
            short = abs(diff)
            return PriceCheckResult(
                status="mismatch",
                offer_platinum=offer,
                listed_platinum=baseline.platinum,
                diff_platinum=diff,
                summary_zh=f"⚠️ 疑似改价！对方出价 {offer}p，你的挂单为 {baseline.platinum}p（少 {short}p）",
                summary_en=f"⚠️ Price altered! Offered {offer}p vs your {baseline.platinum}p (-{short}p)",
                rank_reference_zh=rank_ref_zh,
                rank_reference_en=rank_ref_en,
                from_cache=from_cache,
            )
        return PriceCheckResult(
            status="favorable",
            offer_platinum=offer,
            listed_platinum=baseline.platinum,
            diff_platinum=diff,
            summary_zh=f"✓ 高于挂单价！对方出价 {offer}p，挂单 {baseline.platinum}p（多 {diff}p）",
            summary_en=f"✓ Above listed price! {offer}p vs {baseline.platinum}p (+{diff}p)",
            rank_reference_zh=rank_ref_zh,
            rank_reference_en=rank_ref_en,
            from_cache=from_cache,
        )
    else:
        # Seller wants to sell to our WTB order -> baseline is our highest matching buy price
        baseline = max(candidates, key=lambda o: o.platinum)
        diff = offer - baseline.platinum
        if diff > 0:
            return PriceCheckResult(
                status="mismatch",
                offer_platinum=offer,
                listed_platinum=baseline.platinum,
                diff_platinum=diff,
                summary_zh=f"⚠️ 疑似改价！对方要价 {offer}p，你的求购为 {baseline.platinum}p（多 {diff}p）",
                summary_en=f"⚠️ Price altered! Asking {offer}p vs your WTB {baseline.platinum}p (+{diff}p)",
                rank_reference_zh=rank_ref_zh,
                rank_reference_en=rank_ref_en,
                from_cache=from_cache,
            )
        saved = abs(diff)
        return PriceCheckResult(
            status="favorable",
            offer_platinum=offer,
            listed_platinum=baseline.platinum,
            diff_platinum=diff,
            summary_zh=f"✓ 低于求购价！对方要价 {offer}p，求购 {baseline.platinum}p（省 {saved}p）",
            summary_en=f"✓ Below WTB price! {offer}p vs {baseline.platinum}p (-{saved}p)",
            rank_reference_zh=rank_ref_zh,
            rank_reference_en=rank_ref_en,
            from_cache=from_cache,
        )


def _default_wm_http_get_json(url: str, timeout: int) -> Tuple[int, Any]:
    req = urllib.request.Request(
        url,
        headers=build_wm_headers(language="en", platform="pc"),
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            code = int(getattr(resp, "status", 200) or 200)
            body = resp.read().decode("utf-8", errors="replace")
            return code, json.loads(body)
    except urllib.error.HTTPError as exc:
        return int(exc.code), None


def is_meaningful_subtype(subtype: str) -> bool:
    """Return True if an order subtype has real distinguishing value (filters out 'regular')."""
    cleaned = str(subtype or "").strip().lower()
    if not cleaned:
        return False
    if cleaned == "regular":
        return False
    return True


def extract_48h_stats_from_statistics(
    payload: Any,
) -> Tuple[Optional[int], Optional[float], Dict[int, Tuple[int, Optional[float]]], bool]:
    """Extract 48h closed volume & volume-weighted avg price from WM v1 `/statistics` payload.

    Returns `(total_volume_or_None, total_avg_price_or_None, by_rank_dict, has_mod_rank_field)`
    where `by_rank_dict[rank] = (rank_volume, rank_avg_price_or_None)`.
    """
    if not isinstance(payload, dict):
        return None, None, {}, False
    inner = payload.get("payload")
    if not isinstance(inner, dict):
        return None, None, {}, False
    closed = inner.get("statistics_closed")
    if not isinstance(closed, dict):
        return None, None, {}, False
    rows = closed.get("48hours")
    if not isinstance(rows, list):
        return None, None, {}, False

    total_vol = 0
    total_weighted_sum = 0.0
    total_weighted_vol = 0
    # rank -> [vol, weighted_sum, weighted_vol]
    rank_acc: Dict[int, List[float]] = {}
    has_rank_field = False

    for row in rows:
        if not isinstance(row, dict):
            continue
        raw_vol = row.get("volume", 0)
        try:
            vol = max(0, int(round(float(raw_vol))))
        except (TypeError, ValueError):
            vol = 0
        raw_price = row.get("wa_price")
        if raw_price is None:
            raw_price = row.get("avg_price")
        if raw_price is None:
            raw_price = row.get("median")
        price_val: Optional[float] = None
        if isinstance(raw_price, (int, float)) and not isinstance(raw_price, bool) and float(raw_price) > 0:
            price_val = float(raw_price)

        total_vol += vol
        if vol > 0 and price_val is not None:
            total_weighted_sum += price_val * vol
            total_weighted_vol += vol

        raw_rank = row.get("mod_rank")
        if isinstance(raw_rank, (int, float)) and not isinstance(raw_rank, bool):
            has_rank_field = True
            rk = int(raw_rank)
            acc = rank_acc.setdefault(rk, [0.0, 0.0, 0.0])
            acc[0] += vol
            if vol > 0 and price_val is not None:
                acc[1] += price_val * vol
                acc[2] += vol

    total_avg = round(total_weighted_sum / total_weighted_vol, 1) if total_weighted_vol > 0 else None
    by_rank: Dict[int, Tuple[int, Optional[float]]] = {}
    for rk, (rv, rw_sum, rw_vol) in rank_acc.items():
        r_avg = round(rw_sum / rw_vol, 1) if rw_vol > 0 else None
        by_rank[rk] = (int(rv), r_avg)
    return total_vol, total_avg, by_rank, has_rank_field


def _parse_wm_stat_datetime(raw: Any) -> Optional[datetime]:
    if not isinstance(raw, str):
        return None
    s = raw.strip()
    if not s:
        return None
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def extract_7d_avg_from_statistics(
    payload: Any,
    *,
    now_utc: Optional[datetime] = None,
) -> Tuple[Optional[float], Dict[int, Optional[float]], bool]:
    """Extract 7-day closed (sold) volume-weighted avg price from WM v1 `/statistics` payload.

    Uses `statistics_closed.90days` filtered to the last 7 UTC calendar days, with
    fallback to `statistics_closed.48hours` when `90days` has no recent entries for
    the item or a specific `mod_rank` (e.g. brand-new trades before UTC rollover).

    Returns `(total_avg_7d_or_None, by_rank_avg_7d_dict, has_mod_rank_field)`.
    """
    if not isinstance(payload, dict):
        return None, {}, False
    inner = payload.get("payload")
    if not isinstance(inner, dict):
        return None, {}, False
    closed = inner.get("statistics_closed")
    if not isinstance(closed, dict):
        return None, {}, False

    ref_dt = (now_utc.astimezone(timezone.utc) if now_utc is not None else datetime.now(timezone.utc))
    cutoff = (ref_dt - timedelta(days=7)).replace(hour=0, minute=0, second=0, microsecond=0)

    total_wsum = 0.0
    total_wvol = 0
    rank_acc: Dict[int, List[float]] = {}
    has_rank_field = False

    rows_90 = closed.get("90days")
    if isinstance(rows_90, list):
        for row in rows_90:
            if not isinstance(row, dict):
                continue
            dt = _parse_wm_stat_datetime(row.get("datetime"))
            if dt is not None and dt < cutoff:
                continue
            raw_vol = row.get("volume", 0)
            try:
                vol = max(0, int(round(float(raw_vol))))
            except (TypeError, ValueError):
                vol = 0
            raw_price = row.get("wa_price")
            if raw_price is None:
                raw_price = row.get("avg_price")
            if raw_price is None:
                raw_price = row.get("median")
            price_val: Optional[float] = None
            if isinstance(raw_price, (int, float)) and not isinstance(raw_price, bool) and float(raw_price) > 0:
                price_val = float(raw_price)

            if vol > 0 and price_val is not None:
                total_wsum += price_val * vol
                total_wvol += vol

            raw_rank = row.get("mod_rank")
            if isinstance(raw_rank, (int, float)) and not isinstance(raw_rank, bool):
                has_rank_field = True
                rk = int(raw_rank)
                acc = rank_acc.setdefault(rk, [0.0, 0.0])
                if vol > 0 and price_val is not None:
                    acc[0] += price_val * vol
                    acc[1] += vol

    total_avg = round(total_wsum / total_wvol, 1) if total_wvol > 0 else None
    by_rank: Dict[int, Optional[float]] = {}
    for rk, (rw_sum, rw_vol) in rank_acc.items():
        by_rank[rk] = round(rw_sum / rw_vol, 1) if rw_vol > 0 else None

    # Fallback to 48hours closed avg if 90days had no recent 7-day records (48h is a subset of 7d)
    _vol48, avg48_total, by_rank48, has_rank48 = extract_48h_stats_from_statistics(payload)
    if has_rank48:
        has_rank_field = True
    if total_avg is None and avg48_total is not None:
        total_avg = avg48_total
    for rk, (_rv, ravg48) in by_rank48.items():
        if by_rank.get(rk) is None and ravg48 is not None:
            by_rank[rk] = ravg48

    return total_avg, by_rank, has_rank_field


def extract_all_48h_volumes_from_statistics(payload: Any) -> Tuple[Optional[int], Dict[int, int], bool]:
    """Extract total 48h volume and per-rank 48h volumes from WM v1 `/statistics` payload.

    Returns `(total_volume_or_None, rank_volumes_dict, has_mod_rank_field)`.
    """
    total, _total_avg, by_rank_stats, has_rank_field = extract_48h_stats_from_statistics(payload)
    if total is None:
        return None, {}, False
    by_rank = {rk: int(rv) for rk, (rv, _ravg) in by_rank_stats.items()}
    return total, by_rank, has_rank_field


def parse_wm_48h_volume_from_statistics(
    payload: Any,
    *,
    mod_rank: Optional[int] = None,
) -> Optional[int]:
    """Compute total 48h closed trade volume from WM v1 `/statistics` payload.

    When `mod_rank` is given and entries carry `mod_rank`, sums only entries matching
    that exact `mod_rank`; otherwise falls back to summing all `48hours` entries.
    """
    total, by_rank, has_rank_field = extract_all_48h_volumes_from_statistics(payload)
    if total is None:
        return None
    if mod_rank is not None and has_rank_field:
        return int(by_rank.get(int(mod_rank), 0))
    return int(total)


def _stats_cache_key(slug: str, mod_rank: Optional[int]) -> str:
    s = str(slug or "").strip().lower()
    if mod_rank is None:
        return f"{s}::base"
    return f"{s}::r{int(mod_rank)}"


class WMItemVolumeCache:
    """6-hour local disk + memory cache for Warframe.market 48h historical trade volume.

    Uses `GET https://api.warframe.market/v1/items/{slug}/statistics` under the shared
    global rate limiter (`<= 2.5 req/s`). Caches by `(slug, mod_rank)` and populates all
    ranks returned in a single statistics response to minimize HTTP calls.
    """

    def __init__(
        self,
        *,
        cache_path: Optional[str | Path] = None,
        cache_ttl_sec: float = DEFAULT_STATS_48H_CACHE_TTL_SEC,
        rate_limiter: Optional[WMRateLimiter] = None,
        rate_limit_interval_sec: float = DEFAULT_RATE_LIMIT_INTERVAL_SEC,
        timeout_sec: int = DEFAULT_HTTP_TIMEOUT_SEC,
        http_getter: Optional[Callable[[str, int], Tuple[int, Any]]] = None,
    ) -> None:
        self._cache_path = (
            Path(cache_path)
            if cache_path is not None
            else (get_data_dir() / DEFAULT_STATS_48H_CACHE_FILENAME)
        )
        self._cache_ttl_sec = max(60.0, float(cache_ttl_sec))
        self._rate_limiter = (
            rate_limiter
            if rate_limiter is not None
            else WMRateLimiter(min_interval_sec=rate_limit_interval_sec)
        )
        self._timeout_sec = max(2, int(timeout_sec))
        self._http_getter = http_getter or _default_wm_http_get_json
        self._lock = threading.Lock()
        self._loaded_disk = False
        # cache_key -> (wall_epoch_ts, volume_int, avg_48h_or_None, has_avg_48h, avg_7d_or_None, has_avg_7d)
        self._entries: Dict[str, Tuple[float, int, Optional[float], bool, Optional[float], bool]] = {}

    def _ensure_loaded_locked(self) -> None:
        if self._loaded_disk:
            return
        self._loaded_disk = True
        if not self._cache_path.is_file():
            return
        try:
            raw = json.loads(self._cache_path.read_text(encoding="utf-8"))
            items = raw.get("entries") if isinstance(raw, dict) else None
            if not isinstance(items, dict):
                return
            now = time.time()
            for k, v in items.items():
                if not isinstance(k, str) or not isinstance(v, (list, tuple)) or len(v) < 2:
                    continue
                ts = float(v[0])
                vol = int(v[1])
                has_avg = len(v) >= 3
                avg_p: Optional[float] = None
                if has_avg and isinstance(v[2], (int, float)) and not isinstance(v[2], bool):
                    avg_p = float(v[2])
                has_avg_7d = len(v) >= 4
                avg_7d: Optional[float] = None
                if has_avg_7d and isinstance(v[3], (int, float)) and not isinstance(v[3], bool):
                    avg_7d = float(v[3])
                if (now - ts) <= self._cache_ttl_sec and vol >= 0:
                    self._entries[k] = (ts, vol, avg_p, has_avg, avg_7d, has_avg_7d)
        except Exception:
            pass

    def _save_disk_locked(self) -> None:
        try:
            now = time.time()
            pruned: Dict[str, List[Any]] = {}
            new_entries: Dict[str, Tuple[float, int, Optional[float], bool, Optional[float], bool]] = {}
            for k, (ts, vol, avg_p, has_avg, avg_7d, has_avg_7d) in self._entries.items():
                if (now - ts) <= self._cache_ttl_sec:
                    row: List[Any] = [round(ts, 1), int(vol)]
                    if has_avg or has_avg_7d:
                        row.append(round(float(avg_p), 1) if avg_p is not None else None)
                    if has_avg_7d:
                        row.append(round(float(avg_7d), 1) if avg_7d is not None else None)
                    pruned[k] = row
                    new_entries[k] = (float(ts), int(vol), avg_p, has_avg, avg_7d, has_avg_7d)
            self._entries = new_entries
            self._cache_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._cache_path.with_suffix(self._cache_path.suffix + ".tmp")
            tmp.write_text(
                json.dumps({"schema_version": 1, "entries": pruned}, ensure_ascii=False, separators=(",", ":")) + "\n",
                encoding="utf-8",
            )
            tmp.replace(self._cache_path)
        except Exception:
            pass

    def clear_cache(self, slug: Optional[str] = None) -> None:
        with self._lock:
            self._ensure_loaded_locked()
            if slug is None:
                self._entries.clear()
            else:
                prefix = f"{str(slug).strip().lower()}::"
                for k in list(self._entries.keys()):
                    if k.startswith(prefix):
                        self._entries.pop(k, None)
            self._save_disk_locked()

    def _get_cached_entry(
        self,
        slug: str,
        mod_rank: Optional[int] = None,
        *,
        allow_stale: bool = False,
    ) -> Optional[Tuple[int, Optional[float], bool, Optional[float], bool]]:
        s = str(slug or "").strip().lower()
        if not s:
            return None
        key = _stats_cache_key(s, mod_rank)
        now = time.time()
        with self._lock:
            self._ensure_loaded_locked()
            hit = self._entries.get(key)
            if hit is not None and (allow_stale or (now - hit[0]) <= self._cache_ttl_sec):
                return int(hit[1]), hit[2], bool(hit[3]), hit[4], bool(hit[5])
        return None

    def get_cached_48h_stats(
        self,
        slug: str,
        mod_rank: Optional[int] = None,
        *,
        allow_stale: bool = False,
    ) -> Optional[Tuple[int, Optional[float]]]:
        """Instant O(1) lookup of `(volume, avg_price)` from 6-hour local cache."""
        entry = self._get_cached_entry(slug, mod_rank=mod_rank, allow_stale=allow_stale)
        if entry is None:
            return None
        return entry[0], entry[1]

    def get_cached_7d_avg(
        self,
        slug: str,
        mod_rank: Optional[int] = None,
        *,
        allow_stale: bool = False,
    ) -> Optional[float]:
        """Instant O(1) lookup of 7-day closed (sold) avg price from 6-hour local cache."""
        entry = self._get_cached_entry(slug, mod_rank=mod_rank, allow_stale=allow_stale)
        if entry is None:
            return None
        return entry[3]

    def get_cached_48h_volume(
        self,
        slug: str,
        mod_rank: Optional[int] = None,
        *,
        allow_stale: bool = False,
    ) -> Optional[int]:
        """Instant O(1) lookup from 6-hour local cache (returns None on miss/expiry unless allow_stale)."""
        stats = self.get_cached_48h_stats(slug, mod_rank=mod_rank, allow_stale=allow_stale)
        return int(stats[0]) if stats is not None else None

    def has_fresh_entry(self, slug: str, mod_rank: Optional[int] = None) -> bool:
        return self.get_cached_48h_volume(slug, mod_rank=mod_rank) is not None

    def has_fresh_7d_entry(self, slug: str, mod_rank: Optional[int] = None) -> bool:
        entry = self._get_cached_entry(slug, mod_rank=mod_rank, allow_stale=False)
        return entry is not None and bool(entry[4])

    def fetch_48h_stats(
        self,
        slug: str,
        *,
        mod_rank: Optional[int] = None,
        force_refresh: bool = False,
        require_avg: bool = True,
        require_7d_avg: bool = False,
        cancel_event: Optional[threading.Event] = None,
    ) -> Tuple[str, Optional[int], Optional[float], bool]:
        """Fetch (or reuse 6h cached) 48h closed trade `(volume, avg_price)` under global rate limit.

        Returns `(status, volume_or_None, avg_price_or_None, from_cache)` where `status` is one of:
        `"ok"`, `"cancelled"`, `"rate_limited"`, `"error"`.
        """
        s = str(slug or "").strip().lower()
        if not s:
            return "error", None, None, False

        if not force_refresh:
            cached = self._get_cached_entry(s, mod_rank=mod_rank)
            # Legacy 2-tuple (`[ts, vol]`) or 3-tuple (`[ts, vol, avg48]`) disk entries
            # upgrade once when `require_avg` or `require_7d_avg` is requested.
            avg48_ok = (not require_avg) or (cached is not None and (cached[2] or cached[0] == 0))
            avg7d_ok = (not require_7d_avg) or (cached is not None and cached[4])
            if cached is not None and avg48_ok and avg7d_ok:
                return "ok", cached[0], cached[1], True

        if not self._rate_limiter.acquire(cancel_event=cancel_event):
            if cancel_event is not None and cancel_event.is_set():
                return "cancelled", None, None, False
            stale = self.get_cached_48h_stats(s, mod_rank=mod_rank, allow_stale=True)
            if stale is not None:
                return "ok", stale[0], stale[1], True
            return "rate_limited", None, None, False

        quoted = urllib.parse.quote(s, safe="-_.")
        url = WM_V1_ITEM_STATS_URL.format(slug=quoted)
        try:
            code, payload = self._http_getter(url, self._timeout_sec)
            if code == 429:
                self._rate_limiter.mark_rate_limited()
                stale = self.get_cached_48h_stats(s, mod_rank=mod_rank, allow_stale=True)
                if stale is not None:
                    return "ok", stale[0], stale[1], True
                return "rate_limited", None, None, False
            if code == 200 and isinstance(payload, dict):
                total, total_avg, by_rank, has_rank_field = extract_48h_stats_from_statistics(payload)
                total_avg_7d, by_rank_7d, has_rank_7d = extract_7d_avg_from_statistics(payload)
                if total is not None or total_avg_7d is not None:
                    eff_total = int(total) if total is not None else 0
                    any_rank_field = has_rank_field or has_rank_7d
                    now = time.time()
                    with self._lock:
                        self._ensure_loaded_locked()
                        self._entries[_stats_cache_key(s, None)] = (
                            now, eff_total, total_avg, True, total_avg_7d, True
                        )
                        if any_rank_field:
                            all_ranks = set(by_rank.keys()) | set(by_rank_7d.keys())
                            for rk in all_ranks:
                                rvol, ravg = by_rank.get(rk, (0, None))
                                ravg7d = by_rank_7d.get(rk)
                                self._entries[_stats_cache_key(s, rk)] = (
                                    now, int(rvol), ravg, True, ravg7d, True
                                )
                            if mod_rank is not None:
                                rvol, ravg = by_rank.get(int(mod_rank), (0, None))
                                ravg7d = by_rank_7d.get(int(mod_rank))
                                req_vol, req_avg = int(rvol), ravg
                                self._entries[_stats_cache_key(s, mod_rank)] = (
                                    now, req_vol, req_avg, True, ravg7d, True
                                )
                            else:
                                req_vol, req_avg = eff_total, total_avg
                        else:
                            req_vol, req_avg = eff_total, total_avg
                            if mod_rank is not None:
                                self._entries[_stats_cache_key(s, mod_rank)] = (
                                    now, req_vol, req_avg, True, total_avg_7d, True
                                )
                        self._save_disk_locked()
                    return "ok", req_vol, req_avg, False
        except Exception:
            pass
        stale = self.get_cached_48h_stats(s, mod_rank=mod_rank, allow_stale=True)
        if stale is not None:
            return "ok", stale[0], stale[1], True
        return "error", None, None, False

    def fetch_item_stats(
        self,
        slug: str,
        *,
        mod_rank: Optional[int] = None,
        force_refresh: bool = False,
        cancel_event: Optional[threading.Event] = None,
    ) -> Tuple[str, Optional[int], Optional[float], bool]:
        """Fetch (or reuse 6h cached) `(48h_volume, 7d_sold_avg)` under global rate limit."""
        status, vol, _avg48, from_cache = self.fetch_48h_stats(
            slug,
            mod_rank=mod_rank,
            force_refresh=force_refresh,
            require_avg=True,
            require_7d_avg=True,
            cancel_event=cancel_event,
        )
        if status != "ok":
            return status, vol, None, from_cache
        avg_7d = self.get_cached_7d_avg(slug, mod_rank=mod_rank, allow_stale=True)
        return status, vol, avg_7d, from_cache

    def fetch_48h_volume(
        self,
        slug: str,
        *,
        mod_rank: Optional[int] = None,
        force_refresh: bool = False,
        cancel_event: Optional[threading.Event] = None,
    ) -> Tuple[str, Optional[int], bool]:
        """Fetch (or reuse 6h cached) 48h closed trade volume under global rate limit."""
        status, vol, _avg, from_cache = self.fetch_48h_stats(
            slug,
            mod_rank=mod_rank,
            force_refresh=force_refresh,
            require_avg=False,
            require_7d_avg=False,
            cancel_event=cancel_event,
        )
        return status, vol, from_cache


def chinese_pinyin_sort_key(text: str) -> Tuple[Any, ...]:
    """Build a deterministic sort key sorting Simplified Chinese by GB2312 pinyin & ASCII A-Z.

    Zero third-party dependencies: GBK Level-1 Chinese characters (`0xB0A1`..`0xD7F9`) are
    natively ordered by Mandarin Pinyin A..Z; ASCII/Latin letters are lowercased cleanly.
    """
    s = (text or "").strip()
    if not s:
        return ((2, b""),)
    tokens: List[Tuple[int, bytes]] = []
    for ch in s:
        if "a" <= ch.lower() <= "z" or ch.isdigit():
            tokens.append((0, ch.lower().encode("ascii", errors="ignore")))
        elif "\u4e00" <= ch <= "\u9fff":
            try:
                gb = ch.encode("gbk")
                tokens.append((1, gb))
            except UnicodeEncodeError:
                tokens.append((2, ch.encode("utf-8", errors="ignore")))
        elif not ch.isspace():
            tokens.append((0, ch.lower().encode("utf-8", errors="ignore")))
    return tuple(tokens) if tokens else ((2, b""),)


@dataclass(frozen=True)
class WMPublicItemOrder:
    """One public Warframe.market market order returned by `/v2/orders/item/{slug}` or v1."""

    order_type: str                 # "sell" | "buy"
    platinum: int
    quantity: int
    visible: bool
    user_status: str                # "ingame" | "online" | "offline"
    mod_rank: Optional[int] = None
    subtype: str = ""
    user_ingame_name: str = ""
    user_locale: str = ""
    per_trade: int = 1              # WM v2 bulk-trade bundle size (e.g. 6 relics per trade)


def format_wm_locale_badge(locale: str) -> str:
    """Format WM `user.locale` into a compact badge (`简中` / `繁中` / uppercase code like `EN`)."""
    loc = str(locale or "").strip().lower().replace("_", "-")
    if not loc:
        return ""
    if loc in ("zh-hans", "zh-cn", "zh"):
        return "简中"
    if loc in ("zh-hant", "zh-tw", "zh-hk"):
        return "繁中"
    return loc.split("-")[0].upper()


def is_wm_locale_matching_app_lang(app_lang: str, seller_locale: str) -> bool:
    """Return True if the counterparty's WM locale matches our Chinese app language for direct ZH whisper."""
    app = str(app_lang or "").strip()
    loc = str(seller_locale or "").strip().lower().replace("_", "-")
    if app == "zh_CN" and loc in ("zh-hans", "zh-cn"):
        return True
    if app == "zh_TW" and loc in ("zh-hant", "zh-tw", "zh-hk"):
        return True
    return False


def build_wm_whisper_message(
    *,
    player_ign: str,
    order_type: str,
    item_en: str,
    platinum: int,
    app_lang: str,
    seller_locale: str = "",
    item_zh: str = "",
    item_zh_tw: str = "",
    mod_rank: Optional[int] = None,
) -> str:
    """Build a `/w` Warframe trade whisper matching both local app language and counterparty locale.

    `order_type`: the counterparty's order type:
      - `"sell"` (WTS): we want to **buy** from them.
      - `"buy"` (WTB): we want to **sell** to them.
    """
    ign = str(player_ign or "").strip()
    is_buying = str(order_type or "sell").strip().lower() != "buy"
    price = max(1, int(round(float(platinum))))
    app = str(app_lang or "").strip()
    loc = str(seller_locale or "").strip().lower().replace("_", "-")
    en_clean = str(item_en or "").strip()
    zh_clean = str(item_zh or "").strip()
    tw_clean = str(item_zh_tw or "").strip()

    # 1. Both sides Simplified Chinese (and Chinese item name available)
    if app == "zh_CN" and loc in ("zh-hans", "zh-cn") and zh_clean:
        rank_part = f"（等级 {int(mod_rank)}）" if mod_rank is not None else ""
        verb = "购买" if is_buying else "出售"
        return f"/w {ign} 你好，我想{verb}：{zh_clean}{rank_part}，价格 {price} 白金。(warframe.market)"

    # 2. Both sides Traditional Chinese
    if app == "zh_TW" and loc in ("zh-hant", "zh-tw", "zh-hk"):
        disp = tw_clean or zh_clean or en_clean
        if disp:
            rank_part = f"（等級 {int(mod_rank)}）" if mod_rank is not None else ""
            verb = "購買" if is_buying else "出售"
            return f"/w {ign} 你好，我想{verb}：{disp}{rank_part}，價格 {price} 白金。(warframe.market)"

    # 3. All other combinations: standard English template (prevents *** mojibake in client)
    rank_en = f" (rank {int(mod_rank)})" if mod_rank is not None else ""
    verb_en = "buy" if is_buying else "sell"
    return f'/w {ign} Hi! I want to {verb_en}: "{en_clean}{rank_en}" for {price} platinum. (warframe.market)'


def filter_top_ingame_orders(
    orders: Sequence[WMPublicItemOrder],
    *,
    order_type: str = "sell",
    mod_rank: Optional[int] = None,
    top_n: Optional[int] = 10,
) -> List[WMPublicItemOrder]:
    """Filter visible `ingame` orders by side and optional `mod_rank`, returning best `top_n` (or all if `<= 0`/None)."""
    otype = "buy" if str(order_type).strip().lower() == "buy" else "sell"
    matched: List[WMPublicItemOrder] = []
    for o in orders:
        if not o.visible or o.order_type != otype:
            continue
        if o.user_status != "ingame":
            continue
        if mod_rank is not None and o.mod_rank != mod_rank:
            continue
        if o.platinum > 0:
            matched.append(o)
    matched.sort(key=lambda o: o.platinum, reverse=(otype == "buy"))
    if top_n is None or int(top_n) <= 0:
        return matched
    return matched[: int(top_n)]


@dataclass(frozen=True)
class WMMarketTop10Summary:
    """Aggregated Top-10 online (`ingame`) market snapshot for an item + side + rank."""

    item_slug: str
    order_type: str                 # "sell" | "buy"
    mod_rank: Optional[int] = None
    subtype: str = ""
    status: str = "ok"              # "ok" | "no_data" | "rate_limited" | "error"
    sample_count: int = 0
    avg_price: Optional[float] = None
    best_price: Optional[int] = None  # lowest sell for "sell", highest buy for "buy"
    fetched_at: float = 0.0           # wall-clock epoch seconds
    from_cache: bool = False


@dataclass(frozen=True)
class PriceDeviation:
    """Deviation between player's listed price and market Top-10 online average."""

    diff_platinum: float            # my_price - avg_price
    diff_pct: float                 # (my_price - avg_price) / avg_price * 100
    level: str                      # "normal" | "slightly_high" | "high" | "slightly_low" | "low"


def parse_wm_item_orders_payload(payload: Any) -> List[WMPublicItemOrder]:
    """Parse WM v2 `/v2/orders/item/{slug}` or v1 `/v1/items/{slug}/orders` payload."""
    if not isinstance(payload, dict):
        return []
    out: List[WMPublicItemOrder] = []

    # Format 1: WM v2 `{ "data": [ { "type", "platinum", "quantity", "visible", "rank"?, "user": {"status"} } ] }`
    v2_rows = payload.get("data")
    if isinstance(v2_rows, list):
        for row in v2_rows:
            if not isinstance(row, dict):
                continue
            visible = bool(row.get("visible", True))
            if not visible:
                continue
            otype = str(row.get("type") or "").strip().lower()
            if otype not in ("sell", "buy"):
                continue
            raw_plat = row.get("platinum")
            if not isinstance(raw_plat, (int, float)) or raw_plat <= 0:
                continue
            user_obj = row.get("user") if isinstance(row.get("user"), dict) else {}
            user_status = str(user_obj.get("status") or "").strip().lower()
            user_ign = str(user_obj.get("ingameName") or user_obj.get("ingame_name") or "").strip()
            user_loc = str(user_obj.get("locale") or user_obj.get("region") or "").strip().lower()
            raw_rank = row.get("rank")
            rank_int = (
                int(raw_rank)
                if isinstance(raw_rank, (int, float)) and not isinstance(raw_rank, bool)
                else None
            )
            qty_raw = row.get("quantity", 1)
            qty_int = int(qty_raw) if isinstance(qty_raw, (int, float)) else 1
            pt_raw = row.get("perTrade") if "perTrade" in row else row.get("per_trade")
            per_trade = (
                max(1, int(pt_raw))
                if isinstance(pt_raw, (int, float)) and not isinstance(pt_raw, bool) and int(pt_raw) > 0
                else 1
            )
            unit_plat = float(raw_plat) / float(per_trade) if per_trade > 1 else float(raw_plat)
            out.append(
                WMPublicItemOrder(
                    order_type=otype,
                    platinum=max(1, int(round(unit_plat))),
                    quantity=max(1, qty_int),
                    visible=True,
                    user_status=user_status,
                    mod_rank=rank_int,
                    subtype=str(row.get("subtype") or "").strip().lower(),
                    user_ingame_name=user_ign,
                    user_locale=user_loc,
                    per_trade=per_trade,
                )
            )
        return out

    # Format 2: WM v1 `{ "payload": { "orders": [ { "order_type", "platinum", "mod_rank"?, "user": {"status"} } ] } }`
    v1_payload = payload.get("payload")
    if isinstance(v1_payload, dict):
        rows = v1_payload.get("orders")
        if isinstance(rows, list):
            for row in rows:
                if not isinstance(row, dict):
                    continue
                if not bool(row.get("visible", True)):
                    continue
                otype = str(row.get("order_type") or "").strip().lower()
                if otype not in ("sell", "buy"):
                    continue
                raw_plat = row.get("platinum")
                if not isinstance(raw_plat, (int, float)) or raw_plat <= 0:
                    continue
                user_obj = row.get("user") if isinstance(row.get("user"), dict) else {}
                user_status = str(user_obj.get("status") or "").strip().lower()
                user_ign = str(user_obj.get("ingame_name") or user_obj.get("ingameName") or "").strip()
                user_loc = str(user_obj.get("locale") or user_obj.get("region") or "").strip().lower()
                raw_rank = row.get("mod_rank")
                rank_int = (
                    int(raw_rank)
                    if isinstance(raw_rank, (int, float)) and not isinstance(raw_rank, bool)
                    else None
                )
                qty_raw = row.get("quantity", 1)
                qty_int = int(qty_raw) if isinstance(qty_raw, (int, float)) else 1
                pt_raw = row.get("per_trade") if "per_trade" in row else row.get("perTrade")
                per_trade = (
                    max(1, int(pt_raw))
                    if isinstance(pt_raw, (int, float)) and not isinstance(pt_raw, bool) and int(pt_raw) > 0
                    else 1
                )
                unit_plat = float(raw_plat) / float(per_trade) if per_trade > 1 else float(raw_plat)
                out.append(
                    WMPublicItemOrder(
                        order_type=otype,
                        platinum=max(1, int(round(unit_plat))),
                        quantity=max(1, qty_int),
                        visible=True,
                        user_status=user_status,
                        mod_rank=rank_int,
                        subtype=str(row.get("subtype") or "").strip().lower(),
                        user_ingame_name=user_ign,
                        user_locale=user_loc,
                        per_trade=per_trade,
                    )
                )
    return out


def compute_market_top10_from_orders(
    orders: Sequence[WMPublicItemOrder],
    *,
    item_slug: str,
    order_type: str = "sell",
    mod_rank: Optional[int] = None,
    subtype: str = "",
    top_n: int = 10,
    fetched_at: float = 0.0,
    from_cache: bool = False,
) -> WMMarketTop10Summary:
    """Compute Top-10 `ingame` average & best price from parsed market orders.

    - For `"sell"`: lowest 10 online (`ingame`) sell orders.
    - For `"buy"`: highest 10 online (`ingame`) buy orders.
    - When `mod_rank` is specified, strictly filters matching `mod_rank`.
    """
    otype = "buy" if str(order_type).strip().lower() == "buy" else "sell"
    sub_norm = str(subtype or "").strip().lower()
    limit = max(1, int(top_n))

    prices: List[int] = []
    for o in orders:
        if not o.visible or o.order_type != otype:
            continue
        if o.user_status != "ingame":
            continue
        if mod_rank is not None and o.mod_rank != mod_rank:
            continue
        if sub_norm and o.subtype and o.subtype != sub_norm:
            continue
        if o.platinum > 0:
            prices.append(int(o.platinum))

    if not prices:
        return WMMarketTop10Summary(
            item_slug=item_slug,
            order_type=otype,
            mod_rank=mod_rank,
            subtype=sub_norm,
            status="no_data",
            sample_count=0,
            avg_price=None,
            best_price=None,
            fetched_at=fetched_at,
            from_cache=from_cache,
        )

    prices.sort(reverse=(otype == "buy"))
    top = prices[:limit]
    avg = round(sum(top) / float(len(top)), 1)
    return WMMarketTop10Summary(
        item_slug=item_slug,
        order_type=otype,
        mod_rank=mod_rank,
        subtype=sub_norm,
        status="ok",
        sample_count=len(top),
        avg_price=avg,
        best_price=top[0],
        fetched_at=fetched_at,
        from_cache=from_cache,
    )


def compute_market_top10(
    payload: Any,
    *,
    item_slug: str,
    order_type: str = "sell",
    mod_rank: Optional[int] = None,
    subtype: str = "",
    top_n: int = 10,
    fetched_at: float = 0.0,
    from_cache: bool = False,
) -> WMMarketTop10Summary:
    """Parse a raw WM v2/v1 item orders payload and compute its Top-10 ingame summary."""
    parsed = parse_wm_item_orders_payload(payload)
    return compute_market_top10_from_orders(
        parsed,
        item_slug=item_slug,
        order_type=order_type,
        mod_rank=mod_rank,
        subtype=subtype,
        top_n=top_n,
        fetched_at=fetched_at,
        from_cache=from_cache,
    )


def compute_price_deviation(my_price: int, avg_price: Optional[float]) -> Optional[PriceDeviation]:
    """Compute signed difference & percentage deviation of `my_price` against market Top-10 avg."""
    if avg_price is None or avg_price <= 0:
        return None
    diff = round(float(my_price) - float(avg_price), 1)
    pct = round((float(my_price) - float(avg_price)) / float(avg_price) * 100.0, 1)
    if pct > 15.0:
        level = "high"
    elif pct < -15.0:
        level = "low"
    elif pct > 10.0:
        level = "slightly_high"
    elif pct < -10.0:
        level = "slightly_low"
    else:
        level = "normal"
    return PriceDeviation(diff_platinum=diff, diff_pct=pct, level=level)


class WMMarketPriceCache:
    """Rate-limited, zero-auth Warframe.market item Top-10 online price cache (TTL 12 min).

    Caches parsed item orders per `item_slug` so multi-rank orders (e.g. R0 & R5) or
    Sell/Buy toggles of the same item reuse a single HTTP fetch without extra API traffic.
    """

    def __init__(
        self,
        *,
        cache_ttl_sec: float = DEFAULT_MARKET_CACHE_TTL_SEC,
        rate_limiter: Optional[WMRateLimiter] = None,
        rate_limit_interval_sec: float = DEFAULT_RATE_LIMIT_INTERVAL_SEC,
        timeout_sec: int = DEFAULT_HTTP_TIMEOUT_SEC,
        http_getter: Optional[Callable[[str, int], Tuple[int, Any]]] = None,
    ) -> None:
        self._cache_ttl_sec = max(60.0, float(cache_ttl_sec))
        self._rate_limiter = (
            rate_limiter
            if rate_limiter is not None
            else WMRateLimiter(min_interval_sec=rate_limit_interval_sec)
        )
        self._timeout_sec = max(2, int(timeout_sec))
        self._http_getter = http_getter or _default_wm_http_get_json
        self._lock = threading.Lock()
        # slug -> (monotonic_ts, wall_epoch_ts, parsed_orders)
        self._slug_cache: Dict[str, Tuple[float, float, List[WMPublicItemOrder]]] = {}

    def clear_cache(self, slug: Optional[str] = None) -> None:
        with self._lock:
            if slug is None:
                self._slug_cache.clear()
            else:
                self._slug_cache.pop(str(slug).strip().lower(), None)

    def has_fresh_slug(self, slug: str) -> bool:
        key = str(slug or "").strip().lower()
        if not key:
            return False
        now = time.monotonic()
        with self._lock:
            entry = self._slug_cache.get(key)
            if entry is None:
                return False
            return (now - entry[0]) <= self._cache_ttl_sec

    def _get_cached_raw(self, slug: str, *, allow_stale: bool = False) -> Optional[Tuple[float, List[WMPublicItemOrder]]]:
        key = str(slug or "").strip().lower()
        if not key:
            return None
        now = time.monotonic()
        with self._lock:
            entry = self._slug_cache.get(key)
            if entry is None:
                return None
            mono_ts, wall_ts, orders = entry
            if allow_stale or (now - mono_ts) <= self._cache_ttl_sec:
                return wall_ts, list(orders)
        return None

    def get_cached_top10(
        self,
        item_slug: str,
        *,
        order_type: str = "sell",
        mod_rank: Optional[int] = None,
        subtype: str = "",
        top_n: int = 10,
    ) -> Optional[WMMarketTop10Summary]:
        """Instant O(1) lookup from memory cache (returns None on miss/expiry)."""
        slug = str(item_slug or "").strip().lower()
        cached = self._get_cached_raw(slug, allow_stale=False)
        if cached is None:
            return None
        wall_ts, orders = cached
        return compute_market_top10_from_orders(
            orders,
            item_slug=slug,
            order_type=order_type,
            mod_rank=mod_rank,
            subtype=subtype,
            top_n=top_n,
            fetched_at=wall_ts,
            from_cache=True,
        )

    def fetch_slug_orders(
        self,
        item_slug: str,
        *,
        force_refresh: bool = False,
        cancel_event: Optional[threading.Event] = None,
    ) -> Tuple[str, List[WMPublicItemOrder], float, bool]:
        """Fetch raw public orders for `item_slug` under global rate limit (background thread only).

        Returns `(status, orders, fetched_wall_epoch, from_cache)` where `status` is one of:
        `"ok"`, `"cancelled"`, `"rate_limited"`, `"error"`.
        """
        slug = str(item_slug or "").strip().lower()
        if not slug:
            return "error", [], 0.0, False

        if not force_refresh:
            cached = self._get_cached_raw(slug, allow_stale=False)
            if cached is not None:
                return "ok", cached[1], cached[0], True

        if not self._rate_limiter.acquire(cancel_event=cancel_event):
            if cancel_event is not None and cancel_event.is_set():
                return "cancelled", [], 0.0, False
            stale = self._get_cached_raw(slug, allow_stale=True)
            if stale is not None:
                return "ok", stale[1], stale[0], True
            return "rate_limited", [], 0.0, False

        quoted = urllib.parse.quote(slug, safe="-_.")
        v2_url = WM_V2_ITEM_ORDERS_URL.format(slug=quoted)
        try:
            code, payload = self._http_getter(v2_url, self._timeout_sec)
            if code == 429:
                self._rate_limiter.mark_rate_limited()
                stale = self._get_cached_raw(slug, allow_stale=True)
                if stale is not None:
                    return "ok", stale[1], stale[0], True
                return "rate_limited", [], 0.0, False

            if code == 200 and isinstance(payload, dict):
                parsed = parse_wm_item_orders_payload(payload)
                wall_ts = time.time()
                with self._lock:
                    self._slug_cache[slug] = (time.monotonic(), wall_ts, parsed)
                return "ok", parsed, wall_ts, False

            # Fallback to WM v1 public item orders endpoint
            if code in (400, 404, 500, 502, 503):
                if not self._rate_limiter.acquire(cancel_event=cancel_event):
                    if cancel_event is not None and cancel_event.is_set():
                        return "cancelled", [], 0.0, False
                    stale = self._get_cached_raw(slug, allow_stale=True)
                    if stale is not None:
                        return "ok", stale[1], stale[0], True
                    return "rate_limited", [], 0.0, False
                v1_url = WM_V1_ITEM_ORDERS_URL.format(slug=quoted)
                v1_code, v1_payload = self._http_getter(v1_url, self._timeout_sec)
                if v1_code == 429:
                    self._rate_limiter.mark_rate_limited()
                    stale = self._get_cached_raw(slug, allow_stale=True)
                    if stale is not None:
                        return "ok", stale[1], stale[0], True
                    return "rate_limited", [], 0.0, False
                if v1_code == 200 and isinstance(v1_payload, dict):
                    parsed = parse_wm_item_orders_payload(v1_payload)
                    wall_ts = time.time()
                    with self._lock:
                        self._slug_cache[slug] = (time.monotonic(), wall_ts, parsed)
                    return "ok", parsed, wall_ts, False
        except Exception:
            pass

        stale = self._get_cached_raw(slug, allow_stale=True)
        if stale is not None:
            return "ok", stale[1], stale[0], True
        return "error", [], 0.0, False

    def fetch_item_top10(
        self,
        item_slug: str,
        *,
        order_type: str = "sell",
        mod_rank: Optional[int] = None,
        subtype: str = "",
        top_n: int = 10,
        force_refresh: bool = False,
        cancel_event: Optional[threading.Event] = None,
    ) -> WMMarketTop10Summary:
        """Fetch (or reuse cached) Top-10 ingame market summary for an item."""
        slug = str(item_slug or "").strip().lower()
        otype = "buy" if str(order_type).strip().lower() == "buy" else "sell"
        status, orders, wall_ts, from_cache = self.fetch_slug_orders(
            slug,
            force_refresh=force_refresh,
            cancel_event=cancel_event,
        )
        if status == "ok":
            return compute_market_top10_from_orders(
                orders,
                item_slug=slug,
                order_type=otype,
                mod_rank=mod_rank,
                subtype=subtype,
                top_n=top_n,
                fetched_at=wall_ts,
                from_cache=from_cache,
            )
        return WMMarketTop10Summary(
            item_slug=slug,
            order_type=otype,
            mod_rank=mod_rank,
            subtype=str(subtype or "").strip().lower(),
            status="rate_limited" if status == "rate_limited" else "error",
            sample_count=0,
            avg_price=None,
            best_price=None,
            fetched_at=0.0,
            from_cache=False,
        )


class WMUserOrderVerifier:
    """Rate-limited, zero-auth public Warframe.market user order fetcher with memory caching."""

    def __init__(
        self,
        *,
        dictionary: Optional[LocalItemDictionary] = None,
        cache_ttl_sec: float = DEFAULT_ORDER_CACHE_TTL_SEC,
        min_refresh_gap_sec: float = DEFAULT_MIN_REFRESH_GAP_SEC,
        rate_limit_interval_sec: float = DEFAULT_RATE_LIMIT_INTERVAL_SEC,
        rate_limiter: Optional[WMRateLimiter] = None,
        timeout_sec: int = DEFAULT_HTTP_TIMEOUT_SEC,
        http_getter: Optional[Callable[[str, int], Tuple[int, Any]]] = None,
    ) -> None:
        self._dict = dictionary if dictionary is not None else LOCAL_ITEM_DICT
        self._cache_ttl_sec = max(30.0, float(cache_ttl_sec))
        self._min_refresh_gap_sec = max(0.0, float(min_refresh_gap_sec))
        self._rate_limit_interval_sec = max(0.0, float(rate_limit_interval_sec))
        self._rate_limiter = (
            rate_limiter
            if rate_limiter is not None
            else WMRateLimiter(min_interval_sec=self._rate_limit_interval_sec)
        )
        self._timeout_sec = max(2, int(timeout_sec))
        self._http_getter = http_getter or _default_wm_http_get_json

        self._lock = threading.Lock()
        # slug -> (monotonic_ts, wall_epoch_ts, all_orders_including_hidden)
        self._cache: Dict[str, Tuple[float, float, List[WMUserOrder]]] = {}
        # slug -> (monotonic_ts, wall_epoch_ts, all_auctions_including_hidden)
        self._auctions_cache: Dict[str, Tuple[float, float, List[WMUserAuction]]] = {}

    @staticmethod
    def _default_http_get_json(url: str, timeout: int) -> Tuple[int, Any]:
        return _default_wm_http_get_json(url, timeout)

    def get_cached_orders(
        self,
        ign: str,
        *,
        include_hidden: bool = False,
        allow_stale: bool = False,
    ) -> Optional[List[WMUserOrder]]:
        """Return cached orders if present & within TTL (or any age if `allow_stale`), else None."""
        slug = normalize_wm_user_slug(ign)
        if not slug:
            return None
        now = time.monotonic()
        with self._lock:
            entry = self._cache.get(slug)
            if entry is None:
                return None
            fetched_ts, _wall_ts, orders = entry
            if allow_stale or (now - fetched_ts) <= self._cache_ttl_sec:
                return list(orders) if include_hidden else [o for o in orders if o.visible]
        return None

    def get_cached_orders_wall_time(self, ign: str) -> float:
        """Return wall-clock epoch timestamp of the cached user orders (0.0 if absent)."""
        slug = normalize_wm_user_slug(ign)
        if not slug:
            return 0.0
        with self._lock:
            entry = self._cache.get(slug)
            return float(entry[1]) if entry is not None else 0.0

    def should_background_refresh(self, ign: str) -> bool:
        """Return True if a background refresh is allowed (respects 429 cooldown & burst gap)."""
        slug = normalize_wm_user_slug(ign)
        if not slug:
            return False
        if self._rate_limiter.is_in_cooldown():
            return False
        now = time.monotonic()
        with self._lock:
            entry = self._cache.get(slug)
            if entry is None:
                return True
            fetched_ts = entry[0]
            return (now - fetched_ts) >= self._min_refresh_gap_sec

    def clear_cache(self, ign: Optional[str] = None) -> None:
        with self._lock:
            if ign is None:
                self._cache.clear()
                self._auctions_cache.clear()
            else:
                slug = normalize_wm_user_slug(ign)
                self._cache.pop(slug, None)
                self._auctions_cache.pop(slug, None)

    def get_cached_auctions(
        self,
        ign: str,
        *,
        include_hidden: bool = True,
        allow_stale: bool = False,
    ) -> Optional[List[WMUserAuction]]:
        """Return cached user auctions if present & within TTL (or any age if `allow_stale`)."""
        slug = normalize_wm_user_slug(ign)
        if not slug:
            return None
        now = time.monotonic()
        with self._lock:
            entry = self._auctions_cache.get(slug)
            if entry is None:
                return None
            fetched_ts, _wall_ts, auctions = entry
            if allow_stale or (now - fetched_ts) <= self._cache_ttl_sec:
                return list(auctions) if include_hidden else [a for a in auctions if a.visible]
        return None

    def get_cached_auctions_wall_time(self, ign: str) -> float:
        """Return wall-clock epoch timestamp of cached user auctions (0.0 if absent)."""
        slug = normalize_wm_user_slug(ign)
        if not slug:
            return 0.0
        with self._lock:
            entry = self._auctions_cache.get(slug)
            return float(entry[1]) if entry is not None else 0.0

    def fetch_user_auctions(
        self,
        ign: str,
        *,
        force_refresh: bool = False,
        include_hidden: bool = True,
    ) -> Tuple[str, List[WMUserAuction], bool]:
        """Fetch player's public WM v1 auctions synchronously (background thread only).

        Uses `GET /v1/profile/{ign}/auctions` under the shared global rate limiter with
        429 stale-cache fallback. Returns `(status, auctions, from_cache)`.
        """
        slug = normalize_wm_user_slug(ign)
        if not slug:
            return "no_ign", [], False

        if not force_refresh:
            cached = self.get_cached_auctions(ign, include_hidden=include_hidden)
            if cached is not None:
                return "ok", cached, True

        if not self._respect_rate_limit():
            stale = self.get_cached_auctions(ign, include_hidden=include_hidden, allow_stale=True)
            if stale is not None:
                return "ok", stale, True
            return "rate_limited", [], False

        quoted_slug = urllib.parse.quote(slug, safe="-_.")
        url = WM_V1_USER_AUCTIONS_URL.format(slug=quoted_slug)
        try:
            code, payload = self._http_getter(url, self._timeout_sec)
            if code == 429:
                self._rate_limiter.mark_rate_limited()
                stale = self.get_cached_auctions(ign, include_hidden=include_hidden, allow_stale=True)
                return ("ok", stale, True) if stale is not None else ("rate_limited", [], False)
            if code == 200 and isinstance(payload, dict):
                all_auctions = parse_wm_user_auctions_payload(
                    payload, include_hidden=True, include_closed=False
                )
                with self._lock:
                    self._auctions_cache[slug] = (time.monotonic(), time.time(), all_auctions)
                result = list(all_auctions) if include_hidden else [a for a in all_auctions if a.visible]
                return "ok", result, False
            if code == 404:
                return "not_found", [], False
        except Exception:
            pass

        stale = self.get_cached_auctions(ign, include_hidden=include_hidden, allow_stale=True)
        if stale is not None:
            return "ok", stale, True
        return "error", [], False

    def _respect_rate_limit(self) -> bool:
        """Sleep briefly if needed to stay strictly under 3 req/s. Returns False if in 429 cooldown."""
        return self._rate_limiter.acquire()

    def fetch_user_orders(
        self,
        ign: str,
        *,
        force_refresh: bool = False,
        include_hidden: bool = False,
    ) -> Tuple[str, List[WMUserOrder], bool]:
        """Fetch player's public WM orders synchronously (call from background thread only).

        Returns `(fetch_status, orders, from_cache)` where `fetch_status` is one of:
        `"ok"`, `"no_ign"`, `"rate_limited"`, `"not_found"`, `"error"`.
        """
        slug = normalize_wm_user_slug(ign)
        if not slug:
            return "no_ign", [], False

        if not force_refresh:
            cached = self.get_cached_orders(ign, include_hidden=include_hidden)
            if cached is not None:
                return "ok", cached, True

        if not self._respect_rate_limit():
            stale = self.get_cached_orders(ign, include_hidden=include_hidden, allow_stale=True)
            if stale is not None:
                return "ok", stale, True
            return "rate_limited", [], False

        quoted_slug = urllib.parse.quote(slug, safe="-_.")
        v2_url = WM_V2_USER_ORDERS_URL.format(slug=quoted_slug)
        try:
            status_code, payload = self._http_getter(v2_url, self._timeout_sec)
            if status_code == 429:
                self._rate_limiter.mark_rate_limited()
                stale = self.get_cached_orders(ign, include_hidden=include_hidden, allow_stale=True)
                return ("ok", stale, True) if stale is not None else ("rate_limited", [], False)

            if status_code == 200 and isinstance(payload, dict):
                all_orders = parse_wm_user_orders_payload(
                    payload, dictionary=self._dict, include_hidden=True
                )
                with self._lock:
                    self._cache[slug] = (time.monotonic(), time.time(), all_orders)
                result = list(all_orders) if include_hidden else [o for o in all_orders if o.visible]
                return "ok", result, False

            # Fallback to WM v1 public user orders endpoint when v2 returns 404 or non-200
            if status_code in (404, 400, 500, 502, 503):
                if not self._respect_rate_limit():
                    stale = self.get_cached_orders(ign, include_hidden=include_hidden, allow_stale=True)
                    return ("ok", stale, True) if stale is not None else ("rate_limited", [], False)
                v1_url = WM_V1_USER_ORDERS_URL.format(slug=quoted_slug)
                v1_code, v1_payload = self._http_getter(v1_url, self._timeout_sec)
                if v1_code == 429:
                    self._rate_limiter.mark_rate_limited()
                    stale = self.get_cached_orders(ign, include_hidden=include_hidden, allow_stale=True)
                    return ("ok", stale, True) if stale is not None else ("rate_limited", [], False)
                if v1_code == 200 and isinstance(v1_payload, dict):
                    all_orders = parse_wm_user_orders_payload(
                        v1_payload, dictionary=self._dict, include_hidden=True
                    )
                    with self._lock:
                        self._cache[slug] = (time.monotonic(), time.time(), all_orders)
                    result = (
                        list(all_orders) if include_hidden else [o for o in all_orders if o.visible]
                    )
                    return "ok", result, False
                if v1_code == 404:
                    return "not_found", [], False
        except Exception:
            pass

        stale = self.get_cached_orders(ign, include_hidden=include_hidden, allow_stale=True)
        if stale is not None:
            return "ok", stale, True
        return "error", [], False

    def verify_cached(self, ign: str, trade: ParsedTradeWhisper) -> Optional[PriceCheckResult]:
        """Instant 0ms verification from in-memory cache (returns None if cache miss)."""
        if not normalize_wm_user_slug(ign):
            return PriceCheckResult(
                status="no_ign",
                offer_platinum=trade.offer_platinum,
                summary_zh="ℹ 未设置游戏 ID，暂未核对 WM 挂单",
                summary_en="ℹ Set your IGN in Settings to verify WM order prices",
                from_cache=False,
            )
        cached = self.get_cached_orders(ign, include_hidden=False)
        if cached is None:
            return None
        return verify_trade_offer(trade, cached, from_cache=True)

    def fetch_and_verify(
        self,
        ign: str,
        trade: ParsedTradeWhisper,
        *,
        force_refresh: bool = True,
    ) -> PriceCheckResult:
        """Fetch/refresh public WM orders (respecting rate limits) and verify the trade offer."""
        if not normalize_wm_user_slug(ign):
            return PriceCheckResult(
                status="no_ign",
                offer_platinum=trade.offer_platinum,
                summary_zh="ℹ 未设置游戏 ID，暂未核对 WM 挂单",
                summary_en="ℹ Set your IGN in Settings to verify WM order prices",
                from_cache=False,
            )

        status, orders, from_cache = self.fetch_user_orders(
            ign, force_refresh=force_refresh, include_hidden=False
        )
        if status == "ok":
            return verify_trade_offer(trade, orders, from_cache=from_cache)
        if status == "rate_limited":
            return PriceCheckResult(
                status="rate_limited",
                offer_platinum=trade.offer_platinum,
                summary_zh="ℹ WM 接口限流中，稍后自动恢复核对",
                summary_en="ℹ WM API rate-limited; skipping verification briefly",
                from_cache=False,
            )
        if status == "not_found":
            return PriceCheckResult(
                status="no_order",
                offer_platinum=trade.offer_platinum,
                summary_zh=f"⚠️ 未找到 WM 用户「{ign.strip()}」的公开挂单",
                summary_en=f"⚠️ WM user '{ign.strip()}' not found or no public orders",
                from_cache=False,
            )
        return PriceCheckResult(
            status="error",
            offer_platinum=trade.offer_platinum,
            summary_zh="ℹ WM 挂单核对超时（已静默忽略）",
            summary_en="ℹ WM order check timed out (ignored)",
            from_cache=False,
        )


# Shared module-level singletons reused across the application
LOCAL_ITEM_DICT = LocalItemDictionary()
WM_ORDER_VERIFIER = WMUserOrderVerifier(
    dictionary=LOCAL_ITEM_DICT,
    rate_limiter=WM_GLOBAL_RATE_LIMITER,
)
WM_MARKET_CACHE = WMMarketPriceCache(rate_limiter=WM_GLOBAL_RATE_LIMITER)
WM_VOLUME_CACHE = WMItemVolumeCache(rate_limiter=WM_GLOBAL_RATE_LIMITER)
