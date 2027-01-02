"""Player-curated Fixed Builds Repository & Dedicated Warframe / Companion Build Dialogs (`data/Build/*.json`).

Loads community/player-developed fixed builds from `data/Build/` with zero-restart `reload()`,
and provides dedicated, non-confusing dialogs for Warframe builds (`kind="warframe"`) and
Companion builds (`kind="companion"`) matching Warframe's in-game Arsenal layout:
  - Prominent highlighted Fixed Build dropdown so users immediately see switchable builds.
  - Real Mod polarity icons & drain from `data/mod_stats.json` + `ModDropRepository`.
  - Frameless Arcane icons (`arcane_icon.png`) in the right column (no box borders).
  - Author, update date, and clickable source video link.
"""

from __future__ import annotations

import json
import re
import sys
import threading
import webbrowser
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QGuiApplication, QPainter, QPixmap
from PyQt6.QtWidgets import (
    QComboBox,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from src.data_updater import HotDataManager
from src.icon_manager import IconManager, get_polarity_default_color
from src.settings_manager import (
    DEFAULT_OVERLAY_FONT_PX,
    DEFAULT_THEME_PRESET,
    build_themed_tooltip_qss,
    clamp_overlay_font_size,
    get_data_dir,
    resolve_theme_colors,
)
from src.tray_manager import load_app_icon

CATEGORY_ALL = "all"
CATEGORY_FRAME = "frame"
CATEGORY_COMPANION = "companion"
CATEGORY_WEAPON = "weapon"
CATEGORY_GENERIC_ARCHETYPE = "generic_archetype"

_STAT_LABELS_ZH: Dict[str, str] = {
    "health": "生命",
    "shield": "护盾",
    "armor": "护甲",
    "energy": "能量",
    "strength": "强度",
    "duration": "持续",
    "efficiency": "效率",
    "range": "范围",
}

_STAT_LABELS_EN: Dict[str, str] = {
    "health": "Health",
    "shield": "Shield",
    "armor": "Armor",
    "energy": "Energy",
    "strength": "Strength",
    "duration": "Duration",
    "efficiency": "Efficiency",
    "range": "Range",
}

_PANEL_STAT_ICON_FILES: Dict[str, str] = {
    "health": "IconHealth.webp",
    "shield": "IconShield.webp",
    "energy": "IconEnergy.gif",
    "armor": "IconArmor.png",
}

_SIDEBAR_BASIC_STATS: Tuple[str, ...] = ("health", "energy", "shield")
_SIDEBAR_ABILITY_STATS: Tuple[str, ...] = ("strength", "duration", "efficiency", "range")

_STAT_COLORS: Dict[str, str] = {
    "health": "#FB7185",
    "shield": "#38BDF8",
    "armor": "#F59E0B",
    "energy": "#A78BFA",
    "strength": "#F87171",
    "duration": "#60A5FA",
    "efficiency": "#34D399",
    "range": "#FBBF24",
}

_STAT_ORDER: Tuple[str, ...] = (
    "health",
    "energy",
    "shield",
    "armor",
    "strength",
    "duration",
    "efficiency",
    "range",
)

_MOD_POLARITY_CACHE_LOCK = threading.Lock()
_MOD_POLARITY_CACHE: Optional[Dict[str, Tuple[str, Optional[int]]]] = None
_MOD_STATS_TEXT_CACHE: Optional[Dict[str, Tuple[str, str]]] = None
_MOD_STATS_ZH_CACHE: Optional[Dict[str, str]] = None
_MOD_ZH_TO_EN_CACHE: Optional[Dict[str, str]] = None
_ARCANE_ZH_TO_EN_CACHE: Optional[Dict[str, str]] = None

_MOD_EN_FALLBACKS: Dict[str, str] = {
    "土石坍方": "Landslide",
    "长鞭利爪": "Whipclaw",
    "剃刀之翼": "Razorwing",
    "狂化爆发": "Hysteria",
    "黄蜂蛰刺": "Hornet Strike",
    "黄蜂螫刺": "Hornet Strike",
    "聚焦氢气": "Focus Radon",
    "聚焦氡气": "Focus Radon",
    "撞击": "Maul",
    "捶击": "Maul",
    "腐蚀瞄具": "Corrosive Sight",
    "待补(截图被遮挡)": "TBD (Occluded)",
    "待补(截图被遮挡，预计为延伸)": "TBD (Likely Stretch)",
    "待补(截图被遮挡，预计为执刑官川流不息)": "TBD (Likely Archon Flow)",
}

_ARCANE_EN_FALLBACKS: Dict[str, str] = {
    "赋能守护": "Arcane Guardian",
    "赋能保卫者": "Arcane Guardian",
    "赋能默武": "Arcane Bellicose",
    "赋能黩武": "Arcane Bellicose",
}

_SHARD_DETAIL_ZH_TO_EN: Dict[str, str] = {
    "开局能量": "Starting Energy",
    "进图能量": "Starting Energy",
    "进图45%能量": "Starting Energy (+45%)",
    "施放速度": "Casting Speed",
    "技能施放速度": "Casting Speed",
    "施放速度足以": "Casting Speed (sufficient)",
    "释放速度": "Casting Speed",
    "跑酷速度": "Parkour Velocity",
    "能量球效果": "Energy Orb Effectiveness",
    "技能强度": "Ability Strength",
    "强度": "Ability Strength",
    "持续时间": "Ability Duration",
    "技能持续时间": "Ability Duration",
    "技能持续时间或技能强度": "Ability Duration or Strength",
    "能量上限": "Energy Max",
    "均衡点": "Equilibrium",
    "护甲": "Armor",
    "护甲，凑至860": "Armor (to 860)",
    "每秒回血": "Health Regen/s",
    "腐蚀层数上限": "Corrosive Max Stacks",
    "腐蚀层数": "Corrosive Max Stacks",
    "腐蚀异常状态最高叠加层数+2": "Max Corrosive Stacks +2",
    "毒素异常状态造成额外+45%伤害": "+45% Toxin Status Damage",
    "火杀次要暴击率": "Secondary Crit on Heat Kill",
    "火杀次要暴击率（可以换1黄T施放速度）": "Secondary Crit on Heat Kill (or 1 Tau Amber Casting Speed)",
    "强度或持续皆可": "Strength or Duration",
    "技能强度或持续": "Strength or Duration",
    "其余随意": "Flex Slots",
    "建议含 · 开局能量": "Rec: Starting Energy",
    "近战暴击伤害": "Melee Crit Damage",
    "近战暴击伤": "Melee Crit Damage",
    "近战爆伤": "Melee Crit Damage",
    "近战37%爆伤": "Melee Crit Damage (+37%)",
    "近战暴击伤害（可换黄T施放速度）": "Melee Crit Damage (or Tau Amber Casting Speed)",
    "生命值": "Health",
    "电击异常+技能伤害": "Ability Dmg vs Electric",
    "娱乐甲随意上": "Fun build — flex shards",
    "娱乐甲，不推荐上源力石": "Fun build — shards not recommended",
    "工具甲不推荐上源力石": "Utility build — shards not recommended",
    "工具甲不配上源力石": "Utility build — no shards needed",
    "无所谓": "Flex / Any",
}


def _blend_hex(c1_hex: str, c2_hex: str, ratio: float) -> str:
    a = QColor(c1_hex)
    b = QColor(c2_hex)
    r = max(0, min(255, int(round(a.red() * (1.0 - ratio) + b.red() * ratio))))
    g = max(0, min(255, int(round(a.green() * (1.0 - ratio) + b.green() * ratio))))
    bl = max(0, min(255, int(round(a.blue() * (1.0 - ratio) + b.blue() * ratio))))
    return f"#{r:02X}{g:02X}{bl:02X}"


def _is_light_hex(hex_c: str) -> bool:
    c = QColor(hex_c)
    return (0.299 * c.red() + 0.587 * c.green() + 0.114 * c.blue()) / 255.0 >= 0.55


def _rgba_str(hex_c: str, alpha: float) -> str:
    c = QColor(hex_c)
    a = max(0.0, min(1.0, float(alpha)))
    return f"rgba({c.red()}, {c.green()}, {c.blue()}, {a:.2f})"


def _normalize_match_token(text: str) -> str:
    s = (text or "").strip().lower()
    for prefix in ("warframe:", "companion:"):
        if s.startswith(prefix):
            s = s[len(prefix):]
    for sep in ("(", "（", "·", "-", "_"):
        s = s.replace(sep, " ")
    tokens = [t for t in s.split() if t not in ("prime", "umbra", "wraith", "vandal", "prisma")]
    return " ".join(tokens).strip()


def _normalize_zh_core(text: str) -> str:
    s = (text or "").strip()
    for sep in ("（", "(", "·"):
        if sep in s:
            s = s.split(sep, 1)[0]
    for suffix in ("Prime", "prime", "Umbra", "umbra"):
        s = s.replace(suffix, "")
    return "".join(s.split()).strip().lower()


def _build_source_url(platform: str, source_id: str) -> Optional[str]:
    sid = (source_id or "").strip()
    if not sid:
        return None
    plat = (platform or "").strip().lower()
    if plat == "bilibili" or sid.upper().startswith("BV"):
        return f"https://www.bilibili.com/video/{sid}"
    if sid.startswith(("http://", "https://")):
        return sid
    return None


def _load_mod_polarity_index(force: bool = False) -> Dict[str, Tuple[str, Optional[int]]]:
    """Build normalized mod-name (zh/en) -> (polarity, drain), stats text, and zh->en caches."""
    global _MOD_POLARITY_CACHE, _MOD_STATS_TEXT_CACHE, _MOD_STATS_ZH_CACHE, _MOD_ZH_TO_EN_CACHE, _ARCANE_ZH_TO_EN_CACHE
    with _MOD_POLARITY_CACHE_LOCK:
        if (
            _MOD_POLARITY_CACHE is not None
            and _MOD_STATS_TEXT_CACHE is not None
            and _MOD_STATS_ZH_CACHE is not None
            and _MOD_ZH_TO_EN_CACHE is not None
            and _ARCANE_ZH_TO_EN_CACHE is not None
            and not force
        ):
            return _MOD_POLARITY_CACHE

        en_to_info: Dict[str, Tuple[str, Optional[int]]] = {}
        name_to_info: Dict[str, Tuple[str, Optional[int]]] = {}
        en_to_stats: Dict[str, Tuple[str, str]] = {}
        name_to_stats: Dict[str, Tuple[str, str]] = {}
        en_to_zh_stats: Dict[str, str] = {}
        name_to_zh_stats: Dict[str, str] = {}
        mod_zh_to_en: Dict[str, str] = {}
        arcane_zh_to_en: Dict[str, str] = {}

        # 1. Load data/mod_stats.json
        for base in (
            Path(get_data_dir()),
            Path(__file__).resolve().parent.parent / "data",
            (Path(getattr(sys, "_MEIPASS", "")) / "data") if getattr(sys, "_MEIPASS", "") else None,
        ):
            if base is None:
                continue
            fp = base / "mod_stats.json"
            if not fp.is_file():
                continue
            try:
                raw = json.loads(fp.read_text(encoding="utf-8"))
                stats_map = raw.get("stats", {}) if isinstance(raw, dict) else {}
                if isinstance(stats_map, dict):
                    for k, v in stats_map.items():
                        if not isinstance(v, dict):
                            continue
                        nk = "".join(str(k).split()).lower()
                        en_txt = str(v.get("en") or "").strip()
                        zh_txt = str(v.get("zh") or "").strip()
                        if en_txt:
                            en_to_stats[nk] = (nk, en_txt)
                            name_to_stats[nk] = (nk, en_txt)
                        if zh_txt:
                            en_to_zh_stats[nk] = zh_txt
                            name_to_zh_stats[nk] = zh_txt
                        pol = str(v.get("pol") or v.get("polarity") or "").strip()
                        if not pol:
                            continue
                        drain_raw = v.get("drain")
                        drain = int(drain_raw) if isinstance(drain_raw, (int, float)) else None
                        en_to_info[nk] = (pol, drain)
                        name_to_info[nk] = (pol, drain)
                break
            except Exception:
                continue

        # 2. Cross-reference zh_CN names via ModDropRepository
        try:
            from src.mod_drop_data import ModDropRepository

            repo = ModDropRepository.instance()
            if not repo.list_mods():
                repo.load_cache()
            for rec in repo.list_mods():
                en_k = "".join((rec.name_en or "").split()).lower()
                if rec.name_zh and rec.name_en:
                    mod_zh_to_en.setdefault("".join(rec.name_zh.split()).lower(), rec.name_en)
                info = en_to_info.get(en_k)
                if info:
                    for nm in (rec.name_zh, rec.name_en):
                        if nm:
                            name_to_info.setdefault("".join(nm.split()).lower(), info)
                st_info = en_to_stats.get(en_k)
                if st_info:
                    for nm in (rec.name_zh, rec.name_en):
                        if nm:
                            name_to_stats.setdefault("".join(nm.split()).lower(), st_info)
                zh_st = en_to_zh_stats.get(en_k)
                if zh_st:
                    for nm in (rec.name_zh, rec.name_en):
                        if nm:
                            name_to_zh_stats.setdefault("".join(nm.split()).lower(), zh_st)
        except Exception:
            pass

        # 3. Cross-reference Arcane zh_CN -> en_US via GearDropRepository
        try:
            from src.gear_drop_data import GearDropRepository

            grepo = GearDropRepository.instance()
            if not grepo.list_gear():
                grepo.load_cache()
            for rec in grepo.list_gear():
                if rec.name_zh and rec.name_en:
                    arcane_zh_to_en.setdefault("".join(rec.name_zh.split()).lower(), rec.name_en)
                    arcane_zh_to_en.setdefault("".join(rec.name_zh.replace("·", "").split()).lower(), rec.name_en)
        except Exception:
            pass

        _MOD_POLARITY_CACHE = name_to_info
        _MOD_STATS_TEXT_CACHE = name_to_stats
        _MOD_STATS_ZH_CACHE = name_to_zh_stats
        _MOD_ZH_TO_EN_CACHE = mod_zh_to_en
        _ARCANE_ZH_TO_EN_CACHE = arcane_zh_to_en
        return name_to_info


def lookup_mod_detail_info(mod_name: str, is_zh: bool = True) -> Dict[str, Any]:
    """Resolve max-rank stats, polarity, drain, and Top 3 acquisition sources for a Mod."""
    raw = (mod_name or "").strip()
    _load_mod_polarity_index()
    pol, drain = lookup_mod_polarity_and_drain_by_name(raw)
    nk = "".join(raw.split()).lower()
    en_guess = translate_mod_name(raw, is_zh=False)
    en_nk = "".join(en_guess.split()).lower()

    zh_stats = (_MOD_STATS_ZH_CACHE or {}).get(nk) or (_MOD_STATS_ZH_CACHE or {}).get(en_nk) or ""
    en_pair = (_MOD_STATS_TEXT_CACHE or {}).get(nk) or (_MOD_STATS_TEXT_CACHE or {}).get(en_nk)
    en_stats = en_pair[1] if en_pair else ""

    name_zh = raw if is_zh else ""
    name_en = en_guess
    sources: List[str] = []
    rec_found = None
    try:
        from src.mod_drop_data import ModDropRepository

        repo = ModDropRepository.instance()
        if not repo.list_mods():
            repo.load_cache()
        for rec in repo.list_mods():
            r_zh = "".join((rec.name_zh or "").split()).lower()
            r_en = "".join((rec.name_en or "").split()).lower()
            if nk in (r_zh, r_en) or (en_nk and en_nk == r_en):
                rec_found = rec
                break
        if rec_found is not None:
            name_zh = rec_found.name_zh or name_zh or rec_found.name_en
            name_en = rec_found.name_en or name_en
            if not pol and getattr(rec_found, "polarity", ""):
                pol = str(rec_found.polarity)
            if drain is None and getattr(rec_found, "drain", 0):
                drain = int(rec_found.drain)
            if not zh_stats and getattr(rec_found, "stats_zh", ""):
                zh_stats = str(rec_found.stats_zh).strip()
            if not en_stats and getattr(rec_found, "stats_en", ""):
                en_stats = str(rec_found.stats_en).strip()

            raw_sources = list(getattr(rec_found, "sources", []) or [])
            raw_sources.sort(
                key=lambda s: (
                    0 if getattr(s, "baro_live", False) else 1,
                    0 if getattr(s, "group", "") in ("special", "shop", "vendor", "bounty") else 1,
                    -(float(getattr(s, "chance", 0.0) or 0.0)),
                )
            )
            seen_src: set[str] = set()
            for src in raw_sources:
                loc = (src.location_zh if is_zh else src.location_en) or src.location_en or src.location_zh or ""
                loc = loc.strip()
                if not loc:
                    continue
                parts = [loc]
                rot = str(getattr(src, "rotation", "") or "").strip()
                if rot:
                    parts.append(f"Rot {rot}" if not is_zh else f"轮次 {rot}")
                ch = getattr(src, "chance", None)
                if isinstance(ch, (int, float)) and ch > 0:
                    parts.append(f"{ch:.2f}%")
                note = (getattr(src, "note_zh", "") if is_zh else getattr(src, "note_en", "")) or ""
                if note.strip():
                    parts.append(note.strip())
                line = " · ".join(parts)
                if line not in seen_src:
                    seen_src.add(line)
                    sources.append(line)
                if len(sources) >= 3:
                    break
    except Exception:
        pass

    stats_text = (zh_stats or en_stats) if is_zh else (en_stats or zh_stats)
    display_name = (name_zh or raw) if is_zh else (name_en or raw)
    alt_name = name_en if (is_zh and name_en and name_en.lower() != display_name.lower()) else (
        name_zh if (not is_zh and name_zh and name_zh.lower() != display_name.lower()) else ""
    )
    return {
        "display_name": display_name,
        "alt_name": alt_name,
        "name_zh": name_zh or raw,
        "name_en": name_en or raw,
        "polarity": pol or "",
        "drain": drain,
        "stats_text": stats_text,
        "sources": sources,
    }


class ModDetailPopup(QFrame):
    """Frameless themed popup showing a Mod's max-rank stats, polarity, and Top 3 acquisition sources."""

    def __init__(
        self,
        info: Dict[str, Any],
        *,
        is_zh: bool,
        theme_colors: Optional[Dict[str, str]],
        font_px: int = 12,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        self.setObjectName("ModDetailPopup")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)

        colors = theme_colors or resolve_theme_colors(DEFAULT_THEME_PRESET)
        bg = colors.get("bg", "#120C20")
        accent = colors.get("accent", colors.get("border", "#A876FF"))
        text_c = colors.get("text", "#EFE4FF")
        is_light = _is_light_hex(bg)
        panel_bg = _blend_hex(bg, "#FFFFFF" if is_light else "#FFFFFF", 0.02 if is_light else 0.08)
        border_c = "rgba(0, 0, 0, 0.16)" if is_light else "rgba(255, 255, 255, 0.16)"
        muted_c = _rgba_str(text_c, 0.62)
        fpx = max(11, int(font_px))
        sub_px = max(10, fpx - 1)

        self.setStyleSheet(
            f"QFrame#ModDetailPopup {{"
            f"  background-color: {panel_bg};"
            f"  border: 1px solid {border_c};"
            f"  border-radius: 10px;"
            f"}}"
            + build_themed_tooltip_qss(colors, sub_px)
        )
        self.setMinimumWidth(290)
        self.setMaximumWidth(400)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)

        # Header: Mod name + polarity + drain
        hdr = QHBoxLayout()
        hdr.setContentsMargins(0, 0, 0, 0)
        hdr.setSpacing(6)
        title_lbl = QLabel(str(info.get("display_name") or ""), self)
        title_lbl.setWordWrap(True)
        title_lbl.setStyleSheet(
            f"color: {text_c}; font-size: {fpx + 2}px; font-weight: bold; background: transparent; border: none;"
        )
        hdr.addWidget(title_lbl, 1)

        drain = info.get("drain")
        if drain is not None:
            drain_lbl = QLabel(f"{drain}", self)
            drain_lbl.setStyleSheet(
                f"color: {muted_c}; font-size: {sub_px}px; font-weight: bold; background: transparent; border: none;"
            )
            hdr.addWidget(drain_lbl, 0)

        pol = str(info.get("polarity") or "").strip()
        if pol:
            pol_color = get_polarity_default_color(pol, is_light=is_light)
            pm = IconManager.instance().get_polarity_pixmap(pol, size=max(14, fpx + 2), color_hex=pol_color)
            if not pm.isNull():
                pol_lbl = QLabel(self)
                pol_lbl.setPixmap(pm)
                pol_lbl.setToolTip(pol.capitalize())
                pol_lbl.setStyleSheet("background: transparent; border: none;")
                hdr.addWidget(pol_lbl, 0)
        lay.addLayout(hdr)

        alt_name = str(info.get("alt_name") or "").strip()
        if alt_name:
            alt_lbl = QLabel(alt_name, self)
            alt_lbl.setStyleSheet(
                f"color: {muted_c}; font-size: {sub_px}px; background: transparent; border: none;"
            )
            lay.addWidget(alt_lbl)

        # Max-rank stats section
        stats_hdr = QLabel("满级属性" if is_zh else "Max-Rank Stats", self)
        stats_hdr.setStyleSheet(
            f"color: {accent}; font-size: {sub_px}px; font-weight: bold; background: transparent; border: none;"
        )
        lay.addWidget(stats_hdr)

        stats_txt = str(info.get("stats_text") or "").strip() or (
            "暂无满级数值记录" if is_zh else "No max-rank stat data available"
        )
        stats_lbl = QLabel(stats_txt, self)
        stats_lbl.setWordWrap(True)
        stats_lbl.setStyleSheet(
            f"color: {text_c}; font-size: {fpx}px; background: transparent; border: none;"
        )
        lay.addWidget(stats_lbl)

        # Top 3 acquisition sources
        src_hdr = QLabel("获取途径（Top 3）" if is_zh else "Acquisition (Top 3)", self)
        src_hdr.setStyleSheet(
            f"color: {accent}; font-size: {sub_px}px; font-weight: bold; background: transparent; border: none;"
        )
        lay.addWidget(src_hdr)

        sources = list(info.get("sources") or [])
        if sources:
            for line in sources[:3]:
                s_lbl = QLabel(f"• {line}", self)
                s_lbl.setWordWrap(True)
                s_lbl.setStyleSheet(
                    f"color: {text_c}; font-size: {sub_px}px; background: transparent; border: none;"
                )
                lay.addWidget(s_lbl)
        else:
            empty_lbl = QLabel(
                "暂无掉落数据（请查看资料图鉴或官方 Wiki）"
                if is_zh
                else "No drop table data yet (check Codex or Wiki)",
                self,
            )
            empty_lbl.setWordWrap(True)
            empty_lbl.setStyleSheet(
                f"color: {muted_c}; font-size: {sub_px}px; background: transparent; border: none;"
            )
            lay.addWidget(empty_lbl)

        self.adjustSize()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event is not None and event.key() == Qt.Key.Key_Escape:
            self.close()
            event.accept()
            return
        super().keyPressEvent(event)


def translate_mod_name(mod_name: str, is_zh: bool) -> str:
    """Return official English Mod name when `is_zh` is False, preserving Chinese when `is_zh` is True."""
    raw = (mod_name or "").strip()
    if is_zh or not raw:
        return raw
    _load_mod_polarity_index()
    key = "".join(raw.split()).lower()
    if key in _MOD_EN_FALLBACKS:
        return _MOD_EN_FALLBACKS[key]
    if raw.startswith("紫卡"):
        return raw.replace("紫卡", "Riven", 1).replace("巴托腾", "Batoten")
    hit = (_MOD_ZH_TO_EN_CACHE or {}).get(key)
    if hit:
        return hit
    return raw


def translate_arcane_name(arcane_name: str, is_zh: bool) -> str:
    """Return official English Arcane name when `is_zh` is False."""
    raw = (arcane_name or "").strip()
    if is_zh or not raw:
        return raw
    _load_mod_polarity_index()
    key = "".join(raw.split()).lower()
    key_nodot = "".join(raw.replace("·", "").split()).lower()
    for k in (key, key_nodot):
        hit = (_ARCANE_ZH_TO_EN_CACHE or {}).get(k)
        if hit:
            return hit
        fb = _ARCANE_EN_FALLBACKS.get(k)
        if fb:
            return fb
    return raw


def translate_shard_detail(detail: str, is_zh: bool) -> str:
    """Translate Archon Shard effect notes to concise English when `is_zh` is False."""
    s = (detail or "").strip()
    if is_zh or not s:
        return s
    if s in _SHARD_DETAIL_ZH_TO_EN:
        return _SHARD_DETAIL_ZH_TO_EN[s]

    prefixes: List[str] = []
    rest = s
    while True:
        changed = False
        for opt_tok in ("(可选)", "（可选）", "可选·", "可选 · "):
            if rest.startswith(opt_tok):
                if "Optional" not in prefixes:
                    prefixes.append("Optional")
                rest = rest[len(opt_tok):].strip()
                changed = True
        for tau_tok in ("陶融·", "陶融 · ", "T ", "T·", "T"):
            if tau_tok == "T":
                if rest.startswith("T") and len(rest) > 1 and not rest[1].isascii():
                    if "Tauforged" not in prefixes:
                        prefixes.append("Tauforged")
                    rest = rest[1:].strip()
                    changed = True
            elif rest.startswith(tau_tok):
                if "Tauforged" not in prefixes:
                    prefixes.append("Tauforged")
                rest = rest[len(tau_tok):].strip()
                changed = True
        if not changed:
            break

    if (rest.startswith("(") and rest.endswith(")")) or (rest.startswith("（") and rest.endswith("）")):
        rest = rest[1:-1].strip()

    translated = _SHARD_DETAIL_ZH_TO_EN.get(rest, rest)
    if prefixes:
        return f"{' · '.join(prefixes)}: {translated}" if translated else " · ".join(prefixes)
    return translated


_ADDITIVE_STAT_RE = re.compile(
    r"^\s*([+-]?\d+(?:\.\d+)?)\s*%\s+"
    r"(Ability Strength|Ability Duration|Ability Efficiency|Ability Range|"
    r"Max Health|Health|Max Shield Capacity|Shield Capacity|Energy Max|Max Energy|Armor)\s*$",
    re.IGNORECASE,
)
_MULT_STAT_RE = re.compile(
    r"^\s*[x×]\s*(\d+(?:\.\d+)?)\s+"
    r"(Max Health|Health|Max Shield Capacity|Shield Capacity|Energy Max|Max Energy|Armor)\s*$",
    re.IGNORECASE,
)

_UMBRAL_SET_BONUSES: Dict[str, Dict[int, Tuple[str, float]]] = {
    "umbralintensify": {1: ("strength", 44.0), 2: ("strength", 55.0), 3: ("strength", 77.0)},
    "umbralvitality": {1: ("health", 100.0), 2: ("health", 130.0), 3: ("health", 180.0)},
    "umbralfiber": {1: ("armor", 100.0), 2: ("armor", 130.0), 3: ("armor", 180.0)},
}

_STAT_NAME_CANON: Dict[str, str] = {
    "ability strength": "strength",
    "ability duration": "duration",
    "ability efficiency": "efficiency",
    "ability range": "range",
    "health": "health",
    "max health": "health",
    "shield capacity": "shield",
    "max shield capacity": "shield",
    "energy max": "energy",
    "max energy": "energy",
    "armor": "armor",
}


def _fmt_pct_val(val: float) -> str:
    rounded = round(val, 1)
    if abs(rounded - round(rounded)) < 1e-6:
        return f"{int(round(rounded))}%"
    return f"{rounded:g}%"


def compute_panel_stats_from_mods(
    mod_names: Sequence[str],
    *,
    exilus: str = "",
    aura: str = "",
) -> Dict[str, str]:
    """Dynamically compute Warframe panel stats from equipped Mods using `data/mod_stats.json`.

    - Ability stats (`strength`, `duration`, `efficiency`, `range`) start at 100% (efficiency capped at 175%).
    - Base stats (`health`, `shield`, `energy`, `armor`) are formatted as `'X × N%'` only when modified,
      otherwise omitted so the UI renders `'—'`.
    """
    _load_mod_polarity_index()
    stats_idx = _MOD_STATS_TEXT_CACHE or {}

    all_mods = [m for m in (aura, exilus, *mod_names) if (m or "").strip()]
    resolved: List[Tuple[str, str]] = []
    seen_keys: set[str] = set()
    for raw in all_mods:
        if "待补" in raw or "TBD" in raw.upper():
            continue
        k = "".join(raw.split()).lower()
        hit = stats_idx.get(k)
        if hit is None:
            for sep in ("(", "（"):
                if sep in raw:
                    hit = stats_idx.get("".join(raw.split(sep, 1)[0].split()).lower())
                    if hit is not None:
                        break
        if hit is not None and hit[0] not in seen_keys:
            seen_keys.add(hit[0])
            resolved.append(hit)

    umbral_count = sum(1 for en_k, _ in resolved if en_k in _UMBRAL_SET_BONUSES)

    add_totals: Dict[str, float] = {
        "strength": 0.0,
        "duration": 0.0,
        "efficiency": 0.0,
        "range": 0.0,
        "health": 0.0,
        "shield": 0.0,
        "energy": 0.0,
        "armor": 0.0,
    }
    mult_totals: Dict[str, float] = {
        "health": 1.0,
        "shield": 1.0,
        "energy": 1.0,
        "armor": 1.0,
    }

    for en_k, en_txt in resolved:
        if en_k in _UMBRAL_SET_BONUSES and umbral_count >= 1:
            sk, val = _UMBRAL_SET_BONUSES[en_k][min(3, umbral_count)]
            add_totals[sk] += val
            continue
        for seg in en_txt.split("·"):
            seg_s = seg.strip()
            if not seg_s:
                continue
            m_add = _ADDITIVE_STAT_RE.match(seg_s)
            if m_add:
                sk = _STAT_NAME_CANON.get(m_add.group(2).lower())
                if sk:
                    add_totals[sk] += float(m_add.group(1))
                continue
            m_mul = _MULT_STAT_RE.match(seg_s)
            if m_mul:
                sk = _STAT_NAME_CANON.get(m_mul.group(2).lower())
                if sk and sk in mult_totals:
                    mult_totals[sk] *= float(m_mul.group(1))

    out: Dict[str, str] = {
        "strength": _fmt_pct_val(max(10.0, 100.0 + add_totals["strength"])),
        "duration": _fmt_pct_val(max(10.0, 100.0 + add_totals["duration"])),
        "efficiency": _fmt_pct_val(min(175.0, max(10.0, 100.0 + add_totals["efficiency"]))),
        "range": _fmt_pct_val(max(10.0, 100.0 + add_totals["range"])),
    }

    for bk in ("health", "shield", "energy", "armor"):
        has_add = abs(add_totals[bk]) > 1e-6
        has_mul = abs(mult_totals[bk] - 1.0) > 1e-6
        if has_add or has_mul:
            pct = max(0.0, (100.0 + add_totals[bk]) * mult_totals[bk])
            out[bk] = f"×{_fmt_pct_val(pct)}"

    return out


def lookup_mod_polarity_and_drain_by_name(mod_name: str) -> Tuple[Optional[str], Optional[int]]:
    """Look up official polarity key and max drain for any Chinese/English Mod name."""
    raw = (mod_name or "").strip()
    if not raw or "待补" in raw or "TBD" in raw.upper():
        return None, None
    idx = _load_mod_polarity_index()
    key = "".join(raw.split()).lower()
    hit = idx.get(key)
    if hit is not None:
        return hit
    # Strip parenthetical notes if any (e.g. "紫卡(...)")
    for sep in ("(", "（"):
        if sep in raw:
            base_key = "".join(raw.split(sep, 1)[0].split()).lower()
            hit = idx.get(base_key)
            if hit is not None:
                return hit
    return None, None


_ARCHON_SHARD_FILES: Dict[str, str] = {
    "crimson": "shard_crimson.png",
    "amber": "shard_amber.png",
    "azure": "shard_azure.png",
    "emerald": "shard_emerald.png",
    "topaz": "shard_topaz.png",
    "violet": "shard_violet.png",
}

_ARCHON_SHARD_NAMES_ZH: Dict[str, str] = {
    "crimson": "绯红源力石",
    "amber": "琥珀源力石",
    "azure": "蔚蓝源力石",
    "emerald": "翡翠源力石",
    "topaz": "黄玉源力石",
    "violet": "紫罗兰源力石",
}

_ARCHON_SHARD_NAMES_EN: Dict[str, str] = {
    "crimson": "Crimson Archon Shard",
    "amber": "Amber Archon Shard",
    "azure": "Azure Archon Shard",
    "emerald": "Emerald Archon Shard",
    "topaz": "Topaz Archon Shard",
    "violet": "Violet Archon Shard",
}

_ARCHON_SHARD_COLOR_TOKENS: Dict[str, str] = {
    "红": "crimson",
    "绯红": "crimson",
    "crimson": "crimson",
    "red": "crimson",
    "黄": "amber",
    "琥珀": "amber",
    "amber": "amber",
    "yellow": "amber",
    "蓝": "azure",
    "蔚蓝": "azure",
    "azure": "azure",
    "blue": "azure",
    "绿": "emerald",
    "翡翠": "emerald",
    "emerald": "emerald",
    "green": "emerald",
    "橙": "topaz",
    "黄玉": "topaz",
    "托帕": "topaz",
    "topaz": "topaz",
    "orange": "topaz",
    "紫": "violet",
    "紫罗兰": "violet",
    "violet": "violet",
    "purple": "violet",
}

_SHARD_COUNT_RE = re.compile(
    r"^\s*(?:[\(（]可选[\)）]\s*)?(\d+)\s*(?:个|颗|块|小|x|×)?\s*(绯红|琥珀|蔚蓝|翡翠|黄玉|托帕|紫罗兰|红|黄|蓝|绿|橙|紫|crimson|amber|azure|emerald|topaz|violet|red|yellow|blue|green|orange|purple)\s*(?:源力石|石|shards?)?\s*(.*)$",
    re.IGNORECASE,
)
_SHARD_EMBEDDED_COLOR_RE = re.compile(
    r"^(.*?)(绯红|琥珀|蔚蓝|翡翠|黄玉|托帕|紫罗兰|红|黄|蓝|绿|橙|紫|crimson|amber|azure|emerald|topaz|violet)\s*(?:源力石|石|shards?)\s*(.*)$",
    re.IGNORECASE,
)


def parse_archon_shard_spec(raw: str) -> Tuple[Optional[str], int, str]:
    """Parse an Archon Shard spec like `'3红(技能强度)'` or `'(可选)2红T技能强度'` into `(shard_key, count, detail)`."""
    s = (raw or "").strip()
    if not s:
        return None, 0, ""

    is_optional = False
    for opt_tok in ("(可选)", "（可选）"):
        if s.startswith(opt_tok):
            is_optional = True
            s = s[len(opt_tok):].strip()
            break

    def _clean_detail(tail: str) -> str:
        t = (tail or "").strip()
        is_tau = False
        if t.startswith(("T", "t")) and len(t) > 1 and not t[1].isascii():
            is_tau = True
            t = t[1:].strip()
        if (t.startswith("(") and t.endswith(")")) or (t.startswith("（") and t.endswith("）")):
            t = t[1:-1].strip()
        parts: List[str] = []
        if is_optional:
            parts.append("(可选)")
        if is_tau:
            parts.append("陶融·")
        prefix = "".join(parts)
        return f"{prefix}{t}" if prefix else t

    m = _SHARD_COUNT_RE.match(s)
    if m:
        cnt = max(1, min(5, int(m.group(1))))
        key = _ARCHON_SHARD_COLOR_TOKENS.get(m.group(2).lower())
        return key, cnt, _clean_detail(m.group(3))

    m2 = _SHARD_EMBEDDED_COLOR_RE.match(s)
    if m2:
        prefix = m2.group(1).strip()
        key = _ARCHON_SHARD_COLOR_TOKENS.get(m2.group(2).lower())
        tail = _clean_detail(m2.group(3))
        if prefix and tail:
            detail = f"{prefix} · {tail}"
        else:
            detail = prefix or tail
        return key, 1, detail

    return None, 0, s


def _load_shard_icon_pixmap(shard_key: str, size: int = 18) -> QPixmap:
    """Load an Archon Shard icon from `assets/icons/worldstate/shard_*.png`."""
    fname = _ARCHON_SHARD_FILES.get((shard_key or "").strip().lower())
    if not fname:
        return QPixmap()
    root_dir = Path(__file__).resolve().parent.parent
    meipass = Path(getattr(sys, "_MEIPASS", "")) if getattr(sys, "_MEIPASS", "") else None
    candidates = [root_dir / "assets" / "icons" / "worldstate" / fname]
    if meipass is not None:
        candidates.insert(0, meipass / "assets" / "icons" / "worldstate" / fname)
    for fp in candidates:
        if fp.is_file():
            pm = QPixmap(str(fp))
            if not pm.isNull():
                return pm.scaled(
                    size,
                    size,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
    return QPixmap()


def _load_panel_stat_icon_pixmap(stat_key: str, size: int = 15, tint_hex: str = "") -> QPixmap:
    """Load local Health / Shield / Energy / Armor stat icons from `assets/icons/` (in-memory only)."""
    fname = _PANEL_STAT_ICON_FILES.get((stat_key or "").strip().lower())
    if not fname:
        return QPixmap()
    root_dir = Path(__file__).resolve().parent.parent
    meipass = Path(getattr(sys, "_MEIPASS", "")) if getattr(sys, "_MEIPASS", "") else None
    candidates = [root_dir / "assets" / "icons" / fname]
    if meipass is not None:
        candidates.insert(0, meipass / "assets" / "icons" / fname)
    for fp in candidates:
        if fp.is_file():
            pm = QPixmap(str(fp))
            if not pm.isNull():
                scaled = pm.scaled(
                    size,
                    size,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
                if tint_hex:
                    tinted = QPixmap(scaled.size())
                    tinted.fill(Qt.GlobalColor.transparent)
                    p = QPainter(tinted)
                    p.drawPixmap(0, 0, scaled)
                    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
                    p.fillRect(tinted.rect(), QColor(tint_hex))
                    p.end()
                    return tinted
                return scaled
    return QPixmap()


def _load_arcane_icon_pixmap(size: int = 14, tint_hex: Optional[str] = None) -> QPixmap:
    """Load the official Arcane badge icon (`arcane_icon.png` -> fallback `data/icons/arcane.png`)."""
    root_dir = Path(__file__).resolve().parent.parent
    meipass = Path(getattr(sys, "_MEIPASS", "")) if getattr(sys, "_MEIPASS", "") else None
    candidates = [
        root_dir / "assets" / "icons" / "worldstate" / "arcane_icon.png",
        Path(get_data_dir()) / "icons" / "arcane.png",
        root_dir / "data" / "icons" / "arcane.png",
    ]
    if meipass is not None:
        candidates.insert(0, meipass / "assets" / "icons" / "worldstate" / "arcane_icon.png")
        candidates.append(meipass / "data" / "icons" / "arcane.png")

    for fp in candidates:
        if fp.is_file():
            pm = QPixmap(str(fp))
            if not pm.isNull():
                scaled = pm.scaled(
                    size,
                    size,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
                if tint_hex:
                    tinted = QPixmap(scaled.size())
                    tinted.fill(Qt.GlobalColor.transparent)
                    painter = QPainter(tinted)
                    painter.drawPixmap(0, 0, scaled)
                    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
                    painter.fillRect(tinted.rect(), QColor(tint_hex))
                    painter.end()
                    return tinted
                return scaled
    return QPixmap()


@dataclass
class PlayerBuildEntry:
    id: str
    category: str  # "frame" | "companion" | "weapon" | "generic_archetype"
    name: str
    name_en: str = ""
    entity_name: str = ""
    entity_name_zh: str = ""
    source_author: str = ""
    source_author_en: str = ""
    source_platform: str = ""
    source_id: str = ""
    updated_at: str = ""
    helminth: str = ""
    helminth_en: str = ""
    archon_shards: List[str] = field(default_factory=list)
    panel_stats: Dict[str, str] = field(default_factory=dict)
    aura: str = ""
    exilus: str = ""
    arcanes: List[str] = field(default_factory=list)
    stance: str = ""
    trait: str = ""
    trait_en: str = ""
    mods: List[str] = field(default_factory=list)
    exalted_weapon: Optional[Dict[str, Any]] = None
    exalted_weapon_id: str = ""
    claws: Optional[Dict[str, Any]] = None
    required_synergies: List[Dict[str, str]] = field(default_factory=list)
    signature_mechanics: List[str] = field(default_factory=list)
    signature_mechanics_en: List[str] = field(default_factory=list)
    notes: str = ""
    notes_en: str = ""
    source_file: str = ""

    def display_name(self, is_zh: bool = True) -> str:
        return self.name if is_zh else (self.name_en or self.name)

    def display_author(self, is_zh: bool = True) -> str:
        return self.source_author if is_zh else (self.source_author_en or self.source_author)

    def display_helminth(self, is_zh: bool = True) -> str:
        return self.helminth if is_zh else (self.helminth_en or self.helminth)

    def display_trait(self, is_zh: bool = True) -> str:
        return self.trait if is_zh else (self.trait_en or self.trait)

    def display_mechanics(self, is_zh: bool = True) -> List[str]:
        return self.signature_mechanics if is_zh else (self.signature_mechanics_en or self.signature_mechanics)

    def display_notes(self, is_zh: bool = True) -> str:
        return self.notes if is_zh else (self.notes_en or self.notes)

    def dropdown_label(self, is_zh: bool = True, include_category: bool = True) -> str:
        dname = self.display_name(is_zh=is_zh)
        if not include_category:
            return dname
        cat_tag = {
            CATEGORY_FRAME: ("战甲" if is_zh else "Frame"),
            CATEGORY_COMPANION: ("同伴" if is_zh else "Companion"),
            CATEGORY_WEAPON: ("武器" if is_zh else "Weapon"),
        }.get(self.category, self.category)
        if self.category == CATEGORY_FRAME:
            subject = self.entity_name_zh if (is_zh and self.entity_name_zh) else (self.entity_name or self.entity_name_zh)
            if subject:
                return f"[{cat_tag}] {subject} · {dname}"
        return f"[{cat_tag}] {dname}"


@dataclass
class CompanionRivenRecommendation:
    target: str
    target_en: str = ""
    source_author: str = ""
    source_id: str = ""
    recommended_stats: str = ""
    recommended_stats_en: str = ""
    notes: str = ""
    notes_en: str = ""


class PlayerBuildRepository:
    """Thread-safe singleton loader for `data/Build/*.json` with zero-restart `reload()`."""

    _instance: Optional["PlayerBuildRepository"] = None
    _inst_lock = threading.Lock()

    def __init__(self, build_dir: Optional[Path] = None) -> None:
        self._lock = threading.RLock()
        self._custom_dir = Path(build_dir) if build_dir is not None else None
        self._entries: List[PlayerBuildEntry] = []
        self._generic_archetypes: List[PlayerBuildEntry] = []
        self._riven_recs: List[CompanionRivenRecommendation] = []
        self._updated_at: str = ""
        self.reload()

    @classmethod
    def instance(cls) -> "PlayerBuildRepository":
        with cls._inst_lock:
            if cls._instance is None:
                cls._instance = cls()
            return cls._instance

    @classmethod
    def reset_instance_for_tests(cls) -> None:
        with cls._inst_lock:
            cls._instance = None

    def _resolve_build_dirs(self) -> List[Path]:
        if self._custom_dir is not None:
            return [self._custom_dir]
        candidates: List[Path] = []
        seen: set[str] = set()
        for base in (
            Path(get_data_dir()) / "Build",
            Path(__file__).resolve().parent.parent / "data" / "Build",
            (Path(getattr(sys, "_MEIPASS", "")) / "data" / "Build") if getattr(sys, "_MEIPASS", "") else None,
        ):
            if base is None:
                continue
            try:
                key = str(base.resolve()).lower()
            except OSError:
                key = str(base).lower()
            if key not in seen and base.is_dir():
                seen.add(key)
                candidates.append(base)
        return candidates

    @staticmethod
    def _parse_entry(raw: Dict[str, Any], category: str, default_updated: str, source_file: str) -> Optional[PlayerBuildEntry]:
        if not isinstance(raw, dict):
            return None
        tid = str(raw.get("id") or "").strip()
        name = str(raw.get("name") or "").strip()
        if not tid and not name:
            return None
        arcanes_raw = raw.get("arcanes")
        arcanes: List[str] = []
        if isinstance(arcanes_raw, list):
            arcanes = [str(x).strip() for x in arcanes_raw if str(x).strip()]
        elif isinstance(raw.get("arcane"), str) and raw.get("arcane").strip():
            arcanes = [raw["arcane"].strip()]

        panel_raw = raw.get("panel_stats")
        panel_stats: Dict[str, str] = {}
        if isinstance(panel_raw, dict):
            for k, v in panel_raw.items():
                ks = str(k).strip()
                vs = str(v).strip()
                if ks and vs:
                    panel_stats[ks] = vs

        return PlayerBuildEntry(
            id=tid or f"{category}_{name}",
            category=category,
            name=name or tid,
            name_en=str(raw.get("name_en") or "").strip(),
            entity_name=str(raw.get("frame") or "").strip(),
            entity_name_zh=str(raw.get("frame_zh") or "").strip(),
            source_author=str(raw.get("source_author") or "").strip(),
            source_author_en=str(raw.get("source_author_en") or "").strip(),
            source_platform=str(raw.get("source_platform") or "").strip(),
            source_id=str(raw.get("source_id") or "").strip(),
            updated_at=str(raw.get("updated_at") or default_updated or "").strip(),
            helminth=str(raw.get("helminth") or "").strip(),
            helminth_en=str(raw.get("helminth_en") or "").strip(),
            archon_shards=[str(x).strip() for x in (raw.get("archon_shards") or []) if str(x).strip()]
            if isinstance(raw.get("archon_shards"), list)
            else [],
            panel_stats=panel_stats,
            aura=str(raw.get("aura") or "").strip(),
            exilus=str(raw.get("exilus") or "").strip(),
            arcanes=arcanes,
            stance=str(raw.get("stance") or "").strip(),
            trait=str(raw.get("trait") or "").strip(),
            trait_en=str(raw.get("trait_en") or "").strip(),
            mods=[str(x).strip() for x in (raw.get("mods") or []) if str(x).strip()]
            if isinstance(raw.get("mods"), list)
            else [],
            exalted_weapon=raw.get("exalted_weapon") if isinstance(raw.get("exalted_weapon"), dict) else None,
            exalted_weapon_id=str(raw.get("exalted_weapon_id") or "").strip(),
            claws=raw.get("claws") if isinstance(raw.get("claws"), dict) else None,
            required_synergies=[
                {
                    "role": str(s.get("role") or "").strip(),
                    "role_en": str(s.get("role_en") or "").strip(),
                    "ref_id": str(s.get("ref_id") or "").strip(),
                    "name": str(s.get("name") or "").strip(),
                    "name_en": str(s.get("name_en") or "").strip(),
                    "reason": str(s.get("reason") or "").strip(),
                    "reason_en": str(s.get("reason_en") or "").strip(),
                }
                for s in (raw.get("required_synergies") or [])
                if isinstance(s, dict)
            ]
            if isinstance(raw.get("required_synergies"), list)
            else [],
            signature_mechanics=[str(x).strip() for x in (raw.get("signature_mechanics") or []) if str(x).strip()]
            if isinstance(raw.get("signature_mechanics"), list)
            else [],
            signature_mechanics_en=[str(x).strip() for x in (raw.get("signature_mechanics_en") or []) if str(x).strip()]
            if isinstance(raw.get("signature_mechanics_en"), list)
            else [],
            notes=str(raw.get("notes") or "").strip(),
            notes_en=str(raw.get("notes_en") or "").strip(),
            source_file=source_file,
        )

    def reload(self) -> int:
        """Reload all JSON files under `data/Build/` without restarting the app."""
        _load_mod_polarity_index(force=True)
        entries_by_id: Dict[str, PlayerBuildEntry] = {}
        entries_order: List[str] = []
        generics_by_id: Dict[str, PlayerBuildEntry] = {}
        generics_order: List[str] = []
        riven_recs: List[CompanionRivenRecommendation] = []
        seen_riven_keys: set[tuple[str, str]] = set()
        latest_updated = ""

        for bdir in self._resolve_build_dirs():
            for fp in sorted(bdir.glob("*.json")):
                try:
                    raw = json.loads(fp.read_text(encoding="utf-8"))
                except Exception:
                    continue
                if not isinstance(raw, dict):
                    continue
                file_updated = str(raw.get("updated_at") or "").strip()
                if file_updated and file_updated > latest_updated:
                    latest_updated = file_updated

                for key, cat in (
                    ("frame_templates", CATEGORY_FRAME),
                    ("companion_templates", CATEGORY_COMPANION),
                    ("weapon_templates", CATEGORY_WEAPON),
                ):
                    items = raw.get(key)
                    if not isinstance(items, list):
                        continue
                    for item in items:
                        parsed = self._parse_entry(item, cat, file_updated, fp.name)
                        if parsed is None:
                            continue
                        if parsed.id not in entries_by_id:
                            entries_order.append(parsed.id)
                            entries_by_id[parsed.id] = parsed
                        if parsed.updated_at and parsed.updated_at > latest_updated:
                            latest_updated = parsed.updated_at

                # Decoupled generic archetypes (never mixed into frame_templates)
                generic_items = raw.get("generic_archetypes")
                if isinstance(generic_items, list):
                    for item in generic_items:
                        parsed = self._parse_entry(item, CATEGORY_GENERIC_ARCHETYPE, file_updated, fp.name)
                        if parsed is None:
                            continue
                        if parsed.id not in generics_by_id:
                            generics_order.append(parsed.id)
                            generics_by_id[parsed.id] = parsed
                        if parsed.updated_at and parsed.updated_at > latest_updated:
                            latest_updated = parsed.updated_at

                recs_raw = raw.get("companion_riven_recommendations")
                if isinstance(recs_raw, list):
                    for rec in recs_raw:
                        if not isinstance(rec, dict):
                            continue
                        target = str(rec.get("target") or "").strip()
                        stats = str(rec.get("recommended_stats") or "").strip()
                        if not target and not stats:
                            continue
                        rkey = (target, str(rec.get("source_id") or "").strip())
                        if rkey in seen_riven_keys:
                            continue
                        seen_riven_keys.add(rkey)
                        riven_recs.append(
                            CompanionRivenRecommendation(
                                target=target,
                                target_en=str(rec.get("target_en") or "").strip(),
                                source_author=str(rec.get("source_author") or "").strip(),
                                source_id=str(rec.get("source_id") or "").strip(),
                                recommended_stats=stats,
                                recommended_stats_en=str(rec.get("recommended_stats_en") or "").strip(),
                                notes=str(rec.get("notes") or "").strip(),
                                notes_en=str(rec.get("notes_en") or "").strip(),
                            )
                        )

        with self._lock:
            self._entries = [entries_by_id[eid] for eid in entries_order]
            self._generic_archetypes = [generics_by_id[gid] for gid in generics_order]
            self._riven_recs = riven_recs
            self._updated_at = latest_updated
            return len(self._entries)

    def list_entries(self, category: str = CATEGORY_ALL) -> List[PlayerBuildEntry]:
        with self._lock:
            if category == CATEGORY_ALL:
                return list(self._entries)
            if category == CATEGORY_GENERIC_ARCHETYPE:
                return list(self._generic_archetypes)
            return [e for e in self._entries if e.category == category]

    def list_generic_archetypes(self) -> List[PlayerBuildEntry]:
        """Return decoupled generic Warframe archetypes (never mixed into individual Warframe lists)."""
        with self._lock:
            return list(self._generic_archetypes)

    def list_riven_recommendations(self) -> List[CompanionRivenRecommendation]:
        with self._lock:
            return list(self._riven_recs)

    def get_by_id(self, entry_id: str) -> Optional[PlayerBuildEntry]:
        eid = (entry_id or "").strip()
        if not eid:
            return None
        with self._lock:
            for e in self._entries:
                if e.id == eid:
                    return e
        return None

    def total_count(self) -> int:
        with self._lock:
            return len(self._entries)

    def latest_updated_at(self) -> str:
        with self._lock:
            return self._updated_at

    def find_for_entity(
        self,
        category: str,
        slug: str = "",
        name_en: str = "",
        name_zh: str = "",
    ) -> List[PlayerBuildEntry]:
        """Find all player fixed builds matching a given Warframe, Companion, or Weapon."""
        cat = category
        if cat == "warframe":
            cat = CATEGORY_FRAME
        elif cat not in (CATEGORY_FRAME, CATEGORY_COMPANION, CATEGORY_WEAPON):
            cat = CATEGORY_WEAPON

        target_en = _normalize_match_token(name_en or slug)
        target_slug = _normalize_match_token(slug)
        target_zh = _normalize_zh_core(name_zh)

        matched: List[PlayerBuildEntry] = []
        with self._lock:
            candidates = [e for e in self._entries if e.category == cat]

        for entry in candidates:
            if cat == CATEGORY_FRAME:
                e_en = _normalize_match_token(entry.entity_name)
                e_zh = _normalize_zh_core(entry.entity_name_zh)
                if (target_en and e_en and target_en == e_en) or (target_slug and e_en and target_slug == e_en):
                    matched.append(entry)
                    continue
                if target_zh and e_zh and (target_zh == e_zh or target_zh in e_zh or e_zh in target_zh):
                    matched.append(entry)
                    continue
            else:
                e_name_en = _normalize_match_token(entry.entity_name or entry.name)
                e_name_zh = _normalize_zh_core(entry.entity_name_zh or entry.name)
                e_id_norm = _normalize_match_token(entry.id)
                if target_slug and (target_slug == e_id_norm or target_slug in e_id_norm):
                    matched.append(entry)
                    continue
                if target_en and e_name_en and (target_en == e_name_en or target_en in e_name_en):
                    matched.append(entry)
                    continue
                if target_zh and e_name_zh and (target_zh == e_name_zh or target_zh in e_name_zh or e_name_zh in target_zh):
                    matched.append(entry)
                    continue
        return matched

    def list_distinct_frame_entities(self) -> List[tuple[str, str, str]]:
        """Return distinct (slug, name_en, name_zh) for Warframes present in `data/Build/`."""
        seen: set[str] = set()
        out: List[tuple[str, str, str]] = []
        with self._lock:
            frames = [e for e in self._entries if e.category == CATEGORY_FRAME]
        for e in frames:
            base_en = _normalize_match_token(e.entity_name)
            if not base_en:
                continue
            slug = base_en.replace(" ", "_")
            if slug in seen:
                continue
            seen.add(slug)
            disp_en = " ".join(w.capitalize() for w in base_en.split())
            zh_short = _normalize_zh_core(e.entity_name_zh)
            disp_zh = f"{disp_en} ({zh_short})" if zh_short and zh_short != base_en else disp_en
            out.append((slug, disp_en, disp_zh))
        return out


class PlayerBuildsDialog(QDialog):
    """Dedicated standalone dialog for Warframe Builds (`kind="warframe"`) or Companion Builds (`kind="companion"`)."""

    def __init__(
        self,
        kind: str = "warframe",
        lang: str = "zh_CN",
        theme_colors: Optional[Dict[str, str]] = None,
        font_px: int = DEFAULT_OVERLAY_FONT_PX,
        repo: Optional[PlayerBuildRepository] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._kind = "companion" if kind == "companion" else "warframe"
        self._lang = lang if lang in ("zh_CN", "zh_TW", "en_US") else "zh_CN"
        self._theme_colors: Dict[str, str] = dict(theme_colors or resolve_theme_colors(DEFAULT_THEME_PRESET))
        self._font_px: int = self._derive_dialog_font_px(font_px)
        self._repo = repo or PlayerBuildRepository.instance()
        self._target_name_en: str = ""
        self._target_name_zh: str = ""
        self._showing_generic_mode: bool = False
        self._current_entries: List[PlayerBuildEntry] = []
        self._slot_frames: List[QWidget] = []
        self._active_source_url: Optional[str] = None
        self._hot_mgr = HotDataManager.instance()

        self.setWindowIcon(load_app_icon())
        self.setModal(False)
        self._apply_responsive_window_bounds()
        self._build_ui()
        self._apply_stylesheet()
        self.retranslate_ui(self._lang)
        self._hot_mgr.data_hot_reloaded.connect(self._on_hot_reloaded)

    @staticmethod
    def _derive_dialog_font_px(overlay_px: int) -> int:
        clamped = clamp_overlay_font_size(overlay_px)
        scaled = int(round(12 + (clamped - DEFAULT_OVERLAY_FONT_PX) * 0.55))
        return max(10, min(18, scaled))

    def _apply_responsive_window_bounds(self) -> None:
        screen = QGuiApplication.primaryScreen()
        avail = screen.availableGeometry() if screen is not None else None
        scale = self._font_px / 12.0
        target_w = int(round(940 * max(1.0, min(1.25, scale))))
        target_h = int(round(680 * max(1.0, min(1.22, scale))))
        if avail is not None:
            max_w = max(660, avail.width() - 60)
            max_h = max(480, avail.height() - 70)
            self.setMinimumSize(min(680, max_w), min(480, max_h))
            self.resize(min(target_w, max_w), min(target_h, max_h))
        else:
            self.setMinimumSize(680, 480)
            self.resize(target_w, target_h)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        # Header Card: Dedicated Warframe / Companion title + entity subtitle + Reload button
        self._hdr_frame = QFrame()
        self._hdr_frame.setObjectName("HdrFrame")
        hdr_lay = QVBoxLayout(self._hdr_frame)
        hdr_lay.setContentsMargins(12, 10, 12, 10)
        hdr_lay.setSpacing(8)

        top_row = QHBoxLayout()
        top_row.setContentsMargins(0, 0, 0, 0)
        top_row.setSpacing(8)
        self._lbl_title = QLabel("")
        self._lbl_title.setObjectName("DialogTitle")
        top_row.addWidget(self._lbl_title, stretch=1)

        self._btn_generic_templates = QPushButton("")
        self._btn_generic_templates.setObjectName("GenericToggleBtn")
        self._btn_generic_templates.setCheckable(True)
        self._btn_generic_templates.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_generic_templates.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_generic_templates.clicked.connect(self._on_toggle_generic_templates)
        if self._kind == "warframe":
            top_row.addWidget(self._btn_generic_templates, 0, Qt.AlignmentFlag.AlignRight)
        else:
            self._btn_generic_templates.hide()

        self._btn_reload = QPushButton("")
        self._btn_reload.setObjectName("SecondaryBtn")
        self._btn_reload.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_reload.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_reload.clicked.connect(self._on_reload_clicked)
        top_row.addWidget(self._btn_reload, 0, Qt.AlignmentFlag.AlignRight)
        hdr_lay.addLayout(top_row)

        self._lbl_entity_sub = QLabel("")
        self._lbl_entity_sub.setObjectName("MetaMuted")
        hdr_lay.addWidget(self._lbl_entity_sub)

        # Highlighted Fixed Build Dropdown Box (visually signals switchable builds)
        self._dropdown_box = QFrame()
        self._dropdown_box.setObjectName("HighlightDropdownBox")
        drop_lay = QHBoxLayout(self._dropdown_box)
        drop_lay.setContentsMargins(12, 8, 12, 8)
        drop_lay.setSpacing(8)
        self._lbl_select = QLabel("")
        self._lbl_select.setObjectName("DropdownPromptLabel")
        self._cmb_build = QComboBox()
        self._cmb_build.setObjectName("BuildDropdown")
        self._cmb_build.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._cmb_build.setMinimumHeight(32)
        self._cmb_build.setCursor(Qt.CursorShape.PointingHandCursor)
        self._cmb_build.currentIndexChanged.connect(self._on_build_selected)
        self._lbl_switch_hint = QLabel("")
        self._lbl_switch_hint.setObjectName("SwitchHintBadge")
        drop_lay.addWidget(self._lbl_select)
        drop_lay.addWidget(self._cmb_build, stretch=1)
        drop_lay.addWidget(self._lbl_switch_hint)
        hdr_lay.addWidget(self._dropdown_box)

        # Author / Date / Source row
        meta_row = QHBoxLayout()
        meta_row.setContentsMargins(2, 0, 2, 0)
        meta_row.setSpacing(12)
        self._lbl_author = QLabel("")
        self._lbl_author.setObjectName("MetaMuted")
        self._lbl_date = QLabel("")
        self._lbl_date.setObjectName("MetaMuted")
        self._lbl_source = QLabel("")
        self._lbl_source.setObjectName("MetaMuted")
        self._btn_open_source = QPushButton("")
        self._btn_open_source.setObjectName("SourceLinkBtn")
        self._btn_open_source.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_open_source.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_open_source.clicked.connect(self._on_open_source_clicked)
        self._btn_open_source.hide()
        meta_row.addWidget(self._lbl_author)
        meta_row.addWidget(self._lbl_date)
        meta_row.addWidget(self._lbl_source)
        meta_row.addStretch(1)
        meta_row.addWidget(self._btn_open_source)
        hdr_lay.addLayout(meta_row)

        root.addWidget(self._hdr_frame)

        # Scrollable middle body
        self._scroll_area = QScrollArea()
        self._scroll_area.setObjectName("BuildScrollArea")
        self._scroll_area.setWidgetResizable(True)
        self._scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        self._scroll_body = QWidget()
        self._scroll_body.setObjectName("BuildScrollBody")
        body_lay = QVBoxLayout(self._scroll_body)
        body_lay.setContentsMargins(0, 0, 4, 4)
        body_lay.setSpacing(8)

        # Arsenal 3-Column Area: Left Panel Stats Sidebar (Warframe only) + Middle Mod Grid + Compact Right Arcane Column
        self._grid_container = QFrame()
        self._grid_container.setObjectName("SectionCard")
        self._grid_outer_layout = QHBoxLayout(self._grid_container)
        self._grid_outer_layout.setContentsMargins(12, 10, 12, 10)
        self._grid_outer_layout.setSpacing(12)

        self._stats_sidebar = QFrame()
        self._stats_sidebar.setObjectName("WarframeStatsSidebar")
        self._stats_sidebar.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
        self._stats_sidebar_layout = QVBoxLayout(self._stats_sidebar)
        self._stats_sidebar_layout.setContentsMargins(12, 10, 12, 10)
        self._stats_sidebar_layout.setSpacing(6)
        if self._kind == "warframe":
            self._grid_outer_layout.addWidget(self._stats_sidebar, 0, Qt.AlignmentFlag.AlignTop)
        else:
            self._stats_sidebar.hide()

        self._mod_grid_host = QWidget()
        self._mod_grid_host.setStyleSheet("background: transparent; border: none;")
        self._mod_grid = QGridLayout(self._mod_grid_host)
        self._mod_grid.setContentsMargins(0, 0, 0, 0)
        self._mod_grid.setHorizontalSpacing(8)
        self._mod_grid.setVerticalSpacing(8)
        self._grid_outer_layout.addWidget(self._mod_grid_host, stretch=1)
        body_lay.addWidget(self._grid_container)

        # Details / Panel Stats / Mechanics / Exalted / Claws / Riven Recs container
        self._detail_container = QWidget()
        self._detail_container.setStyleSheet("background: transparent;")
        self._detail_layout = QVBoxLayout(self._detail_container)
        self._detail_layout.setContentsMargins(0, 0, 0, 0)
        self._detail_layout.setSpacing(8)
        body_lay.addWidget(self._detail_container)
        body_lay.addStretch(1)

        self._scroll_area.setWidget(self._scroll_body)
        root.addWidget(self._scroll_area, stretch=1)

        # Clean Footer (Close button only — zero weapon/WFSim clutter)
        bot_row = QHBoxLayout()
        bot_row.setContentsMargins(0, 0, 0, 0)
        self._lbl_footer_hint = QLabel("")
        self._lbl_footer_hint.setObjectName("MetaMuted")
        bot_row.addWidget(self._lbl_footer_hint, stretch=1)

        self._btn_close = QPushButton("")
        self._btn_close.setObjectName("SecondaryBtn")
        self._btn_close.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_close.clicked.connect(self.close)
        bot_row.addWidget(self._btn_close)
        root.addLayout(bot_row)

    def _apply_stylesheet(self) -> None:
        colors = self._theme_colors or resolve_theme_colors(DEFAULT_THEME_PRESET)
        bg = colors.get("bg", "#120C20")
        border = colors.get("border", "#A876FF")
        accent = colors.get("accent", border)
        text = colors.get("text", "#EFE4FF")
        is_light = _is_light_hex(bg)
        elev = "#000000" if is_light else "#FFFFFF"
        # 3-tier luminance ladder: L0 bg -> L1 card_bg -> L2 card_bg_alt / hover
        card_bg = _blend_hex(bg, elev, 0.045 if is_light else 0.075)
        card_bg_alt = _blend_hex(bg, elev, 0.075 if is_light else 0.115)
        card_bg_hover = _blend_hex(bg, elev, 0.105 if is_light else 0.14)
        card_bg_pressed = _blend_hex(bg, elev, 0.025 if is_light else 0.035)
        disabled_bg = _blend_hex(bg, elev, 0.02)
        disabled_fg = _rgba_str(text, 0.38)
        sidebar_bg = _blend_hex(bg, elev, 0.045 if is_light else 0.075)
        card_border = "rgba(0, 0, 0, 0.14)" if is_light else "rgba(255, 255, 255, 0.14)"
        hover_border = _rgba_str(accent, 0.65)
        border_soft = card_border
        muted = _rgba_str(text, 0.58)
        highlight_bg = _blend_hex(bg, "#F59E0B", 0.09)
        highlight_bd = "rgba(245, 158, 11, 0.45)"
        fpx = self._font_px
        title_px = fpx + 3
        sub_px = max(9, fpx - 1)

        self.setStyleSheet(
            f"""
            QDialog {{
                background-color: {bg};
                color: {text};
                border-radius: 12px;
                font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif;
                font-size: {fpx}px;
            }}
            QFrame#HdrFrame, QFrame#SectionCard, QFrame#ExaltedWeaponCard, QFrame#RequiredSynergiesCard {{
                background-color: {card_bg};
                border: 1px solid {card_border};
                border-radius: 8px;
            }}
            QFrame#WarframeStatsSidebar {{
                background-color: {sidebar_bg};
                border: 1px solid {card_border};
                border-radius: 8px;
            }}
            QFrame#HighlightDropdownBox {{
                background-color: {highlight_bg};
                border: 1px solid {highlight_bd};
                border-radius: 8px;
            }}
            QWidget#BuildScrollBody, QScrollArea#BuildScrollArea {{
                background-color: transparent;
                border: none;
            }}
            QLabel {{
                color: {text};
                background: transparent;
                border: none;
            }}
            QLabel#DialogTitle {{
                font-size: {title_px}px;
                font-weight: bold;
                color: {text};
            }}
            QLabel#DropdownPromptLabel {{
                font-size: {fpx}px;
                font-weight: bold;
                color: {"#B45309" if is_light else "#FDE68A"};
            }}
            QLabel#SwitchHintBadge {{
                font-size: {sub_px}px;
                color: {"#92400E" if is_light else "#FEF3C7"};
                background-color: {_blend_hex(bg, "#F59E0B", 0.20)};
                border: 1px solid {highlight_bd};
                border-radius: 10px;
                padding: 2px 10px;
                font-weight: 600;
            }}
            QLabel#MetaHighlight {{
                font-size: {fpx}px;
                font-weight: bold;
                color: {accent};
            }}
            QLabel#MetaMuted {{
                font-size: {sub_px}px;
                color: {muted};
            }}
            QLabel#SectionTitle {{
                font-size: {fpx}px;
                font-weight: bold;
                color: {accent};
            }}
            QComboBox#BuildDropdown {{
                background-color: {card_bg_alt};
                color: {text};
                border: 1px solid {highlight_bd};
                border-radius: 6px;
                padding: 5px 10px;
                font-size: {fpx}px;
                font-weight: bold;
            }}
            QComboBox#BuildDropdown:hover {{
                border-color: {hover_border};
                background-color: {card_bg_hover};
            }}
            QComboBox#BuildDropdown:focus {{
                border-color: {accent};
                background-color: {card_bg_hover};
            }}
            QComboBox#BuildDropdown:disabled {{
                background-color: {disabled_bg};
                color: {disabled_fg};
                border-color: {card_border};
            }}
            QComboBox#BuildDropdown QAbstractItemView {{
                background-color: {card_bg};
                color: {text};
                border: 1px solid {hover_border};
                border-radius: 6px;
                selection-background-color: {_blend_hex(bg, "#F59E0B", 0.28)};
                selection-color: {text};
                padding: 4px;
            }}
            QPushButton#SecondaryBtn, QPushButton#SourceLinkBtn, QPushButton#GenericToggleBtn {{
                background-color: {card_bg_alt};
                color: {text};
                border: 1px solid {card_border};
                border-radius: 6px;
                padding: 5px 12px;
                font-size: {sub_px}px;
                font-weight: 600;
            }}
            QPushButton#SecondaryBtn:hover, QPushButton#SourceLinkBtn:hover, QPushButton#GenericToggleBtn:hover {{
                border-color: {hover_border};
                background-color: {card_bg_hover};
            }}
            QPushButton#SecondaryBtn:pressed, QPushButton#SourceLinkBtn:pressed, QPushButton#GenericToggleBtn:pressed {{
                border-color: {accent};
                background-color: {card_bg_pressed};
            }}
            QPushButton#SecondaryBtn:disabled, QPushButton#SourceLinkBtn:disabled, QPushButton#GenericToggleBtn:disabled {{
                background-color: {disabled_bg};
                color: {disabled_fg};
                border-color: {card_border};
            }}
            QPushButton#GenericToggleBtn:checked {{
                background-color: {_blend_hex(bg, "#F59E0B", 0.20)};
                color: {"#78350F" if is_light else "#FEF3C7"};
                border: 1px solid {highlight_bd};
                font-weight: bold;
            }}
            QPushButton#GenericToggleBtn:checked:hover {{
                background-color: {_blend_hex(bg, "#F59E0B", 0.28)};
                border-color: #F59E0B;
            }}
            QPushButton#GenericToggleBtn:checked:pressed {{
                background-color: {_blend_hex(bg, "#F59E0B", 0.14)};
            }}
            QScrollBar:vertical {{
                background: transparent;
                width: 8px;
                margin: 2px 0;
            }}
            QScrollBar::handle:vertical {{
                background: {border_soft};
                border-radius: 4px;
                min-height: 24px;
            }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
                height: 0px;
            }}
            {build_themed_tooltip_qss(colors, max(10, fpx - 1))}
            """
        )

    def apply_theme(self, theme_colors: Dict[str, str], font_px: Optional[int] = None) -> None:
        self._theme_colors = dict(theme_colors or resolve_theme_colors(DEFAULT_THEME_PRESET))
        if font_px is not None:
            self._font_px = self._derive_dialog_font_px(font_px)
        self._apply_stylesheet()
        self._render_current_build()

    def show_for_entity(self, name_en: str, name_zh: str = "") -> None:
        """Open this dedicated Warframe or Companion dialog pre-filtered to the target entity."""
        self._target_name_en = (name_en or "").strip()
        self._target_name_zh = (name_zh or "").strip()
        self._showing_generic_mode = False
        self._repo.reload()
        self._populate_dropdown(preserve_id=None)
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _sync_generic_toggle_button(self) -> None:
        if self._kind != "warframe":
            self._btn_generic_templates.hide()
            return
        is_zh = self._lang in ("zh_CN", "zh_TW")
        g_count = len(self._repo.list_generic_archetypes())
        self._btn_generic_templates.blockSignals(True)
        self._btn_generic_templates.setChecked(self._showing_generic_mode)
        self._btn_generic_templates.blockSignals(False)
        if g_count <= 0:
            self._btn_generic_templates.hide()
            return
        self._btn_generic_templates.show()
        if self._showing_generic_mode:
            self._btn_generic_templates.setText("▾ 返回专属流派" if is_zh else "▾ Back to Exclusive")
        else:
            self._btn_generic_templates.setText(
                f"▸ 通用模板 ({g_count})" if is_zh else f"▸ Generic Templates ({g_count})"
            )

    def _on_toggle_generic_templates(self) -> None:
        if self._kind != "warframe":
            return
        self._showing_generic_mode = not self._showing_generic_mode
        self._populate_dropdown(preserve_id=None)

    def set_generic_mode(self, enabled: bool) -> None:
        """Explicitly switch between exclusive Warframe builds and generic archetype reference mode."""
        if self._kind != "warframe":
            return
        self._showing_generic_mode = bool(enabled)
        self._populate_dropdown(preserve_id=None)

    def retranslate_ui(self, lang: str) -> None:
        self._lang = lang if lang in ("zh_CN", "zh_TW", "en_US") else "zh_CN"
        is_zh = self._lang in ("zh_CN", "zh_TW")
        if self._kind == "warframe":
            base_title = "战甲固定配卡" if is_zh else "Warframe Fixed Builds"
        else:
            base_title = "同伴固定配卡" if is_zh else "Companion Fixed Builds"
        self.setWindowTitle(f"{base_title} - {'裂罅透镜' if is_zh else 'Riven Lens'}")
        self._lbl_title.setText(base_title)
        self._btn_reload.setText("↻ 刷新配卡" if is_zh else "↻ Reload")
        self._lbl_select.setText("固定流派：" if is_zh else "Fixed Build:")
        self._btn_close.setText("关闭" if is_zh else "Close")
        self._lbl_footer_hint.setText(
            "玩家社区固定配卡（data/Build/），修改数据后点击「刷新配卡」零重启生效"
            if is_zh
            else "Player-curated fixed builds (data/Build/) — click Reload for zero-restart refresh"
        )
        self._populate_dropdown(preserve_id=self.current_build_id())

    def current_build_id(self) -> Optional[str]:
        idx = self._cmb_build.currentIndex()
        if 0 <= idx < len(self._current_entries):
            return self._current_entries[idx].id
        return None

    def _populate_dropdown(self, preserve_id: Optional[str] = None) -> None:
        is_zh = self._lang in ("zh_CN", "zh_TW")
        cat = CATEGORY_FRAME if self._kind == "warframe" else CATEGORY_COMPANION
        if self._kind == "warframe" and self._showing_generic_mode:
            entries = self._repo.list_generic_archetypes()
            include_cat = False
            self._lbl_select.setText("通用模板：" if is_zh else "Generic Template:")
        else:
            self._lbl_select.setText("固定流派：" if is_zh else "Fixed Build:")
            if self._target_name_en or self._target_name_zh:
                entries = self._repo.find_for_entity(
                    cat,
                    slug="",
                    name_en=self._target_name_en,
                    name_zh=self._target_name_zh,
                )
                include_cat = False
            else:
                entries = self._repo.list_entries(cat)
                include_cat = True

        self._sync_generic_toggle_button()
        self._current_entries = entries
        self._cmb_build.blockSignals(True)
        self._cmb_build.clear()
        target_idx = 0
        for idx, entry in enumerate(entries):
            self._cmb_build.addItem(entry.dropdown_label(is_zh=is_zh, include_category=include_cat), entry.id)
            if preserve_id and entry.id == preserve_id:
                target_idx = idx
        if entries:
            self._cmb_build.setCurrentIndex(target_idx)
        self._cmb_build.blockSignals(False)

        # Update switch hint badge
        n = len(entries)
        if self._kind == "warframe" and self._showing_generic_mode:
            self._lbl_switch_hint.setText(f"▾ 通用参考 {n} 套" if is_zh else f"▾ {n} generic")
            self._lbl_switch_hint.show()
        elif n > 1:
            self._lbl_switch_hint.setText(f"▾ 可切换 {n} 套流派" if is_zh else f"▾ {n} builds")
            self._lbl_switch_hint.show()
        elif n == 1:
            self._lbl_switch_hint.setText("共 1 套流派" if is_zh else "1 build")
            self._lbl_switch_hint.show()
        else:
            self._lbl_switch_hint.setText("暂无专属" if is_zh else "No builds")
            self._lbl_switch_hint.show()

        self._render_current_build()

    def _on_build_selected(self, _index: int) -> None:
        self._render_current_build()

    def _on_reload_clicked(self, _checked: bool = False, *, fetch_remote: bool = True) -> None:
        cur_id = self.current_build_id()
        self._repo.reload()
        self._populate_dropdown(preserve_id=cur_id)
        is_zh = self._lang in ("zh_CN", "zh_TW")
        self._btn_reload.setText("✓ 已刷新" if is_zh else "✓ Reloaded")
        if not hasattr(self, "_reload_reset_timer"):
            from PyQt6.QtCore import QTimer
            self._reload_reset_timer = QTimer(self)
            self._reload_reset_timer.setSingleShot(True)
            self._reload_reset_timer.timeout.connect(self._restore_reload_btn_text)
        self._reload_reset_timer.start(1500)

        # Optionally pull latest community builds from GitHub/jsDelivr in background (non-blocking)
        if fetch_remote and self._repo._custom_dir is None and not getattr(self, "_remote_sync_busy", False):
            self._start_remote_builds_sync()

    def _start_remote_builds_sync(self) -> None:
        self._remote_sync_busy = True

        def _bg() -> None:
            ok = False
            try:
                from src.data_updater import sync_player_builds_from_remote

                sync_player_builds_from_remote(timeout=12)
                ok = True
            except Exception:
                ok = False
            try:
                from PyQt6.QtCore import QTimer

                QTimer.singleShot(0, self, lambda r=ok: self._on_remote_builds_synced(r))
            except Exception:
                self._remote_sync_busy = False

        threading.Thread(target=_bg, name="PlayerBuildsRemoteSync", daemon=True).start()

    def _on_remote_builds_synced(self, ok: bool) -> None:
        self._remote_sync_busy = False
        if not ok:
            return
        try:
            cur_id = self.current_build_id()
            self._repo.reload()
            self._populate_dropdown(preserve_id=cur_id)
            is_zh = self._lang in ("zh_CN", "zh_TW")
            self._btn_reload.setText("✓ 已同步云端" if is_zh else "✓ Synced Cloud")
            if hasattr(self, "_reload_reset_timer"):
                self._reload_reset_timer.start(1800)
        except RuntimeError:
            pass

    def _restore_reload_btn_text(self) -> None:
        is_zh = self._lang in ("zh_CN", "zh_TW")
        self._btn_reload.setText("↻ 刷新配卡" if is_zh else "↻ Reload")

    def _on_hot_reloaded(self, modules: list) -> None:
        mods_set = set(modules or [])
        if mods_set & {"builds", "player_builds", "mods"}:
            self._on_reload_clicked(fetch_remote=False)

    def _on_open_source_clicked(self) -> None:
        if self._active_source_url:
            try:
                webbrowser.open(self._active_source_url)
            except Exception:
                pass

    def _clear_stats_sidebar(self) -> None:
        while self._stats_sidebar_layout.count():
            it = self._stats_sidebar_layout.takeAt(0)
            w = it.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()

    def _populate_stats_sidebar(
        self,
        panel_stats: Dict[str, str],
        *,
        is_zh: bool,
        text_c: str,
        muted_c: str,
        border_soft: str,
    ) -> None:
        """Render compact left-hand Warframe Panel Stats sidebar (icons ONLY for health/shield/energy)."""
        self._clear_stats_sidebar()
        if self._kind != "warframe":
            self._stats_sidebar.hide()
            return

        fpx = self._font_px
        sub_px = max(9, fpx - 1)
        icon_px = max(14, min(16, fpx + 2))
        base_sidebar_w = 148 if is_zh else 156
        sidebar_w = max(140, min(160, int(round(base_sidebar_w * (fpx / 12.0)))))
        self._stats_sidebar.setFixedWidth(sidebar_w)
        self._stats_sidebar.show()

        lbl_map = _STAT_LABELS_ZH if is_zh else _STAT_LABELS_EN
        norm_stats = {str(k).strip().lower(): str(v).strip() for k, v in (panel_stats or {}).items() if str(v).strip()}

        hdr = QLabel("面板属性" if is_zh else "Panel Stats")
        hdr.setObjectName("SectionTitle")
        self._stats_sidebar_layout.addWidget(hdr)

        def _add_stat_row(stat_key: str, *, with_icon: bool) -> None:
            row = QWidget()
            row.setObjectName(f"StatRow_{stat_key}")
            row.setStyleSheet("background: transparent; border: none;")
            rlay = QHBoxLayout(row)
            rlay.setContentsMargins(0, 1, 0, 1)
            rlay.setSpacing(5)

            if with_icon and stat_key in _PANEL_STAT_ICON_FILES:
                ic = QLabel()
                ic.setObjectName("PanelStatIconLabel")
                ic.setProperty("stat_key", stat_key)
                ic.setFixedSize(icon_px, icon_px)
                ic.setAlignment(Qt.AlignmentFlag.AlignCenter)
                ic.setStyleSheet("background: transparent; border: none;")
                tint_c = _STAT_COLORS.get(stat_key, text_c) if stat_key == "armor" else ""
                pm = _load_panel_stat_icon_pixmap(stat_key, size=icon_px, tint_hex=tint_c)
                if not pm.isNull():
                    ic.setPixmap(pm)
                rlay.addWidget(ic, 0, Qt.AlignmentFlag.AlignVCenter)

            name_lbl = QLabel(lbl_map.get(stat_key, stat_key))
            name_lbl.setStyleSheet(f"color: {muted_c}; font-size: {sub_px}px; background: transparent; border: none;")
            rlay.addWidget(name_lbl, 0, Qt.AlignmentFlag.AlignVCenter)
            rlay.addStretch(1)

            val_raw = norm_stats.get(stat_key, "")
            val_txt = val_raw if val_raw else "—"
            val_color = _STAT_COLORS.get(stat_key, text_c) if val_raw else muted_c
            val_lbl = QLabel(val_txt)
            val_lbl.setObjectName(f"StatValue_{stat_key}")
            val_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            val_lbl.setStyleSheet(
                f"color: {val_color}; font-size: {sub_px}px; font-weight: bold; background: transparent; border: none;"
            )
            rlay.addWidget(val_lbl, 0, Qt.AlignmentFlag.AlignVCenter)
            self._stats_sidebar_layout.addWidget(row)

        # Basic stats (Health / Shield / Energy / optional Armor with local icons)
        for sk in _SIDEBAR_BASIC_STATS:
            _add_stat_row(sk, with_icon=True)
        if "armor" in norm_stats:
            _add_stat_row("armor", with_icon=True)

        div = QFrame()
        div.setFrameShape(QFrame.Shape.HLine)
        div.setFixedHeight(1)
        div.setStyleSheet(f"background-color: {border_soft}; border: none; margin: 2px 0;")
        self._stats_sidebar_layout.addWidget(div)

        # Ability stats (Strength / Duration / Efficiency / Range — strictly pure text, NO icons)
        for sk in _SIDEBAR_ABILITY_STATS:
            _add_stat_row(sk, with_icon=False)

        self._stats_sidebar_layout.addStretch(1)

    def _clear_mod_grid(self) -> None:
        while self._mod_grid.count():
            it = self._mod_grid.takeAt(0)
            w = it.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        self._slot_frames.clear()

    def _clear_detail_layout(self) -> None:
        while self._detail_layout.count():
            item = self._detail_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()

    def _make_section_card(self, title: str) -> tuple[QFrame, QVBoxLayout]:
        card = QFrame()
        card.setObjectName("SectionCard")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(6)
        lbl = QLabel(title)
        lbl.setObjectName("SectionTitle")
        lay.addWidget(lbl)
        return card, lay

    def _make_mod_card(
        self,
        slot_tag: str,
        mod_name: str,
        *,
        bg_c: str,
        bd_c: str,
        title_c: str,
        muted_c: str,
        dashed: bool = False,
        compact: bool = False,
    ) -> QFrame:
        fpx = self._font_px
        sub_px = max(9, fpx - 2)
        colors = self._theme_colors or resolve_theme_colors(DEFAULT_THEME_PRESET)
        accent = colors.get("accent", colors.get("border", "#A876FF"))
        is_light = _is_light_hex(colors.get("bg", "#120C20"))
        hover_bg = _blend_hex(bg_c, "#000000" if is_light else "#FFFFFF", 0.05)
        hover_bd = _rgba_str(accent, 0.45)
        card = QFrame()
        card.setObjectName("ModCard")
        bstyle = "dashed" if dashed else "solid"
        card.setStyleSheet(
            f"QFrame#ModCard {{ background-color: {bg_c}; border: 1px {bstyle} {bd_c}; border-radius: 8px; }}"
            f"QFrame#ModCard:hover {{ background-color: {hover_bg}; border-color: {hover_bd}; }}"
        )
        lay = QVBoxLayout(card)
        if compact:
            lay.setContentsMargins(10, 5, 10, 5)
            lay.setSpacing(2)
            card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        else:
            lay.setContentsMargins(10, 8, 10, 8)
            lay.setSpacing(4)

        # Top row: Slot tag on left, Polarity icon + drain on right
        top_row = QHBoxLayout()
        top_row.setContentsMargins(0, 0, 0, 0)
        top_row.setSpacing(4)
        tag_lbl = QLabel(slot_tag)
        tag_lbl.setStyleSheet(f"color: {muted_c}; font-size: {sub_px}px; background: transparent; border: none;")
        top_row.addWidget(tag_lbl)
        top_row.addStretch(1)

        pol, drain = lookup_mod_polarity_and_drain_by_name(mod_name)
        if drain is not None:
            drain_lbl = QLabel(str(drain))
            drain_lbl.setStyleSheet(
                f"color: {muted_c}; font-size: {sub_px}px; font-weight: bold; background: transparent; border: none;"
            )
            top_row.addWidget(drain_lbl)
        if pol:
            pol_color = get_polarity_default_color(pol, is_light=is_light)
            pm = IconManager.instance().get_polarity_pixmap(pol, size=max(13, fpx + 1), color_hex=pol_color)
            if not pm.isNull():
                pol_lbl = QLabel()
                pol_lbl.setObjectName("PolarityIconLabel")
                pol_lbl.setPixmap(pm)
                pol_lbl.setToolTip(pol.capitalize())
                pol_lbl.setStyleSheet("background: transparent; border: none;")
                top_row.addWidget(pol_lbl)
        lay.addLayout(top_row)

        display_mod = translate_mod_name(mod_name, is_zh=self._lang in ("zh_CN", "zh_TW"))
        name_lbl = QLabel(display_mod)
        name_lbl.setWordWrap(True)
        name_lbl.setStyleSheet(
            f"color: {title_c}; font-size: {fpx}px; font-weight: bold; background: transparent; border: none;"
        )
        lay.addWidget(name_lbl, stretch=1)
        if not dashed and display_mod.strip():
            self._attach_slot_copy_behavior(card, display_mod, raw_mod_name=mod_name)
        return card

    def _make_frameless_arcane_widget(self, arcane_name: str, text_c: str, *, compact: bool = True) -> QWidget:
        """Render a frameless inline Arcane slot: `[Arcane Icon] [Arcane Name]` matching polarity icon size."""
        is_zh = self._lang in ("zh_CN", "zh_TW")
        disp_arcane = translate_arcane_name(arcane_name, is_zh=is_zh)
        fpx = self._font_px
        icon_size = max(13, fpx + 1)
        w = QWidget()
        w.setObjectName("FramelessArcaneSlot")
        w.setStyleSheet("background: transparent; border: none;")
        if compact:
            if is_zh:
                col_w = max(110, min(130, int(round(118 * (fpx / 12.0)))))
            else:
                col_w = max(126, min(148, int(round(136 * (fpx / 12.0)))))
            w.setFixedWidth(col_w)
            w.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
        lay = QHBoxLayout(w)
        lay.setContentsMargins(2, 2, 2, 2)
        lay.setSpacing(5)
        lay.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

        icon_lbl = QLabel()
        icon_lbl.setObjectName("ArcaneIconLabel")
        icon_lbl.setFixedSize(icon_size, icon_size)
        icon_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon_lbl.setStyleSheet("background: transparent; border: none;")
        colors = self._theme_colors or resolve_theme_colors(DEFAULT_THEME_PRESET)
        is_light = _is_light_hex(colors.get("bg", "#120C20"))
        pm = _load_arcane_icon_pixmap(size=icon_size, tint_hex=(text_c if is_light else None))
        if not pm.isNull():
            icon_lbl.setPixmap(pm)
        else:
            icon_lbl.setText("◈")
            icon_lbl.setStyleSheet(f"color: #F59E0B; font-size: {icon_size}px; background: transparent; border: none;")
        lay.addWidget(icon_lbl, 0, Qt.AlignmentFlag.AlignVCenter)

        name_lbl = QLabel(disp_arcane)
        name_lbl.setObjectName("ArcaneNameLabel")
        name_lbl.setWordWrap(True)
        name_lbl.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        name_lbl.setStyleSheet(
            f"color: {text_c}; font-size: {fpx}px; font-weight: bold; background: transparent; border: none;"
        )
        lay.addWidget(name_lbl, 1, Qt.AlignmentFlag.AlignVCenter)
        if disp_arcane.strip():
            self._attach_slot_copy_behavior(w, disp_arcane)
        return w

    def _attach_slot_copy_behavior(
        self,
        widget: QWidget,
        copy_text: str,
        *,
        raw_mod_name: Optional[str] = None,
    ) -> None:
        is_zh = self._lang in ("zh_CN", "zh_TW")
        widget.setCursor(Qt.CursorShape.PointingHandCursor)
        if raw_mod_name:
            widget.setToolTip(
                f"左键复制「{copy_text}」 · 右键查看满级属性与获取途径"
                if is_zh
                else f"Left-click to copy '{copy_text}' · Right-click for max-rank stats & drops"
            )
        else:
            widget.setToolTip(
                f"点击或右键复制「{copy_text}」" if is_zh else f"Click or right-click to copy '{copy_text}'"
            )

        def _on_mouse_press(ev) -> None:
            if ev is not None and ev.button() == Qt.MouseButton.LeftButton:
                self._copy_slot_name(copy_text)
                ev.accept()
                return
            QWidget.mousePressEvent(widget, ev)

        widget.mousePressEvent = _on_mouse_press  # type: ignore[method-assign]
        widget.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        widget.customContextMenuRequested.connect(
            lambda pos, w=widget, txt=copy_text, rm=raw_mod_name: self._show_slot_copy_menu(
                w, pos, txt, raw_mod_name=rm
            )
        )

    def build_slot_context_menu(
        self,
        widget: QWidget,
        copy_text: str,
        *,
        raw_mod_name: Optional[str] = None,
    ):
        from PyQt6.QtWidgets import QMenu
        from src.settings_manager import build_themed_menu_qss

        is_zh = self._lang in ("zh_CN", "zh_TW")
        menu = QMenu(widget)
        menu.setStyleSheet(build_themed_menu_qss(self._theme_colors, self._font_px))
        act = menu.addAction(f"📋 复制「{copy_text}」" if is_zh else f"📋 Copy '{copy_text}'")
        act.triggered.connect(lambda _c=False, t=copy_text: self._copy_slot_name(t))
        if raw_mod_name:
            menu.addSeparator()
            act_detail = menu.addAction(
                "🔍 查看满级属性 & 获取途径" if is_zh else "🔍 View Max-Rank Stats & Drops"
            )
            act_detail.triggered.connect(
                lambda _c=False, w=widget, rm=raw_mod_name: self.show_mod_detail_popup(w, rm)
            )
        return menu

    def show_mod_detail_popup(self, anchor_widget: Optional[QWidget], mod_name: str) -> ModDetailPopup:
        """Show a themed frameless popup with Mod max-rank stats & Top 3 drops near anchor_widget."""
        old = getattr(self, "_active_mod_popup", None)
        if old is not None:
            try:
                old.close()
            except RuntimeError:
                pass
            self._active_mod_popup = None

        is_zh = self._lang in ("zh_CN", "zh_TW")
        info = lookup_mod_detail_info(mod_name, is_zh=is_zh)
        popup = ModDetailPopup(
            info,
            is_zh=is_zh,
            theme_colors=self._theme_colors,
            font_px=self._font_px,
            parent=self,
        )
        self._active_mod_popup = popup

        # Position near anchor widget (clamped to available screen geometry)
        from PyQt6.QtGui import QCursor

        pos = QCursor.pos()
        if anchor_widget is not None:
            try:
                g = anchor_widget.mapToGlobal(anchor_widget.rect().bottomLeft())
                pos = g
            except Exception:
                pass
        screen = QGuiApplication.screenAt(pos) or QGuiApplication.primaryScreen()
        if screen is not None:
            geo = screen.availableGeometry()
            x = max(geo.left() + 8, min(pos.x(), geo.right() - popup.width() - 8))
            y = max(geo.top() + 8, min(pos.y() + 4, geo.bottom() - popup.height() - 8))
            popup.move(x, y)
        else:
            popup.move(pos)
        popup.show()
        return popup

    def _show_slot_copy_menu(
        self,
        widget: QWidget,
        pos,
        copy_text: str,
        *,
        raw_mod_name: Optional[str] = None,
    ) -> None:
        menu = self.build_slot_context_menu(widget, copy_text, raw_mod_name=raw_mod_name)
        menu.exec(widget.mapToGlobal(pos))
        menu.deleteLater()

    def _copy_slot_name(self, text: str) -> None:
        val = str(text or "").strip()
        if not val:
            return
        cb = QGuiApplication.clipboard()
        if cb is not None:
            cb.setText(val)
        is_zh = self._lang in ("zh_CN", "zh_TW")
        if hasattr(self, "_lbl_footer_hint"):
            self._lbl_footer_hint.setText(f"✓ 已复制：{val}" if is_zh else f"✓ Copied: {val}")
            if not hasattr(self, "_copy_footer_timer"):
                from PyQt6.QtCore import QTimer

                self._copy_footer_timer = QTimer(self)
                self._copy_footer_timer.setSingleShot(True)
                self._copy_footer_timer.timeout.connect(self._restore_footer_text)
            self._copy_footer_timer.start(1500)

    def _restore_footer_text(self) -> None:
        if hasattr(self, "_lbl_footer_hint"):
            is_zh = self._lang in ("zh_CN", "zh_TW")
            self._lbl_footer_hint.setText(
                "社区固定配卡库（data/Build/） · 点击「刷新配卡」可零重启热重载"
                if is_zh
                else "Player-curated fixed builds (data/Build/) — click Reload for zero-restart refresh"
            )

    def _make_archon_shards_row(
        self,
        shards: Sequence[str],
        *,
        is_zh: bool,
        muted_c: str,
        text_c: str,
    ) -> QWidget:
        """Render Archon Shards using official `shard_*.png` icons with safe wrapping in EN mode."""
        fpx = self._font_px
        sub_px = max(9, fpx - 1)
        shard_px = max(18, fpx + 6)

        row_w = QWidget()
        row_w.setObjectName("ArchonShardsRow")
        row_w.setStyleSheet("background: transparent; border: none;")

        # Only wrap when English has 4+ shard groups; 1-3 groups fit comfortably on a single line
        per_line = 3 if (not is_zh and len(shards) >= 4) else len(shards)
        outer = QVBoxLayout(row_w)
        outer.setContentsMargins(0, 2, 0, 2)
        outer.setSpacing(4)

        def _make_shard_group(spec: str) -> QWidget:
            shard_key, count, detail_raw = parse_archon_shard_spec(spec)
            detail = translate_shard_detail(detail_raw, is_zh=is_zh)
            if shard_key and count > 0:
                grp = QWidget()
                grp.setStyleSheet("background: transparent; border: none;")
                grp_lay = QHBoxLayout(grp)
                grp_lay.setContentsMargins(0, 0, 0, 0)
                grp_lay.setSpacing(2)
                pm = _load_shard_icon_pixmap(shard_key, size=shard_px)
                shard_title = (_ARCHON_SHARD_NAMES_ZH if is_zh else _ARCHON_SHARD_NAMES_EN).get(shard_key, shard_key)
                tip = f"{shard_title} ×{count}" + (f" ({detail})" if detail else "")
                for _ in range(count):
                    ic = QLabel()
                    ic.setObjectName("ArchonShardIconLabel")
                    ic.setProperty("shard_key", shard_key)
                    ic.setFixedSize(shard_px, shard_px)
                    ic.setAlignment(Qt.AlignmentFlag.AlignCenter)
                    ic.setToolTip(tip)
                    ic.setStyleSheet("background: transparent; border: none;")
                    if not pm.isNull():
                        ic.setPixmap(pm)
                    else:
                        ic.setText("◆")
                    grp_lay.addWidget(ic, 0, Qt.AlignmentFlag.AlignVCenter)
                if detail:
                    dl = QLabel(f"({detail})")
                    dl.setStyleSheet(
                        f"color: {text_c}; font-size: {sub_px}px; margin-left: 2px; background: transparent; border: none;"
                    )
                    dl.setToolTip(tip)
                    grp_lay.addWidget(dl, 0, Qt.AlignmentFlag.AlignVCenter)
                return grp
            fb = QLabel(detail or spec)
            fb.setStyleSheet(f"color: {muted_c}; font-size: {sub_px}px; background: transparent; border: none;")
            return fb

        shard_title_plain = "执刑官源力石：" if is_zh else "Archon Shards: "
        shard_title_font = QFont(self.font())
        shard_title_font.setPixelSize(fpx)
        shard_title_font.setBold(True)
        shard_indent_w = max(64, QFontMetrics(shard_title_font).horizontalAdvance(shard_title_plain) + 4)

        for start in range(0, len(shards), max(1, per_line)):
            chunk = shards[start : start + max(1, per_line)]
            line_lay = QHBoxLayout()
            line_lay.setContentsMargins(0, 0, 0, 0)
            line_lay.setSpacing(6)
            line_lay.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            if start == 0:
                title_lbl = QLabel(f"<b>{shard_title_plain}</b>")
                title_lbl.setTextFormat(Qt.TextFormat.RichText)
                line_lay.addWidget(title_lbl, 0, Qt.AlignmentFlag.AlignVCenter)
            else:
                indent = QLabel("")
                indent.setFixedWidth(shard_indent_w)
                line_lay.addWidget(indent, 0)

            for c_idx, spec in enumerate(chunk):
                if c_idx > 0:
                    sep = QLabel("·")
                    sep.setStyleSheet(f"color: {muted_c}; font-size: {fpx}px; background: transparent; border: none;")
                    line_lay.addWidget(sep, 0, Qt.AlignmentFlag.AlignVCenter)
                line_lay.addWidget(_make_shard_group(spec), 0, Qt.AlignmentFlag.AlignVCenter)
            line_lay.addStretch(1)
            outer.addLayout(line_lay)

        return row_w

    def _render_current_build(self) -> None:
        self._clear_mod_grid()
        self._clear_detail_layout()
        is_zh = self._lang in ("zh_CN", "zh_TW")

        colors = self._theme_colors or resolve_theme_colors(DEFAULT_THEME_PRESET)
        bg = colors.get("bg", "#120C20")
        border = colors.get("border", "#A876FF")
        text = colors.get("text", "#EFE4FF")
        is_light = _is_light_hex(bg)
        elev = "#000000" if is_light else "#FFFFFF"
        card_bg = _blend_hex(bg, elev, 0.055 if is_light else 0.08)
        pending_bg = _blend_hex(bg, "#F59E0B", 0.10)
        border_soft = "rgba(0, 0, 0, 0.14)" if is_light else "rgba(255, 255, 255, 0.14)"
        muted = _rgba_str(text, 0.58)
        aura_bg = _blend_hex(bg, "#38BDF8", 0.12)
        exilus_bg = _blend_hex(bg, "#34D399", 0.12)
        pill_bg = _blend_hex(bg, elev, 0.06)
        fpx = self._font_px
        sub_px = max(9, fpx - 1)

        disp_entity = (
            (self._target_name_zh or self._target_name_en)
            if is_zh
            else (self._target_name_en or self._target_name_zh)
        )
        kind_tag = ("战甲" if is_zh else "Warframe") if self._kind == "warframe" else ("同伴" if is_zh else "Companion")

        idx = self._cmb_build.currentIndex()
        if idx < 0 or idx >= len(self._current_entries):
            self._populate_stats_sidebar({}, is_zh=is_zh, text_c=text, muted_c=muted, border_soft=border_soft)
            self._lbl_entity_sub.setText(
                f"{disp_entity} [{kind_tag}]  ·  "
                + ("暂无该战甲的专属固定流派" if (is_zh and self._kind == "warframe") else ("暂未收录玩家固定配卡" if is_zh else "No curated player builds yet"))
                if disp_entity
                else ("暂无收录数据" if is_zh else "No builds available")
            )
            self._lbl_author.setText("作者：—" if is_zh else "Author: —")
            self._lbl_date.setText("更新日期：—" if is_zh else "Updated: —")
            self._lbl_source.setText("")
            self._btn_open_source.hide()
            self._active_source_url = None

            if self._kind == "warframe" and not self._showing_generic_mode:
                # Concise empty state card + direct button to browse generic archetype templates
                self._grid_container.hide()
                empty_card = QFrame()
                empty_card.setObjectName("EmptyStateCard")
                empty_card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
                empty_card.setStyleSheet(
                    f"QFrame#EmptyStateCard {{ background-color: {card_bg}; border: 1px dashed {border_soft}; border-radius: 8px; }}"
                )
                elay = QVBoxLayout(empty_card)
                elay.setContentsMargins(24, 24, 24, 24)
                elay.setSpacing(max(10, int(round(fpx * 0.9))))

                e_title = QLabel(
                    "暂无该战甲的专属固定流派" if is_zh else "No exclusive curated builds for this Warframe yet"
                )
                e_title.setObjectName("EmptyStateTitle")
                e_title.setWordWrap(True)
                e_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
                e_title.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
                e_title.setStyleSheet(
                    f"color: {text}; font-size: {fpx + 2}px; font-weight: bold; background: transparent; border: none;"
                )
                elay.addWidget(e_title)

                g_count = len(self._repo.list_generic_archetypes())
                e_sub = QLabel(
                    "社区专属配卡持续收录中；你可以按需点击下方按钮参考通用配卡思路（护盾门 / 血甲硬扛 / 范围核爆 / 团队辅助）。"
                    if is_zh
                    else "Exclusive community builds are being curated. You can optionally browse generic build archetypes below."
                )
                e_sub.setObjectName("EmptyStateSubtitle")
                e_sub.setWordWrap(True)
                e_sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
                e_sub.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
                e_sub.setStyleSheet(
                    f"color: {muted}; font-size: {fpx}px; padding: 2px 16px; background: transparent; border: none;"
                )
                elay.addWidget(e_sub)

                if g_count > 0:
                    btn_open_gen = QPushButton(
                        f"▸ 查看通用模板参考（{g_count}套）" if is_zh else f"▸ Browse Generic Templates ({g_count})"
                    )
                    btn_open_gen.setObjectName("EmptyOpenGenericBtn")
                    btn_open_gen.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                    btn_open_gen.setCursor(Qt.CursorShape.PointingHandCursor)
                    btn_h = max(34, int(round(fpx * 2.6)))
                    btn_open_gen.setMinimumHeight(btn_h)
                    btn_open_gen.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
                    btn_open_gen.setStyleSheet(
                        f"QPushButton#EmptyOpenGenericBtn {{ background-color: {_blend_hex(bg, '#F59E0B', 0.20)}; "
                        f"color: {'#78350F' if is_light else '#FEF3C7'}; border: 1px solid rgba(245, 158, 11, 0.55); border-radius: 6px; "
                        f"padding: 6px 18px; font-size: {fpx}px; font-weight: bold; }}"
                        f"QPushButton#EmptyOpenGenericBtn:hover {{ background-color: {_blend_hex(bg, '#F59E0B', 0.30)}; border-color: #F59E0B; }}"
                        f"QPushButton#EmptyOpenGenericBtn:pressed {{ background-color: {_blend_hex(bg, '#F59E0B', 0.14)}; }}"
                    )
                    btn_open_gen.clicked.connect(lambda: self.set_generic_mode(True))
                    elay.addWidget(btn_open_gen, 0, Qt.AlignmentFlag.AlignHCenter)

                self._detail_layout.addWidget(empty_card)
                return

            self._grid_container.show()
            # Render clean empty placeholder slots
            cols = 4 if self._kind == "warframe" else 5
            total = 8 if self._kind == "warframe" else 10
            for c_i in range(5):
                self._mod_grid.setColumnStretch(c_i, 1 if c_i < cols else 0)
            empty_txt = "（暂未收录）" if is_zh else "(Empty)"
            for m_idx in range(total):
                c = self._make_mod_card(
                    f"#{m_idx + 1}",
                    empty_txt,
                    bg_c=card_bg,
                    bd_c=border_soft,
                    title_c=muted,
                    muted_c=muted,
                    dashed=True,
                )
                self._slot_frames.append(c)
                self._mod_grid.addWidget(c, m_idx // cols, m_idx % cols)
            return

        self._grid_container.show()
        pb = self._current_entries[idx]
        if self._kind == "warframe" and self._showing_generic_mode:
            self._lbl_entity_sub.setText(
                f"{'通用配卡思路参考' if is_zh else 'Generic Build Archetypes'}  ·  "
                + (
                    f"共 {len(self._current_entries)} 套通用模板（不绑定单个战甲，按需参考）"
                    if is_zh
                    else f"{len(self._current_entries)} generic archetype(s)"
                )
            )
        else:
            entity_label = disp_entity or (pb.entity_name_zh if is_zh else pb.entity_name) or pb.display_name(is_zh)
            self._lbl_entity_sub.setText(
                f"{entity_label} [{kind_tag}]  ·  "
                + (f"共 {len(self._current_entries)} 套固定流派" if is_zh else f"{len(self._current_entries)} fixed build(s)")
            )

        # Author / Date / Source banner
        author_val = pb.display_author(is_zh) or ("未知" if is_zh else "Unknown")
        date_val = pb.updated_at or ("未知" if is_zh else "Unknown")
        self._lbl_author.setText(f"作者：{author_val}" if is_zh else f"Author: {author_val}")
        self._lbl_date.setText(f"更新日期：{date_val}" if is_zh else f"Updated: {date_val}")
        src_parts = [p for p in (pb.source_platform, pb.source_id) if p]
        self._lbl_source.setText(
            (f"出处：{' · '.join(src_parts)}" if is_zh else f"Source: {' · '.join(src_parts)}")
            if src_parts
            else ""
        )
        self._active_source_url = _build_source_url(pb.source_platform, pb.source_id)
        if self._active_source_url:
            self._btn_open_source.setText("↗ 打开原视频" if is_zh else "↗ Open Source")
            self._btn_open_source.show()
        else:
            self._btn_open_source.hide()

        # 1. In-Game Arsenal 3-Column Layout (Left Panel Stats + Middle Mods + Compact Right Arcanes)
        if self._kind == "warframe":
            if self._showing_generic_mode or pb.category == CATEGORY_GENERIC_ARCHETYPE:
                effective_panel_stats = compute_panel_stats_from_mods(
                    pb.mods,
                    exilus=pb.exilus,
                    aura=pb.aura,
                )
                if pb.panel_stats:
                    effective_panel_stats.update(pb.panel_stats)
            else:
                effective_panel_stats = pb.panel_stats
            self._populate_stats_sidebar(
                effective_panel_stats,
                is_zh=is_zh,
                text_c=text,
                muted_c=muted,
                border_soft=border_soft,
            )
            for col_i in range(4):
                self._mod_grid.setColumnStretch(col_i, 1)
            # Compact right Arcane column: stretch=0 so it never steals horizontal space from Mods
            self._mod_grid.setColumnStretch(4, 0)

            has_top_row = bool(pb.aura or pb.exilus)
            aura_title_c = "#0369A1" if is_light else "#E0F2FE"
            aura_bd_c = _rgba_str("#38BDF8", 0.38)
            exilus_title_c = "#047857" if is_light else "#D1FAE5"
            exilus_bd_c = _rgba_str("#34D399", 0.38)
            arcane_title_c = "#92400E" if is_light else "#FEF3C7"
            if pb.aura:
                c_aura = self._make_mod_card(
                    "光环 (Aura)" if is_zh else "Aura",
                    pb.aura,
                    bg_c=aura_bg,
                    bd_c=aura_bd_c,
                    title_c=aura_title_c,
                    muted_c=muted,
                    compact=True,
                )
                self._slot_frames.append(c_aura)
                self._mod_grid.addWidget(c_aura, 0, 1)
            if pb.exilus:
                c_ex = self._make_mod_card(
                    "特殊功能 (Exilus)" if is_zh else "Exilus",
                    pb.exilus,
                    bg_c=exilus_bg,
                    bd_c=exilus_bd_c,
                    title_c=exilus_title_c,
                    muted_c=muted,
                    compact=True,
                )
                self._slot_frames.append(c_ex)
                self._mod_grid.addWidget(c_ex, 0, 2)

            mod_row_offset = 1 if has_top_row else 0
            for m_idx, mod_name in enumerate(pb.mods):
                is_pending = "待补" in mod_name or "TBD" in mod_name.upper()
                c_mod = self._make_mod_card(
                    f"#{m_idx + 1}",
                    mod_name,
                    bg_c=pending_bg if is_pending else card_bg,
                    bd_c=_rgba_str("#F59E0B", 0.55) if is_pending else border_soft,
                    title_c=("#B45309" if is_light else "#FBBF24") if is_pending else text,
                    muted_c=muted,
                    dashed=is_pending,
                )
                self._slot_frames.append(c_mod)
                self._mod_grid.addWidget(c_mod, mod_row_offset + (m_idx // 4), m_idx % 4)

            # Compact frameless Arcane icons on the right column (aligned with rows 1 & 2)
            for a_idx, arc_name in enumerate(pb.arcanes[:2]):
                arc_w = self._make_frameless_arcane_widget(arc_name, text_c=arcane_title_c, compact=True)
                self._slot_frames.append(arc_w)
                self._mod_grid.addWidget(
                    arc_w,
                    mod_row_offset + a_idx,
                    4,
                    Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                )
        else:
            # Companion layout: hide Warframe stats sidebar, 5 columns x 2 rows (10 slots)
            self._stats_sidebar.hide()
            cols = 5 if len(pb.mods) > 8 else 4
            for col_i in range(5):
                self._mod_grid.setColumnStretch(col_i, 1 if col_i < cols else 0)
            for m_idx, mod_name in enumerate(pb.mods):
                is_pending = "待补" in mod_name or "TBD" in mod_name.upper()
                c_mod = self._make_mod_card(
                    f"#{m_idx + 1}",
                    mod_name,
                    bg_c=pending_bg if is_pending else card_bg,
                    bd_c="#F59E0B" if is_pending else border_soft,
                    title_c="#FBBF24" if is_pending else text,
                    muted_c=muted,
                    dashed=is_pending,
                )
                self._slot_frames.append(c_mod)
                self._mod_grid.addWidget(c_mod, m_idx // cols, m_idx % cols)

        # 2. Companion-only Panel Stats Pills (Warframe panel stats are displayed in the left sidebar)
        if self._kind != "warframe" and pb.panel_stats:
            scard, slay = self._make_section_card("面板属性" if is_zh else "Panel Stats")
            sgrid = QGridLayout()
            sgrid.setContentsMargins(0, 0, 0, 0)
            sgrid.setSpacing(6)
            lbl_map = _STAT_LABELS_ZH if is_zh else _STAT_LABELS_EN
            ordered = sorted(
                pb.panel_stats.items(),
                key=lambda kv: (_STAT_ORDER.index(kv[0].lower()) if kv[0].lower() in _STAT_ORDER else 99, kv[0].lower()),
            )
            for s_idx, (sk, sv) in enumerate(ordered):
                col_hex = _STAT_COLORS.get(sk.lower(), text)
                pill = QLabel(f"{lbl_map.get(sk.lower(), sk)}：{sv}" if is_zh else f"{lbl_map.get(sk.lower(), sk)}: {sv}")
                pill.setStyleSheet(
                    f"background-color: {pill_bg}; color: {col_hex}; border: 1px solid {border_soft}; "
                    f"border-radius: 10px; padding: 4px 10px; font-size: {sub_px}px; font-weight: bold;"
                )
                sgrid.addWidget(pill, s_idx // 4, s_idx % 4)
            slay.addLayout(sgrid)
            self._detail_layout.addWidget(scard)

        # 3. Core Setup (Helminth / Archon Shards / Trait / Stance)
        meta_rows: List[tuple[str, str]] = []
        disp_trait = pb.display_trait(is_zh)
        disp_helminth = pb.display_helminth(is_zh)
        if disp_trait:
            meta_rows.append(("自带特质" if is_zh else "Trait", disp_trait))
        if disp_helminth:
            clean_helminth = re.sub(
                r"^(?:技能移植|移植|Helminth)\s*[：:]\s*",
                "",
                disp_helminth.strip(),
                flags=re.IGNORECASE,
            ).strip()
            meta_rows.append(("技能移植" if is_zh else "Helminth", clean_helminth or disp_helminth))
        if pb.stance:
            meta_rows.append(("架势槽位" if is_zh else "Stance", translate_mod_name(pb.stance, is_zh=is_zh)))
        if meta_rows or pb.archon_shards:
            mcard, mlay = self._make_section_card("移植与源力石" if is_zh else "Helminth & Shards")
            for k_txt, v_txt in meta_rows:
                rl = QLabel(f"<b>{k_txt}：</b>{v_txt}" if is_zh else f"<b>{k_txt}: </b>{v_txt}")
                rl.setWordWrap(True)
                rl.setTextFormat(Qt.TextFormat.RichText)
                mlay.addWidget(rl)
            if pb.archon_shards:
                mlay.addWidget(
                    self._make_archon_shards_row(
                        pb.archon_shards,
                        is_zh=is_zh,
                        muted_c=muted,
                        text_c=text,
                    )
                )
            self._detail_layout.addWidget(mcard)

        # 4. Exalted Weapon (inline dict or referenced via exalted_weapon_id)
        ew: Optional[Dict[str, Any]] = pb.exalted_weapon
        if ew is None and pb.exalted_weapon_id:
            ref_ew = self._repo.get_by_id(pb.exalted_weapon_id)
            if ref_ew is not None:
                ew = {
                    "name": ref_ew.name,
                    "name_en": ref_ew.name_en,
                    "stance": ref_ew.stance,
                    "arcane": ref_ew.arcanes[0] if ref_ew.arcanes else "",
                    "exilus": ref_ew.exilus,
                    "mods": list(ref_ew.mods),
                    "notes": ref_ew.notes,
                    "notes_en": ref_ew.notes_en,
                }
        if ew:
            ew_name = str(
                (ew.get("name") if is_zh else (ew.get("name_en") or ew.get("name")))
                or ("显赫武器" if is_zh else "Exalted Weapon")
            )
            ew_card, ew_lay = self._make_section_card(
                f"显赫武器 · {ew_name}" if is_zh else f"Exalted Weapon · {ew_name}"
            )
            ew_card.setObjectName("ExaltedWeaponCard")
            ew_meta_parts: List[str] = []
            if ew.get("stance"):
                st_disp = translate_mod_name(str(ew["stance"]), is_zh=is_zh)
                ew_meta_parts.append(f"<b>{'架势：' if is_zh else 'Stance: '}</b>{st_disp}")
            if ew.get("exilus"):
                ex_disp = translate_mod_name(str(ew["exilus"]), is_zh=is_zh)
                ew_meta_parts.append(f"<b>{'特殊功能槽：' if is_zh else 'Exilus: '}</b>{ex_disp}")
            if ew_meta_parts:
                ex_l = QLabel("   |   ".join(ew_meta_parts))
                ex_l.setWordWrap(True)
                ex_l.setTextFormat(Qt.TextFormat.RichText)
                ew_lay.addWidget(ex_l)

            ew_grid = QGridLayout()
            ew_grid.setContentsMargins(0, 0, 0, 0)
            ew_grid.setSpacing(8)
            ew_mods = [str(x) for x in (ew.get("mods") or [])]
            for m_idx, mn in enumerate(ew_mods):
                is_p = "待补" in mn or "TBD" in mn.upper()
                cm = self._make_mod_card(
                    f"#{m_idx + 1}",
                    mn,
                    bg_c=pending_bg if is_p else card_bg,
                    bd_c="#F59E0B" if is_p else border_soft,
                    title_c="#FBBF24" if is_p else text,
                    muted_c=muted,
                    dashed=is_p,
                )
                ew_grid.addWidget(cm, m_idx // 4, m_idx % 4)
            if ew.get("arcane"):
                ew_grid.addWidget(
                    self._make_frameless_arcane_widget(str(ew["arcane"]), text_c="#92400E" if is_light else "#FEF3C7"),
                    0,
                    4,
                    2,
                    1,
                    Qt.AlignmentFlag.AlignCenter,
                )
            ew_lay.addLayout(ew_grid)
            ew_notes = str((ew.get("notes") if is_zh else (ew.get("notes_en") or ew.get("notes"))) or "")
            if ew_notes:
                nl = QLabel(ew_notes)
                nl.setWordWrap(True)
                nl.setObjectName("MetaMuted")
                ew_lay.addWidget(nl)
            self._detail_layout.addWidget(ew_card)

        # 4b. Required Synergies (Companion / Weapon loadouts required or recommended for this build to function)
        if pb.required_synergies:
            syn_card, syn_lay = self._make_section_card(
                "🔗 必要联动配置" if is_zh else "🔗 Required Synergies"
            )
            syn_card.setObjectName("RequiredSynergiesCard")
            for syn in pb.required_synergies:
                role = (syn.get("role") if is_zh else (syn.get("role_en") or syn.get("role"))) or (
                    "联动配置" if is_zh else "Synergy"
                )
                ref_id = syn.get("ref_id") or ""
                reason = (syn.get("reason") if is_zh else (syn.get("reason_en") or syn.get("reason"))) or ""
                ref_entry = self._repo.get_by_id(ref_id) if ref_id else None
                syn_title = (
                    ref_entry.display_name(is_zh)
                    if ref_entry is not None
                    else (syn.get("name") if is_zh else (syn.get("name_en") or syn.get("name")))
                ) or ref_id

                is_mandatory = ("必要" in role) or ("required" in role.lower())
                badge_bd = _rgba_str("#F59E0B", 0.55) if is_mandatory else _rgba_str(border, 0.45)
                badge_bg = _blend_hex(bg, "#F59E0B" if is_mandatory else border, 0.18)
                badge_fg = ("#92400E" if is_light else "#FEF3C7") if is_mandatory else text

                hdr_row = QHBoxLayout()
                hdr_row.setContentsMargins(0, 4, 0, 0)
                hdr_row.setSpacing(8)
                role_lbl = QLabel(role)
                role_lbl.setStyleSheet(
                    f"background-color: {badge_bg}; color: {badge_fg}; border: 1px solid {badge_bd}; "
                    f"border-radius: 10px; padding: 2px 10px; font-size: {sub_px}px; font-weight: bold;"
                )
                title_lbl = QLabel(f"<b>{syn_title}</b>")
                title_lbl.setTextFormat(Qt.TextFormat.RichText)
                title_lbl.setWordWrap(True)
                hdr_row.addWidget(role_lbl, 0)
                hdr_row.addWidget(title_lbl, 1)
                syn_lay.addLayout(hdr_row)

                if reason:
                    r_lbl = QLabel(reason)
                    r_lbl.setWordWrap(True)
                    r_lbl.setObjectName("MetaMuted")
                    syn_lay.addWidget(r_lbl)

                if ref_entry is not None and ref_entry.mods:
                    s_cols = 5 if len(ref_entry.mods) > 8 else 4
                    s_grid = QGridLayout()
                    s_grid.setContentsMargins(0, 2, 0, 4)
                    s_grid.setSpacing(6)
                    for m_idx, mn in enumerate(ref_entry.mods):
                        is_p = "待补" in mn or "TBD" in mn.upper()
                        cm = self._make_mod_card(
                            f"#{m_idx + 1}",
                            mn,
                            bg_c=pending_bg if is_p else card_bg,
                            bd_c="#F59E0B" if is_p else border_soft,
                            title_c="#FBBF24" if is_p else text,
                            muted_c=muted,
                            dashed=is_p,
                        )
                        s_grid.addWidget(cm, m_idx // s_cols, m_idx % s_cols)
                    if ref_entry.arcanes:
                        s_grid.addWidget(
                            self._make_frameless_arcane_widget(
                                ref_entry.arcanes[0],
                                text_c="#92400E" if is_light else "#FEF3C7",
                            ),
                            0,
                            s_cols,
                            2,
                            1,
                            Qt.AlignmentFlag.AlignCenter,
                        )
                    syn_lay.addLayout(s_grid)

                    if ref_entry.claws and isinstance(ref_entry.claws.get("mods"), list):
                        cl_nm = str(
                            (ref_entry.claws.get("name") if is_zh else (ref_entry.claws.get("name_en") or ref_entry.claws.get("name")))
                            or ("利爪" if is_zh else "Claws")
                        )
                        cl_st_raw = str(ref_entry.claws.get("stance") or "")
                        cl_st_disp = translate_mod_name(cl_st_raw, is_zh=is_zh) if cl_st_raw else ""
                        cl_st = (f"（{cl_st_disp}）" if is_zh else f" ({cl_st_disp})") if cl_st_disp else ""
                        cl_mods_disp = [translate_mod_name(str(x), is_zh=is_zh) for x in ref_entry.claws["mods"]]
                        cl_lbl = QLabel(
                            (f"<b>{cl_nm}{cl_st}：</b>" if is_zh else f"<b>{cl_nm}{cl_st}: </b>")
                            + " · ".join(cl_mods_disp)
                        )
                        cl_lbl.setWordWrap(True)
                        cl_lbl.setTextFormat(Qt.TextFormat.RichText)
                        syn_lay.addWidget(cl_lbl)
            self._detail_layout.addWidget(syn_card)

        # 5. Companion Claws (with polarity icons)
        if pb.claws:
            cl = pb.claws
            cl_name = str(
                (cl.get("name") if is_zh else (cl.get("name_en") or cl.get("name")))
                or ("同伴利爪" if is_zh else "Companion Claws")
            )
            cl_card, cl_lay = self._make_section_card(
                f"同伴利爪 · {cl_name}" if is_zh else f"Companion Claws · {cl_name}"
            )
            if cl.get("stance"):
                st_disp = translate_mod_name(str(cl["stance"]), is_zh=is_zh)
                st_l = QLabel(f"<b>{'架势：' if is_zh else 'Stance: '}</b>{st_disp}")
                st_l.setTextFormat(Qt.TextFormat.RichText)
                cl_lay.addWidget(st_l)
            cl_grid = QGridLayout()
            cl_grid.setContentsMargins(0, 0, 0, 0)
            cl_grid.setSpacing(8)
            for m_idx, mn in enumerate([str(x) for x in (cl.get("mods") or [])]):
                cm = self._make_mod_card(
                    f"#{m_idx + 1}",
                    mn,
                    bg_c=card_bg,
                    bd_c=border_soft,
                    title_c=text,
                    muted_c=muted,
                )
                cl_grid.addWidget(cm, m_idx // 4, m_idx % 4)
            cl_lay.addLayout(cl_grid)
            self._detail_layout.addWidget(cl_card)

        # 6. Signature Mechanics & Notes
        disp_mechs = pb.display_mechanics(is_zh)
        disp_notes = pb.display_notes(is_zh)
        if disp_mechs or disp_notes:
            ncard, nlay = self._make_section_card("机制要点与实战备注" if is_zh else "Mechanics & Notes")
            for mech in disp_mechs:
                ml = QLabel(f"• {mech}")
                ml.setWordWrap(True)
                nlay.addWidget(ml)
            if disp_notes:
                nl = QLabel(f"<b>{'实战备注：' if is_zh else 'Notes: '}</b>{disp_notes}")
                nl.setWordWrap(True)
                nl.setTextFormat(Qt.TextFormat.RichText)
                nlay.addWidget(nl)
            self._detail_layout.addWidget(ncard)

        # 7. Companion Riven Recommendations (Companion dialog only)
        if self._kind == "companion":
            riven_recs = self._repo.list_riven_recommendations()
            if riven_recs:
                rcard, rlay = self._make_section_card("同伴武器紫卡推荐" if is_zh else "Companion Riven Recommendations")
                for rec in riven_recs:
                    rec_target = rec.target if is_zh else (rec.target_en or rec.target)
                    rec_stats = rec.recommended_stats if is_zh else (rec.recommended_stats_en or rec.recommended_stats)
                    rec_notes = rec.notes if is_zh else (rec.notes_en or rec.notes)
                    head = f"<b>{rec_target}</b>" + (f" ({rec.source_author})" if rec.source_author else "")
                    rl = QLabel(f"{head}<br/>{rec_stats}")
                    rl.setWordWrap(True)
                    rl.setTextFormat(Qt.TextFormat.RichText)
                    rlay.addWidget(rl)
                    if rec_notes:
                        rn = QLabel(rec_notes)
                        rn.setWordWrap(True)
                        rn.setObjectName("MetaMuted")
                        rlay.addWidget(rn)
                self._detail_layout.addWidget(rcard)

    def closeEvent(self, event) -> None:  # noqa: N802
        try:
            self._hot_mgr.data_hot_reloaded.disconnect(self._on_hot_reloaded)
        except (TypeError, RuntimeError):
            pass
        super().closeEvent(event)
