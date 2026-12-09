"""Persistent market price watchlist (favorites + target prices + price deltas + search history).

Stored atomically in `get_data_dir() / "market_watchlist.json"` via `_write_json_atomic`.
Never bundled in public releases (filtered in `.gitignore`, `.spec` files, and release scripts).
"""

from __future__ import annotations

import json
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from src.data_updater import _write_json_atomic, get_data_dir

DEFAULT_WATCHLIST_FILENAME = "market_watchlist.json"
MAX_SEARCH_HISTORY = 10
VALID_TARGET_DIRECTIONS = ("", "buy_below", "sell_above")
VALID_ORDER_DISPLAY_LIMITS = (10, 20, 30, 50, 0)  # 0 means "All"
DEFAULT_ORDER_DISPLAY_LIMIT = 10


def normalize_order_display_limit(value: Any) -> int:
    """Normalize persisted order display limit to one of `VALID_ORDER_DISPLAY_LIMITS`."""
    try:
        iv = int(value)
    except (TypeError, ValueError):
        return DEFAULT_ORDER_DISPLAY_LIMIT
    return iv if iv in VALID_ORDER_DISPLAY_LIMITS else DEFAULT_ORDER_DISPLAY_LIMIT


@dataclass
class MarketHistoryEntry:
    """One recent manual market price lookup history entry."""

    slug: str
    en_name: str
    zh_name: str = ""
    max_rank: Optional[int] = None

    def to_dict(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {
            "slug": self.slug,
            "en_name": self.en_name,
            "zh_name": self.zh_name,
        }
        if self.max_rank is not None:
            out["max_rank"] = int(self.max_rank)
        return out

    @classmethod
    def from_dict(cls, raw: Any) -> Optional["MarketHistoryEntry"]:
        if not isinstance(raw, dict):
            return None
        slug = str(raw.get("slug") or "").strip().lower()
        en_name = str(raw.get("en_name") or "").strip()
        zh_name = str(raw.get("zh_name") or "").strip()
        if not slug:
            return None
        mr = raw.get("max_rank")
        mr_val = (
            int(mr)
            if isinstance(mr, (int, float)) and not isinstance(mr, bool) and int(mr) > 0
            else None
        )
        return cls(slug=slug, en_name=en_name or slug, zh_name=zh_name, max_rank=mr_val)


@dataclass
class MarketWatchlistItem:
    """One favorited / watched Warframe.market item with price history & optional target alert."""

    slug: str
    en_name: str
    zh_name: str = ""
    max_rank: Optional[int] = None
    rank_filter: Optional[int] = None
    last_sell_price: Optional[int] = None
    prev_sell_price: Optional[int] = None
    last_buy_price: Optional[int] = None
    target_direction: str = ""          # "" | "buy_below" | "sell_above"
    target_price: Optional[int] = None
    updated_at: float = 0.0

    @property
    def price_delta(self) -> Optional[int]:
        """Signed change relative to previous sell price (e.g. -5 or +10)."""
        if self.last_sell_price is None or self.prev_sell_price is None:
            return None
        return int(self.last_sell_price) - int(self.prev_sell_price)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "slug": self.slug,
            "en_name": self.en_name,
            "zh_name": self.zh_name,
            "max_rank": self.max_rank,
            "rank_filter": self.rank_filter,
            "last_sell_price": self.last_sell_price,
            "prev_sell_price": self.prev_sell_price,
            "last_buy_price": self.last_buy_price,
            "target_direction": self.target_direction,
            "target_price": self.target_price,
            "updated_at": round(float(self.updated_at or 0.0), 1),
        }

    @classmethod
    def from_dict(cls, raw: Any) -> Optional["MarketWatchlistItem"]:
        if not isinstance(raw, dict):
            return None
        slug = str(raw.get("slug") or "").strip().lower()
        if not slug:
            return None
        en_name = str(raw.get("en_name") or "").strip() or slug
        zh_name = str(raw.get("zh_name") or "").strip()

        def _opt_int(val: Any, *, allow_zero: bool = True) -> Optional[int]:
            if isinstance(val, (int, float)) and not isinstance(val, bool):
                iv = int(round(float(val)))
                if iv > 0 or (allow_zero and iv == 0):
                    return iv
            return None

        t_dir = str(raw.get("target_direction") or "").strip().lower()
        if t_dir not in VALID_TARGET_DIRECTIONS:
            t_dir = ""
        t_price = _opt_int(raw.get("target_price"), allow_zero=False)
        if not t_dir or t_price is None:
            t_dir = ""
            t_price = None

        try:
            upd = float(raw.get("updated_at") or 0.0)
        except (TypeError, ValueError):
            upd = 0.0

        return cls(
            slug=slug,
            en_name=en_name,
            zh_name=zh_name,
            max_rank=_opt_int(raw.get("max_rank"), allow_zero=False),
            rank_filter=_opt_int(raw.get("rank_filter"), allow_zero=True),
            last_sell_price=_opt_int(raw.get("last_sell_price"), allow_zero=False),
            prev_sell_price=_opt_int(raw.get("prev_sell_price"), allow_zero=False),
            last_buy_price=_opt_int(raw.get("last_buy_price"), allow_zero=False),
            target_direction=t_dir,
            target_price=t_price,
            updated_at=upd,
        )


def evaluate_target_price_hit(
    item: MarketWatchlistItem,
    current_sell_price: Optional[int],
    current_buy_price: Optional[int] = None,
) -> bool:
    """Return True if the item's current price meets its configured target alert condition."""
    if not item.target_direction or item.target_price is None or item.target_price <= 0:
        return False
    target = int(item.target_price)
    if item.target_direction == "buy_below":
        return current_sell_price is not None and int(current_sell_price) <= target
    if item.target_direction == "sell_above":
        ref = current_sell_price if current_sell_price is not None else current_buy_price
        return ref is not None and int(ref) >= target
    return False


class MarketWatchlistStore:
    """Thread-safe atomic JSON store for market favorites, targets, price deltas, and search history."""

    def __init__(self, path: Optional[str | Path] = None) -> None:
        self._path = Path(path) if path is not None else (get_data_dir() / DEFAULT_WATCHLIST_FILENAME)
        self._lock = threading.Lock()
        self._loaded = False
        self._history: List[MarketHistoryEntry] = []
        self._favorites: List[MarketWatchlistItem] = []
        self._order_display_limit: int = DEFAULT_ORDER_DISPLAY_LIMIT

    @property
    def path(self) -> Path:
        return self._path

    def _ensure_loaded_locked(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        self._history = []
        self._favorites = []
        self._order_display_limit = DEFAULT_ORDER_DISPLAY_LIMIT
        if not self._path.is_file():
            return
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                return
            self._order_display_limit = normalize_order_display_limit(
                raw.get("order_display_limit", DEFAULT_ORDER_DISPLAY_LIMIT)
            )
            seen_h: set[str] = set()
            for row in raw.get("history") or []:
                entry = MarketHistoryEntry.from_dict(row)
                if entry is not None and entry.slug not in seen_h:
                    seen_h.add(entry.slug)
                    self._history.append(entry)
                    if len(self._history) >= MAX_SEARCH_HISTORY:
                        break
            seen_f: set[str] = set()
            for row in raw.get("favorites") or []:
                fav = MarketWatchlistItem.from_dict(row)
                if fav is not None and fav.slug not in seen_f:
                    seen_f.add(fav.slug)
                    self._favorites.append(fav)
        except Exception:
            pass

    def _save_locked(self) -> None:
        payload = {
            "schema_version": 1,
            "order_display_limit": int(self._order_display_limit),
            "history": [h.to_dict() for h in self._history[:MAX_SEARCH_HISTORY]],
            "favorites": [f.to_dict() for f in self._favorites],
        }
        try:
            _write_json_atomic(self._path, payload)
        except Exception:
            pass

    def get_order_display_limit(self) -> int:
        with self._lock:
            self._ensure_loaded_locked()
            return int(self._order_display_limit)

    def set_order_display_limit(self, limit: int) -> int:
        norm = normalize_order_display_limit(limit)
        with self._lock:
            self._ensure_loaded_locked()
            self._order_display_limit = norm
            self._save_locked()
            return norm

    def reload(self) -> None:
        with self._lock:
            self._loaded = False
            self._ensure_loaded_locked()

    def get_history(self) -> List[MarketHistoryEntry]:
        with self._lock:
            self._ensure_loaded_locked()
            return [MarketHistoryEntry(**h.__dict__) for h in self._history]

    def add_history(
        self,
        slug: str,
        en_name: str,
        zh_name: str = "",
        max_rank: Optional[int] = None,
    ) -> List[MarketHistoryEntry]:
        s = str(slug or "").strip().lower()
        if not s:
            return self.get_history()
        entry = MarketHistoryEntry(
            slug=s,
            en_name=str(en_name or s).strip(),
            zh_name=str(zh_name or "").strip(),
            max_rank=max_rank,
        )
        with self._lock:
            self._ensure_loaded_locked()
            self._history = [h for h in self._history if h.slug != s]
            self._history.insert(0, entry)
            self._history = self._history[:MAX_SEARCH_HISTORY]
            self._save_locked()
            return [MarketHistoryEntry(**h.__dict__) for h in self._history]

    def get_favorites(self) -> List[MarketWatchlistItem]:
        with self._lock:
            self._ensure_loaded_locked()
            return [MarketWatchlistItem(**f.__dict__) for f in self._favorites]

    def is_favorite(self, slug: str) -> bool:
        s = str(slug or "").strip().lower()
        if not s:
            return False
        with self._lock:
            self._ensure_loaded_locked()
            return any(f.slug == s for f in self._favorites)

    def get_favorite(self, slug: str) -> Optional[MarketWatchlistItem]:
        s = str(slug or "").strip().lower()
        if not s:
            return None
        with self._lock:
            self._ensure_loaded_locked()
            for f in self._favorites:
                if f.slug == s:
                    return MarketWatchlistItem(**f.__dict__)
        return None

    def add_favorite(
        self,
        slug: str,
        en_name: str,
        zh_name: str = "",
        *,
        max_rank: Optional[int] = None,
        rank_filter: Optional[int] = None,
        last_sell_price: Optional[int] = None,
        last_buy_price: Optional[int] = None,
    ) -> MarketWatchlistItem:
        s = str(slug or "").strip().lower()
        with self._lock:
            self._ensure_loaded_locked()
            for f in self._favorites:
                if f.slug == s:
                    if en_name:
                        f.en_name = en_name.strip()
                    if zh_name:
                        f.zh_name = zh_name.strip()
                    if max_rank is not None:
                        f.max_rank = int(max_rank)
                    if rank_filter is not None:
                        f.rank_filter = int(rank_filter)
                    if last_sell_price is not None and f.last_sell_price is None:
                        f.last_sell_price = int(last_sell_price)
                    if last_buy_price is not None and f.last_buy_price is None:
                        f.last_buy_price = int(last_buy_price)
                    self._save_locked()
                    return MarketWatchlistItem(**f.__dict__)
            item = MarketWatchlistItem(
                slug=s,
                en_name=str(en_name or s).strip(),
                zh_name=str(zh_name or "").strip(),
                max_rank=max_rank,
                rank_filter=rank_filter,
                last_sell_price=last_sell_price,
                last_buy_price=last_buy_price,
                updated_at=time.time() if last_sell_price is not None else 0.0,
            )
            self._favorites.append(item)
            self._save_locked()
            return MarketWatchlistItem(**item.__dict__)

    def remove_favorite(self, slug: str) -> bool:
        s = str(slug or "").strip().lower()
        with self._lock:
            self._ensure_loaded_locked()
            before = len(self._favorites)
            self._favorites = [f for f in self._favorites if f.slug != s]
            changed = len(self._favorites) != before
            if changed:
                self._save_locked()
            return changed

    def set_target_price(
        self,
        slug: str,
        direction: str,
        target_price: Optional[int],
    ) -> Optional[MarketWatchlistItem]:
        s = str(slug or "").strip().lower()
        t_dir = str(direction or "").strip().lower()
        if t_dir not in VALID_TARGET_DIRECTIONS or target_price is None or int(target_price) <= 0:
            t_dir = ""
            t_val: Optional[int] = None
        else:
            t_val = int(target_price)
        with self._lock:
            self._ensure_loaded_locked()
            for f in self._favorites:
                if f.slug == s:
                    f.target_direction = t_dir
                    f.target_price = t_val
                    self._save_locked()
                    return MarketWatchlistItem(**f.__dict__)
        return None

    def record_price_update(
        self,
        slug: str,
        sell_price: Optional[int],
        buy_price: Optional[int] = None,
    ) -> Tuple[Optional[MarketWatchlistItem], bool]:
        """Update stored price & delta for a favorited item. Returns `(updated_item, target_hit)`."""
        s = str(slug or "").strip().lower()
        with self._lock:
            self._ensure_loaded_locked()
            for f in self._favorites:
                if f.slug == s:
                    if sell_price is not None:
                        if f.last_sell_price is not None:
                            f.prev_sell_price = f.last_sell_price
                        f.last_sell_price = int(sell_price)
                    if buy_price is not None:
                        f.last_buy_price = int(buy_price)
                    f.updated_at = time.time()
                    hit = evaluate_target_price_hit(f, f.last_sell_price, f.last_buy_price)
                    self._save_locked()
                    return MarketWatchlistItem(**f.__dict__), hit
        return None, False
