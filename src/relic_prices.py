"""Void Relic (开核桃) Prime reward instant local price & Ducat lookup engine.

Fetches all tradable Prime parts' ZH/EN names, recent 24h average platinum price,
and Ducat value in TWO lightweight bulk requests to Warframe.market:
  1. `https://api.warframe.market/v2/items` (`Language: zh-hans`) -> ~759 Prime items
  2. `https://api.warframe.market/v1/tools/ducats`                -> live 24h `wa_price`, `median`, `ducats`

Caches results atomically to `data/prime_prices.json` and keeps an indexed
in-memory dictionary for sub-millisecond (`< 1ms`) fuzzy matching when F9 is
pressed in `[Mode 4/4] Relic Rewards`.
"""

from __future__ import annotations

import difflib
import json
import re
import threading
import time
import urllib.request
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from src.data_updater import extract_wm_item_thumb, get_data_dir, resolve_icon_category

WM_V2_ITEMS_URL = "https://api.warframe.market/v2/items"
WM_V1_DUCATS_URL = "https://api.warframe.market/v1/tools/ducats"
WFCD_RELICS_URLS = (
    "https://fastly.jsdelivr.net/gh/WFCD/warframe-items@master/data/json/Relics.json",
    "https://cdn.jsdelivr.net/gh/WFCD/warframe-items@master/data/json/Relics.json",
    "https://raw.githubusercontent.com/WFCD/warframe-items/master/data/json/Relics.json",
)
DEFAULT_PRIME_PRICES_FILENAME = "prime_prices.json"
DEFAULT_WM_ITEMS_DICT_FILENAME = "wm_items_dict.json"
HTTP_TIMEOUT_SEC = 16

# Common Void Relic UI chrome text that is NOT a reward name
_RELIC_NOISE_PATTERNS = (
    "选择奖励",
    "選擇獎勵",
    "虚空遗物",
    "虛空遺物",
    "奖励选择",
    "獎勵選擇",
    "已拥有",
    "已擁有",
    "已制造",
    "已製造",
    "制作完成",
    "製作完成",
    "剩余时间",
    "剩餘時間",
    "select reward",
    "void fissure",
    "owned",
    "crafted",
    "vaulted",
)

# Common Prime part suffixes (used to merge wrapped 2-line OCR reward labels)
_PART_SUFFIX_KEYWORDS = (
    "蓝图",
    "机体",
    "系统",
    "头部神经光元",
    "枪管",
    "枪机",
    "枪托",
    "握柄",
    "刀刃",
    "拳套",
    "弓臂",
    "弓弦",
    "连接器",
    "饰物",
    "外壳",
    "头部",
    "翅膀",
    "动力装置",
    "blueprint",
    "chassis",
    "systems",
    "neuroptics",
    "barrel",
    "receiver",
    "stock",
    "handle",
    "blade",
    "gauntlet",
    "limb",
    "string",
    "link",
    "ornament",
    "carapace",
    "cerebrum",
    "harness",
    "wings",
)


# Evergreen Prime weapons that NEVER enter the Prime Vault (classic "Prime Junk" for Ducats)
EVERGREEN_PRIME_WEAPON_SLUGS: Tuple[str, ...] = (
    "braton_prime",
    "burston_prime",
    "paris_prime",
    "lex_prime",
    "bronco_prime",
    "akbronco_prime",
    "fang_prime",
    "orthos_prime",
)
_EVERGREEN_PRIME_NAME_TOKENS: Tuple[str, ...] = (
    "braton prime",
    "burston prime",
    "paris prime",
    "lex prime",
    "bronco prime",
    "akbronco prime",
    "fang prime",
    "orthos prime",
    "布莱顿 prime",
    "伯斯顿 prime",
    "帕里斯 prime",
    "雷克斯 prime",
    "野马 prime",
    "双持野马 prime",
    "狼牙 prime",
    "欧特鲁斯 prime",
)


def is_evergreen_prime_junk(name_en: str = "", name_zh: str = "", slug: str = "") -> bool:
    """Return True if the item belongs to the 8 classic never-vaulted Evergreen Prime weapons."""
    sl = str(slug or "").strip().lower()
    if sl and any(sl == p or sl.startswith(f"{p}_") for p in EVERGREEN_PRIME_WEAPON_SLUGS):
        return True
    en_l = str(name_en or "").strip().lower()
    zh_l = str(name_zh or "").strip().lower()
    return any(tok in en_l or tok in zh_l for tok in _EVERGREEN_PRIME_NAME_TOKENS)


def should_convert_to_ducats(
    ducats: int,
    plat_price: Optional[float],
    *,
    is_vaulted: bool = False,
    is_evergreen: bool = False,
) -> bool:
    """Return True when a Prime part is better converted to Ducats than sold individually on WM.

    Aligned with real Warframe Prime Junk economics (15d=1p, 45d=3p, 100d=10p):
      - Evergreen never-vaulted weapons (Bronco/Braton/Paris/Lex/Fang/Orthos/Burston/Akbronco)
      - Unvaulted 15-ducat parts <= 3p (rarely sell individually on WM)
      - Unvaulted 45-ducat parts <= 5p (rarely sell individually on WM)
      - Any part with Ducats/Plat >= 10 (e.g. 100-ducat part <= 10p)
    """
    if is_evergreen:
        return True
    if ducats <= 0 or plat_price is None or plat_price <= 0:
        return False
    p = float(plat_price)
    if (float(ducats) / p) >= 10.0:
        return True
    if not is_vaulted:
        if ducats <= 15 and p <= 3.0:
            return True
        if ducats <= 45 and p <= 5.0:
            return True
    return False


def get_prime_prices_path() -> Path:
    return get_data_dir() / DEFAULT_PRIME_PRICES_FILENAME


def get_wm_items_dict_path() -> Path:
    return get_data_dir() / DEFAULT_WM_ITEMS_DICT_FILENAME


def save_wm_items_dict_from_v2(
    v2_items: Sequence[Dict[str, Any]],
    target_path: Optional[str | Path] = None,
) -> int:
    """Persist compact full Warframe.market ZH/EN item dictionary from `/v2/items` payload.

    Each item stores `[item_id, slug, en_name, zh_name]` (plus optional 5th integer `max_rank`
    for Mods / Arcanes) for sub-millisecond local lookup during whisper translation, WM public
    order price verification, and the My Orders dashboard.
    """
    rows: List[List[Any]] = []
    seen: set[str] = set()
    for item in v2_items:
        if not isinstance(item, dict):
            continue
        slug = str(item.get("slug") or "").strip().lower()
        if not slug or slug in seen:
            continue
        iid = str(item.get("id") or "").strip()
        i18n = item.get("i18n") or {}
        en_name = str((i18n.get("en") or {}).get("name") or "").strip()
        zh_name = str((i18n.get("zh-hans") or {}).get("name") or "").strip()
        if not en_name and not zh_name:
            continue
        seen.add(slug)
        raw_max_rank = item.get("maxRank")
        max_rank_val = (
            int(raw_max_rank)
            if isinstance(raw_max_rank, (int, float))
            and not isinstance(raw_max_rank, bool)
            and int(raw_max_rank) > 0
            else None
        )
        thumb = extract_wm_item_thumb(item)
        tags = item.get("tags") or []
        icon_cat = resolve_icon_category(tags, item_name=en_name or zh_name, mod_rank=max_rank_val)
        row: List[Any] = [iid, slug, en_name or zh_name, zh_name or en_name, max_rank_val, thumb, icon_cat]
        rows.append(row)
    if not rows:
        return 0
    rows.sort(key=lambda r: str(r[1]))
    dest = Path(target_path) if target_path else get_wm_items_dict_path()
    dest.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": 2,
        "updated_at_iso": datetime.now(tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": WM_V2_ITEMS_URL,
        "item_count": len(rows),
        "items": rows,
    }
    tmp = dest.with_suffix(dest.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    tmp.replace(dest)
    return len(rows)


def _normalize_key(text: str) -> str:
    cleaned = re.sub(r"[\s·•\-_:：|（）()\[\]【】]+", "", (text or "").strip().lower())
    return cleaned


def _strip_blueprint_suffix(norm_key: str) -> str:
    for suf in ("蓝图", "藍圖", "blueprint"):
        if norm_key.endswith(suf) and len(norm_key) > len(suf) + 2:
            return norm_key[: -len(suf)]
    # Handle 2-line wrap where "蓝图" split into line1 "...蓝" + line2 "图" (e.g. "Lavos Prime 机体 蓝")
    for suf in ("蓝", "藍"):
        if norm_key.endswith(suf) and len(norm_key) > len(suf) + 4 and "prime" in norm_key:
            return norm_key[: -len(suf)]
    return norm_key


def _is_forma_text(text: str) -> bool:
    low = _normalize_key(text)
    if not low:
        return False
    return low in ("forma", "forma蓝图", "formablueprint", "福马", "福马蓝图") or (
        "forma" in low and "prime" not in low and len(low) <= 16
    )


# Single-character Chinese wrap fragments that RapidOCR may emit on line 2/3 of inventory cards
_SINGLE_CJK_WRAP_CHARS = frozenset(
    "图圖蓝藍枪槍管机機托刃柄弦臂头頭体體统統元套壳殼饰飾物件盘盤翼尾首身链鏈环環核甲弓刀剑劍拳"
)


def _pre_split_multi_prime_box(
    text: str,
    x0: float,
    x1: float,
    y0: float,
    y1: float,
) -> List[Tuple[str, float, float, float, float]]:
    """Split a single OCR box horizontally if RapidOCR glued 2+ adjacent Prime cards into one box.

    Example: `'Zephyr Prime 蓝·Zephyr Prime头'` spanning columns 4 & 5 splits cleanly into
    `('Zephyr Prime 蓝', col4_x)` and `('Zephyr Prime头', col5_x)` proportional to character spans.
    """
    raw = (text or "").strip()
    if not raw:
        return []
    prime_hits = list(re.finditer(r"prime", raw, re.IGNORECASE))
    if len(prime_hits) < 2:
        return [(raw, x0, x1, y0, y1)]

    split_spans: List[Tuple[int, int]] = []
    cur_start = 0
    for idx in range(len(prime_hits) - 1):
        p_cur = prime_hits[idx]
        p_nxt = prime_hits[idx + 1]
        between = raw[p_cur.end() : p_nxt.start()]
        cut_rel: Optional[int] = None

        # Prefer an explicit separator (dot/pipe/space) right before the next item's weapon name token
        m_sep = re.search(
            r"[\s·•|._,]+(?=[^\s·•|._,]+\s*$)",
            between,
        )
        if m_sep is not None:
            cut_rel = m_sep.start()
            next_rel = m_sep.end()
        else:
            # Fallback: CJK-to-ASCII boundary (e.g. "蓝Zephyr")
            m_b = re.search(r"(?<=[\u4e00-\u9fff])(?=[A-Za-z])", between)
            if m_b is not None:
                cut_rel = m_b.start()
                next_rel = m_b.end()
            else:
                next_rel = 0

        if cut_rel is not None:
            seg_end = p_cur.end() + cut_rel
            nxt_start = p_cur.end() + next_rel
            if seg_end > cur_start:
                split_spans.append((cur_start, seg_end))
                cur_start = nxt_start

    if cur_start < len(raw):
        split_spans.append((cur_start, len(raw)))

    if len(split_spans) < 2:
        return [(raw, x0, x1, y0, y1)]

    total_len = float(max(1, len(raw)))
    box_w = max(1.0, x1 - x0)
    out: List[Tuple[str, float, float, float, float]] = []
    for s0, s1 in split_spans:
        seg_txt = raw[s0:s1].strip(" ·•|._,")
        if not seg_txt:
            continue
        sx0 = x0 + (s0 / total_len) * box_w
        sx1 = x0 + (s1 / total_len) * box_w
        out.append((seg_txt, sx0, sx1, y0, y1))
    return out if len(out) >= 2 else [(raw, x0, x1, y0, y1)]


def _is_snip_noise_box(text: str) -> bool:
    """Noise filter for 2D snip OCR boxes (preserves single-char CJK wrapped suffixes like '图'/'管')."""
    t = (text or "").strip()
    if not t:
        return True
    if len(t) == 1:
        return t not in _SINGLE_CJK_WRAP_CHARS
    if _is_noise_line(t):
        return True
    low = t.lower()
    if "prime" in low or "forma" in low or "福马" in t:
        return False
    if any(k in low for k in _PART_SUFFIX_KEYWORDS):
        return False
    # Filter short digit-heavy UI counters / badge artifacts (e.g. "014", "O15", "45业", "8|45", "业36")
    compact = re.sub(r"\s+", "", t)
    digits = sum(1 for ch in compact if ch.isdigit())
    if digits > 0 and len(compact) <= 8 and (digits / float(len(compact))) >= 0.40:
        return True
    return False


def _is_noise_line(text: str) -> bool:
    t = (text or "").strip()
    if len(t) < 2:
        return True
    if re.fullmatch(r"[\d\s.,:%/+\-xX秒s]+", t):
        return True
    low = t.lower()
    if any(p in low for p in _RELIC_NOISE_PATTERNS):
        return True
    return False


@dataclass
class PrimeItemPrice:
    """Cached market & Ducat value for one tradable Prime part."""

    item_id: str
    slug: str
    zh_name: str
    en_name: str
    plat_price: float
    ducats: int
    volume: int = 0
    vaulted: bool = False
    thumb: str = ""

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        if not d.get("thumb"):
            d.pop("thumb", None)
        return d


@dataclass
class RelicRewardMatch:
    """Resolved reward entry displayed in the Void Relic comparison overlay."""

    raw_text: str
    matched_zh: str
    matched_en: str
    plat_price: Optional[float]  # None for Forma / unknown
    ducats: int
    is_forma: bool = False
    is_matched: bool = False
    is_best_plat: bool = False
    is_best_ducats: bool = False
    is_vaulted: bool = False
    is_evergreen_junk: bool = False
    recommend_rank: int = 0  # 1=1st recommendation (Gold), 2=2nd recommendation (Silver), 0=Normal
    match_score: float = 0.0
    column_center_x_ratio: Optional[float] = None
    box_norm_rect: Optional[Tuple[float, float, float, float]] = None  # (x0_r, y0_r, x1_r, y1_r) in snip crop
    item_slug: str = ""
    item_category: str = "prime"  # "prime" | "relic" | "mod" | "arcane" | "other"
    max_rank: Optional[int] = None
    relic_subtype: str = ""  # "" | "intact" | "exceptional" | "flawless" | "radiant"
    wm_live_price: Optional[float] = None  # Live WM ingame sell best price (R0 / intact / subtype)
    wm_max_rank_price: Optional[float] = None  # Live WM ingame sell best price (Max Rank for Mods/Arcanes)
    wm_order_count: int = 0
    wm_price_status: str = ""  # "" | "loading" | "live" | "no_orders" | "rate_limited" | "error"

    def display_name(self, lang: str = "zh_CN") -> str:
        if self.is_forma:
            return "Forma 蓝图" if lang in ("zh_CN", "zh_TW") else "Forma Blueprint"
        if lang not in ("zh_CN", "zh_TW"):
            return self.matched_en or self.matched_zh or self.raw_text
        return self.matched_zh or self.matched_en or self.raw_text

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _extract_box_geometry(box: Any) -> Tuple[str, float, float, float, float]:
    """Extract `(text, x_min, x_max, y_min, y_max)` from an `OCRBox`, dict, or `(bbox, text, score)`."""
    if isinstance(box, dict):
        text = str(box.get("text") or "").strip()
        pts = box.get("bbox") or []
    elif hasattr(box, "text") and hasattr(box, "bbox"):
        text = str(box.text or "").strip()
        pts = box.bbox or []
    elif isinstance(box, (list, tuple)) and len(box) >= 2:
        pts, text = box[0], str(box[1] or "").strip()
    else:
        return "", 0.0, 0.0, 0.0, 0.0

    if not pts:
        return text, 0.0, 0.0, 0.0, 0.0
    xs = [float(p[0]) for p in pts]
    ys = [float(p[1]) for p in pts]
    return text, min(xs), max(xs), min(ys), max(ys)


def _split_glued_prime_string(text: str) -> List[str]:
    """Safety net: if one OCR box accidentally glued 2+ Prime/Forma rewards together, split them cleanly.

    Handles both:
      1. Full/partial part suffix between two items (spaced or tightly glued, e.g.
         `"Yareli Prime 机体 蓝图 收割者 Prime 握柄"` or `"Forma 蓝图HydroidPrime头部神"`).
      2. Wrapped first-lines where card A ends right after `Prime` and card B's name
         starts immediately with or without a space (e.g.
         `"海波斯库拉对剑 PrimeHydroidPrime头部神"` ->
         `["海波斯库拉对剑 Prime", "HydroidPrime头部神"]`).
    """
    cleaned = re.sub(r"\s+", " ", (text or "").strip())
    if not cleaned:
        return []
    anchors = list(re.finditer(r"prime|forma|福马", cleaned, re.IGNORECASE))
    if len(anchors) <= 1:
        return [cleaned]

    extra_part_tokens = (
        "头部神经光元",
        "头部神",
        "上弓臂",
        "下弓臂",
        "总图",
        "upper limb",
        "lower limb",
        "grip",
        "pouch",
        "stars",
        "hilt",
        "guard",
        "chain",
        "boot",
        "band",
        "buckle",
    )
    all_suffixes = sorted(set(_PART_SUFFIX_KEYWORDS) | set(extra_part_tokens), key=len, reverse=True)
    suffix_alt = "|".join(re.escape(k) for k in all_suffixes)
    gap_part_re = re.compile(
        rf"^\s*((?:(?:上|下)?(?:{suffix_alt}))(?:\s*(?:蓝图|blueprint|蓝))?)",
        re.IGNORECASE,
    )

    parts: List[str] = []
    start = 0
    for idx in range(len(anchors) - 1):
        m_prev = anchors[idx]
        m_next = anchors[idx + 1]
        gap = cleaned[m_prev.end() : m_next.start()]
        m_part = gap_part_re.match(gap)
        if m_part:
            # Consume the leading part suffix (and optional trailing Blueprint/蓝 wrap) for item `idx`
            split_pos = m_prev.end() + m_part.end(1)
        else:
            # No part suffix after `Prime` (e.g. part wrapped to line 2) -> entire gap is next item's name
            split_pos = m_prev.end()

        seg = cleaned[start:split_pos].strip()
        rem = cleaned[split_pos:].strip()
        if seg and rem:
            parts.append(seg)
            start = split_pos

    tail = cleaned[start:].strip()
    if tail:
        parts.append(tail)
    return parts if len(parts) >= 2 else [cleaned]


def split_ocr_boxes_into_relic_columns_with_centers(
    boxes: Sequence[Any],
    image_width: int = 0,
    max_columns: int = 4,
) -> List[Tuple[str, Optional[float]]]:
    """Group RapidOCR text boxes into 1..4 dynamic horizontal reward columns by X clustering.

    Automatically handles 1 (solo), 2 (duo), 3 (trio), and 4 (full squad) Void Relic
    layouts — including centered 1/2/3-card screens where fixed 4-bucket slicing would
    otherwise split centered reward names across bucket boundaries.

    Returns:
        List of `(assembled_text, center_x_ratio_in_roi_or_None)` ordered left-to-right.
    """
    parsed: List[Tuple[str, float, float, float, float, float, float]] = []
    eff_width = float(image_width) if image_width and image_width > 0 else 0.0
    slot_w_est = (eff_width / float(max_columns)) if eff_width > 0 else 0.0

    for box in boxes:
        text, x_min, x_max, y_min, y_max = _extract_box_geometry(box)
        is_single_cjk_wrap = len(text) == 1 and text in _SINGLE_CJK_WRAP_CHARS
        if not text or (not is_single_cjk_wrap and _is_noise_line(text)):
            continue
        box_w = x_max - x_min
        # If a single OCR detector box spanned > 1.35 card widths and glued 2+ Prime names, split first
        if slot_w_est > 0 and box_w > slot_w_est * 1.35:
            split_pieces = _split_glued_prime_string(text)
            if len(split_pieces) >= 2:
                sub_w = box_w / float(len(split_pieces))
                y_center = (y_min + y_max) / 2.0
                for si, sp in enumerate(split_pieces):
                    sx0 = x_min + si * sub_w
                    sx1 = x_min + (si + 1) * sub_w
                    parsed.append((sp, sx0, sx1, y_min, y_max, (sx0 + sx1) / 2.0, y_center))
                continue
        x_center = (x_min + x_max) / 2.0
        y_center = (y_min + y_max) / 2.0
        parsed.append((text, x_min, x_max, y_min, y_max, x_center, y_center))

    if not parsed:
        return []

    # Estimate single reward card width (Warframe uses fixed card width ~= ROI_width / 4 for 1..4 rewards)
    if slot_w_est > 0:
        card_w = slot_w_est
    else:
        span = max(p[2] for p in parsed) - min(p[1] for p in parsed)
        card_w = max(120.0, span / float(max_columns)) if span >= 240.0 else max(180.0, span + 40.0)

    # Dynamic 1D X-center & horizontal-span clustering (works seamlessly for 1, 2, 3, or 4 centered cards!)
    center_gap_thresh = card_w * 0.58
    max_cluster_span = card_w * 1.18

    by_x = sorted(parsed, key=lambda p: p[5])
    clusters: List[List[Tuple[str, float, float, float, float, float, float]]] = [[by_x[0]]]
    for item in by_x[1:]:
        prev_cluster = clusters[-1]
        cl_center = sum(p[5] for p in prev_cluster) / len(prev_cluster)
        cl_xmin = min(p[1] for p in prev_cluster)
        cl_xmax = max(p[2] for p in prev_cluster)
        merged_span = max(cl_xmax, item[2]) - min(cl_xmin, item[1])
        same_col = (
            abs(item[5] - cl_center) <= center_gap_thresh
            and merged_span <= max_cluster_span
        )
        if same_col:
            prev_cluster.append(item)
        else:
            clusters.append([item])

    # Assemble each cluster strictly top-to-bottom (NEVER across columns)
    column_entries: List[Tuple[str, Optional[float]]] = []
    for col_boxes in clusters:
        col_boxes.sort(key=lambda p: (p[6], p[1]))
        v_rows: List[List[Tuple[str, float, float, float, float, float, float]]] = []
        for item in col_boxes:
            placed = False
            h_item = max(8.0, item[4] - item[3])
            for vr in v_rows:
                avg_y = sum(x[6] for x in vr) / len(vr)
                avg_h = sum(max(8.0, x[4] - x[3]) for x in vr) / len(vr)
                if abs(item[6] - avg_y) <= max(8.0, min(h_item, avg_h) * 0.55):
                    vr.append(item)
                    placed = True
                    break
            if not placed:
                v_rows.append([item])

        v_rows.sort(key=lambda vr: sum(x[6] for x in vr) / len(vr))
        row_strings: List[str] = []
        for vr in v_rows:
            vr.sort(key=lambda x: x[1])
            row_txt = " ".join(x[0].strip() for x in vr if x[0].strip()).strip()
            if row_txt:
                row_strings.append(row_txt)

        joined = re.sub(r"\s+", " ", " ".join(row_strings)).strip()
        if not joined or _is_noise_line(joined):
            continue

        cl_x0 = min(p[1] for p in col_boxes)
        cl_x1 = max(p[2] for p in col_boxes)
        cl_xc = (cl_x0 + cl_x1) / 2.0

        segs = [s for s in _split_glued_prime_string(joined) if s and not _is_noise_line(s)]
        if len(segs) >= 2 and eff_width > 0:
            seg_w = max(1.0, (cl_x1 - cl_x0) / float(len(segs)))
            for si, seg in enumerate(segs):
                ratio = max(0.0, min(1.0, (cl_x0 + (si + 0.5) * seg_w) / eff_width))
                column_entries.append((seg, round(ratio, 4)))
        else:
            ratio = round(max(0.0, min(1.0, cl_xc / eff_width)), 4) if eff_width > 0 else None
            for seg in segs:
                column_entries.append((seg, ratio))

    return column_entries[:max_columns]


def split_ocr_boxes_into_relic_columns(
    boxes: Sequence[Any],
    image_width: int = 0,
    max_columns: int = 4,
) -> List[str]:
    """Group RapidOCR text boxes into 1..4 independent horizontal reward strings."""
    return [
        txt
        for txt, _ratio in split_ocr_boxes_into_relic_columns_with_centers(
            boxes,
            image_width=image_width,
            max_columns=max_columns,
        )
    ]


def _http_get_json(url: str, timeout: int = HTTP_TIMEOUT_SEC) -> Any:
    from src.wm_rate_limit import WM_GLOBAL_RATE_LIMITER, build_wm_headers, is_warframe_market_url

    is_wm = is_warframe_market_url(url)
    if is_wm and not WM_GLOBAL_RATE_LIMITER.acquire():
        raise urllib.error.HTTPError(url, 429, "WM rate-limit cooldown", hdrs=None, fp=None)  # type: ignore[arg-type]
    headers = build_wm_headers(language="zh-hans", platform="pc")
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if is_wm and exc.code == 429:
            WM_GLOBAL_RATE_LIMITER.mark_rate_limited()
        raise


def build_vaulted_part_map_from_relics(relics_data: Sequence[Dict[str, Any]]) -> Dict[str, bool]:
    """Compute `{normalized_en_part_key: is_vaulted}` from WFCD `Relics.json`.

    Ground-truth rule:
      - Inspects all `Intact` Void Relics.
      - A relic is currently unvaulted (farmable) iff `not relic.get("vaulted", True)`
        or it has active mission `drops`.
      - A Prime part is `vaulted=False` if AT LEAST ONE unvaulted relic contains it,
        and `vaulted=True` if ALL relics containing it are vaulted.
    """
    part_has_unvaulted: Dict[str, bool] = {}
    for rel in relics_data:
        if not isinstance(rel, dict):
            continue
        name = str(rel.get("name") or "")
        if not name.endswith("Intact"):
            continue
        is_unvaulted_relic = (not bool(rel.get("vaulted", True))) or bool(rel.get("drops"))
        for rw in rel.get("rewards") or []:
            if not isinstance(rw, dict):
                continue
            item_obj = rw.get("item")
            if not isinstance(item_obj, dict):
                continue
            part_name = str(item_obj.get("name") or "").strip()
            if not part_name or _is_forma_text(part_name):
                continue
            nk = _normalize_key(part_name)
            bk = _strip_blueprint_suffix(nk)
            for key in (nk, bk):
                if not key:
                    continue
                if is_unvaulted_relic:
                    part_has_unvaulted[key] = True
                elif key not in part_has_unvaulted:
                    part_has_unvaulted[key] = False
    return {k: (not has_uv) for k, has_uv in part_has_unvaulted.items()}


def fetch_wfcd_relics_vaulted_map(timeout: int = HTTP_TIMEOUT_SEC) -> Dict[str, bool]:
    """Fetch `WFCD/warframe-items` `Relics.json` (CDN + GitHub fallback) and build vaulted map."""
    for url in WFCD_RELICS_URLS:
        try:
            data = _http_get_json(url, timeout=timeout)
            if isinstance(data, list) and data:
                vmap = build_vaulted_part_map_from_relics(data)
                if vmap:
                    return vmap
        except Exception:
            continue
    return {}


def build_prime_price_records(
    v2_items: Sequence[Dict[str, Any]],
    ducats_payload: Dict[str, Any],
    vaulted_part_map: Optional[Dict[str, bool]] = None,
    fallback_vaulted_by_slug: Optional[Dict[str, bool]] = None,
) -> List[PrimeItemPrice]:
    """Join WM v2 items metadata with WM v1 tools/ducats 24h price snapshot & WFCD Vault status."""
    by_id: Dict[str, Dict[str, Any]] = {}
    for item in v2_items:
        if not isinstance(item, dict):
            continue
        iid = str(item.get("id") or "").strip()
        if iid:
            by_id[iid] = item

    # Prefer 24h `previous_day` snapshot for smoother averages, fallback to `previous_hour`
    rows = ducats_payload.get("previous_day") or ducats_payload.get("previous_hour") or []
    price_by_id: Dict[str, Dict[str, Any]] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        iid = str(row.get("item") or "").strip()
        if iid:
            price_by_id[iid] = row

    records: List[PrimeItemPrice] = []
    seen_slugs = set()

    for iid, item in by_id.items():
        tags = set(item.get("tags") or [])
        if "prime" not in tags or "set" in tags:
            continue
        slug = str(item.get("slug") or "").strip()
        if not slug or slug in seen_slugs:
            continue

        i18n = item.get("i18n") or {}
        zh_name = str((i18n.get("zh-hans") or {}).get("name") or "").strip()
        en_name = str((i18n.get("en") or {}).get("name") or "").strip()
        if not zh_name and not en_name:
            continue

        prow = price_by_id.get(iid) or {}
        raw_plat = prow.get("wa_price")
        if not isinstance(raw_plat, (int, float)) or raw_plat <= 0:
            raw_plat = prow.get("median")
        if not isinstance(raw_plat, (int, float)) or raw_plat <= 0:
            raw_plat = prow.get("plat_worth")
        plat_val = round(float(raw_plat), 1) if isinstance(raw_plat, (int, float)) and raw_plat > 0 else 0.0

        raw_ducats = prow.get("ducats")
        if not isinstance(raw_ducats, (int, float)):
            raw_ducats = item.get("ducats", 0)
        ducats_val = int(raw_ducats) if isinstance(raw_ducats, (int, float)) and raw_ducats >= 0 else 0

        vol = prow.get("volume", 0)
        vol_int = int(vol) if isinstance(vol, (int, float)) else 0

        # Only keep relic-relevant Prime parts (ducats > 0 or price > 0)
        if ducats_val <= 0 and plat_val <= 0:
            continue

        is_vaulted = bool(item.get("vaulted", False))
        if vaulted_part_map:
            ek = _normalize_key(en_name)
            ekb = _strip_blueprint_suffix(ek)
            if ek in vaulted_part_map:
                is_vaulted = bool(vaulted_part_map[ek])
            elif ekb in vaulted_part_map:
                is_vaulted = bool(vaulted_part_map[ekb])
        elif fallback_vaulted_by_slug and slug in fallback_vaulted_by_slug:
            is_vaulted = bool(fallback_vaulted_by_slug[slug])

        seen_slugs.add(slug)
        records.append(
            PrimeItemPrice(
                item_id=iid,
                slug=slug,
                zh_name=zh_name or en_name,
                en_name=en_name or zh_name,
                plat_price=plat_val,
                ducats=ducats_val,
                volume=vol_int,
                vaulted=is_vaulted,
                thumb=extract_wm_item_thumb(item),
            )
        )

    records.sort(key=lambda r: r.slug)
    return records


class PrimePriceStore:
    """In-memory + disk-cached (`data/prime_prices.json`) Prime parts price store."""

    def __init__(self, cache_path: Optional[str | Path] = None) -> None:
        self.cache_path = Path(cache_path) if cache_path else get_prime_prices_path()
        self._lock = threading.RLock()
        self.items: List[PrimeItemPrice] = []
        self.updated_at_iso: str = ""
        self._exact_index: Dict[str, PrimeItemPrice] = {}
        self._base_index: Dict[str, PrimeItemPrice] = {}
        self._all_keys: List[str] = []
        self.reload()

    def _rebuild_indices(self) -> None:
        exact: Dict[str, PrimeItemPrice] = {}
        base: Dict[str, PrimeItemPrice] = {}
        for item in self.items:
            for raw in (item.zh_name, item.en_name):
                nk = _normalize_key(raw)
                if not nk:
                    continue
                exact[nk] = item
                bk = _strip_blueprint_suffix(nk)
                if bk and bk != nk and bk not in base:
                    base[bk] = item
        self._exact_index = exact
        self._base_index = base
        self._all_keys = list(exact.keys())

    def reload(self) -> int:
        """Load cached `data/prime_prices.json` into memory."""
        if not self.cache_path.is_file():
            return 0
        try:
            payload = json.loads(self.cache_path.read_text(encoding="utf-8"))
            raw_items = payload.get("items") or []
            parsed: List[PrimeItemPrice] = []
            for entry in raw_items:
                if not isinstance(entry, dict):
                    continue
                parsed.append(
                    PrimeItemPrice(
                        item_id=str(entry.get("item_id") or ""),
                        slug=str(entry.get("slug") or ""),
                        zh_name=str(entry.get("zh_name") or ""),
                        en_name=str(entry.get("en_name") or ""),
                        plat_price=float(entry.get("plat_price") or 0.0),
                        ducats=int(entry.get("ducats") or 0),
                        volume=int(entry.get("volume") or 0),
                        vaulted=bool(entry.get("vaulted", False)),
                        thumb=str(entry.get("thumb") or "").strip().lstrip("/"),
                    )
                )
            with self._lock:
                self.items = parsed
                self.updated_at_iso = str(payload.get("updated_at_iso") or "")
                self._rebuild_indices()
            return len(parsed)
        except Exception:
            return 0

    def load_records_in_memory(self, records: Sequence[PrimeItemPrice]) -> None:
        """Hydrate store directly from in-memory records (useful for unit tests)."""
        with self._lock:
            self.items = list(records)
            self._rebuild_indices()

    def sync_from_network(self, timeout: int = HTTP_TIMEOUT_SEC) -> Dict[str, Any]:
        """Fetch latest Prime prices & Ducats from WM public JSON endpoints and persist locally."""
        try:
            items_resp = _http_get_json(WM_V2_ITEMS_URL, timeout=timeout)
            v2_items = items_resp.get("data", []) if isinstance(items_resp, dict) else []
            try:
                save_wm_items_dict_from_v2(
                    v2_items,
                    target_path=self.cache_path.parent / DEFAULT_WM_ITEMS_DICT_FILENAME,
                )
            except Exception:
                pass
            time.sleep(0.25)
            duc_resp = _http_get_json(WM_V1_DUCATS_URL, timeout=timeout)
            duc_payload = duc_resp.get("payload", {}) if isinstance(duc_resp, dict) else {}

            # Fetch ground-truth Vaulted/Unvaulted map from WFCD Relics.json (non-fatal fallback)
            vaulted_map = fetch_wfcd_relics_vaulted_map(timeout=timeout)
            with self._lock:
                prev_vaulted_by_slug = {it.slug: bool(it.vaulted) for it in self.items}

            records = build_prime_price_records(
                v2_items,
                duc_payload,
                vaulted_part_map=vaulted_map or None,
                fallback_vaulted_by_slug=prev_vaulted_by_slug,
            )
            if not records:
                raise RuntimeError("WM returned 0 Prime items")

            now_ts = int(time.time())
            now_iso = datetime.now(tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            out_payload = {
                "schema_version": 1,
                "updated_at": now_ts,
                "updated_at_iso": now_iso,
                "sources": [WM_V2_ITEMS_URL, WM_V1_DUCATS_URL, WFCD_RELICS_URLS[0]],
                "item_count": len(records),
                "vaulted_count": sum(1 for r in records if r.vaulted),
                "items": [r.to_dict() for r in records],
            }

            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.cache_path.with_suffix(self.cache_path.suffix + ".tmp")
            tmp.write_text(json.dumps(out_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            tmp.replace(self.cache_path)

            with self._lock:
                self.items = records
                self.updated_at_iso = now_iso
                self._rebuild_indices()

            return {
                "status": "updated",
                "item_count": len(records),
                "updated_at_iso": now_iso,
                "path": str(self.cache_path),
            }
        except Exception as exc:
            has_cache = len(self.items) > 0 or self.cache_path.is_file()
            if not self.items and self.cache_path.is_file():
                self.reload()
            return {
                "status": "fallback_cache" if has_cache else "failed",
                "item_count": len(self.items),
                "error": str(exc),
            }

    def start_background_sync(
        self,
        on_done: Optional[Callable[[Dict[str, Any]], None]] = None,
    ) -> threading.Thread:
        """Silently refresh Prime price dictionary on startup in a daemon thread."""

        def _worker() -> None:
            res = self.sync_from_network()
            if on_done is not None:
                try:
                    on_done(res)
                except Exception:
                    pass

        t = threading.Thread(target=_worker, name="PrimePriceSync", daemon=True)
        t.start()
        return t

    def lookup_single(self, raw_text: str) -> RelicRewardMatch:
        """Look up a single reward label in memory (<1ms)."""
        cleaned = (raw_text or "").strip()
        if _is_forma_text(cleaned):
            return RelicRewardMatch(
                raw_text=cleaned,
                matched_zh="Forma 蓝图",
                matched_en="Forma Blueprint",
                plat_price=None,
                ducats=0,
                is_forma=True,
                is_matched=True,
                match_score=1.0,
            )

        nk = _normalize_key(cleaned)
        bk = _strip_blueprint_suffix(nk)

        # Guard: a Prime item must have a weapon/warframe name prefix before "Prime".
        # Never fuzzy-match an orphaned part fragment like "Prime 上弓臂" or "Prime 枪机"
        # to an arbitrary short-named weapon (e.g. "西诺斯 Prime 上弓臂" / "黑鸦 Prime 枪机").
        if nk.startswith("prime"):
            return RelicRewardMatch(
                raw_text=cleaned,
                matched_zh=cleaned,
                matched_en=cleaned,
                plat_price=None,
                ducats=0,
                is_matched=False,
                match_score=0.0,
            )

        with self._lock:
            # 1. Exact O(1) match (including truncated trailing '蓝' -> '蓝图' wrap recovery)
            nk_bp = f"{nk}图" if nk.endswith("蓝") else ""
            hit = (
                self._exact_index.get(nk)
                or (self._exact_index.get(nk_bp) if nk_bp else None)
                or self._exact_index.get(bk)
                or self._base_index.get(nk)
                or self._base_index.get(bk)
            )
            if hit is not None:
                return RelicRewardMatch(
                    raw_text=cleaned,
                    matched_zh=hit.zh_name,
                    matched_en=hit.en_name,
                    plat_price=hit.plat_price,
                    ducats=hit.ducats,
                    is_matched=True,
                    is_vaulted=bool(hit.vaulted),
                    is_evergreen_junk=is_evergreen_prime_junk(hit.en_name, hit.zh_name, hit.slug),
                    match_score=1.0,
                    item_slug=hit.slug,
                    item_category="prime",
                )

            # 2. Fast fuzzy + token-overlap match against normalized keys (handles OCR typos & mixed ZH/EN)
            if nk and self._all_keys:
                close = difflib.get_close_matches(nk, self._all_keys, n=1, cutoff=0.68)
                if not close and bk != nk:
                    close = difflib.get_close_matches(bk, self._all_keys, n=1, cutoff=0.68)
                if close:
                    best_k = close[0]
                    hit = self._exact_index[best_k]
                    score = round(difflib.SequenceMatcher(None, nk, best_k).ratio(), 3)
                    return RelicRewardMatch(
                        raw_text=cleaned,
                        matched_zh=hit.zh_name,
                        matched_en=hit.en_name,
                        plat_price=hit.plat_price,
                        ducats=hit.ducats,
                        is_matched=True,
                        is_vaulted=bool(hit.vaulted),
                        is_evergreen_junk=is_evergreen_prime_junk(hit.en_name, hit.zh_name, hit.slug),
                        match_score=score,
                        item_slug=hit.slug,
                        item_category="prime",
                    )

                # 3. Substring / token-based fallback for mixed ZH/EN or partial OCR drops
                # e.g. "CalibanPrime蓝图" or "帕里斯Prime下弓臂" with minor noise tokens
                best_item: Optional[PrimeItemPrice] = None
                best_ratio = 0.0
                for key_cand, item_cand in self._exact_index.items():
                    if bk and (bk in key_cand or key_cand in nk):
                        r = difflib.SequenceMatcher(None, nk, key_cand).ratio()
                        if r > best_ratio:
                            best_ratio = r
                            best_item = item_cand
                if best_item is not None and best_ratio >= 0.62:
                    return RelicRewardMatch(
                        raw_text=cleaned,
                        matched_zh=best_item.zh_name,
                        matched_en=best_item.en_name,
                        plat_price=best_item.plat_price,
                        ducats=best_item.ducats,
                        is_matched=True,
                        is_vaulted=bool(best_item.vaulted),
                        is_evergreen_junk=is_evergreen_prime_junk(best_item.en_name, best_item.zh_name, best_item.slug),
                        match_score=round(best_ratio, 3),
                        item_slug=best_item.slug,
                        item_category="prime",
                    )

        return RelicRewardMatch(
            raw_text=cleaned,
            matched_zh=cleaned,
            matched_en=cleaned,
            plat_price=None,
            ducats=0,
            is_matched=False,
            match_score=0.0,
        )

    def _merge_wrapped_reward_lines(self, lines: Sequence[str]) -> List[str]:
        """Merge wrapped 2-line OCR reward labels (e.g. '高斯 Prime' + '头部神经光元 蓝图')."""
        cleaned = [ln.strip() for ln in lines if ln and not _is_noise_line(ln)]
        merged: List[str] = []
        i = 0
        while i < len(cleaned):
            cur = cleaned[i]
            if i + 1 < len(cleaned):
                nxt = cleaned[i + 1]
                cur_low = cur.lower()
                nxt_low = nxt.lower()
                # Merge when current line ends with "prime" (missing part name) and next line is a part suffix
                if (
                    ("prime" in cur_low and not any(s in cur_low for s in _PART_SUFFIX_KEYWORDS))
                    and ("prime" not in nxt_low and any(s in nxt_low for s in _PART_SUFFIX_KEYWORDS))
                ):
                    merged.append(f"{cur} {nxt}")
                    i += 2
                    continue
                # Merge when current line is a weapon/warframe name (no "prime"/Forma/part suffix)
                # and next line wraps starting with "Prime" (e.g. "布里斯提卡" + "Prime 上弓臂").
                if (
                    ("prime" not in cur_low)
                    and not _is_forma_text(cur_low)
                    and not any(s in cur_low for s in _PART_SUFFIX_KEYWORDS)
                    and nxt_low.lstrip().startswith("prime")
                ):
                    merged.append(f"{cur} {nxt}")
                    i += 2
                    continue
                # Or when combining current + next yields an exact match in our Prime dictionary!
                combined_nk = _normalize_key(f"{cur} {nxt}")
                with self._lock:
                    if combined_nk in self._exact_index or combined_nk in self._base_index:
                        merged.append(f"{cur} {nxt}")
                        i += 2
                        continue
            merged.append(cur)
            i += 1
        return merged

    @staticmethod
    def _highlight_best_rewards(results: List[RelicRewardMatch]) -> List[RelicRewardMatch]:
        """Mark highest-platinum item(s), highest-ducat item(s), and Rank 1 (Gold) / Rank 2 (Silver)."""
        for r in results:
            r.is_best_plat = False
            r.is_best_ducats = False
            r.recommend_rank = 0

        valid_prices = [r.plat_price for r in results if r.plat_price is not None and r.plat_price > 0]
        if valid_prices:
            max_p = max(valid_prices)
            for r in results:
                if r.plat_price is not None and r.plat_price >= max_p:
                    r.is_best_plat = True

        valid_ducats = [r.ducats for r in results if r.ducats > 0]
        if valid_ducats:
            max_d = max(valid_ducats)
            for r in results:
                if r.ducats >= max_d:
                    r.is_best_ducats = True

        # Assign Rank 1 (Gold: highest Platinum, tie-break Ducats) and Rank 2 (Silver: 2nd highest Plat / high Ducat alt)
        valued_indices = [
            idx
            for idx, r in enumerate(results)
            if not r.is_forma and ((r.plat_price is not None and r.plat_price > 0) or r.ducats > 0)
        ]
        if valued_indices:
            ranked = sorted(
                valued_indices,
                key=lambda i: (
                    float(results[i].plat_price or 0.0),
                    int(results[i].ducats or 0),
                    -i,
                ),
                reverse=True,
            )
            rank1_idx = ranked[0]
            results[rank1_idx].recommend_rank = 1
            if len(ranked) >= 2:
                # 2nd recommendation: 2nd highest Platinum, or highest Ducat alternative if plats are tied/absent
                remaining = ranked[1:]
                rank2_idx = remaining[0]
                if not any((results[i].plat_price or 0.0) > 0 for i in remaining):
                    rank2_idx = max(remaining, key=lambda i: (int(results[i].ducats or 0), -i))
                results[rank2_idx].recommend_rank = 2

        return results

    def match_ocr_boxes(
        self,
        boxes: Sequence[Any],
        image_width: int = 0,
        max_rewards: int = 4,
    ) -> List[RelicRewardMatch]:
        """Split RapidOCR bounding boxes horizontally into 1..4 dynamic columns & look up each reward."""
        column_entries = split_ocr_boxes_into_relic_columns_with_centers(
            boxes,
            image_width=image_width,
            max_columns=max_rewards,
        )
        all_results: List[RelicRewardMatch] = []
        for col_txt, center_ratio in column_entries[:max_rewards]:
            m = self.lookup_single(col_txt)
            m.column_center_x_ratio = center_ratio
            all_results.append(m)

        # If at least one real Prime/Forma reward matched, drop stray non-reward UI noise columns
        # so 1/2/3-relic squads show strictly the true 1/2/3 rewards!
        matched_only = [
            m for m in all_results if m.is_matched or m.is_forma or ("prime" in m.raw_text.lower())
        ]
        results = matched_only if matched_only else all_results
        return self._highlight_best_rewards(results)

    def match_ocr_lines(
        self,
        lines: Sequence[str],
        max_rewards: int = 4,
    ) -> List[RelicRewardMatch]:
        """Match 1~4 Void Relic reward OCR lines (splitting any glued Prime lines) & highlight best items."""
        expanded: List[str] = []
        for ln in lines:
            for seg in _split_glued_prime_string(ln):
                if seg and not _is_noise_line(seg):
                    expanded.append(seg)
        candidates = self._merge_wrapped_reward_lines(expanded)
        results: List[RelicRewardMatch] = []
        for cand in candidates:
            m = self.lookup_single(cand)
            if m.is_matched or ("prime" in cand.lower()):
                results.append(m)
            if len(results) >= max_rewards:
                break

        # If nothing matched Prime/Forma cleanly, still return raw non-noise candidates up to 4
        if not results:
            for cand in candidates[:max_rewards]:
                results.append(self.lookup_single(cand))

        return self._highlight_best_rewards(results)

    def match_snip_ocr(
        self,
        boxes: Sequence[Any],
        lines: Sequence[str],
        *,
        image_width: int = 0,
        image_height: int = 0,
        max_items: int = 24,
    ) -> List[RelicRewardMatch]:
        """Match 1..N Prime/Forma items from a user-snipped region, preserving each item's text bbox.

        Handles single tooltips, horizontal strips, vertical lists, and multi-row 2D inventory grids
        so floating price badges can be placed directly underneath each recognized item's text.
        """
        cap = max(1, int(max_items))

        # Strategy A: 2D spatial clustering of OCR boxes (preserves exact bbox for under-text placement)
        spatial_hits: List[RelicRewardMatch] = []
        if boxes:
            parsed_boxes: List[Tuple[str, float, float, float, float, float, float, float]] = []
            max_x_seen = 0.0
            max_y_seen = 0.0
            for b in boxes:
                raw_txt, bx0, bx1, by0, by1 = _extract_box_geometry(b)
                if not raw_txt or _is_snip_noise_box(raw_txt):
                    continue
                for txt, x0, x1, y0, y1 in _pre_split_multi_prime_box(raw_txt, bx0, bx1, by0, by1):
                    if not txt or _is_snip_noise_box(txt):
                        continue
                    max_x_seen = max(max_x_seen, x1)
                    max_y_seen = max(max_y_seen, y1)
                    xc = (x0 + x1) * 0.5
                    yc = (y0 + y1) * 0.5
                    bh = max(8.0, y1 - y0)
                    parsed_boxes.append((txt, x0, x1, y0, y1, xc, yc, bh))

            eff_w = float(image_width) if image_width and image_width > 0 else max(1.0, max_x_seen)
            eff_h = float(image_height) if image_height and image_height > 0 else max(1.0, max_y_seen)

            # Group boxes into 2D item cells with strict horizontal card-boundary separation
            # and tight vertical alignment so adjacent cards in multi-column grids never merge.
            parsed_boxes.sort(key=lambda p: (p[3], p[1]))
            clusters: List[List[Tuple[str, float, float, float, float, float, float, float]]] = []
            for item in parsed_boxes:
                t_i, x0_i, x1_i, y0_i, y1_i, xc_i, yc_i, h_i = item
                t_i_low = t_i.lower()
                item_has_prime = "prime" in t_i_low
                item_is_single_wrap = len(t_i.strip()) == 1 and t_i.strip() in _SINGLE_CJK_WRAP_CHARS

                best_cl: Optional[List[Tuple[str, float, float, float, float, float, float, float]]] = None
                best_dist = float("inf")
                for cl in clusters:
                    cl_x0 = min(p[1] for p in cl)
                    cl_x1 = max(p[2] for p in cl)
                    cl_y0 = min(p[3] for p in cl)
                    cl_y1 = max(p[4] for p in cl)
                    cl_xc = (cl_x0 + cl_x1) * 0.5
                    avg_h = sum(p[7] for p in cl) / len(cl)
                    ref_h = max(avg_h, h_i)
                    cl_text_low = " ".join(p[0] for p in cl).lower()
                    cl_has_prime = "prime" in cl_text_low

                    # Hard guard: NEVER merge two distinct Prime items together
                    if item_has_prime and cl_has_prime:
                        continue

                    # 1. Same horizontal line, tight X gap (within one card line, never across adjacent cards)
                    # Compare against the vertical center of boxes in `cl` that sit near `yc_i`
                    same_row_boxes = [p for p in cl if abs(yc_i - p[6]) <= max(p[7], h_i) * 0.55]
                    if same_row_boxes and not item_is_single_wrap:
                        row_x0 = min(p[1] for p in same_row_boxes)
                        row_x1 = max(p[2] for p in same_row_boxes)
                        x_gap = max(0.0, max(x0_i - row_x1, row_x0 - x1_i))
                        if x_gap <= ref_h * 0.55:
                            dist = x_gap
                            if dist < best_dist:
                                best_dist = dist
                                best_cl = cl
                            continue

                    # 2. Vertically wrapped line belonging to the SAME item card directly above
                    # A line containing "Prime" in the middle starts a new item card (e.g. "Rhino Prime 蓝图");
                    # however, long weapon names wrap BEFORE "Prime" (e.g. "布里斯提卡" / "Prime 上弓臂"),
                    # so allow vertical merge when the lower line starts with "Prime" and the upper cluster
                    # is a plain weapon/warframe name without "Prime", Forma, or part suffixes.
                    if item_has_prime:
                        can_merge_prime_wrap = (
                            t_i_low.lstrip().startswith("prime")
                            and not _is_forma_text(cl_text_low)
                            and not any(s in cl_text_low for s in _PART_SUFFIX_KEYWORDS)
                        )
                        if not can_merge_prime_wrap:
                            continue
                    v_gap = y0_i - cl_y1
                    horiz_overlap = min(x1_i, cl_x1) - max(x0_i, cl_x0)
                    item_center_inside = (cl_x0 - ref_h * 0.15) <= xc_i <= (cl_x1 + ref_h * 0.15)
                    cl_center_inside = (x0_i - ref_h * 0.15) <= cl_xc <= (x1_i + ref_h * 0.15)
                    if -ref_h * 0.25 <= v_gap <= ref_h * 0.95 and (
                        horiz_overlap >= 0.0 or item_center_inside or cl_center_inside
                    ):
                        dist = abs(xc_i - cl_xc) + max(0.0, v_gap) * 0.65
                        if dist < best_dist:
                            best_dist = dist
                            best_cl = cl

                if best_cl is not None:
                    best_cl.append(item)
                elif not item_is_single_wrap:
                    clusters.append([item])

            # Sort clusters in reading order (top-to-bottom bands, left-to-right within each band)
            clusters.sort(key=lambda cl: (round(min(p[3] for p in cl) / 48.0), min(p[1] for p in cl)))

            raw_spatial_entries: List[Tuple[RelicRewardMatch, float, float, float, float, float, int]] = []
            for cl in clusters:
                # Stable visual-row grouping (never quantizes by per-box height, preventing vertical line swaps)
                by_y = sorted(cl, key=lambda p: (p[6], p[1]))
                v_rows: List[List[Tuple[str, float, float, float, float, float, float, float]]] = []
                for p in by_y:
                    placed = False
                    for r in v_rows:
                        r_yc = sum(q[6] for q in r) / len(r)
                        r_h = min(q[7] for q in r)
                        if abs(p[6] - r_yc) <= min(r_h, p[7]) * 0.48:
                            r.append(p)
                            placed = True
                            break
                    if not placed:
                        v_rows.append([p])
                v_rows.sort(key=lambda r: sum(q[6] for q in r) / len(r))
                row_texts: List[str] = []
                for r in v_rows:
                    r.sort(key=lambda q: q[1])
                    row_texts.append(" ".join(q[0].strip() for q in r if q[0].strip()))

                joined = re.sub(r"\s+", " ", " ".join(row_texts)).strip()
                if not joined or _is_noise_line(joined):
                    continue
                cl_x0 = min(p[1] for p in cl)
                cl_x1 = max(p[2] for p in cl)
                cl_y0 = min(p[3] for p in cl)
                cl_y1 = max(p[4] for p in cl)
                avg_line_h = sum(p[7] for p in cl) / float(len(cl))

                segs = [s for s in _split_glued_prime_string(joined) if s and not _is_noise_line(s)]
                n_seg = max(1, len(segs))
                seg_w = (cl_x1 - cl_x0) / float(n_seg)
                for si, seg in enumerate(segs):
                    m = self.lookup_single(seg)
                    if m.is_matched or m.is_forma:
                        sx0 = cl_x0 + si * seg_w
                        sx1 = cl_x0 + (si + 1) * seg_w
                        adj_y1 = cl_y1
                        # If a wrapped 1-char bottom line ('图' / '管' / etc.) was missed by OCR,
                        # pad bottom slightly so the floating price badge drops cleanly beneath it.
                        seg_compact = re.sub(r"\s+", "", seg)
                        zh_compact = re.sub(r"\s+", "", m.matched_zh or "")
                        if (
                            (seg_compact.endswith("蓝") and zh_compact.endswith("蓝图"))
                            or (
                                seg_compact.endswith("枪")
                                and any(zh_compact.endswith(s) for s in ("枪管", "枪机", "枪托"))
                            )
                        ):
                            adj_y1 = min(eff_h, cl_y1 + avg_line_h * 0.95)
                        raw_spatial_entries.append((m, sx0, cl_y0, sx1, adj_y1, avg_line_h, len(v_rows)))

            # Align badge vertical baselines cleanly across cards sharing the same horizontal inventory grid row
            if len(raw_spatial_entries) >= 2:
                grid_rows: List[List[int]] = []
                for idx_e, ent in enumerate(raw_spatial_entries):
                    ey0 = ent[2]
                    eh = ent[5]
                    placed = False
                    for gr in grid_rows:
                        ref_y0 = sum(raw_spatial_entries[k][2] for k in gr) / len(gr)
                        ref_h_g = sum(raw_spatial_entries[k][5] for k in gr) / len(gr)
                        if abs(ey0 - ref_y0) <= max(ref_h_g * 1.45, eff_h * 0.045):
                            gr.append(idx_e)
                            placed = True
                            break
                    if not placed:
                        grid_rows.append([idx_e])

                for gr in grid_rows:
                    if len(gr) < 2:
                        continue
                    ys1 = [raw_spatial_entries[k][4] for k in gr]
                    ref_h_g = sum(raw_spatial_entries[k][5] for k in gr) / len(gr)
                    max_row_y1 = max(ys1)
                    if max_row_y1 - min(ys1) <= max(ref_h_g * 2.2, eff_h * 0.08):
                        for k in gr:
                            m_k, x0_k, y0_k, x1_k, _y1_k, lh_k, nr_k = raw_spatial_entries[k]
                            raw_spatial_entries[k] = (m_k, x0_k, y0_k, x1_k, max_row_y1, lh_k, nr_k)

            for m, sx0, sy0, sx1, sy1, _lh, _nr in raw_spatial_entries:
                m.box_norm_rect = (
                    round(max(0.0, min(1.0, sx0 / eff_w)), 4),
                    round(max(0.0, min(1.0, sy0 / eff_h)), 4),
                    round(max(0.0, min(1.0, sx1 / eff_w)), 4),
                    round(max(0.0, min(1.0, sy1 / eff_h)), 4),
                )
                m.column_center_x_ratio = round((m.box_norm_rect[0] + m.box_norm_rect[2]) * 0.5, 4)
                spatial_hits.append(m)

        # Strategy B: line-based matching (fallback when boxes are absent or fragmented)
        line_matches = self.match_ocr_lines(lines, max_rewards=cap)
        line_hits = [m for m in line_matches if m.is_matched or m.is_forma]

        # Strategy C: single combined query (tight single-item snip)
        combo_hits: List[RelicRewardMatch] = []
        clean_lines = [ln.strip() for ln in lines if ln and not _is_noise_line(ln)]
        if 1 <= len(clean_lines) <= 4:
            joined_all = re.sub(r"\s+", " ", " ".join(clean_lines)).strip()
            if joined_all:
                m_all = self.lookup_single(joined_all)
                if m_all.is_matched or m_all.is_forma:
                    if boxes:
                        xs0, xs1, ys0, ys1 = [], [], [], []
                        for b in boxes:
                            txt, x0, x1, y0, y1 = _extract_box_geometry(b)
                            if txt and not _is_noise_line(txt):
                                xs0.append(x0)
                                xs1.append(x1)
                                ys0.append(y0)
                                ys1.append(y1)
                        if xs0:
                            ew = float(image_width) if image_width and image_width > 0 else max(1.0, max(xs1))
                            eh = float(image_height) if image_height and image_height > 0 else max(1.0, max(ys1))
                            m_all.box_norm_rect = (
                                round(max(0.0, min(1.0, min(xs0) / ew)), 4),
                                round(max(0.0, min(1.0, min(ys0) / eh)), 4),
                                round(max(0.0, min(1.0, max(xs1) / ew)), 4),
                                round(max(0.0, min(1.0, max(ys1) / eh)), 4),
                            )
                    combo_hits = [m_all]

        # Prefer spatial_hits when it has >= as many matches (preserves exact under-text bboxes!)
        candidates = [spatial_hits, line_hits, combo_hits]
        best = max(
            candidates,
            key=lambda lst: (
                len(lst),
                1 if any(x.box_norm_rect is not None for x in lst) else 0,
                sum(float(x.match_score or 0.0) for x in lst) / float(len(lst)) if lst else 0.0,
            ),
        )

        # Preserve every distinct spatial occurrence (e.g. duplicate Prime parts in inventory grid);
        # deduplicate only when items lack spatial bboxes.
        out: List[RelicRewardMatch] = []
        seen_keys: set[str] = set()
        for m in best:
            if m.box_norm_rect is not None or m.is_forma:
                out.append(m)
            else:
                k = _normalize_key(m.matched_en or m.matched_zh or m.raw_text)
                if k and k in seen_keys:
                    continue
                if k:
                    seen_keys.add(k)
                out.append(m)
            if len(out) >= cap:
                break

        return self._highlight_best_rewards(out)


# Shared singleton store
PRIME_PRICE_STORE = PrimePriceStore()
