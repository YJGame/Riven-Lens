"""Shared client for DE official `browse.wf/warframe-public-export-plus/` tables.

Deduplicates downloads and parsing of large official export JSON files
(`dict.en.json`, `dict.zh.json`, `ExportRewards.json`, `ExportSyndicates.json`,
`ExportRegions.json`, `ExportEnemies.json`, `ExportRelics.json`,
`ExportUpgrades.json`, `ExportWarframes.json`, `ExportWeapons.json`,
`ExportRecipes.json`, `ExportVendors.json`, `ExportDojoRecipes.json`)
across `relic_data`, `mod_drop_data`, and `gear_drop_data` within a single
update cycle.

Thread-safe with per-table locking so concurrent callers never duplicate HTTP
requests, and provides explicit `clear_session_cache()` + short TTL auto-expiry
so memory is freed immediately after a hot-update cycle completes.
"""

from __future__ import annotations

import re
import threading
import time
from typing import Any, Callable, Dict, Optional, Tuple

from src.io_utils import http_get_json

BROWSE_WF_EXPORT_BASE = "https://browse.wf/warframe-public-export-plus"
DEFAULT_EXPORT_TIMEOUT_SEC = 25
DEFAULT_SESSION_TTL_SEC = 180.0  # 3 minutes safety net if clear_session_cache() is not called

_TAG_STRIP_RE = re.compile(r"<[^>]+>")
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")


def _dict_key_priority(lang_key: str, zh_val: str) -> int:
    """Rank `/Lotus/Language/...` keys when multiple keys share the same English string."""
    has_cjk = bool(_CJK_RE.search(zh_val))
    low_k = str(lang_key or "").strip().lower()
    if not has_cjk:
        return 1
    if any(
        pref in low_k
        for pref in (
            "/lotus/language/enemies/",
            "/lotus/language/units/",
            "/lotus/language/bosses/",
            "/lotus/language/agents/",
        )
    ):
        return 4
    if any(
        pref in low_k
        for pref in (
            "/lotus/language/items/",
            "/lotus/language/locations/",
            "/lotus/language/syndicates/",
            "/lotus/language/game/",
        )
    ):
        return 3
    return 2


def build_en_to_zh_map(
    dict_en: Optional[Dict[str, str]] = None,
    dict_zh: Optional[Dict[str, str]] = None,
    *,
    export_enemies: Optional[Dict[str, Any]] = None,
    export_regions: Optional[Dict[str, Any]] = None,
    export_syndicates: Optional[Dict[str, Any]] = None,
) -> Dict[str, str]:
    """Build a case-insensitive English -> Simplified Chinese lookup map from `browse.wf` exports.

    Aligns `dict.en.json` and `dict.zh.json` by identical `/Lotus/Language/...` key, prioritizing
    entity keys (`/Lotus/Language/Enemies/`, `/Lotus/Language/Items/`, etc.) on collisions, then
    overlays domain-accurate mappings from `ExportEnemies`, `ExportRegions`, and `ExportSyndicates`.
    """
    en_map = dict_en or {}
    zh_map = dict_zh or {}
    rev: Dict[str, str] = {}
    rev_prio: Dict[str, int] = {}

    # 1. Generic dict.en -> dict.zh reverse index with entity-key priority
    if en_map and zh_map:
        for k, en_val in en_map.items():
            zh_val = zh_map.get(k)
            if not en_val or not zh_val:
                continue
            ek = re.sub(r"\s+", " ", _TAG_STRIP_RE.sub("", str(en_val))).strip().lower()
            zv = re.sub(r"\s+", " ", _TAG_STRIP_RE.sub("", str(zh_val))).strip()
            if not ek or not zv:
                continue
            prio = _dict_key_priority(k, zv)
            if prio > rev_prio.get(ek, 0):
                rev[ek] = zv
                rev_prio[ek] = prio

    # 2. Domain-accurate overlays (Enemies, Regions, Syndicates)
    def _bind_key(lang_key: Any) -> None:
        lk = str(lang_key or "").strip()
        if not lk:
            return
        zv = re.sub(r"\s+", " ", _TAG_STRIP_RE.sub("", str(zh_map.get(lk) or ""))).strip()
        if not zv:
            return
        if lk.startswith("/"):
            rev[lk.lower()] = zv
        ev = re.sub(r"\s+", " ", _TAG_STRIP_RE.sub("", str(en_map.get(lk) or ""))).strip().lower()
        if ev:
            rev[ev] = zv

    if isinstance(export_enemies, dict):
        for bucket_name in ("avatars", "agents"):
            bucket = export_enemies.get(bucket_name)
            if isinstance(bucket, dict):
                for av in bucket.values():
                    if isinstance(av, dict):
                        _bind_key(av.get("name"))
            elif isinstance(bucket, list):
                for av in bucket:
                    if isinstance(av, dict):
                        _bind_key(av.get("name"))

    if isinstance(export_regions, dict):
        for reg in export_regions.values():
            if isinstance(reg, dict):
                _bind_key(reg.get("name"))
                _bind_key(reg.get("systemName"))

    if isinstance(export_syndicates, dict):
        for syn in export_syndicates.values():
            if isinstance(syn, dict):
                _bind_key(syn.get("name"))
                for title in syn.get("titles") or []:
                    if isinstance(title, dict):
                        _bind_key(title.get("name"))

    return rev


class PublicExportClient:
    """Thread-safe shared session cache for `browse.wf/warframe-public-export-plus/` tables."""

    _instance: Optional["PublicExportClient"] = None
    _instance_lock = threading.Lock()

    def __init__(
        self,
        *,
        base_url: str = BROWSE_WF_EXPORT_BASE,
        ttl_sec: float = DEFAULT_SESSION_TTL_SEC,
        default_fetcher: Optional[Callable[[str, int], Any]] = None,
    ) -> None:
        self._base_url = str(base_url or BROWSE_WF_EXPORT_BASE).rstrip("/")
        self._ttl_sec = max(1.0, float(ttl_sec))
        self._default_fetcher = default_fetcher
        self._meta_lock = threading.Lock()
        self._table_locks: Dict[str, threading.Lock] = {}
        self._cache: Dict[Tuple[int, str], Tuple[float, Any]] = {}
        self._en_to_zh_cache: Optional[Tuple[float, Tuple[int, bool, bool, bool], Dict[str, str]]] = None

    @classmethod
    def instance(cls) -> "PublicExportClient":
        with cls._instance_lock:
            if cls._instance is None:
                cls._instance = cls()
            return cls._instance

    @classmethod
    def reset_instance_for_tests(cls) -> None:
        with cls._instance_lock:
            cls._instance = None

    def _get_table_lock(self, key: str) -> threading.Lock:
        with self._meta_lock:
            lk = self._table_locks.get(key)
            if lk is None:
                lk = threading.Lock()
                self._table_locks[key] = lk
            return lk

    def build_url(self, table_name: str) -> str:
        t = str(table_name or "").strip().lstrip("/")
        if t.startswith("http://") or t.startswith("https://"):
            return t
        return f"{self._base_url}/{t}"

    def _normalize_key(self, table_or_url: str) -> Tuple[str, str]:
        s = str(table_or_url or "").strip()
        if s.startswith("http://") or s.startswith("https://"):
            url = s
            prefix = self._base_url + "/"
            key = s[len(prefix):] if s.startswith(prefix) else s
        else:
            key = s.lstrip("/")
            url = f"{self._base_url}/{key}"
        return key, url

    def get_table(
        self,
        table_or_url: str,
        *,
        timeout: int = DEFAULT_EXPORT_TIMEOUT_SEC,
        fetcher: Optional[Callable[[str, int], Any]] = None,
        use_cache: bool = True,
    ) -> Any:
        """Fetch a `browse.wf` JSON table, returning cached payload if still fresh in session."""
        key, url = self._normalize_key(table_or_url)
        scope_id = 0 if fetcher is None else id(fetcher)
        cache_key = (scope_id, key)
        now = time.monotonic()

        if use_cache:
            with self._meta_lock:
                hit = self._cache.get(cache_key)
                if hit is not None and (now - hit[0]) < self._ttl_sec:
                    return hit[1]

        tlock = self._get_table_lock(f"{scope_id}:{key}")
        with tlock:
            now = time.monotonic()
            if use_cache:
                with self._meta_lock:
                    hit = self._cache.get(cache_key)
                    if hit is not None and (now - hit[0]) < self._ttl_sec:
                        return hit[1]

            fn = fetcher or self._default_fetcher
            if fn is not None:
                payload = fn(url, timeout)
            else:
                payload = http_get_json(url, timeout=timeout)

            if use_cache and payload is not None:
                with self._meta_lock:
                    self._cache[cache_key] = (time.monotonic(), payload)
            return payload

    def get_table_safe(
        self,
        table_or_url: str,
        *,
        timeout: int = DEFAULT_EXPORT_TIMEOUT_SEC,
        fetcher: Optional[Callable[[str, int], Any]] = None,
        use_cache: bool = True,
    ) -> Optional[Dict[str, Any]]:
        """Fetch a `browse.wf` dict table, returning `None` on any error."""
        try:
            payload = self.get_table(
                table_or_url,
                timeout=timeout,
                fetcher=fetcher,
                use_cache=use_cache,
            )
            return payload if isinstance(payload, dict) else None
        except Exception:
            return None

    def get_en_to_zh_map(
        self,
        *,
        timeout: int = DEFAULT_EXPORT_TIMEOUT_SEC,
        fetcher: Optional[Callable[[str, int], Any]] = None,
        include_enemies: bool = True,
        include_regions: bool = True,
        include_syndicates: bool = True,
        use_cache: bool = True,
    ) -> Dict[str, str]:
        """Return the aligned English -> Simplified Chinese map, reusing session-cached tables."""
        scope_id = 0 if fetcher is None else id(fetcher)
        flags = (scope_id, bool(include_enemies), bool(include_regions), bool(include_syndicates))
        now = time.monotonic()
        if use_cache:
            with self._meta_lock:
                cached = self._en_to_zh_cache
                if cached is not None and cached[1] == flags and (now - cached[0]) < self._ttl_sec:
                    return cached[2]

        dict_en = self.get_table_safe("dict.en.json", timeout=timeout, fetcher=fetcher, use_cache=use_cache)
        dict_zh = self.get_table_safe("dict.zh.json", timeout=timeout, fetcher=fetcher, use_cache=use_cache)
        enemies = (
            self.get_table_safe("ExportEnemies.json", timeout=timeout, fetcher=fetcher, use_cache=use_cache)
            if include_enemies
            else None
        )
        regions = (
            self.get_table_safe("ExportRegions.json", timeout=timeout, fetcher=fetcher, use_cache=use_cache)
            if include_regions
            else None
        )
        syndicates = (
            self.get_table_safe("ExportSyndicates.json", timeout=timeout, fetcher=fetcher, use_cache=use_cache)
            if include_syndicates
            else None
        )
        mapping = build_en_to_zh_map(
            dict_en,
            dict_zh,
            export_enemies=enemies,
            export_regions=regions,
            export_syndicates=syndicates,
        )
        if use_cache:
            with self._meta_lock:
                self._en_to_zh_cache = (time.monotonic(), flags, mapping)
        return mapping

    def cached_table_count(self) -> int:
        with self._meta_lock:
            return len(self._cache)

    def clear_session_cache(self) -> None:
        """Release all cached `browse.wf` tables and derived dictionaries to free memory."""
        with self._meta_lock:
            self._cache.clear()
            self._en_to_zh_cache = None


def get_public_export_client() -> PublicExportClient:
    return PublicExportClient.instance()


def clear_public_export_session_cache() -> None:
    PublicExportClient.instance().clear_session_cache()
