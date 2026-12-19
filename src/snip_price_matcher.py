"""Unified screenshot snip matcher & Warframe.market live price enricher.

Extends the existing Prime-only snip scanner (`PrimePriceStore.match_snip_ocr`) so
dragging a rectangle over Warframe's inventory, Relic console, Mod bench, Arcane
manager, or trade window recognizes:
  1. Prime parts & Forma (instant local 24h avg + Ducats via `PrimePriceStore`)
  2. Void Relics (Lith / Meso / Neo / Axi / Requiem, including refinement subtype)
  3. Tradable Mods (including Primed / Galvanized / Archon / Corrupted / Nightmare)
  4. Tradable Arcanes (Warframe / Primary / Secondary / Melee / Operator / Zaw / Kitgun)

For Relics, Mods, and Arcanes (plus optional Prime live refresh), connects to
Warframe.market live public orders via `WMMarketPriceCache` under the global
2.5 req/s rate limiter (`WM_GLOBAL_RATE_LIMITER`) with per-request cancellation.
"""

from __future__ import annotations

import difflib
import re
import threading
from typing import Any, Dict, List, Optional, Sequence, Tuple

from src.relic_prices import (
    PrimePriceStore,
    RelicRewardMatch,
    _extract_box_geometry,
    _is_noise_line,
)
from src.trade_helper import (
    LocalItemDictionary,
    WMItemEntry,
    WMMarketPriceCache,
    compute_market_top10_from_orders,
)

# Relic tier mappings (ZH <-> EN)
_ZH_RELIC_ERA_MAP: Dict[str, Tuple[str, str]] = {
    "古纪": ("lith", "Lith"),
    "古紀": ("lith", "Lith"),
    "前纪": ("meso", "Meso"),
    "前紀": ("meso", "Meso"),
    "中纪": ("neo", "Neo"),
    "中紀": ("neo", "Neo"),
    "后纪": ("axi", "Axi"),
    "後紀": ("axi", "Axi"),
}

_EN_RELIC_ERA_MAP: Dict[str, Tuple[str, str]] = {
    "lith": ("lith", "古纪"),
    "meso": ("meso", "前纪"),
    "neo": ("neo", "中纪"),
    "axi": ("axi", "后纪"),
}

_RELIC_ZH_RE = re.compile(
    r"(古[纪紀]|前[纪紀]|中[纪紀]|后[纪紀]|後[纪紀])\s*([A-Za-z]\s*\d{1,2})(?![A-Za-z0-9])",
    re.IGNORECASE,
)
_RELIC_EN_RE = re.compile(
    r"\b(lith|meso|neo|axi)\s+([a-z]\d{1,2})\b",
    re.IGNORECASE,
)
_RELIC_REQUIEM_ZH_RE = re.compile(
    r"安魂\s*(IV|III|II|I|Eterna|永恒|永恆)(?![A-Za-z0-9])",
    re.IGNORECASE,
)
_RELIC_REQUIEM_EN_RE = re.compile(
    r"\brequiem\s+(iv|iii|ii|i|eterna)\b",
    re.IGNORECASE,
)

_RELIC_SUBTYPE_PATTERNS: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    ("radiant", ("光辉", "光輝", "radiant")),
    ("flawless", ("无暇", "無暇", "无瑕", "flawless")),
    ("exceptional", ("优良", "優良", "exceptional")),
    ("intact", ("完整", "intact")),
)

# Common UI chrome / Mod stat words that must NEVER be matched as an item name
_SNIP_UI_STOPWORDS = frozenset(
    {
        "全部",
        "已拥有",
        "已擁有",
        "未拥有",
        "已装备",
        "装备",
        "出售",
        "购买",
        "交易",
        "筛选",
        "排序",
        "搜索",
        "退出",
        "返回",
        "确认",
        "取消",
        "仓库",
        "铸造厂",
        "遗物",
        "赋能",
        "战甲",
        "主要",
        "次要",
        "近战",
        "步枪",
        "手枪",
        "霰弹枪",
        "弓箭",
        "同伴",
        "守护",
        "库娃",
        "库狛",
        "光环",
        "架式",
        "极性",
        "容量",
        "等级",
        "消耗",
        "伤害",
        "暴击",
        "触发",
        "护盾",
        "生命",
        "护甲",
        "能量",
        "效率",
        "强度",
        "范围",
        "持续",
        "完整",
        "优良",
        "无暇",
        "无瑕",
        "光辉",
        "全部遗物",
        "已入库",
        "all",
        "owned",
        "equipped",
        "sell",
        "buy",
        "trade",
        "search",
        "filter",
        "sort",
        "exit",
        "back",
        "inventory",
        "foundry",
        "relic",
        "relics",
        "arcane",
        "arcanes",
        "mod",
        "mods",
        "warframe",
        "primary",
        "secondary",
        "melee",
        "rifle",
        "pistol",
        "shotgun",
        "aura",
        "stance",
        "intact",
        "exceptional",
        "flawless",
        "radiant",
        "rank",
        "drain",
        "capacity",
    }
)

# Strip quantity / rank / bracket suffixes before matching a Mod / Arcane title
_TRAILING_META_RE = re.compile(
    r"(?:\s*[\[\(（【]\s*(?:光辉|光輝|无暇|無暇|无瑕|优良|優良|完整|满级|滿級|未升级|r\s*\d+|rank\s*\d+|intact|exceptional|flawless|radiant|max)\s*[\]\)）】])+$",
    re.IGNORECASE,
)
_STACK_COUNT_RE = re.compile(r"(?:^|\s)[xX×]\s*\d+$|^\d+\s*[xX×]\s*")
_STAT_DESC_RE = re.compile(r"[+\-]\s*\d+(?:\.\d+)?\s*%|\d+\s*(?:秒|米|sec|m\b|%|/s)", re.IGNORECASE)


def _norm_catalog_key(text: str) -> str:
    """Normalize ZH/EN item title for punctuation/space-insensitive lookup."""
    s = str(text or "").strip().lower()
    if not s:
        return ""
    s = _TRAILING_META_RE.sub("", s).strip()
    s = _STACK_COUNT_RE.sub("", s).strip()
    # Keep CJK, ASCII letters, and digits; drop dots/middle-dots/hyphens/spaces
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", s)


def _is_cjk_text(text: str) -> bool:
    return any("\u4e00" <= ch <= "\u9fff" for ch in text)


def _extract_relic_subtype(text: str) -> str:
    low = str(text or "").lower()
    for subtype, kws in _RELIC_SUBTYPE_PATTERNS:
        if any(k in low for k in kws):
            return subtype
    return ""


def _is_wm_box_noise(text: str) -> bool:
    """Filter out obvious Mod card description lines, counters, and UI chrome."""
    t = str(text or "").strip()
    if not t:
        return True
    if len(t) == 1:
        return True
    # Always preserve Relic refinement tags (e.g. "[光辉]", "光辉", "Radiant") so they attach to the Relic above
    if _extract_relic_subtype(t) and len(t) <= 14:
        return False
    # Filter pure symbol/diamond rank rows (e.g. "◇◇◇◇◇")
    if not re.search(r"[A-Za-z0-9\u4e00-\u9fff]", t):
        return True
    if _is_noise_line(t):
        return True
    if _STAT_DESC_RE.search(t):
        return True
    # Long sentences are Mod descriptions, not item titles
    if len(t) > 36:
        return True
    cjk_count = sum(1 for ch in t if "\u4e00" <= ch <= "\u9fff")
    if cjk_count > 14:
        return True
    low = t.lower()
    if low in _SNIP_UI_STOPWORDS:
        return True
    # Filter pure digit-heavy counters (e.g. "14", "x12", "0/5", "3/3")
    compact = re.sub(r"\s+", "", t)
    digits = sum(1 for ch in compact if ch.isdigit())
    if digits > 0 and len(compact) <= 6 and (digits / float(len(compact))) >= 0.55:
        # Preserve Relic codes like "C7", "A10", "N12"
        if not re.fullmatch(r"[A-Za-z]\d{1,2}", compact):
            return True
    return False


def _box_overlaps_rect(
    rect_a: Tuple[float, float, float, float],
    rect_b: Tuple[float, float, float, float],
) -> bool:
    """Return True if two normalized rects significantly overlap (same UI card)."""
    ax0, ay0, ax1, ay1 = rect_a
    bx0, by0, bx1, by1 = rect_b
    ix0 = max(ax0, bx0)
    iy0 = max(ay0, by0)
    ix1 = min(ax1, bx1)
    iy1 = min(ay1, by1)
    if ix1 <= ix0 or iy1 <= iy0:
        return False
    inter = (ix1 - ix0) * (iy1 - iy0)
    area_a = max(1e-6, (ax1 - ax0) * (ay1 - ay0))
    area_b = max(1e-6, (bx1 - bx0) * (by1 - by0))
    return (inter / min(area_a, area_b)) >= 0.35


class SnipCatalogMatcher:
    """Matches Prime parts, Relics, Mods, and Arcanes from snip OCR output."""

    def __init__(
        self,
        prime_prices: PrimePriceStore,
        item_dict: Optional[LocalItemDictionary] = None,
    ) -> None:
        self._prime_prices = prime_prices
        self._item_dict = item_dict
        self._lock = threading.RLock()
        self._indexed_count: int = -1
        self._relic_by_slug: Dict[str, WMItemEntry] = {}
        self._exact_index: Dict[str, Tuple[WMItemEntry, str]] = {}  # norm_key -> (entry, category)
        self._fuzzy_keys: List[str] = []

    def _ensure_index(self) -> None:
        if self._item_dict is None:
            return
        cur_count = self._item_dict.item_count
        if cur_count == self._indexed_count and self._indexed_count > 0:
            return
        with self._lock:
            cur_count = self._item_dict.item_count
            if cur_count == self._indexed_count and self._indexed_count > 0:
                return
            relic_by_slug: Dict[str, WMItemEntry] = {}
            exact_index: Dict[str, Tuple[WMItemEntry, str]] = {}
            fuzzy_keys: List[str] = []

            for entry in self._item_dict.all_entries():
                cat_raw = str(entry.icon_category or "").strip().lower()
                slug = str(entry.slug or "").strip().lower()
                if not slug:
                    continue

                if cat_raw.startswith("relic_") or slug.endswith("_relic"):
                    relic_by_slug[slug] = entry
                    category = "relic"
                elif cat_raw == "arcane" or slug.startswith("arcane_"):
                    # Exclude old Arcane Helmets ("cosmetic")
                    if cat_raw == "cosmetic" or slug.endswith("_helmet"):
                        continue
                    category = "arcane"
                elif cat_raw == "mod":
                    category = "mod"
                else:
                    continue

                for raw_name in (entry.zh_name, entry.en_name):
                    nk = _norm_catalog_key(raw_name)
                    if not nk or nk in _SNIP_UI_STOPWORDS:
                        continue
                    if nk not in exact_index:
                        exact_index[nk] = (entry, category)
                        # Only add keys long enough to avoid noisy fuzzy collisions
                        if (_is_cjk_text(nk) and len(nk) >= 3) or (not _is_cjk_text(nk) and len(nk) >= 5):
                            fuzzy_keys.append(nk)

            self._relic_by_slug = relic_by_slug
            self._exact_index = exact_index
            self._fuzzy_keys = fuzzy_keys
            self._indexed_count = cur_count

    def parse_relic_text(self, text: str) -> Optional[Tuple[WMItemEntry, str]]:
        """Parse a Void Relic title + optional refinement subtype from ZH/EN OCR text."""
        self._ensure_index()
        raw = str(text or "").strip()
        if not raw:
            return None
        subtype = _extract_relic_subtype(raw)

        slug = ""
        fallback_en = ""
        fallback_zh = ""

        m_zh = _RELIC_ZH_RE.search(raw)
        if m_zh:
            era_zh = m_zh.group(1)
            code = re.sub(r"\s+", "", m_zh.group(2)).upper()
            era_slug, era_en = _ZH_RELIC_ERA_MAP[era_zh]
            slug = f"{era_slug}_{code.lower()}_relic"
            fallback_en = f"{era_en} {code} Relic"
            fallback_zh = f"{era_zh.replace('紀', '纪').replace('後', '后')} {code} 遗物"
        else:
            m_en = _RELIC_EN_RE.search(raw)
            if m_en:
                era_key = m_en.group(1).lower()
                code = m_en.group(2).upper()
                era_slug, era_zh = _EN_RELIC_ERA_MAP[era_key]
                slug = f"{era_slug}_{code.lower()}_relic"
                fallback_en = f"{era_slug.capitalize()} {code} Relic"
                fallback_zh = f"{era_zh} {code} 遗物"
            else:
                m_req_zh = _RELIC_REQUIEM_ZH_RE.search(raw)
                m_req_en = _RELIC_REQUIEM_EN_RE.search(raw) if not m_req_zh else None
                if m_req_zh or m_req_en:
                    tok = (m_req_zh.group(1) if m_req_zh else m_req_en.group(1)).strip()  # type: ignore[union-attr]
                    tok_low = tok.lower()
                    if tok_low in ("eterna", "永恒", "永恆"):
                        slug = "requiem_eterna_relic"
                        fallback_en = "Requiem Eterna Relic"
                        fallback_zh = "安魂 永恒 遗物"
                    else:
                        roman = tok.upper()
                        slug = f"requiem_{roman.lower()}_relic"
                        fallback_en = f"Requiem {roman} Relic"
                        fallback_zh = f"安魂 {roman} 遗物"

        if not slug:
            return None

        with self._lock:
            entry = self._relic_by_slug.get(slug)
        if entry is None:
            entry = WMItemEntry(
                item_id="",
                slug=slug,
                en_name=fallback_en,
                zh_name=fallback_zh,
                max_rank=None,
                icon_category=f"relic_{slug.split('_', 1)[0]}",
            )
        return entry, subtype

    def lookup_wm_item(self, text: str) -> Optional[RelicRewardMatch]:
        """Lookup a single Relic, Mod, or Arcane from OCR text."""
        self._ensure_index()
        cleaned = re.sub(r"\s+", " ", str(text or "").strip())
        if not cleaned or _is_wm_box_noise(cleaned):
            return None

        # 1. Explicit Relic parser (handles wrapped/abbreviated titles + refinement subtype)
        relic_hit = self.parse_relic_text(cleaned)
        if relic_hit is not None:
            entry, subtype = relic_hit
            return RelicRewardMatch(
                raw_text=cleaned,
                matched_zh=entry.zh_name or entry.en_name,
                matched_en=entry.en_name or entry.zh_name,
                plat_price=None,
                ducats=0,
                is_matched=True,
                match_score=1.0,
                item_slug=entry.slug,
                item_category="relic",
                max_rank=None,
                relic_subtype=subtype,
                wm_price_status="loading",
            )

        # 2. Exact normalized match for Mods & Arcanes
        nk = _norm_catalog_key(cleaned)
        if not nk or nk in _SNIP_UI_STOPWORDS:
            return None

        with self._lock:
            hit = self._exact_index.get(nk)
            if hit is not None:
                entry, cat = hit
                return RelicRewardMatch(
                    raw_text=cleaned,
                    matched_zh=entry.zh_name or entry.en_name,
                    matched_en=entry.en_name or entry.zh_name,
                    plat_price=None,
                    ducats=0,
                    is_matched=True,
                    match_score=1.0,
                    item_slug=entry.slug,
                    item_category=cat,
                    max_rank=entry.max_rank,
                    relic_subtype=_extract_relic_subtype(cleaned) if cat == "relic" else "",
                    wm_price_status="loading",
                )

            # 3. Strict fuzzy match for longer Mod / Arcane titles (handles 1-char OCR typos)
            can_fuzzy = (_is_cjk_text(nk) and len(nk) >= 3) or (not _is_cjk_text(nk) and len(nk) >= 5)
            if can_fuzzy and self._fuzzy_keys:
                close = difflib.get_close_matches(nk, self._fuzzy_keys, n=1, cutoff=0.84)
                if close:
                    best_k = close[0]
                    # Guard against matching a short word against a much longer one
                    if abs(len(best_k) - len(nk)) <= max(2, int(len(best_k) * 0.25)):
                        entry, cat = self._exact_index[best_k]
                        score = round(difflib.SequenceMatcher(None, nk, best_k).ratio(), 3)
                        return RelicRewardMatch(
                            raw_text=cleaned,
                            matched_zh=entry.zh_name or entry.en_name,
                            matched_en=entry.en_name or entry.zh_name,
                            plat_price=None,
                            ducats=0,
                            is_matched=True,
                            match_score=score,
                            item_slug=entry.slug,
                            item_category=cat,
                            max_rank=entry.max_rank,
                            wm_price_status="loading",
                        )
        return None

    def match_snip_ocr(
        self,
        boxes: Sequence[Any],
        lines: Sequence[str],
        *,
        image_width: int = 0,
        image_height: int = 0,
        max_items: int = 36,
    ) -> List[RelicRewardMatch]:
        """Match Prime parts, Relics, Mods, and Arcanes with preserved 2D bounding boxes."""
        cap = max(1, int(max_items))

        # 1. Existing Prime / Forma matcher (battle-tested for inventory & relic grids)
        prime_hits = self._prime_prices.match_snip_ocr(
            boxes,
            lines,
            image_width=image_width,
            image_height=image_height,
            max_items=cap,
        )
        # Filter out accidental low-confidence Prime fuzzy matches on Primed Mods (e.g. "川流不息 Prime")
        filtered_prime_hits: List[RelicRewardMatch] = []
        for pm in prime_hits:
            wm_mod = self.lookup_wm_item(pm.raw_text)
            if wm_mod is not None and wm_mod.item_category == "mod" and wm_mod.match_score >= pm.match_score:
                continue
            filtered_prime_hits.append(pm)

        prime_rects: List[Tuple[float, float, float, float]] = [
            pm.box_norm_rect for pm in filtered_prime_hits if pm.box_norm_rect is not None
        ]

        # 2. Match Relics / Mods / Arcanes from 2D OCR boxes
        wm_spatial_hits: List[RelicRewardMatch] = []
        if boxes:
            parsed: List[Tuple[str, float, float, float, float, float, float, float]] = []
            max_x_seen = 0.0
            max_y_seen = 0.0
            for b in boxes:
                txt, x0, x1, y0, y1 = _extract_box_geometry(b)
                if not txt or _is_wm_box_noise(txt):
                    continue
                max_x_seen = max(max_x_seen, x1)
                max_y_seen = max(max_y_seen, y1)
                xc = (x0 + x1) * 0.5
                yc = (y0 + y1) * 0.5
                bh = max(8.0, y1 - y0)
                parsed.append((txt, x0, x1, y0, y1, xc, yc, bh))

            eff_w = float(image_width) if image_width and image_width > 0 else max(1.0, max_x_seen)
            eff_h = float(image_height) if image_height and image_height > 0 else max(1.0, max_y_seen)

            # First pass: try direct single-box matches so adjacent grid cards never glue together
            parsed.sort(key=lambda p: (p[3], p[1]))
            clusters: List[List[Tuple[str, float, float, float, float, float, float, float]]] = []
            for item in parsed:
                t_i, x0_i, x1_i, y0_i, y1_i, xc_i, yc_i, h_i = item
                item_direct_hit = self.lookup_wm_item(t_i)

                best_cl: Optional[List[Tuple[str, float, float, float, float, float, float, float]]] = None
                best_dist = float("inf")
                for cl in clusters:
                    cl_x0 = min(p[1] for p in cl)
                    cl_x1 = max(p[2] for p in cl)
                    cl_y1 = max(p[4] for p in cl)
                    cl_xc = (cl_x0 + cl_x1) * 0.5
                    avg_h = sum(p[7] for p in cl) / len(cl)
                    ref_h = max(avg_h, h_i)
                    cl_text = " ".join(p[0] for p in cl)

                    # Never merge two boxes that are already distinct catalog items
                    cl_direct_hit = self.lookup_wm_item(cl_text)
                    if item_direct_hit is not None and cl_direct_hit is not None:
                        continue
                    # Allow a refinement tag ("[光辉]" / "Radiant") to attach to an existing Relic cluster
                    item_subtype = _extract_relic_subtype(t_i)
                    if cl_direct_hit is not None and cl_direct_hit.item_category == "relic" and not item_subtype:
                        continue
                    if cl_direct_hit is not None and cl_direct_hit.item_category != "relic":
                        continue

                    # Same row, tight horizontal spacing
                    same_row = [p for p in cl if abs(yc_i - p[6]) <= max(p[7], h_i) * 0.55]
                    if same_row:
                        row_x0 = min(p[1] for p in same_row)
                        row_x1 = max(p[2] for p in same_row)
                        x_gap = max(0.0, max(x0_i - row_x1, row_x0 - x1_i))
                        if x_gap <= ref_h * 0.60:
                            if x_gap < best_dist:
                                best_dist = x_gap
                                best_cl = cl
                            continue

                    # Vertically wrapped 2-line title inside the same card
                    # RapidOCR boxes for stacked lines (e.g. "中纪C6遗物" + "[光辉]") can overlap
                    # vertically by up to ~40% of line height, so allow down to -ref_h * 0.55.
                    v_gap = y0_i - cl_y1
                    max_v_gap = ref_h * 1.35 if item_subtype else ref_h * 0.95
                    horiz_overlap = min(x1_i, cl_x1) - max(x0_i, cl_x0)
                    item_center_in = (cl_x0 - ref_h * 0.2) <= xc_i <= (cl_x1 + ref_h * 0.2)
                    cl_center_in = (x0_i - ref_h * 0.2) <= cl_xc <= (x1_i + ref_h * 0.2)
                    if -ref_h * 0.55 <= v_gap <= max_v_gap and (
                        horiz_overlap >= 0.0 or item_center_in or cl_center_in
                    ):
                        dist = abs(xc_i - cl_xc) + max(0.0, v_gap) * 0.65
                        if dist < best_dist:
                            best_dist = dist
                            best_cl = cl

                if best_cl is not None:
                    best_cl.append(item)
                else:
                    clusters.append([item])

            clusters.sort(key=lambda cl: (round(min(p[3] for p in cl) / 48.0), min(p[1] for p in cl)))

            raw_wm_entries: List[Tuple[RelicRewardMatch, float, float, float, float, float]] = []
            for cl in clusters:
                cl_sorted = sorted(cl, key=lambda p: (round(p[6] / max(8.0, p[7] * 0.7)), p[1]))
                joined = re.sub(r"\s+", " ", " ".join(p[0].strip() for p in cl_sorted)).strip()
                m = self.lookup_wm_item(joined)
                if m is None and len(cl_sorted) > 1:
                    # Fallback: check individual boxes in the cluster if joining added noise
                    for p in cl_sorted:
                        sub_m = self.lookup_wm_item(p[0])
                        if sub_m is not None:
                            m = sub_m
                            break
                if m is None:
                    continue

                cl_x0 = min(p[1] for p in cl)
                cl_x1 = max(p[2] for p in cl)
                cl_y0 = min(p[3] for p in cl)
                cl_y1 = max(p[4] for p in cl)
                avg_h = sum(p[7] for p in cl) / float(len(cl))
                raw_wm_entries.append((m, cl_x0, cl_y0, cl_x1, cl_y1, avg_h))

            # Align badge vertical baselines cleanly across cards sharing the same horizontal grid row
            if len(raw_wm_entries) >= 2:
                grid_rows: List[List[int]] = []
                for idx_e, ent in enumerate(raw_wm_entries):
                    ey0 = ent[2]
                    placed = False
                    for gr in grid_rows:
                        ref_y0 = sum(raw_wm_entries[k][2] for k in gr) / len(gr)
                        ref_h_g = sum(raw_wm_entries[k][5] for k in gr) / len(gr)
                        if abs(ey0 - ref_y0) <= max(ref_h_g * 1.45, eff_h * 0.045):
                            gr.append(idx_e)
                            placed = True
                            break
                    if not placed:
                        grid_rows.append([idx_e])

                for gr in grid_rows:
                    if len(gr) < 2:
                        continue
                    ys1 = [raw_wm_entries[k][4] for k in gr]
                    ref_h_g = sum(raw_wm_entries[k][5] for k in gr) / len(gr)
                    max_row_y1 = max(ys1)
                    if max_row_y1 - min(ys1) <= max(ref_h_g * 2.2, eff_h * 0.08):
                        for k in gr:
                            m_k, x0_k, y0_k, x1_k, _y1_k, lh_k = raw_wm_entries[k]
                            raw_wm_entries[k] = (m_k, x0_k, y0_k, x1_k, max_row_y1, lh_k)

            for m, cl_x0, cl_y0, cl_x1, cl_y1, _lh in raw_wm_entries:
                norm_rect = (
                    round(max(0.0, min(1.0, cl_x0 / eff_w)), 4),
                    round(max(0.0, min(1.0, cl_y0 / eff_h)), 4),
                    round(max(0.0, min(1.0, cl_x1 / eff_w)), 4),
                    round(max(0.0, min(1.0, cl_y1 / eff_h)), 4),
                )
                if any(_box_overlaps_rect(norm_rect, pr) for pr in prime_rects):
                    continue
                m.box_norm_rect = norm_rect
                m.column_center_x_ratio = round((norm_rect[0] + norm_rect[2]) * 0.5, 4)
                wm_spatial_hits.append(m)

        # 3. Line-based fallback when boxes yielded no WM hits
        wm_line_hits: List[RelicRewardMatch] = []
        if not wm_spatial_hits and lines:
            clean_lines = [ln.strip() for ln in lines if ln and not _is_wm_box_noise(ln)]
            seen_slugs: set[str] = set()
            i = 0
            while i < len(clean_lines):
                m = self.lookup_wm_item(clean_lines[i])
                if m is None and i + 1 < len(clean_lines):
                    m = self.lookup_wm_item(f"{clean_lines[i]} {clean_lines[i + 1]}")
                    if m is not None:
                        i += 1
                if m is not None and m.item_slug not in seen_slugs:
                    seen_slugs.add(m.item_slug)
                    wm_line_hits.append(m)
                i += 1

        wm_hits = wm_spatial_hits if wm_spatial_hits else wm_line_hits

        # Merge Prime hits + WM (Relic/Mod/Arcane) hits
        merged: List[RelicRewardMatch] = list(filtered_prime_hits) + list(wm_hits)
        # Sort by visual reading order when rects exist
        merged.sort(
            key=lambda m: (
                0 if m.box_norm_rect is not None else 1,
                round((m.box_norm_rect[1] if m.box_norm_rect else 0.0) / 0.08),
                m.box_norm_rect[0] if m.box_norm_rect else 0.0,
            )
        )
        merged = merged[:cap]
        return recompute_snip_highlights(merged)


def recompute_snip_highlights(matches: List[RelicRewardMatch]) -> List[RelicRewardMatch]:
    """Recompute top Platinum / Ducat recommendation highlights across all matched items."""
    for m in matches:
        m.is_best_plat = False
        m.is_best_ducats = False
        m.recommend_rank = 0

    if not matches:
        return matches

    def _effective_plat(m: RelicRewardMatch) -> Optional[float]:
        if m.is_forma:
            return None
        if m.wm_live_price is not None and m.wm_live_price > 0:
            return float(m.wm_live_price)
        if m.wm_max_rank_price is not None and m.wm_max_rank_price > 0:
            return float(m.wm_max_rank_price)
        if m.plat_price is not None and m.plat_price > 0:
            return float(m.plat_price)
        return None

    ranked_plat = sorted(
        [(idx, _effective_plat(m)) for idx, m in enumerate(matches)],
        key=lambda kv: (-1.0 if kv[1] is None else kv[1], int(matches[kv[0]].ducats or 0)),
        reverse=True,
    )
    valid_plat = [(idx, p) for idx, p in ranked_plat if p is not None and p > 0]
    if valid_plat:
        top1_idx, top1_p = valid_plat[0]
        matches[top1_idx].is_best_plat = True
        matches[top1_idx].recommend_rank = 1
        if len(valid_plat) >= 2:
            top2_idx, _top2_p = valid_plat[1]
            matches[top2_idx].recommend_rank = 2

    max_duc = max((int(m.ducats or 0) for m in matches if not m.is_forma), default=0)
    if max_duc > 0:
        for m in matches:
            if not m.is_forma and int(m.ducats or 0) == max_duc:
                m.is_best_ducats = True

    return matches


def enrich_snip_match_with_wm_live(
    match: RelicRewardMatch,
    wm_cache: WMMarketPriceCache,
    *,
    cancel_event: Optional[threading.Event] = None,
) -> bool:
    """Fetch live Warframe.market ingame sell prices for one snip match.

    Uses a single `fetch_slug_orders()` call per slug (shared TTL cache & global
    2.5 req/s rate limiter) and computes both R0 and Max Rank prices for Mods/Arcanes.
    Returns True if live price data was updated.
    """
    slug = str(match.item_slug or "").strip().lower()
    if not slug or match.is_forma:
        return False

    status, orders, _wall_ts, _from_cache = wm_cache.fetch_slug_orders(
        slug,
        force_refresh=False,
        cancel_event=cancel_event,
    )
    if status == "cancelled":
        return False
    if status == "rate_limited":
        match.wm_price_status = "rate_limited"
        return True
    if status != "ok":
        match.wm_price_status = "error"
        return True

    def _pick_top5_avg(summary_obj: Any) -> Optional[float]:
        if summary_obj.avg_price is not None:
            return round(float(summary_obj.avg_price), 1)
        if summary_obj.best_price is not None:
            return float(summary_obj.best_price)
        return None

    cat = str(match.item_category or "prime").lower()
    if cat == "relic":
        req_sub = str(match.relic_subtype or "intact").strip().lower()
        summary = compute_market_top10_from_orders(
            orders,
            item_slug=slug,
            order_type="sell",
            subtype=req_sub,
            top_n=5,
        )
        price = _pick_top5_avg(summary)
        if price is None and req_sub:
            summary = compute_market_top10_from_orders(
                orders,
                item_slug=slug,
                order_type="sell",
                subtype="",
                top_n=5,
            )
            price = _pick_top5_avg(summary)
        if price is not None:
            match.wm_live_price = price
            match.plat_price = price
            match.wm_order_count = int(summary.sample_count)
            match.wm_price_status = "live"
        else:
            match.wm_live_price = None
            match.wm_order_count = 0
            match.wm_price_status = "no_orders"
        return True

    if cat in ("mod", "arcane"):
        max_rank = match.max_rank if isinstance(match.max_rank, int) and match.max_rank > 0 else None
        if max_rank is not None:
            r0_sum = compute_market_top10_from_orders(
                orders,
                item_slug=slug,
                order_type="sell",
                mod_rank=0,
                top_n=5,
            )
            rmax_sum = compute_market_top10_from_orders(
                orders,
                item_slug=slug,
                order_type="sell",
                mod_rank=max_rank,
                top_n=5,
            )
            r0_p = _pick_top5_avg(r0_sum)
            rmax_p = _pick_top5_avg(rmax_sum)
            if r0_p is None and rmax_p is None:
                # Fallback to any rank if neither R0 nor Max Rank is currently listed
                any_sum = compute_market_top10_from_orders(
                    orders,
                    item_slug=slug,
                    order_type="sell",
                    top_n=5,
                )
                r0_p = _pick_top5_avg(any_sum)
                cnt = int(any_sum.sample_count)
            else:
                cnt = int(r0_sum.sample_count) + int(rmax_sum.sample_count)

            match.wm_live_price = r0_p
            match.wm_max_rank_price = rmax_p
            match.plat_price = r0_p if r0_p is not None else rmax_p
            match.wm_order_count = cnt
            match.wm_price_status = "live" if (r0_p is not None or rmax_p is not None) else "no_orders"
            return True

        any_sum = compute_market_top10_from_orders(
            orders,
            item_slug=slug,
            order_type="sell",
            top_n=5,
        )
        any_p = _pick_top5_avg(any_sum)
        if any_p is not None:
            match.wm_live_price = any_p
            match.plat_price = any_p
            match.wm_order_count = int(any_sum.sample_count)
            match.wm_price_status = "live"
        else:
            match.wm_live_price = None
            match.wm_order_count = 0
            match.wm_price_status = "no_orders"
        return True

    # Prime part / other tradable item live refresh (Top-5 ingame sell avg)
    summary = compute_market_top10_from_orders(
        orders,
        item_slug=slug,
        order_type="sell",
        top_n=5,
    )
    prime_p = _pick_top5_avg(summary)
    if prime_p is not None:
        match.wm_live_price = prime_p
        match.plat_price = prime_p
        match.wm_order_count = int(summary.sample_count)
        match.wm_price_status = "live"
    return True
