"""Hot-updatable Normal Steel Path Build Catalog (`builds_sp_cache.json`) for 裂罅透镜 (Riven Lens).

Features:
  - Runtime-first loading: `data/builds_sp_cache.json` -> fallback `_internal/data/builds_sp_default.json`.
  - Atomic JSON persistence via `src/io_utils.atomic_write_json` + timestamp recording in `data/data_versions.json`.
  - Post-fetch validation against local `optimizer_catalog.json` and `browse.wf` `ExportUpgrades.json` +
    `dict.en.json` / `dict.zh.json` (checks Mod existence, weapon-class slot compatibility, and mutual-exclusion groups).
  - Patch comparison (`patch_outdated=True` when catalog `game_patch` lags behind local game patch).
  - Zero-restart in-place `reload()`, wired into `HotDataManager` (`data_hot_reloaded` signal).
"""

from __future__ import annotations

import json
import re
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

from src.data_updater import get_data_dir, record_data_version, resolve_data_file
from src.io_utils import atomic_write_json, http_get_json

BUILDS_SP_CACHE_FILENAME = "builds_sp_cache.json"
BUILDS_SP_DEFAULT_FILENAME = "builds_sp_default.json"
CURRENT_LOCAL_GAME_PATCH = "38.5"

BUILD_TIER_STARTER = "starter"
BUILD_TIER_SP_READY = "sp_ready"
VALID_BUILD_TIERS: Tuple[str, ...] = (BUILD_TIER_STARTER, BUILD_TIER_SP_READY)

WEAPON_PROFILE_CRIT = "crit"
WEAPON_PROFILE_STATUS = "status"
WEAPON_PROFILE_RAPID_FIRE = "rapid_fire"
WEAPON_PROFILE_AOE = "aoe"
WEAPON_PROFILE_MELEE_LIGHT = "melee_light"
WEAPON_PROFILE_MELEE_HEAVY = "melee_heavy"
VALID_WEAPON_PROFILES: Tuple[str, ...] = (
    WEAPON_PROFILE_CRIT,
    WEAPON_PROFILE_STATUS,
    WEAPON_PROFILE_RAPID_FIRE,
    WEAPON_PROFILE_AOE,
    WEAPON_PROFILE_MELEE_LIGHT,
    WEAPON_PROFILE_MELEE_HEAVY,
)

# Ordered China-friendly CDN -> GitHub raw fallback endpoints for community/official SP build catalog
DEFAULT_REMOTE_BUILDS_URLS: Tuple[str, ...] = (
    "https://fastly.jsdelivr.net/gh/YJGame/Riven-Lens@main/data/builds_sp_default.json",
    "https://cdn.jsdelivr.net/gh/YJGame/Riven-Lens@main/data/builds_sp_default.json",
    "https://raw.githubusercontent.com/YJGame/Riven-Lens/main/data/builds_sp_default.json",
)

# Mutual-exclusion groups (kept aligned with `data/optimizer_catalog.json`)
_COMPAT_EXPORT_TYPE_MAP: Dict[str, Set[str]] = {
    "rifle": {"primary", "rifle", "sniper", "bow", "assault rifle"},
    "shotgun": {"primary", "shotgun"},
    "pistol": {"secondary", "pistol"},
    "melee": {"melee", "stance"},
    "archgun": {"arch-gun", "archgun", "primary"},
}

# Same-multiplier base-damage exclusivity per weapon class (no CO + Pressure Point, etc.)
_BASE_DAMAGE_GROUPS: Dict[str, Set[str]] = {
    "melee": {"condition_overload", "pressure_point", "primed_pressure_point", "sacrificial_pressure"},
    "rifle": {"serration", "amalgam_serration", "spectral_serration", "galvanized_aptitude", "heavy_caliber"},
    "shotgun": {"point_blank", "primed_point_blank", "galvanized_savvy"},
    "pistol": {"hornet_strike", "galvanized_shot"},
}


def _norm_key(text: str) -> str:
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", str(text or "").strip().lower())


def _parse_patch_tuple(patch_str: str) -> Tuple[int, ...]:
    nums = [int(x) for x in re.findall(r"\d+", str(patch_str or ""))]
    return tuple(nums) if nums else (0,)


def is_patch_outdated(
    catalog_patch: str,
    local_patch: str = CURRENT_LOCAL_GAME_PATCH,
) -> bool:
    """Return True if `catalog_patch` is strictly older than `local_patch` (or empty)."""
    c_str = str(catalog_patch or "").strip()
    l_str = str(local_patch or "").strip()
    if not c_str:
        return True
    if not l_str:
        return False
    c_tup = _parse_patch_tuple(c_str)
    l_tup = _parse_patch_tuple(l_str)
    max_len = max(len(c_tup), len(l_tup))
    c_pad = c_tup + (0,) * (max_len - len(c_tup))
    l_pad = l_tup + (0,) * (max_len - len(l_tup))
    return c_pad < l_pad


def _load_local_optimizer_mod_index() -> Tuple[Dict[str, Dict[str, Dict[str, Any]]], Dict[str, Set[str]]]:
    """Load `(class -> {mod_id -> mod_dict}, class -> {arcane_id})` from `optimizer_catalog.json`."""
    path = resolve_data_file("optimizer_catalog.json")
    if path is None or not path.is_file():
        return {}, {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}, {}
    mod_idx: Dict[str, Dict[str, Dict[str, Any]]] = {}
    for cls, mods in (raw.get("mods") or {}).items():
        cls_k = str(cls or "").strip().lower()
        mod_idx[cls_k] = {}
        if isinstance(mods, list):
            for m in mods:
                if isinstance(m, dict) and m.get("id"):
                    mod_idx[cls_k][str(m["id"]).strip()] = m
    arc_idx: Dict[str, Set[str]] = {}
    for cls, arcs in (raw.get("arcanes") or {}).items():
        cls_k = str(cls or "").strip().lower()
        arc_idx[cls_k] = {
            str(a.get("id") or "").strip()
            for a in (arcs if isinstance(arcs, list) else [])
            if isinstance(a, dict) and a.get("id")
        }
    return mod_idx, arc_idx


def _build_export_upgrades_index(
    export_upgrades: Optional[Any],
    dict_en: Optional[Dict[str, str]] = None,
    dict_zh: Optional[Dict[str, str]] = None,
) -> Dict[str, Set[str]]:
    """Build `{normalized_mod_name -> set_of_compat_types}` from `ExportUpgrades.json` + `dict.en/zh.json`."""
    if not export_upgrades:
        return {}
    entries: List[Dict[str, Any]] = []
    if isinstance(export_upgrades, dict):
        for val in export_upgrades.values():
            if isinstance(val, dict):
                entries.append(val)
            elif isinstance(val, list):
                entries.extend(x for x in val if isinstance(x, dict))
    elif isinstance(export_upgrades, list):
        entries = [x for x in export_upgrades if isinstance(x, dict)]

    d_en = dict_en if isinstance(dict_en, dict) else {}
    d_zh = dict_zh if isinstance(dict_zh, dict) else {}
    idx: Dict[str, Set[str]] = {}
    for item in entries:
        raw_name = str(item.get("name") or "").strip()
        if not raw_name:
            continue
        en_name = str(d_en.get(raw_name) or raw_name).strip()
        zh_name = str(d_zh.get(raw_name) or "").strip()
        compat = str(item.get("compatName") or item.get("type") or "").strip().lower()
        compat_set = {compat} if compat else set()
        for nm in (en_name, zh_name):
            nk = _norm_key(nm)
            if nk:
                idx.setdefault(nk, set()).update(compat_set)
    return idx


def validate_and_clean_builds_payload(
    payload: Dict[str, Any],
    *,
    export_upgrades: Optional[Any] = None,
    dict_en: Optional[Dict[str, str]] = None,
    dict_zh: Optional[Dict[str, str]] = None,
    mod_index: Optional[Dict[str, Dict[str, Dict[str, Any]]]] = None,
    arcane_index: Optional[Dict[str, Set[str]]] = None,
) -> Tuple[Dict[str, Any], Dict[str, int]]:
    """Validate & sanitize a builds payload: drop nonexistent, wrong-slot, or mutually-exclusive Mods.

    Returns `(cleaned_payload, stats)` where `stats` contains:
    `removed_invalid`, `removed_mismatched`, `removed_conflicts`, `weapons_kept`.
    """
    if not isinstance(payload, dict):
        raise ValueError("builds payload must be a JSON object")

    local_mods, local_arcs = (
        (mod_index, arcane_index or {})
        if mod_index is not None
        else _load_local_optimizer_mod_index()
    )
    export_idx = _build_export_upgrades_index(export_upgrades, dict_en, dict_zh)

    # Flatten all known local mod IDs across classes for distinguishing "nonexistent" vs "wrong weapon slot"
    all_local_mod_ids: Set[str] = set()
    for cls_map in local_mods.values():
        all_local_mod_ids.update(cls_map.keys())

    stats = {
        "removed_invalid": 0,
        "removed_mismatched": 0,
        "removed_conflicts": 0,
        "weapons_kept": 0,
    }

    cleaned_weapons: Dict[str, Dict[str, Any]] = {}
    raw_weapons = payload.get("weapons") or {}
    if isinstance(raw_weapons, dict):
        for en_name, w_obj in raw_weapons.items():
            if not isinstance(en_name, str) or not en_name.strip() or not isinstance(w_obj, dict):
                continue
            w_cls = str(w_obj.get("weapon_class") or "rifle").strip().lower()
            profile = str(w_obj.get("profile") or WEAPON_PROFILE_CRIT).strip().lower()
            if profile not in VALID_WEAPON_PROFILES:
                profile = WEAPON_PROFILE_CRIT
            cls_mods = local_mods.get(w_cls, {})
            cls_arcs = local_arcs.get(w_cls, set())
            allowed_export_compat = _COMPAT_EXPORT_TYPE_MAP.get(w_cls, {w_cls})

            raw_builds = w_obj.get("builds") or {}
            cleaned_builds: Dict[str, Dict[str, Any]] = {}
            if isinstance(raw_builds, dict):
                for tier in VALID_BUILD_TIERS:
                    b_obj = raw_builds.get(tier)
                    if not isinstance(b_obj, dict):
                        continue
                    seen_ids: Set[str] = set()
                    seen_groups: Set[str] = set()
                    clean_mod_ids: List[str] = []

                    for raw_mid in (b_obj.get("mods") or []):
                        mid = str(raw_mid or "").strip()
                        if not mid or mid in seen_ids:
                            continue

                        mod_meta = cls_mods.get(mid)
                        if mod_meta is None:
                            if mid in all_local_mod_ids:
                                # Exists in another weapon class -> slot mismatch
                                stats["removed_mismatched"] += 1
                            else:
                                stats["removed_invalid"] += 1
                            continue

                        # Cross-check against ExportUpgrades.json if provided
                        if export_idx:
                            en_k = _norm_key(str(mod_meta.get("name_en") or mid))
                            zh_k = _norm_key(str(mod_meta.get("name_zh") or ""))
                            compat_found = export_idx.get(en_k) or (export_idx.get(zh_k) if zh_k else None)
                            if compat_found is None:
                                stats["removed_invalid"] += 1
                                continue
                            if compat_found and not any(
                                any(tok in c for tok in allowed_export_compat)
                                for c in compat_found
                            ):
                                stats["removed_mismatched"] += 1
                                continue

                        # Enforce mutual-exclusion group & single base-damage uniqueness
                        excl = str(mod_meta.get("exclusive_group") or "").strip().lower()
                        if excl:
                            if excl in seen_groups:
                                stats["removed_conflicts"] += 1
                                continue
                            seen_groups.add(excl)
                        base_grp = _BASE_DAMAGE_GROUPS.get(w_cls)
                        if base_grp and mid in base_grp:
                            if "__base_damage__" in seen_groups:
                                stats["removed_conflicts"] += 1
                                continue
                            seen_groups.add("__base_damage__")

                        seen_ids.add(mid)
                        clean_mod_ids.append(mid)
                        if len(clean_mod_ids) >= 8:
                            break

                    arc_id = b_obj.get("arcane")
                    if tier == BUILD_TIER_STARTER:
                        # Hard constraint: starter builds never require high-tier arcanes
                        clean_arc = None
                    elif isinstance(arc_id, str) and arc_id.strip():
                        cand_arc = arc_id.strip()
                        clean_arc = cand_arc if (not cls_arcs or cand_arc in cls_arcs) else None
                    else:
                        clean_arc = None

                    riven_rep = str(b_obj.get("riven_replace_slot") or "").strip()
                    if riven_rep and riven_rep not in clean_mod_ids:
                        riven_rep = clean_mod_ids[-1] if clean_mod_ids else ""

                    cleaned_builds[tier] = {
                        "forma_range": str(
                            b_obj.get("forma_range")
                            or ("0-1" if tier == BUILD_TIER_STARTER else "1-3")
                        ).strip(),
                        "mods": clean_mod_ids,
                        "arcane": clean_arc,
                        "riven_replace_slot": riven_rep,
                        "notes_zh": str(b_obj.get("notes_zh") or "").strip(),
                        "notes_en": str(b_obj.get("notes_en") or "").strip(),
                    }

            if cleaned_builds:
                cleaned_weapons[en_name.strip()] = {
                    "zh_name": str(w_obj.get("zh_name") or en_name).strip(),
                    "weapon_class": w_cls,
                    "profile": profile,
                    "builds": cleaned_builds,
                }
                stats["weapons_kept"] += 1

    # Sanitize substitute map (keep only valid mod IDs when local catalog is available)
    raw_subs = payload.get("substitutes") or {}
    cleaned_subs: Dict[str, List[str]] = {}
    if isinstance(raw_subs, dict):
        for k, vals in raw_subs.items():
            ks = str(k or "").strip()
            if not ks or not isinstance(vals, list):
                continue
            v_list = [
                str(v).strip()
                for v in vals
                if str(v or "").strip() and (not all_local_mod_ids or str(v).strip() in all_local_mod_ids)
            ]
            if v_list:
                cleaned_subs[ks] = v_list

    cleaned_payload: Dict[str, Any] = {
        "schema_version": int(payload.get("schema_version") or 1),
        "game_patch": str(payload.get("game_patch") or "").strip() or CURRENT_LOCAL_GAME_PATCH,
        "updated_at": str(payload.get("updated_at") or datetime.now(timezone.utc).isoformat()).strip(),
        "source": str(payload.get("source") or "remote").strip(),
        "substitutes": cleaned_subs,
        "weapons": cleaned_weapons,
    }
    return cleaned_payload, stats


class BuildCatalogRepository:
    """Thread-safe singleton managing Normal Steel Path build presets & substitute chains."""

    _instance: Optional["BuildCatalogRepository"] = None
    _instance_lock = threading.Lock()

    def __init__(
        self,
        cache_path: Optional[Path] = None,
        default_path: Optional[Path] = None,
        local_game_patch: str = CURRENT_LOCAL_GAME_PATCH,
    ) -> None:
        self._lock = threading.RLock()
        self._cache_path = Path(cache_path) if cache_path is not None else (get_data_dir() / BUILDS_SP_CACHE_FILENAME)
        self._default_path = Path(default_path) if default_path is not None else None
        self._local_game_patch = str(local_game_patch or CURRENT_LOCAL_GAME_PATCH).strip()
        self._payload: Dict[str, Any] = {}
        self._by_norm: Dict[str, str] = {}
        self._loaded = False
        self._loaded_from: str = ""

    @classmethod
    def instance(cls) -> "BuildCatalogRepository":
        with cls._instance_lock:
            if cls._instance is None:
                cls._instance = cls()
            return cls._instance

    def _rebuild_index_locked(self) -> None:
        self._by_norm.clear()
        weapons = self._payload.get("weapons") or {}
        if isinstance(weapons, dict):
            for en_name, w_obj in weapons.items():
                if not isinstance(w_obj, dict):
                    continue
                nk_en = _norm_key(en_name)
                if nk_en:
                    self._by_norm[nk_en] = en_name
                zh = str(w_obj.get("zh_name") or "").strip()
                nk_zh = _norm_key(zh)
                if nk_zh:
                    self._by_norm[nk_zh] = en_name

    def load_cache(self) -> bool:
        """Load runtime `data/builds_sp_cache.json`, falling back to built-in `builds_sp_default.json`."""
        with self._lock:
            candidates: List[Tuple[str, Optional[Path]]] = [
                ("runtime_cache", self._cache_path),
                (
                    "builtin_default",
                    self._default_path
                    if self._default_path is not None
                    else resolve_data_file(BUILDS_SP_DEFAULT_FILENAME),
                ),
            ]
            for tag, path in candidates:
                if path is None or not path.is_file():
                    continue
                try:
                    raw = json.loads(path.read_text(encoding="utf-8"))
                    if isinstance(raw, dict) and isinstance(raw.get("weapons"), dict):
                        self._payload = raw
                        self._loaded = True
                        self._loaded_from = tag
                        self._rebuild_index_locked()
                        return True
                except Exception:
                    continue
            self._payload = {
                "schema_version": 1,
                "game_patch": self._local_game_patch,
                "updated_at": "",
                "source": "empty",
                "substitutes": {},
                "weapons": {},
            }
            self._loaded = True
            self._loaded_from = "empty"
            self._rebuild_index_locked()
            return False

    def reload(self) -> bool:
        """Zero-restart in-place reload from disk."""
        with self._lock:
            self._loaded = False
            return self.load_cache()

    def _ensure_loaded_locked(self) -> None:
        if not self._loaded:
            self.load_cache()

    def get_status_info(self, *, local_game_patch: Optional[str] = None) -> Dict[str, Any]:
        with self._lock:
            self._ensure_loaded_locked()
            game_patch = str(self._payload.get("game_patch") or "").strip()
            ref_patch = str(local_game_patch or self._local_game_patch).strip()
            return {
                "schema_version": int(self._payload.get("schema_version") or 1),
                "game_patch": game_patch,
                "local_game_patch": ref_patch,
                "patch_outdated": is_patch_outdated(game_patch, ref_patch),
                "updated_at": str(self._payload.get("updated_at") or "").strip(),
                "source": str(self._payload.get("source") or "").strip(),
                "loaded_from": self._loaded_from,
                "weapon_count": len(self._payload.get("weapons") or {}),
            }

    def get_weapon_entry(self, weapon_name_en: str = "", weapon_name_zh: str = "") -> Optional[Dict[str, Any]]:
        with self._lock:
            self._ensure_loaded_locked()
            weapons = self._payload.get("weapons") or {}
            for cand in (weapon_name_en, weapon_name_zh):
                nk = _norm_key(cand)
                if nk and nk in self._by_norm:
                    key = self._by_norm[nk]
                    entry = weapons.get(key)
                    if isinstance(entry, dict):
                        out = dict(entry)
                        out["en_name"] = key
                        return out
            return None

    def get_weapon_preset(
        self,
        weapon_name_en: str = "",
        weapon_name_zh: str = "",
        *,
        tier: str = BUILD_TIER_SP_READY,
    ) -> Optional[Dict[str, Any]]:
        entry = self.get_weapon_entry(weapon_name_en, weapon_name_zh)
        if not entry:
            return None
        t_key = tier if tier in VALID_BUILD_TIERS else BUILD_TIER_SP_READY
        builds = entry.get("builds") or {}
        preset = builds.get(t_key)
        if isinstance(preset, dict):
            out = dict(preset)
            out["profile"] = entry.get("profile", "")
            out["weapon_class"] = entry.get("weapon_class", "")
            out["en_name"] = entry.get("en_name", "")
            out["zh_name"] = entry.get("zh_name", "")
            return out
        return None

    def get_substitute_chain(self, mod_id: str) -> List[str]:
        with self._lock:
            self._ensure_loaded_locked()
            subs = self._payload.get("substitutes") or {}
            chain = subs.get(str(mod_id or "").strip())
            return [str(x).strip() for x in chain if str(x or "").strip()] if isinstance(chain, list) else []

    def get_all_substitutes(self) -> Dict[str, List[str]]:
        with self._lock:
            self._ensure_loaded_locked()
            subs = self._payload.get("substitutes") or {}
            return {
                str(k): [str(v) for v in vs if str(v or "").strip()]
                for k, vs in subs.items()
                if isinstance(vs, list)
            }

    def refresh_from_network(
        self,
        *,
        urls: Sequence[str] = DEFAULT_REMOTE_BUILDS_URLS,
        timeout: float = 15.0,
        fetcher: Optional[Callable[[str, float], Any]] = None,
        export_upgrades: Optional[Any] = None,
        dict_en: Optional[Dict[str, str]] = None,
        dict_zh: Optional[Dict[str, str]] = None,
        versions_path: Optional[Path] = None,
        local_game_patch: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Fetch latest SP build catalog, validate against ExportUpgrades + local catalog, write atomically & reload."""
        fetch_fn = fetcher or (lambda u, t: http_get_json(u, timeout=t, retries=2))
        raw_payload: Optional[Dict[str, Any]] = None
        last_err: Optional[Exception] = None
        used_url = ""

        for url in urls:
            try:
                data = fetch_fn(url, timeout)
                if isinstance(data, dict) and isinstance(data.get("weapons"), dict):
                    raw_payload = data
                    used_url = url
                    break
            except Exception as exc:
                last_err = exc

        if raw_payload is None:
            raise RuntimeError(f"Failed to fetch builds catalog: {last_err or 'empty payload'}")

        # Optionally fetch ExportUpgrades + dict.en/dict.zh via shared PublicExportClient if not injected
        exp_up = export_upgrades
        d_en = dict_en
        d_zh = dict_zh
        if exp_up is None and fetcher is None:
            try:
                from src.public_export_client import PublicExportClient

                client = PublicExportClient.instance()
                exp_up = client.get_table_safe("ExportUpgrades.json", timeout=timeout)
                d_en = client.get_table_safe("dict.en.json", timeout=timeout)
                d_zh = client.get_table_safe("dict.zh.json", timeout=timeout)
            except Exception:
                exp_up = None

        cleaned, val_stats = validate_and_clean_builds_payload(
            raw_payload,
            export_upgrades=exp_up,
            dict_en=d_en,
            dict_zh=d_zh,
        )
        cleaned["updated_at"] = datetime.now(timezone.utc).isoformat()
        if not cleaned.get("source") or cleaned.get("source") == "builtin_default":
            cleaned["source"] = used_url or "remote"

        atomic_write_json(self._cache_path, cleaned, compact=False)
        ref_patch = str(local_game_patch or self._local_game_patch).strip()
        outdated = is_patch_outdated(cleaned.get("game_patch", ""), ref_patch)

        meta = {
            "weapon_count": val_stats["weapons_kept"],
            "game_patch": cleaned.get("game_patch", ""),
            "patch_outdated": outdated,
            "removed_invalid": val_stats["removed_invalid"],
            "removed_mismatched": val_stats["removed_mismatched"],
            "removed_conflicts": val_stats["removed_conflicts"],
            "updated_ts": time.time(),
        }
        record_data_version("builds", meta=meta, path=versions_path)
        self.reload()
        return {
            "status": "ok",
            "cache_path": str(self._cache_path),
            **meta,
        }
