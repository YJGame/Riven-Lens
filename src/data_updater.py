"""Automatic updater for Warframe official Riven weapon dispositions & attribute data.

Fetches structured public JSON (no HTML scraping) from:
  1. WFCD/warframe-items (GitHub raw JSON): authoritative latest `omegaAttenuation`
     (official DE Riven Disposition) across all weapons and variants
     (Prime, Kuva/赤毒, Tenet/信条, Vandal/破坏者, Wraith/亡魂, Prisma/棱晶, Coda/终幕).
  2. warframe.market v2 public API (`Language: zh-hans`): official Simplified Chinese
     weapon & Riven attribute localizations, slugs, units, and weapon groups.

Caches results locally to:
  - `data/weapons_riven.json`
  - `data/riven_attributes.json`

Supports silent background refresh on startup when cache is missing or older than
7 days, with automatic fallback to existing local cache on network failures.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple


from src.io_utils import atomic_write_json, build_github_cdn_urls, http_get_json, http_get_json_from_mirrors
from src.public_export_client import clear_public_export_session_cache


def get_data_dir() -> Path:
    """Resolve writable `data/` directory cleanly on Windows, macOS, and Linux (source & frozen)."""
    if sys.platform != "win32":
        # On macOS (.app bundle) and Linux (AppImage / /opt), persist mutable caches & configs
        # outside read-only app bundles and seed bundled baseline JSONs if missing.
        if sys.platform == "darwin":
            cfg_data = Path.home() / "Library" / "Application Support" / "WarframeRivenOverlay" / "data"
        else:
            cfg_data = Path.home() / ".config" / "WarframeRivenOverlay" / "data"
        meipass = getattr(sys, "_MEIPASS", None)
        bundled_dir = (
            Path(meipass) / "data"
            if meipass
            else Path(__file__).resolve().parent.parent / "data"
        )
        # In source tree mode where repo `data/` is writable, keep using repo `data/` unless frozen
        if not getattr(sys, "frozen", False) and bundled_dir.is_dir():
            return bundled_dir
        cfg_data.mkdir(parents=True, exist_ok=True)
        if bundled_dir.is_dir():
            import shutil

            # Purely read-only bundled catalogs that should refresh automatically on app upgrades
            _STATIC_BUNDLED_CATALOGS = {
                "archimedea_dict.json",
                "baro_catalog.json",
                "bounty_challenges.json",
                "optimizer_catalog.json",
                "recommended_tiers.json",
                "resources_wiki.json",
                "sol_nodes.json",
                "weapons.json",
            }
            for src_file in bundled_dir.glob("*.json"):
                dst_file = cfg_data / src_file.name
                should_copy = not dst_file.exists()
                if not should_copy and src_file.name in _STATIC_BUNDLED_CATALOGS:
                    try:
                        should_copy = src_file.stat().st_mtime > dst_file.stat().st_mtime
                    except OSError:
                        should_copy = False
                if should_copy:
                    try:
                        shutil.copy2(src_file, dst_file)
                    except Exception:
                        pass
        return cfg_data

    if getattr(sys, "frozen", False):
        exe_data = Path(sys.executable).resolve().parent / "data"
        meipass = getattr(sys, "_MEIPASS", None)
        bundled = Path(meipass) / "data" if meipass else None
        target = exe_data
        try:
            target.mkdir(parents=True, exist_ok=True)
            probe = target / ".write_probe"
            probe.write_text("", encoding="utf-8")
            probe.unlink(missing_ok=True)
        except OSError:
            local_app = os.environ.get("LOCALAPPDATA")
            target = (
                Path(local_app) / "WarframeRivenOverlay" / "data"
                if local_app
                else Path.home() / ".config" / "WarframeRivenOverlay" / "data"
            )
            target.mkdir(parents=True, exist_ok=True)
        if bundled is not None and bundled.is_dir():
            try:
                same_dir = bundled.resolve() == target.resolve()
            except OSError:
                same_dir = False
            if not same_dir:
                import shutil

                for src_file in bundled.glob("*.json"):
                    dst_file = target / src_file.name
                    if not dst_file.exists():
                        try:
                            shutil.copy2(src_file, dst_file)
                        except Exception:
                            pass
        return target
    return Path(__file__).resolve().parent.parent / "data"


PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = get_data_dir()
WEAPONS_CACHE_PATH = DATA_DIR / "weapons_riven.json"
ATTRIBUTES_CACHE_PATH = DATA_DIR / "riven_attributes.json"
DATA_VERSIONS_FILENAME = "data_versions.json"


def resolve_data_file(filename: str, *, runtime_dir: Optional[Path] = None) -> Optional[Path]:
    """Resolve a data file with strict hot-override priority:
    1. Writable runtime `data/` directory (`runtime_dir` or `get_data_dir()`)
    2. Repository `PROJECT_ROOT / "data"` (dev mode)
    3. PyInstaller bundled `_MEIPASS / "data"` (frozen fallback)
    """
    fname = str(filename or "").strip()
    if not fname:
        return None
    candidates: List[Path] = []
    rt = Path(runtime_dir) if runtime_dir is not None else get_data_dir()
    candidates.append(rt / fname)
    candidates.append(PROJECT_ROOT / "data" / fname)
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "data" / fname)
    seen: set[str] = set()
    for p in candidates:
        key = str(p).lower()
        if key in seen:
            continue
        seen.add(key)
        try:
            if p.is_file():
                return p
        except OSError:
            continue
    return None

DEFAULT_MAX_AGE_DAYS = 7
HTTP_TIMEOUT_SEC = 18

WFM_V2_WEAPONS_URL = "https://api.warframe.market/v2/riven/weapons"
WFM_V2_ATTRIBUTES_URL = "https://api.warframe.market/v2/riven/attributes"
WFM_V2_ITEMS_URL = "https://api.warframe.market/v2/items"
WFCD_RAW_BASE = "https://raw.githubusercontent.com/WFCD/warframe-items/master/data/json"
WFCD_WEAPON_FILES = ("Primary.json", "Secondary.json", "Melee.json", "Arch-Gun.json", "SentinelWeapons.json")


def extract_wm_item_thumb(item: Dict[str, Any]) -> str:
    """Extract Warframe.market relative `thumb` (or `icon`) asset path from a v2/v1 item dict."""
    if not isinstance(item, dict):
        return ""
    direct = str(item.get("thumb") or "").strip().lstrip("/")
    if direct:
        return direct
    i18n = item.get("i18n")
    if isinstance(i18n, dict):
        for loc in ("en", "zh-hans", "zh-hant"):
            sub = i18n.get(loc)
            if isinstance(sub, dict):
                th = str(sub.get("thumb") or sub.get("icon") or "").strip().lstrip("/")
                if th:
                    return th
        for sub in i18n.values():
            if isinstance(sub, dict):
                th = str(sub.get("thumb") or sub.get("icon") or "").strip().lstrip("/")
                if th:
                    return th
    return str(item.get("icon") or "").strip().lstrip("/")


_WEAPON_SUBTYPE_CACHE: Optional[Dict[str, str]] = None


def _get_weapon_subtype_map() -> Dict[str, str]:
    """Lazy-load `{normalized_en_or_zh_weapon_name: subtype}` (`shotgun`/`bow`/`melee`/`pistol`/`rifle`) from `weapons_riven.json`."""
    global _WEAPON_SUBTYPE_CACHE
    if _WEAPON_SUBTYPE_CACHE is not None:
        return _WEAPON_SUBTYPE_CACHE
    mapping: Dict[str, str] = {}
    resolved = resolve_data_file("weapons_riven.json")
    candidates = [resolved] if resolved is not None else []
    for p in candidates:
        if not p.is_file():
            continue
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
            weapons = raw.get("weapons") or {}
            if isinstance(weapons, dict):
                for zh_name, rec in weapons.items():
                    if not isinstance(rec, dict):
                        continue
                    wtype = str(rec.get("weapon_type") or "").strip().lower()
                    rclass = str(rec.get("riven_class") or "").strip().lower()
                    wgroup = str(rec.get("weapon_group") or "").strip().lower()
                    if "bow" in wtype or "crossbow" in wtype:
                        sub = "bow"
                    elif rclass == "shotgun" or "shotgun" in wtype:
                        sub = "shotgun"
                    elif rclass == "melee" or wgroup == "melee" or "melee" in wtype:
                        sub = "melee"
                    elif rclass == "pistol" or wgroup == "secondary" or "pistol" in wtype or "throwing" in wtype:
                        sub = "pistol"
                    else:
                        sub = "rifle"
                    en_n = str(rec.get("en_name") or "").strip().lower()
                    slug = str(rec.get("slug") or "").strip().lower()
                    if en_n:
                        mapping[en_n] = sub
                    if slug:
                        mapping[slug] = sub
                    if zh_name:
                        mapping[str(zh_name).strip().lower()] = sub
            break
        except Exception:
            continue
    _WEAPON_SUBTYPE_CACHE = mapping
    return mapping


_COMPONENT_NAME_EN_KEYWORDS = (
    "blueprint",
    "handle",
    "blade",
    "barrel",
    "receiver",
    "stock",
    "chassis",
    "systems",
    "neuroptics",
    "gauntlet",
    "upper limb",
    "lower limb",
    "limb",
    "string",
    "link",
    "ornament",
    "carapace",
    "cerebrum",
    "harness",
    "wings",
    "guard",
    "rivet",
    "grip",
    "hilt",
    "pouch",
    "stars",
    "disc",
    "head",
    "boot",
    "chain",
    "motor",
    "casing",
    "engine",
    "pod",
    "subcortex",
    "avionics",
    "fuselage",
)

_COMPONENT_NAME_ZH_KEYWORDS = (
    "蓝图",
    "握柄",
    "刀刃",
    "枪管",
    "枪机",
    "枪托",
    "机体",
    "系统",
    "头部神经光元",
    "拳套",
    "弓臂",
    "弓弦",
    "连接器",
    "饰物",
    "外壳",
    "脑部",
    "外甲",
    "机翼",
    "护手",
    "铆钉",
    "飞镖",
    "镖袋",
    "圆盘",
    "引擎",
    "机身",
    "航空电子",
)


def _lookup_weapon_subtype_by_name(name_low: str) -> str:
    if not name_low:
        return ""
    wmap = _get_weapon_subtype_map()
    if not wmap:
        return ""
    base = re.sub(r"\s+(set|一套)$", "", name_low).strip()
    for cand in (base, base.replace(" ", "_"), name_low):
        if cand in wmap:
            return wmap[cand]
    return ""


def resolve_icon_category(
    tags: Optional[Sequence[str]],
    item_name: str = "",
    mod_rank: Optional[int] = None,
) -> str:
    """Resolve canonical Wiki Text_Icons category key strictly from WM official `tags`.

    Priority (Phase 1.7):
      1. Relic (`relic` in tags or Relic/遗物 in name) -> `relic_lith` / `relic_meso` /
         `relic_neo` / `relic_axi` / `relic_requiem` (Vanguard/Omnia -> `relic_axi`)
      2. Arcane (`arcane_enhancement` / `arcane` in tags) -> `arcane` (`<ENHANCER>`)
      3. Mod (`mod` / `parazon` in tags, or `mod_rank is not None` and not arcane) -> `mod`
      4. Parts / Components / Blueprints (`component`/`blueprint` in tags without `set`,
         or part/blueprint keywords in name without `set`) -> `modular` (`<CATEGORY_MODULAR>`)
      5. Warframe set (`warframe` in tags) -> `warframe` (`<CATEGORY_WARFRAME>`)
      6. Sentinel / Companion (`sentinel` / `companion` / `kubrow` / `kavat` / ...) -> `sentinel`
      7. Archwing (`archwing` / `necramech` in tags) -> `archwing`
      8. Weapon set subdivision -> `shotgun` / `bow` / `melee` / `pistol` / `amp` / `rifle`
      9. Cosmetics / Resources -> `cosmetic` / `resource`
     10. Fallback -> neutral `default` (NEVER falls back to weapon).
    """
    tag_set = {str(t).strip().lower() for t in (tags or ()) if str(t).strip()}
    name_raw = str(item_name or "").strip()
    name_low = name_raw.lower()

    # 1. Relics (unified Fissure <PROJECTION_*> icon family)
    if "relic" in tag_set or "relic" in name_low or "遗物" in name_raw:
        if "lith" in name_low or "古纪" in name_raw:
            return "relic_lith"
        if "meso" in name_low or "前纪" in name_raw:
            return "relic_meso"
        if "neo" in name_low or "中纪" in name_raw:
            return "relic_neo"
        if "axi" in name_low or "后纪" in name_raw:
            return "relic_axi"
        if "requiem" in name_low or "安魂" in name_raw:
            return "relic_requiem"
        # Vanguard / Omnia / other relics -> bright Axi Fissure icon for consistent dark-theme legibility
        return "relic_axi"

    # 2. Arcanes (<ENHANCER>)
    if "arcane_enhancement" in tag_set or "arcane" in tag_set:
        return "arcane"

    # 3. Mods (covers all standard Mods + Primed/Galvanized/Archon/Riven)
    if "mod" in tag_set or "parazon" in tag_set:
        return "mod"
    if mod_rank is not None and "arcane" not in name_low and "赋能" not in name_raw:
        return "mod"

    # 4. Parts / Components / Blueprints (higher priority than full sets!)
    is_set = ("set" in tag_set) or name_low.endswith(" set") or name_raw.endswith("一套")
    if not is_set:
        if "component" in tag_set or "blueprint" in tag_set:
            return "modular"
        if any(re.search(rf"\b{re.escape(kw)}\b", name_low) for kw in _COMPONENT_NAME_EN_KEYWORDS):
            return "modular"
        if any(kw in name_raw for kw in _COMPONENT_NAME_ZH_KEYWORDS):
            return "modular"

    # 5. Warframe set (<CATEGORY_WARFRAME>)
    if "warframe" in tag_set:
        return "warframe"

    # 6. Sentinel / Companion (<SENTINEL>)
    if tag_set & {
        "sentinel",
        "kubrow",
        "kavat",
        "companion",
        "moa",
        "hound",
        "predasite",
        "vulpaphyla",
        "imprint",
    }:
        return "sentinel"

    # 7. Archwing / Necramech (<ARCHWING>) — archgun/archmelee handled in weapons below
    if tag_set & {"archgun", "archmelee"}:
        return "melee" if "archmelee" in tag_set else "rifle"
    if tag_set & {"archwing", "necramech"}:
        return "archwing"
    if "operator" in tag_set:
        return "operator"
    if "amp" in tag_set:
        return "amp"
    if "landing_craft" in tag_set or (
        not (tag_set - {"set", "blueprint", "component", "prime"})
        and any(k in name_low for k in ("parallax", "scimitar", "mantis", "xiphos"))
    ):
        return "cosmetic"

    # 8. Weapon sets (subdivided into shotgun / bow / melee / pistol / rifle)
    if "shotgun" in tag_set:
        return "shotgun"
    if "bow" in tag_set:
        return "bow"
    if tag_set & {"melee", "zaw"}:
        return "melee"
    if tag_set & {"secondary", "pistol"}:
        return "pistol"
    if tag_set & {"primary", "rifle", "sniper", "weapon", "kitgun"}:
        sub = _lookup_weapon_subtype_by_name(name_low)
        return sub or "rifle"

    # Also refine known weapons when WM tags only say ["set"] (e.g. Vesper 77 Set)
    if is_set and name_low:
        sub = _lookup_weapon_subtype_by_name(name_low)
        if sub:
            return sub

    # 9. Cosmetics & Decorations
    if tag_set & {
        "skin",
        "syandana",
        "helmet",
        "scene",
        "decoration",
        "glyph",
        "armor",
        "ephemera",
        "emote",
        "palette",
        "noggle",
        "captura",
        "animation",
    }:
        return "cosmetic"

    # 10. Resources & Consumables
    if tag_set & {
        "resource",
        "fish",
        "gem",
        "ayatan_sculpture",
        "ayatan_star",
        "lens",
        "focus",
        "key",
        "beacon",
        "misc",
    }:
        return "resource"

    # 11. Lightweight name fallback ONLY when official tags are absent (NEVER defaults to weapon)
    if not tag_set and name_raw:
        if "arcane " in name_low or name_low.startswith("arcane_") or "赋能" in name_raw:
            return "arcane"
        if any(k in name_low for k in ("primed ", "primed_", "galvanized ", "archon ", "umbral ", "riven")) or "mod" in name_low:
            return "mod"
        if any(
            k in name_low
            for k in (
                "skin",
                "syandana",
                "armor",
                "helmet",
                "scene",
                "glyph",
                "emblem",
                "ephemera",
                "palette",
                "noggle",
                "pedestal",
                "floof",
                "decoration",
            )
        ) or any(k in name_raw for k in ("外观", "披饰", "护甲", "场景", "浮印", "纹章", "幻纹", "调色板", "摇头娃娃", "装饰", "基座")):
            return "cosmetic"
        if "forma" in name_low:
            return "forma"
        if "catalyst" in name_low or "催化剂" in name_raw:
            return "orokin_catalyst"
        if "reactor" in name_low or "反应堆" in name_raw:
            return "orokin_reactor"
        if name_low == "aya" or "阿耶" in name_raw:
            return "aya"
        sub = _lookup_weapon_subtype_by_name(name_low)
        if sub:
            return sub

    return "default"

# Official Warframe Riven combination multipliers (Rank 8 = 9x Rank 0)
COMBO_MULTIPLIERS: Dict[str, Dict[str, float]] = {
    "2+0-": {"positive": 0.99, "negative": 0.0},
    "2+1-": {"positive": 1.2375, "negative": -0.495},
    "3+0-": {"positive": 0.75, "negative": 0.0},
    "3+1-": {"positive": 0.9375, "negative": -0.75},
}

# Official International Simplified Chinese weapon aliases & common OCR typo fixes
CN_CLIENT_WEAPON_ALIASES: Dict[str, str] = {
    "哈尔武": "Harpak",
    "冰松": "Verglas",
    "赤毒布拉玛": "Kuva Bramma",
    "赤毒·布拉玛": "Kuva Bramma",
    "布拉玛": "Kuva Bramma",
    "赤毒沙皇": "Kuva Zarr",
    "赤毒努寇微波枪": "Kuva Nukor",
    "赤毒海克": "Kuva Hek",
    "信条漫射者": "Tenet Cycron",
    "信条弧电离子枪": "Tenet Arca Plasmor",
    "信条德特昂": "Tenet Detron",
    "瘟疫克里帕丝": "Plague Kripath",
    "瘟疫 克里帕丝": "Plague Kripath",
    "瘟疫奇沃": "Plague Keewar",
    "瘟疫 奇沃": "Plague Keewar",
    "托理德": "Torid",
    "伯斯顿": "Burston",
}

# English variant prefix/suffix -> Simplified Chinese localization patterns
VARIANT_PREFIX_ZH: Dict[str, str] = {
    "Kuva ": "赤毒·",
    "Tenet ": "信条·",
    "Prisma ": "棱晶 ",
    "Coda ": "终幕·",
    "Dex ": "Dex ",
    "MK1-": "MK1-",
    "Mara ": "玛拉 ",
    "Prime ": "Prime ",
    "Telos ": "终极 ",
    "Synoid ": "枢议 ",
    "Secura ": "保障 ",
    "Sancti ": "圣洁 ",
    "Rakta ": "绯红 ",
    "Vaykor ": "勇气 ",
    "Carmine ": "绯红 ",
    "Mutalist ": "异融 ",
    "Proboscis ": "异化 ",
}

VARIANT_SUFFIX_ZH: Dict[str, str] = {
    " Prime": " Prime",
    " Vandal": " 破坏者",
    " Wraith": " 亡魂",
    " Umbra": " Umbra",
}

# Official max-rank (Rank 8 = 9x Rank 0) Riven attribute base values at Disposition = 1.0
# Exact 0.1%-verified values matching Warframe official tables (`3+1`, `3+0`, `2+1`, `2+0` at Dispo 1.20).
OFFICIAL_BASE_VALUES_BY_SLUG: Dict[str, Dict[str, float]] = {
    "base_damage_/_melee_damage": {"rifle": 165.0, "shotgun": 164.7, "pistol": 219.6, "melee": 164.7, "archgun": 99.9},
    "critical_chance": {"rifle": 150.0, "shotgun": 90.0, "pistol": 150.0, "melee": 180.0, "archgun": 99.9},
    "critical_damage": {"rifle": 120.0, "shotgun": 90.0, "pistol": 90.0, "melee": 90.0, "archgun": 80.1},
    "multishot": {"rifle": 90.0, "shotgun": 119.7, "pistol": 119.7, "archgun": 60.3},
    "fire_rate_/_attack_speed": {"rifle": 60.03, "shotgun": 90.0, "pistol": 74.7, "melee": 54.9, "archgun": 60.03},
    "heat_damage": {"rifle": 90.0, "shotgun": 90.0, "pistol": 90.0, "melee": 90.0, "archgun": 119.7},
    "cold_damage": {"rifle": 90.0, "shotgun": 90.0, "pistol": 90.0, "melee": 90.0, "archgun": 119.7},
    "electric_damage": {"rifle": 90.0, "shotgun": 90.0, "pistol": 90.0, "melee": 90.0, "archgun": 119.7},
    "toxin_damage": {"rifle": 90.0, "shotgun": 90.0, "pistol": 90.0, "melee": 90.0, "archgun": 119.7},
    "viral": {"rifle": 90.0, "shotgun": 90.0, "pistol": 90.0, "melee": 90.0, "archgun": 90.0},
    "corrosive": {"rifle": 90.0, "shotgun": 90.0, "pistol": 90.0, "melee": 90.0, "archgun": 90.0},
    "radiation": {"rifle": 90.0, "shotgun": 90.0, "pistol": 90.0, "melee": 90.0, "archgun": 90.0},
    "magnetic": {"rifle": 90.0, "shotgun": 90.0, "pistol": 90.0, "melee": 90.0, "archgun": 90.0},
    "gas": {"rifle": 90.0, "shotgun": 90.0, "pistol": 90.0, "melee": 90.0, "archgun": 90.0},
    "blast": {"rifle": 90.0, "shotgun": 90.0, "pistol": 90.0, "melee": 90.0, "archgun": 90.0},
    "impact_damage": {"rifle": 120.0, "shotgun": 120.0, "pistol": 120.0, "melee": 119.7, "archgun": 90.0},
    "puncture_damage": {"rifle": 120.0, "shotgun": 120.0, "pistol": 120.0, "melee": 119.7, "archgun": 90.0},
    "slash_damage": {"rifle": 120.0, "shotgun": 120.0, "pistol": 120.0, "melee": 119.7, "archgun": 90.0},
    "status_chance": {"rifle": 90.0, "shotgun": 90.0, "pistol": 90.0, "melee": 90.0, "archgun": 60.3},
    "status_duration": {"rifle": 99.99, "shotgun": 99.99, "pistol": 99.99, "melee": 99.99, "archgun": 99.99},
    "status_damage": {"rifle": 90.0, "shotgun": 90.0, "pistol": 90.0, "melee": 90.0, "archgun": 90.0},
    "reload_speed": {"rifle": 50.0, "shotgun": 50.0, "pistol": 50.0, "archgun": 99.9},
    "magazine_capacity": {"rifle": 50.0, "shotgun": 50.0, "pistol": 50.0, "archgun": 60.3},
    "ammo_maximum": {"rifle": 49.95, "shotgun": 90.0, "pistol": 90.0, "archgun": 99.9},
    "ammo_efficiency": {"rifle": 45.0, "shotgun": 45.0, "pistol": 45.0, "archgun": 45.0},
    "magazine_reloaded_s_when_holstered": {"rifle": 90.0, "shotgun": 90.0, "pistol": 90.0},
    "projectile_speed": {"rifle": 90.0, "shotgun": 90.0, "pistol": 90.0},
    "punch_through": {"rifle": 2.7, "shotgun": 2.7, "pistol": 2.7, "archgun": 2.7},
    "zoom": {"rifle": 60.0, "shotgun": 42.0, "pistol": 80.1, "archgun": 60.0},
    "recoil": {"rifle": 90.0, "shotgun": 90.0, "pistol": 90.0, "archgun": 90.0},
    "damage_vs_grineer": {"rifle": 45.0, "shotgun": 45.0, "pistol": 45.0, "melee": 45.0, "archgun": 45.0},
    "damage_vs_corpus": {"rifle": 45.0, "shotgun": 45.0, "pistol": 45.0, "melee": 45.0, "archgun": 45.0},
    "damage_vs_infested": {"rifle": 45.0, "shotgun": 45.0, "pistol": 45.0, "melee": 45.0, "archgun": 45.0},
    "damage_to_orokin": {"rifle": 45.0, "shotgun": 45.0, "pistol": 45.0, "melee": 45.0, "archgun": 45.0},
    "damage_to_scaldra": {"rifle": 45.0, "shotgun": 45.0, "pistol": 45.0, "melee": 45.0, "archgun": 45.0},
    "damage_to_techrot": {"rifle": 45.0, "shotgun": 45.0, "pistol": 45.0, "melee": 45.0, "archgun": 45.0},
    "range": {"melee": 1.94},
    "combo_duration": {"melee": 8.1},
    "channeling_damage": {"melee": 24.48},        # Initial Combo
    "channeling_efficiency": {"melee": 73.44},    # Heavy Attack Efficiency
    "finisher_damage": {"melee": 119.7},
    "critical_chance_on_slide_attack": {"melee": 120.0},
    "chance_to_gain_extra_combo_count": {"melee": 58.77},
    "chance_to_gain_combo_count": {"melee": 58.77},
    "heavy_attack_wind_up_speed": {"melee": 119.7},
    "melee_damage_on_heavy_attack": {"melee": 119.7},
    "slam_attack_damage": {"melee": 119.7},
    "parry_angle": {"melee": 81.0},
    "weak_point_damage": {"rifle": 225.0, "shotgun": 225.0, "pistol": 225.0, "archgun": 225.0},
    "weak_point_critical_chance": {"rifle": 247.5, "shotgun": 247.5, "pistol": 247.5, "archgun": 247.5},
}

# Map WFM attribute slugs to our parser's canonical Simplified Chinese stat names
SLUG_TO_CANONICAL_ZH: Dict[str, str] = {
    "base_damage_/_melee_damage": "伤害",
    "critical_chance": "暴击几率",
    "critical_damage": "暴击伤害",
    "multishot": "多重射击",
    "fire_rate_/_attack_speed": "射速/攻击速度",
    "heat_damage": "火焰伤害",
    "cold_damage": "冰冻伤害",
    "electric_damage": "电击伤害",
    "toxin_damage": "毒素伤害",
    "blast": "爆炸伤害",
    "corrosive": "腐蚀伤害",
    "gas": "毒气伤害",
    "magnetic": "磁力伤害",
    "radiation": "辐射伤害",
    "viral": "病毒伤害",
    "magazine_reloaded_s_when_holstered": "收起武器时弹匣每秒自动装填",
    "impact_damage": "冲击伤害",
    "puncture_damage": "穿刺伤害",
    "slash_damage": "切割伤害",
    "status_chance": "触发几率",
    "status_duration": "触发时间",
    "status_damage": "异常状态伤害",
    "reload_speed": "装填速度",
    "magazine_capacity": "弹匣容量",
    "ammo_maximum": "弹药最大值",
    "ammo_efficiency": "弹药效率",
    "projectile_speed": "投射物速度",
    "punch_through": "穿透",
    "zoom": "变焦",
    "recoil": "武器后坐力",
    "damage_vs_grineer": "对 Grineer 伤害",
    "damage_vs_corpus": "对 Corpus 伤害",
    "damage_vs_infested": "对 Infested 伤害",
    "damage_to_orokin": "对奥罗金伤害",
    "damage_to_scaldra": "对炽蛇军伤害",
    "damage_to_techrot": "对科腐者伤害",
    "range": "攻击范围",
    "combo_duration": "连击持续时间",
    "channeling_damage": "初始连击",
    "channeling_efficiency": "重击效率",
    "finisher_damage": "处决伤害",
    "critical_chance_on_slide_attack": "滑行攻击暴击几率",
    "chance_to_gain_extra_combo_count": "额外连击几率",
    "chance_to_gain_combo_count": "额外连击几率",
    "heavy_attack_wind_up_speed": "重击准备速度",
    "melee_damage_on_heavy_attack": "在重击时的近战伤害",
    "slam_attack_damage": "震地攻击伤害",
    "parry_angle": "招架角度",
    "weak_point_damage": "弱点伤害",
    "weak_point_critical_chance": "弱点暴击几率",
}


def _fetch_json(url: str, headers: Optional[Dict[str, str]] = None, timeout: int = HTTP_TIMEOUT_SEC) -> Any:
    from src.wm_rate_limit import WM_GLOBAL_RATE_LIMITER, WM_USER_AGENT, is_warframe_market_url

    is_wm = is_warframe_market_url(url)
    if is_wm and not WM_GLOBAL_RATE_LIMITER.acquire():
        raise urllib.error.HTTPError(url, 429, "WM rate-limit cooldown", hdrs=None, fp=None)  # type: ignore[arg-type]
    hdrs = {"User-Agent": WM_USER_AGENT, "Accept": "application/json"}
    if is_wm:
        hdrs["Platform"] = "pc"
    if headers:
        hdrs.update(headers)
    try:
        return http_get_json(url, timeout=timeout, headers=hdrs, retries=1)
    except urllib.error.HTTPError as exc:
        if is_wm and exc.code == 429:
            WM_GLOBAL_RATE_LIMITER.mark_rate_limited()
        raise


def _write_json_atomic(path: Path, payload: Dict[str, Any]) -> None:
    atomic_write_json(path, payload, compact=False, trailing_newline=True)


def _is_companion_unique_name(unique_name: str) -> bool:
    un = (unique_name or "").lower()
    return "/sentinels/sentinelweapons/" in un or "/friendly/pets/" in un


def _wfcd_riven_class(category: str, item_type: str, unique_name: str = "") -> str:
    cat = (category or "").lower()
    typ = (item_type or "").lower()
    un = (unique_name or "").lower()
    if cat == "arch-gun" or "arch-gun" in typ:
        return "archgun"
    if "companion" in typ or _is_companion_unique_name(un):
        if "shotgun" in un:
            return "shotgun"
        if "pistol" in un:
            return "pistol"
        if "melee" in un or "glaive" in un:
            return "melee"
        return "rifle"
    if cat == "melee" or "melee" in typ or "zaw" in typ:
        return "melee"
    if cat == "secondary" or "pistol" in typ or "dual" in typ or "thrown" in typ or "throwing" in typ:
        return "pistol"
    if "shotgun" in typ:
        return "shotgun"
    return "rifle"


def _normalize_riven_class(raw_class: Optional[str]) -> str:
    rc = (raw_class or "").lower()
    if rc in ("zaw", "melee"):
        return "melee"
    if rc in ("kitgun", "pistol", "secondary"):
        return "pistol"
    if rc == "shotgun":
        return "shotgun"
    if rc == "archgun":
        return "archgun"
    return "rifle"


def _derive_variant_zh_name(en_name: str, en_to_zh: Dict[str, str]) -> Optional[str]:
    """Synthesize Simplified Chinese name for variant weapons (Prime/Kuva/Tenet/Wraith/Vandal/etc.)."""
    if en_name in en_to_zh:
        return en_to_zh[en_name]

    # Try suffix variants (e.g. "Glaive Prime" -> "战刃 Prime")
    for en_suf, zh_suf in VARIANT_SUFFIX_ZH.items():
        if en_name.endswith(en_suf):
            base_en = en_name[: -len(en_suf)].strip()
            if base_en in en_to_zh:
                return f"{en_to_zh[base_en]}{zh_suf}"

    # Try prefix variants (e.g. "Kuva Bramma" -> "赤毒·布拉玛", "Tenet Glaxion" -> "信条·冷冻光束步枪")
    for en_pre, zh_pre in VARIANT_PREFIX_ZH.items():
        if en_name.startswith(en_pre):
            base_en = en_name[len(en_pre) :].strip()
            if base_en in en_to_zh:
                return f"{zh_pre.strip()}{en_to_zh[base_en]}" if zh_pre.endswith("·") or zh_pre.endswith("-") else f"{zh_pre}{en_to_zh[base_en]}"

    return None


def _load_legacy_weapons_file() -> Tuple[Dict[str, Dict[str, Any]], Dict[str, str]]:
    legacy_path = DATA_DIR / "weapons.json"
    if not legacy_path.is_file():
        return {}, {}
    try:
        data = json.loads(legacy_path.read_text(encoding="utf-8"))
        return data.get("weapons", {}), data.get("ocr_aliases", {})
    except Exception:
        return {}, {}


def is_cache_stale(max_age_days: int = DEFAULT_MAX_AGE_DAYS) -> bool:
    """Return True if either cache file is missing or older than `max_age_days`."""
    now = time.time()
    max_age_sec = max_age_days * 86400
    for path in (WEAPONS_CACHE_PATH, ATTRIBUTES_CACHE_PATH):
        if not path.is_file():
            return True
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            updated_at = float(payload.get("updated_at", 0))
            if updated_at <= 0 or (now - updated_at) > max_age_sec:
                return True
        except Exception:
            return True
    return False


def sync_all_data(force: bool = False, max_age_days: int = DEFAULT_MAX_AGE_DAYS) -> Dict[str, Any]:
    """Fetch latest WFCD & warframe.market v2 JSON data and update local cache files.

    If `force=False` and caches are fresh (< `max_age_days`), returns immediately.
    Raises on network/parse error only if caller invokes directly; use `safe_sync()`
    for automatic local-cache fallback.
    """
    if not force and not is_cache_stale(max_age_days=max_age_days):
        return {"status": "cached", "weapons_path": str(WEAPONS_CACHE_PATH), "attributes_path": str(ATTRIBUTES_CACHE_PATH)}

    now_ts = int(time.time())
    now_iso = datetime.fromtimestamp(now_ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    # 1. Fetch warframe.market v2 weapons & attributes (zh-hans + en in single response!)
    wfm_weapons_raw = _fetch_json(WFM_V2_WEAPONS_URL, headers={"Language": "zh-hans"})
    wfm_weapons: List[Dict[str, Any]] = (wfm_weapons_raw.get("data") or []) if isinstance(wfm_weapons_raw, dict) else []

    wfm_attrs_raw = _fetch_json(WFM_V2_ATTRIBUTES_URL, headers={"Language": "zh-hans"})
    wfm_attrs: List[Dict[str, Any]] = (wfm_attrs_raw.get("data") or []) if isinstance(wfm_attrs_raw, dict) else []

    # 2. Fetch WFCD/warframe-items JSON for authoritative live `omegaAttenuation` & all variants
    wfcd_items: List[Dict[str, Any]] = []
    for fname in WFCD_WEAPON_FILES:
        arr = http_get_json_from_mirrors(
            build_github_cdn_urls("WFCD/warframe-items", "master", f"data/json/{fname}"),
            timeout=HTTP_TIMEOUT_SEC,
        )
        if isinstance(arr, list):
            wfcd_items.extend(arr)

    # Index WFM weapons by gameRef (uniqueName) and English name
    wfm_by_ref: Dict[str, Dict[str, Any]] = {}
    wfm_by_en: Dict[str, Dict[str, Any]] = {}
    en_to_zh: Dict[str, str] = {}

    for item in wfm_weapons:
        if not isinstance(item, dict):
            continue
        i18n = item.get("i18n") or {}
        en_name = str(((i18n.get("en") or {}).get("name") or "")).strip()
        zh_name = str(((i18n.get("zh-hans") or {}).get("name") or "")).strip()
        game_ref = str(item.get("gameRef") or "").strip()
        if game_ref:
            wfm_by_ref[game_ref] = item
        if en_name:
            wfm_by_en[en_name.lower()] = item
            if zh_name:
                en_to_zh[en_name] = zh_name

    # Build unified weapons dictionary keyed by Simplified Chinese name
    weapons_by_zh: Dict[str, Dict[str, Any]] = {}
    en_to_record: Dict[str, Dict[str, Any]] = {}

    # Pass A: Populate from WFCD (covers every base weapon AND variant with live omegaAttenuation)
    for item in wfcd_items:
        omega = item.get("omegaAttenuation")
        if omega is None:
            continue
        en_name = (item.get("name") or "").strip()
        if not en_name:
            continue
        unique_name = (item.get("uniqueName") or "").strip()
        item_type = (item.get("type") or "").strip()
        item_trigger = (item.get("trigger") or "").strip()
        wfcd_class = _wfcd_riven_class(item.get("category", ""), item_type, unique_name)

        wfm_match = wfm_by_ref.get(unique_name) or wfm_by_en.get(en_name.lower())
        slug = wfm_match.get("slug", "") if wfm_match else re.sub(r"[^a-z0-9]+", "_", en_name.lower()).strip("_")
        riven_class = _normalize_riven_class(wfm_match.get("rivenType")) if wfm_match else wfcd_class
        if wfcd_class == "archgun":
            riven_class = "archgun"

        wfm_group = (wfm_match.get("group") or "").strip().lower() if wfm_match else ""
        is_companion = (
            wfm_group == "sentinel"
            or item_type.lower() == "companion weapon"
            or _is_companion_unique_name(unique_name)
        )
        if not wfm_group:
            if is_companion:
                wfm_group = "sentinel"
            elif riven_class == "archgun":
                wfm_group = "archgun"
            elif riven_class == "melee":
                wfm_group = "zaw" if "zaw" in item_type.lower() else "melee"
            elif riven_class == "pistol":
                wfm_group = "secondary"
            else:
                wfm_group = "primary"

        zh_name = (
            str((((wfm_match.get("i18n") or {}).get("zh-hans") or {}).get("name") or "")).strip()
            if wfm_match
            else _derive_variant_zh_name(en_name, en_to_zh)
        )
        if zh_name:
            zh_name = zh_name.strip()

        rec = {
            "en_name": en_name,
            "slug": slug,
            "unique_name": unique_name,
            "riven_class": riven_class,
            "weapon_group": wfm_group,
            "weapon_type": item_type,
            "trigger": item_trigger,
            "is_companion": is_companion,
            "is_canonical_riven": bool(wfm_match is not None),
            "disposition": round(float(omega), 2),
            "omega_attenuation": round(float(omega), 2),
            "wfm_disposition": round(float(wfm_match["disposition"]), 2) if (wfm_match and wfm_match.get("disposition") is not None) else None,
            "crit_chance": round(float(item["criticalChance"]), 4) if item.get("criticalChance") is not None else None,
            "crit_mult": round(float(item["criticalMultiplier"]), 2) if item.get("criticalMultiplier") is not None else None,
            "status_chance": round(float(item["procChance"]), 4) if item.get("procChance") is not None else None,
        }
        en_to_record[en_name.lower()] = rec
        if zh_name:
            weapons_by_zh[zh_name] = rec

    # Pass B: Ensure any WFM weapon absent from WFCD is also included
    for item in wfm_weapons:
        if not isinstance(item, dict):
            continue
        i18n = item.get("i18n") or {}
        en_name = str(((i18n.get("en") or {}).get("name") or "")).strip()
        zh_name = str(((i18n.get("zh-hans") or {}).get("name") or "")).strip()
        if not zh_name:
            continue
        if zh_name in weapons_by_zh:
            continue
        wfm_group = (item.get("group") or "").strip().lower()
        game_ref = (item.get("gameRef") or "").strip()
        is_companion = wfm_group == "sentinel" or _is_companion_unique_name(game_ref)
        # Prefer WFCD omega if matched by English name, otherwise WFM disposition
        wfcd_rec = en_to_record.get(en_name.lower())
        if wfcd_rec:
            merged_rec = dict(wfcd_rec)
            merged_rec["is_canonical_riven"] = True
            if wfm_group:
                merged_rec["weapon_group"] = wfm_group
            if is_companion:
                merged_rec["is_companion"] = True
            weapons_by_zh[zh_name] = merged_rec
        else:
            disp = round(float(item.get("disposition") or 1.0), 2)
            weapons_by_zh[zh_name] = {
                "en_name": en_name,
                "slug": item.get("slug", ""),
                "unique_name": game_ref,
                "riven_class": _normalize_riven_class(item.get("rivenType") or wfm_group),
                "weapon_group": wfm_group or ("sentinel" if is_companion else ""),
                "weapon_type": "Companion Weapon" if is_companion else "",
                "trigger": "",
                "is_companion": is_companion,
                "is_canonical_riven": True,
                "disposition": disp,
                "omega_attenuation": None,
                "wfm_disposition": disp,
            }

    # Pass C: Register International Simplified Chinese weapon aliases & OCR typo map
    aliases: Dict[str, str] = {}
    legacy_weapons, legacy_aliases = _load_legacy_weapons_file()
    aliases.update(legacy_aliases)
    aliases["信条·冰凇"] = "信条·冷冻光束步枪"
    aliases["信条冰凇"] = "信条·冷冻光束步枪"

    for cn_name, target_en in CN_CLIENT_WEAPON_ALIASES.items():
        rec = en_to_record.get(target_en.lower())
        if rec:
            # Never overwrite an already-present canonical weapon entry; mark alias-only entries non-canonical
            if cn_name not in weapons_by_zh:
                alias_rec = dict(rec)
                alias_rec["is_canonical_riven"] = False
                weapons_by_zh[cn_name] = alias_rec
            # Keep OCR typo alias pointing to clean CN name
            if cn_name == "冰松":
                aliases["冰松"] = "冰凇"
            elif cn_name == "托理德":
                aliases["托理德"] = "托里德"

    # Preserve any extra manually-entered weapons from legacy `data/weapons.json`
    for legacy_name, legacy_entry in legacy_weapons.items():
        if legacy_name not in weapons_by_zh:
            weapons_by_zh[legacy_name] = {
                "en_name": "",
                "slug": "",
                "unique_name": "",
                "riven_class": _normalize_riven_class(legacy_entry.get("class")),
                "weapon_group": "",
                "weapon_type": "",
                "trigger": "",
                "is_companion": False,
                "is_canonical_riven": False,
                "disposition": round(float(legacy_entry.get("disposition", 1.2)), 2),
                "omega_attenuation": None,
                "wfm_disposition": None,
            }

    weapons_payload = {
        "schema_version": 2,
        "updated_at": now_ts,
        "updated_at_iso": now_iso,
        "sources": [
            f"{WFCD_RAW_BASE}/({','.join(WFCD_WEAPON_FILES)})",
            WFM_V2_WEAPONS_URL,
        ],
        "weapon_count": len(weapons_by_zh),
        "aliases": aliases,
        "weapons": dict(sorted(weapons_by_zh.items())),
    }

    # 3. Build `data/riven_attributes.json` merging WFM v2 metadata + official base stat values
    attributes_map: Dict[str, Dict[str, Any]] = {}
    for attr in wfm_attrs:
        if not isinstance(attr, dict):
            continue
        slug = str(attr.get("slug") or "").strip()
        if not slug:
            continue
        i18n = attr.get("i18n") or {}
        wfm_zh = str(((i18n.get("zh-hans") or {}).get("name") or "")).strip()
        wfm_en = str(((i18n.get("en") or {}).get("name") or "")).strip()
        canon_zh = SLUG_TO_CANONICAL_ZH.get(slug, wfm_zh or slug)
        attributes_map[slug] = {
            "slug": slug,
            "zh_name": canon_zh,
            "wfm_zh_name": wfm_zh,
            "en_name": wfm_en,
            "unit": attr.get("unit"),
            "exclusive_to": attr.get("exclusiveTo"),
            "positive_only": bool(attr.get("positiveOnly", False)),
            "negative_only": bool(attr.get("negativeOnly", False)),
            "base_values": OFFICIAL_BASE_VALUES_BY_SLUG.get(slug, {}),
        }

    attributes_payload = {
        "schema_version": 2,
        "updated_at": now_ts,
        "updated_at_iso": now_iso,
        "sources": [
            WFM_V2_ATTRIBUTES_URL,
            "Warframe Official Riven Math (Rank 8 = 9x base)",
        ],
        "attribute_count": len(attributes_map),
        "combo_multipliers": COMBO_MULTIPLIERS,
        "attributes": attributes_map,
    }

    _write_json_atomic(WEAPONS_CACHE_PATH, weapons_payload)
    _write_json_atomic(ATTRIBUTES_CACHE_PATH, attributes_payload)

    return {
        "status": "updated",
        "updated_at_iso": now_iso,
        "weapon_count": len(weapons_by_zh),
        "attribute_count": len(attributes_map),
        "weapons_path": str(WEAPONS_CACHE_PATH),
        "attributes_path": str(ATTRIBUTES_CACHE_PATH),
    }


def safe_sync(force: bool = False, max_age_days: int = DEFAULT_MAX_AGE_DAYS) -> Dict[str, Any]:
    """Run sync with automatic fallback to local cache if network fails."""
    try:
        return sync_all_data(force=force, max_age_days=max_age_days)
    except Exception as exc:
        from src.dummy_proof import format_friendly_network_error

        has_cache = WEAPONS_CACHE_PATH.is_file() and ATTRIBUTES_CACHE_PATH.is_file()
        return {
            "status": "fallback_cache" if has_cache else "failed",
            "error": format_friendly_network_error(exc, service="官方武器/词条数据服务器"),
        }


def start_background_sync_if_needed(
    max_age_days: int = DEFAULT_MAX_AGE_DAYS,
    on_done: Optional[Callable[[Dict[str, Any]], None]] = None,
) -> Optional[threading.Thread]:
    """Silently sync official data in a background daemon thread if cache is missing or >7 days old."""
    if not is_cache_stale(max_age_days=max_age_days):
        return None

    def _worker() -> None:
        res = safe_sync(force=True, max_age_days=max_age_days)
        if on_done is not None:
            try:
                on_done(res)
            except Exception:
                pass

    t = threading.Thread(target=_worker, name="RivenDataUpdater", daemon=True)
    t.start()
    return t


# ---------------------------------------------------------------------------
# Hot-Plug Data Versioning, WM Dict Updater & Global Hot-Reload Manager
# ---------------------------------------------------------------------------

HOT_UPDATE_ALL_MODULES: Tuple[str, ...] = (
    "mods",
    "gear",
    "relics",
    "market",
    "builds",
    "player_builds",
    "static_catalogs",
)

REMOTE_STATIC_CATALOG_FILES: Tuple[str, ...] = (
    "mod_stats.json",
    "arcanes_catalog.json",
    "incarnon_evolutions.json",
    "build_rules.json",
    "optimizer_catalog.json",
    "recommended_tiers.json",
    "resources_wiki.json",
    "baro_catalog.json",
    "relic_overrides.json",
)


def validate_static_catalog_payload(filename: str, payload: Any) -> bool:
    """Validate downloaded JSON structure before atomic write so 404 HTML or truncated files never overwrite local data."""
    fn = str(filename or "").strip().lower()
    if fn == "resources_wiki.json":
        return isinstance(payload, list) and len(payload) > 0 and isinstance(payload[0], dict)
    if not isinstance(payload, dict) or not payload:
        return False
    if fn == "mod_stats.json":
        return isinstance(payload.get("stats"), dict) and len(payload["stats"]) > 0
    if fn == "arcanes_catalog.json":
        return isinstance(payload.get("arcanes"), list) and len(payload["arcanes"]) > 0
    if fn == "incarnon_evolutions.json":
        return isinstance(payload.get("weapons"), dict) and len(payload["weapons"]) > 0
    if fn == "build_rules.json":
        return any(isinstance(payload.get(k), dict) and payload[k] for k in ("scenarios", "archetype_rules", "element_rules"))
    if fn == "optimizer_catalog.json":
        return isinstance(payload.get("mods"), dict) and len(payload["mods"]) > 0
    if fn == "recommended_tiers.json":
        return isinstance(payload.get("weapons"), dict) and len(payload["weapons"]) > 0
    if fn == "baro_catalog.json":
        return any(isinstance(payload.get(k), dict) and payload[k] for k in ("zh_overrides", "en_overrides", "recommendations"))
    if fn == "relic_overrides.json":
        return any(k in payload for k in ("schema_version", "mission_duration_minutes", "day1_patches"))
    return True


def reload_static_catalog_caches(updated_files: Optional[Sequence[str]] = None) -> None:
    """Zero-restart reload of in-memory caches corresponding to updated static JSON catalogs."""
    files_set = {str(f or "").strip().lower() for f in (updated_files or REMOTE_STATIC_CATALOG_FILES)}
    if files_set & {"mod_stats.json", "optimizer_catalog.json", "build_rules.json", "incarnon_evolutions.json"}:
        try:
            from src.build_optimizer import reload_optimizer_catalog

            reload_optimizer_catalog()
        except Exception:
            pass
    if "baro_catalog.json" in files_set:
        try:
            from src.worldstate_client import reload_baro_catalog

            reload_baro_catalog()
        except Exception:
            pass
    if "arcanes_catalog.json" in files_set:
        try:
            from src.gear_drop_data import GearDropRepository

            GearDropRepository.instance().reload()
        except Exception:
            pass
    if "relic_overrides.json" in files_set:
        try:
            from src.relic_data import RelicRepository

            RelicRepository.instance().reload()
        except Exception:
            pass


def sync_static_catalogs_from_remote(
    *,
    files: Optional[Sequence[str]] = None,
    target_dir: Optional[Path] = None,
    timeout: int = HTTP_TIMEOUT_SEC,
    fetcher: Optional[Callable[[str, int], Any]] = None,
    versions_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Fetch core static JSON catalogs via jsDelivr + GitHub Raw mirrors and atomically write to `data/`.

    On 404 / invalid JSON / network failure for any file, existing local files are preserved untouched.
    """
    import hashlib

    target_files = [
        str(f).strip()
        for f in (files if files is not None else REMOTE_STATIC_CATALOG_FILES)
        if str(f).strip()
    ]
    dest_dir = Path(target_dir) if target_dir is not None else get_data_dir()
    dest_dir.mkdir(parents=True, exist_ok=True)
    fetch_fn = fetcher or (lambda url, to: _fetch_json(url, timeout=to))

    updated_files: List[str] = []
    failed_files: Dict[str, str] = {}
    file_hashes: Dict[str, str] = {}
    source_urls: Dict[str, str] = {}

    for fname in target_files:
        urls = build_github_cdn_urls("YJGame/Riven-Lens", "main", f"data/{fname}")
        payload: Any = None
        used_url = ""
        last_err: Optional[Exception] = None
        for url in urls:
            try:
                raw = fetch_fn(url, int(timeout))
                if isinstance(raw, (bytes, bytearray)):
                    raw = json.loads(raw.decode("utf-8"))
                elif isinstance(raw, str):
                    raw = json.loads(raw)
                if validate_static_catalog_payload(fname, raw):
                    payload = raw
                    used_url = url
                    break
                last_err = ValueError(f"Invalid schema for {fname}")
            except Exception as exc:
                last_err = exc

        if payload is None:
            failed_files[fname] = str(last_err or "download failed")
            continue

        dest_file = dest_dir / fname
        _write_json_atomic(dest_file, payload)
        digest = hashlib.sha256(
            json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
        ).hexdigest()[:12]
        updated_files.append(fname)
        file_hashes[fname] = digest
        source_urls[fname] = used_url

    if not updated_files:
        err_preview = "; ".join(f"{k}: {v}" for k, v in list(failed_files.items())[:3])
        raise RuntimeError(f"All static catalog downloads failed ({err_preview})")

    if target_dir is None:
        reload_static_catalog_caches(updated_files)

    result = {
        "updated_files": updated_files,
        "failed_files": failed_files,
        "updated_count": len(updated_files),
        "total_count": len(target_files),
        "hashes": file_hashes,
        "source_urls": source_urls,
    }
    if versions_path is not None or target_dir is None:
        record_data_version(
            "static_catalogs",
            meta={"updated_count": len(updated_files), "hashes": file_hashes},
            path=versions_path,
        )
    return result

PLAYER_BUILDS_REMOTE_URLS: Tuple[str, ...] = (
    "https://fastly.jsdelivr.net/gh/YJGame/Riven-Lens@main/data/Build/companion_and_frame_templates.json",
    "https://cdn.jsdelivr.net/gh/YJGame/Riven-Lens@main/data/Build/companion_and_frame_templates.json",
    "https://raw.githubusercontent.com/YJGame/Riven-Lens/main/data/Build/companion_and_frame_templates.json",
)


def sync_player_builds_from_remote(
    *,
    target_dir: Optional[Path] = None,
    timeout: int = HTTP_TIMEOUT_SEC,
    fetcher: Optional[Callable[[str, int], Any]] = None,
) -> Dict[str, Any]:
    """Fetch latest community fixed builds JSON via jsDelivr/GitHub CDN and atomically save to `data/Build/`."""
    fetch_fn = fetcher or (lambda url, to: _fetch_json(url, timeout=to))
    last_err: Optional[Exception] = None
    payload: Optional[Dict[str, Any]] = None
    used_url = ""

    for url in PLAYER_BUILDS_REMOTE_URLS:
        try:
            raw = fetch_fn(url, int(timeout))
            if (
                isinstance(raw, dict)
                and isinstance(raw.get("frame_templates"), list)
                and len(raw["frame_templates"]) > 0
            ):
                payload = raw
                used_url = url
                break
            last_err = ValueError("Invalid player builds payload: missing non-empty frame_templates")
        except Exception as exc:
            last_err = exc

    if payload is None:
        raise RuntimeError(f"Failed to fetch player builds from all mirrors: {last_err}")

    dest_dir = Path(target_dir) if target_dir is not None else (get_data_dir() / "Build")
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest_file = dest_dir / "companion_and_frame_templates.json"
    _write_json_atomic(dest_file, payload)

    # Zero-restart reload of in-memory repository when updating the live runtime directory
    if target_dir is None:
        try:
            from src.player_builds_dialog import PlayerBuildRepository

            PlayerBuildRepository.instance().reload()
        except Exception:
            pass

    return {
        "frame_count": len(payload.get("frame_templates") or []),
        "companion_count": len(payload.get("companion_templates") or []),
        "weapon_count": len(payload.get("weapon_templates") or []),
        "source_url": used_url,
        "path": str(dest_file),
    }
_VERSIONS_LOCK = threading.Lock()


def get_data_versions_path(path: Optional[Path] = None) -> Path:
    return Path(path) if path is not None else (get_data_dir() / DATA_VERSIONS_FILENAME)


def load_data_versions(path: Optional[Path] = None) -> Dict[str, Any]:
    """Load persisted per-module last-updated timestamps from `data/data_versions.json`."""
    target = get_data_versions_path(path)
    with _VERSIONS_LOCK:
        if not target.is_file():
            return {"schema_version": 1, "modules": {}}
        try:
            raw = json.loads(target.read_text(encoding="utf-8"))
            if isinstance(raw, dict) and isinstance(raw.get("modules"), dict):
                return raw
        except Exception:
            pass
        return {"schema_version": 1, "modules": {}}


def record_data_version(
    module: str,
    *,
    timestamp: Optional[float] = None,
    meta: Optional[Dict[str, Any]] = None,
    path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Atomically record a module's last hot-update timestamp into `data/data_versions.json`."""
    mod_key = str(module or "").strip().lower()
    if not mod_key:
        return load_data_versions(path)
    ts = float(timestamp if timestamp is not None else time.time())
    iso = datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()
    target = get_data_versions_path(path)
    with _VERSIONS_LOCK:
        data: Dict[str, Any] = {"schema_version": 1, "modules": {}}
        if target.is_file():
            try:
                raw = json.loads(target.read_text(encoding="utf-8"))
                if isinstance(raw, dict) and isinstance(raw.get("modules"), dict):
                    data = raw
            except Exception:
                pass
        entry: Dict[str, Any] = {
            "updated_at": round(ts, 1),
            "updated_at_iso": iso,
        }
        if isinstance(meta, dict):
            entry.update(meta)
        data.setdefault("modules", {})[mod_key] = entry
        data["updated_at"] = round(ts, 1)
        _write_json_atomic(target, data)
        return data


def format_last_updated_tooltip(
    modules: Sequence[str],
    *,
    lang: str = "zh_CN",
    path: Optional[Path] = None,
) -> str:
    """Return a concise localized tooltip like `上次更新：2026-12-13 18:30` for the given modules."""
    is_zh = lang in ("zh_CN", "zh_TW")
    versions = load_data_versions(path).get("modules") or {}
    latest_ts = 0.0
    for m in modules:
        rec = versions.get(str(m or "").strip().lower())
        if isinstance(rec, dict):
            try:
                ts = float(rec.get("updated_at") or 0.0)
                if ts > latest_ts:
                    latest_ts = ts
            except (TypeError, ValueError):
                pass
    if latest_ts <= 0:
        return (
            "点击在线热更新最新数据（无需重启）\n上次更新：尚未手动更新"
            if is_zh
            else "Hot-update latest game data without restarting\nLast updated: Never"
        )
    local_str = datetime.fromtimestamp(latest_ts).strftime("%Y-%m-%d %H:%M")
    return (
        f"点击在线热更新最新数据（无需重启）\n上次更新：{local_str}"
        if is_zh
        else f"Hot-update latest game data without restarting\nLast updated: {local_str}"
    )


def sync_wm_items_dict(
    *,
    output_path: Optional[Path] = None,
    timeout: int = HTTP_TIMEOUT_SEC,
    fetcher: Optional[Callable[[str, Optional[Dict[str, str]], int], Any]] = None,
) -> Dict[str, Any]:
    """Fetch Warframe.market v2 items catalog (EN + zh-hans) and write `wm_items_dict.json` atomically."""
    get_fn = fetcher or _fetch_json
    en_payload = get_fn(WFM_V2_ITEMS_URL, {"Language": "en", "Platform": "pc"}, timeout)
    en_items = en_payload.get("data", []) if isinstance(en_payload, dict) else []
    if not isinstance(en_items, list) or not en_items:
        raise RuntimeError("Warframe.market v2/items returned empty data")

    zh_by_slug: Dict[str, str] = {}
    try:
        zh_payload = get_fn(WFM_V2_ITEMS_URL, {"Language": "zh-hans", "Platform": "pc"}, timeout)
        for it in (zh_payload.get("data", []) if isinstance(zh_payload, dict) else []):
            if not isinstance(it, dict):
                continue
            slug = str(it.get("slug") or "").strip().lower()
            i18n = it.get("i18n") or {}
            zh_n = str(((i18n.get("zh-hans") or {}).get("name") or "")).strip()
            if slug and zh_n:
                zh_by_slug[slug] = zh_n
    except Exception:
        pass

    rows: List[List[Any]] = []
    for it in en_items:
        if not isinstance(it, dict):
            continue
        item_id = str(it.get("id") or "").strip()
        slug = str(it.get("slug") or "").strip().lower()
        i18n = it.get("i18n") or {}
        en_name = str(((i18n.get("en") or {}).get("name") or "")).strip()
        zh_name = str(((i18n.get("zh-hans") or {}).get("name") or "")).strip() or zh_by_slug.get(slug, "")
        if not slug or not en_name:
            continue
        mr_raw = it.get("maxRank")
        max_rank = int(mr_raw) if isinstance(mr_raw, (int, float)) and not isinstance(mr_raw, bool) and int(mr_raw) > 0 else None
        thumb = extract_wm_item_thumb(it)
        tags = it.get("tags") if isinstance(it.get("tags"), list) else []
        icon_cat = resolve_icon_category(tags, item_name=en_name, mod_rank=max_rank)
        rows.append([item_id, slug, en_name, zh_name, max_rank, thumb, icon_cat])

    if not rows:
        raise RuntimeError("No valid items parsed from Warframe.market v2/items")

    now_ts = time.time()
    target = Path(output_path) if output_path is not None else (get_data_dir() / "wm_items_dict.json")
    payload = {
        "schema_version": 2,
        "updated_at": round(now_ts, 1),
        "updated_at_iso": datetime.fromtimestamp(now_ts, tz=timezone.utc).isoformat(),
        "item_count": len(rows),
        "items": rows,
    }
    _write_json_atomic(target, payload)
    return {"status": "updated", "item_count": len(rows), "path": str(target)}


try:
    from PyQt6.QtCore import QObject as _QtObject, QThread as _QtThread, pyqtSignal as _pyqtSignal
    _HAS_PYQT_HOT = True
except Exception:  # pragma: no cover
    _QtObject = object  # type: ignore[assignment,misc]
    _QtThread = None  # type: ignore[assignment]
    _pyqtSignal = None  # type: ignore[assignment]
    _HAS_PYQT_HOT = False


class _HotUpdateWorker(_QtThread if _HAS_PYQT_HOT else object):  # type: ignore[misc]
    """Background QThread running `HotDataManager.hot_update_databases` safely."""

    if _HAS_PYQT_HOT:
        done_signal = _pyqtSignal(dict)

    def __init__(
        self,
        manager: "HotDataManager",
        modules: Sequence[str],
        *,
        force: bool = True,
        parent: Optional[Any] = None,
    ) -> None:
        if _HAS_PYQT_HOT:
            super().__init__(parent)
        self._manager = manager
        self._modules = list(modules)
        self._force = bool(force)

    def run(self) -> None:  # noqa: N802
        res = self._manager.hot_update_databases(self._modules, force=self._force)
        if _HAS_PYQT_HOT:
            self.done_signal.emit(res)


class HotDataManager(_QtObject):  # type: ignore[misc]
    """Global singleton coordinating hot-plug database updates, concurrency locks, and zero-restart reload signals."""

    if _HAS_PYQT_HOT:
        data_hot_reloaded = _pyqtSignal(list)       # updated_modules: list[str]
        hot_update_finished = _pyqtSignal(dict)     # full result dict
        hot_update_state_changed = _pyqtSignal(bool, list)  # (is_running, target_modules)

    _instance: Optional["HotDataManager"] = None
    _instance_lock = threading.Lock()

    def __init__(self, *, versions_path: Optional[Path] = None) -> None:
        if _HAS_PYQT_HOT:
            super().__init__()
        self._versions_path = Path(versions_path) if versions_path is not None else None
        self._update_lock = threading.Lock()
        self._is_updating: bool = False
        self._active_worker: Optional[Any] = None
        self._retainer: Optional[Any] = None
        if _HAS_PYQT_HOT:
            try:
                from src.ocr_worker import QThreadRetainer

                self._retainer = QThreadRetainer()
            except Exception:
                self._retainer = None

    @classmethod
    def instance(cls) -> "HotDataManager":
        with cls._instance_lock:
            if cls._instance is not None and _HAS_PYQT_HOT:
                try:
                    from PyQt6 import sip
                    if sip.isdeleted(cls._instance):
                        cls._instance = None
                except Exception:
                    pass
            if cls._instance is None:
                cls._instance = cls()
            return cls._instance

    def is_updating(self) -> bool:
        return bool(self._is_updating) or self._update_lock.locked()

    def _emit_reloaded(self, updated_modules: List[str]) -> None:
        if updated_modules and any(m in updated_modules for m in ("mods", "builds", "weapons", "static_catalogs")):
            try:
                from src.build_optimizer import reload_optimizer_catalog

                reload_optimizer_catalog()
            except Exception:
                pass
        if updated_modules and "static_catalogs" in updated_modules:
            reload_static_catalog_caches()
        if _HAS_PYQT_HOT and updated_modules:
            try:
                self.data_hot_reloaded.emit(list(updated_modules))
            except RuntimeError:
                pass

    def _emit_state(self, running: bool, modules: List[str]) -> None:
        if _HAS_PYQT_HOT:
            try:
                self.hot_update_state_changed.emit(bool(running), list(modules))
            except RuntimeError:
                pass

    def notify_external_reload(self, modules: Sequence[str]) -> None:
        """Broadcast a hot-reload signal after an external updater (e.g. Settings DataSyncWorker) writes files."""
        mods = [str(m or "").strip().lower() for m in modules if str(m or "").strip()]
        if not mods:
            return
        now = time.time()
        for m in mods:
            try:
                record_data_version(m, timestamp=now, path=self._versions_path)
            except Exception:
                pass
        self._emit_reloaded(mods)

    def hot_update_databases(
        self,
        modules: Optional[Sequence[str]] = None,
        *,
        force: bool = True,
        versions_path: Optional[Path] = None,
        module_handlers: Optional[Dict[str, Callable[[], Dict[str, Any]]]] = None,
    ) -> Dict[str, Any]:
        """Run hot-plug updates for requested modules (`mods` / `relics` / `market` / `riven`) with concurrency guard."""
        target_mods = [
            str(m or "").strip().lower()
            for m in (modules if modules is not None else HOT_UPDATE_ALL_MODULES)
            if str(m or "").strip()
        ]
        if not target_mods:
            target_mods = list(HOT_UPDATE_ALL_MODULES)

        if not self._update_lock.acquire(blocking=False):
            return {
                "status": "busy",
                "updated_modules": [],
                "errors": {"_lock": "update_in_progress"},
                "details": {},
            }

        self._is_updating = True
        self._emit_state(True, target_mods)
        v_path = versions_path if versions_path is not None else self._versions_path
        updated: List[str] = []
        errors: Dict[str, str] = {}
        details: Dict[str, Any] = {}
        prime_synced = False
        try:
            for mod in target_mods:
                try:
                    if module_handlers and mod in module_handlers:
                        res = module_handlers[mod]()
                    elif mod == "market":
                        wm_res = sync_wm_items_dict()
                        from src.trade_helper import LOCAL_ITEM_DICT
                        from src.relic_prices import PRIME_PRICE_STORE
                        from src.wishlist_store import clear_prime_sets_catalog_cache

                        p_res = PRIME_PRICE_STORE.sync_from_network()
                        prime_synced = True
                        LOCAL_ITEM_DICT.reload()
                        clear_prime_sets_catalog_cache()
                        res = {
                            "wm_count": wm_res.get("item_count", 0),
                            "prime_status": p_res.get("status"),
                            "prime_count": p_res.get("item_count", 0),
                        }
                    elif mod == "mods":
                        from src.mod_drop_data import ModDropRepository

                        recs = ModDropRepository.instance().refresh_from_network()
                        res = {"mod_count": len(recs)}
                    elif mod == "gear":
                        from src.gear_drop_data import GearDropRepository

                        recs = GearDropRepository.instance().refresh_from_network()
                        res = {"gear_count": len(recs)}
                    elif mod == "relics":
                        from src.relic_data import RelicRepository
                        from src.relic_prices import PRIME_PRICE_STORE
                        from src.wishlist_store import clear_prime_sets_catalog_cache

                        if not prime_synced:
                            PRIME_PRICE_STORE.sync_from_network()
                            clear_prime_sets_catalog_cache()
                            prime_synced = True
                        recs = RelicRepository.instance().refresh_from_network()
                        res = {"relic_count": len(recs)}
                    elif mod == "builds":
                        from src.build_updater import BuildCatalogRepository

                        res = BuildCatalogRepository.instance().refresh_from_network(
                            versions_path=v_path,
                        )
                    elif mod == "player_builds":
                        res = sync_player_builds_from_remote()
                    elif mod == "static_catalogs":
                        res = sync_static_catalogs_from_remote(versions_path=v_path)
                    elif mod == "riven":
                        res = safe_sync(force=force)
                        if res.get("status") == "failed":
                            raise RuntimeError(str(res.get("error") or "riven sync failed"))
                    else:
                        continue

                    details[mod] = res if isinstance(res, dict) else {"result": res}
                    record_data_version(mod, meta=details[mod], path=v_path)
                    updated.append(mod)
                except Exception as exc:
                    errors[mod] = str(exc)

            status = "ok" if (updated and not errors) else ("partial" if updated else "failed")
            result = {
                "status": status,
                "updated_modules": updated,
                "errors": errors,
                "details": details,
            }
            if updated:
                self._emit_reloaded(updated)
            return result
        finally:
            clear_public_export_session_cache()
            self._is_updating = False
            self._update_lock.release()
            self._emit_state(False, target_mods)

    def start_hot_update(
        self,
        modules: Optional[Sequence[str]] = None,
        *,
        force: bool = True,
        on_done: Optional[Callable[[Dict[str, Any]], None]] = None,
    ) -> bool:
        """Launch `hot_update_databases` in a background `QThread` (returns False if already running)."""
        if not _HAS_PYQT_HOT:
            res = self.hot_update_databases(modules, force=force)
            if on_done is not None:
                on_done(res)
            return res.get("status") != "busy"

        if self.is_updating():
            return False
        if self._retainer is not None and self._retainer.is_running(self._active_worker):
            return False

        target_mods = list(modules) if modules is not None else list(HOT_UPDATE_ALL_MODULES)
        worker = _HotUpdateWorker(self, target_mods, force=force, parent=None)
        self._active_worker = worker
        self._pending_on_done = on_done

        worker.done_signal.connect(self._handle_worker_done)
        if self._retainer is not None:
            self._retainer.track(worker, on_finished=lambda: setattr(self, "_active_worker", None))
        worker.start()
        return True

    def _handle_worker_done(self, res: Dict[str, Any]) -> None:
        on_done = getattr(self, "_pending_on_done", None)
        self._pending_on_done = None
        try:
            self.hot_update_finished.emit(res)
        except RuntimeError:
            pass
        if on_done is not None:
            try:
                on_done(res)
            except Exception:
                pass

    def shutdown(self, timeout_ms: int = 1500) -> None:
        if self._retainer is not None:
            try:
                self._retainer.wait_all(timeout_ms=timeout_ms)
            except Exception:
                pass


def hot_update_databases(
    modules: Optional[Sequence[str]] = None,
    *,
    force: bool = True,
    versions_path: Optional[Path] = None,
    module_handlers: Optional[Dict[str, Callable[[], Dict[str, Any]]]] = None,
) -> Dict[str, Any]:
    """Module-level convenience wrapper for `HotDataManager.instance().hot_update_databases(...)`."""
    return HotDataManager.instance().hot_update_databases(
        modules,
        force=force,
        versions_path=versions_path,
        module_handlers=module_handlers,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="同步最新 Warframe 武器裂罅倾向性与词条官方 JSON 数据")
    parser.add_argument("--force", action="store_true", help="忽略 7 天缓存有效期，强制立即更新")
    parser.add_argument("--max-age-days", type=int, default=DEFAULT_MAX_AGE_DAYS, help="缓存过期天数（默认 7 天）")
    args = parser.parse_args()

    result = safe_sync(force=args.force, max_age_days=args.max_age_days)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
