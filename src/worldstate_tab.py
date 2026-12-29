"""Live Warframe Worldstate Tab Widget for RivenControlPanel.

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

import html as _html
import math
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

from PyQt6.QtCore import QMimeData, QPoint, QPointF, QRectF, QSize, Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import QBrush, QColor, QConicalGradient, QDrag, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QGraphicsOpacityEffect,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
    QWidgetAction,
)

from src.companion_overlays import WorkingSpinnerWidget
from src.icon_manager import IconManager, infer_item_category_key, normalize_wiki_title, resolve_theme_icon_tint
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
from src.worldstate_client import (
    BARO_CATEGORY_LABELS,
    SP_INCURSION_FILTER_TYPES,
    CycleInfo,
    FissureInfo,
    SteelPathIncursionInfo,
    WorldstateAlertEvaluator,
    WorldstateSnapshot,
    advance_cycle_to_now,
    compute_cycle_progress,
    dedupe_reward_tokens,
    fetch_worldstate,
    filter_sp_incursions,
    format_countdown,
    format_mission_node_title,
    get_source_health_report,
    group_and_sort_baro_inventory,
    is_expired,
    is_high_value_reward,
    is_untranslated_english,
    load_cached_worldstate,
    localize_boss,
    localize_bounty_job,
    localize_cycle_state,
    localize_event_desc,
    localize_faction,
    localize_item_name,
    localize_mission_type,
    localize_modifier,
    localize_nightwave_desc,
    localize_nightwave_title,
    localize_planet,
    localize_planet_node,
    localize_syndicate,
    localize_tier,
    parse_worldstate_payload,
)
from src.weekly_vendors import (
    DEFAULT_TASK_COMPLETIONS_FILENAME,
    ValenceShopRotation,
    WeeklyVendorClaimStore,
    WorldstateTaskCompletionStore,
    get_task_completions_path,
    get_weekly_claims_path,
    build_weekly_vendor_items,
    compute_next_weekly_reset_utc,
    current_weekly_reset_key,
    get_incarnon_popularity_tier,
    get_warframe_farm_tier,
    rank_circuit_incarnons,
    rank_circuit_warframes,
    localize_calendar_season,
)

SUBVIEW_ORDER: Tuple[str, ...] = (
    "overview",
    "fissures",
    "sortie",
    "invasions",
    "nightwave",
    "baro_news",
)

_ORPHAN_WORKERS: List[QThread] = []


def _retain_orphan_worker(worker: QThread) -> None:
    """Keep a still-running QThread alive until finished so Qt never aborts on GC."""
    if worker in _ORPHAN_WORKERS:
        return
    _ORPHAN_WORKERS.append(worker)

    def _release(w: QThread = worker) -> None:
        if w in _ORPHAN_WORKERS:
            _ORPHAN_WORKERS.remove(w)
        try:
            w.deleteLater()
        except RuntimeError:
            pass

    try:
        worker.finished.connect(_release)
    except Exception:
        pass
    if not worker.isRunning():
        _release()

AUTO_REFRESH_INTERVAL_MS = 120_000  # 2 minutes while tab is actively visible
BG_ALERT_POLL_INTERVAL_MS = 180_000  # 3 minutes low-frequency background check ONLY if alerts enabled
REFRESH_COOLDOWN_SEC = 3
STALE_AUTO_FETCH_SEC = 45.0
ZERO_CROSS_REFETCH_DEBOUNCE_MS = 3000
ZERO_CROSS_MIN_FETCH_GAP_SEC = 15.0

_WS_ICON_CACHE: Dict[Tuple[str, int, str], QPixmap] = {}


def _is_zh_lang(lang: str) -> bool:
    return lang in ("zh_CN", "zh_TW")


def _t(lang: str, zh: str, en: str) -> str:
    return zh if _is_zh_lang(lang) else en


class _AdaptiveWrapLabel(QLabel):
    """Word-wrapping QLabel whose sizeHint prefers a full single line.

    Prevents sibling `addStretch(1)` items in an QHBoxLayout from squeezing the label
    into premature multi-line wraps on wide windows, while still wrapping gracefully
    when the container becomes narrower than the single-line text width.
    """

    def __init__(self, text: str = "", parent: Optional[QWidget] = None) -> None:
        super().__init__(text, parent)
        self.setWordWrap(True)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)

    def sizeHint(self) -> QSize:
        fm = self.fontMetrics()
        single_w = fm.horizontalAdvance(self.text()) + 8
        return QSize(single_w, fm.height() + 4)

    def minimumSizeHint(self) -> QSize:
        fm = self.fontMetrics()
        return QSize(0, fm.height() + 4)


def get_worldstate_icon_path(icon_key: str) -> Path:
    """Resolve `assets/icons/worldstate/<icon_key>.(png|webp)` (fallback `assets/icons/<icon_key>.(png|webp)`)."""
    meipass = getattr(sys, "_MEIPASS", None)
    roots = []
    if meipass:
        roots.append(Path(meipass) / "assets" / "icons" / "worldstate")
        roots.append(Path(meipass) / "assets" / "icons")
    base = Path(__file__).resolve().parent.parent / "assets" / "icons"
    roots.append(base / "worldstate")
    roots.append(base)
    for root in roots:
        for ext in (".png", ".webp"):
            cand = root / f"{icon_key}{ext}"
            if cand.is_file():
                return cand
    return roots[-2] / f"{icon_key}.png"


def load_worldstate_icon_pixmap(
    icon_key: str,
    size_px: int,
    tint_hex: str = "",
) -> QPixmap:
    """Load, scale, and optionally tint a Worldstate/Faction icon PNG (cached)."""
    sz = max(14, int(size_px))
    cache_key = (icon_key, sz, tint_hex.upper())
    cached = _WS_ICON_CACHE.get(cache_key)
    if cached is not None and not cached.isNull():
        return cached
    # Prefer unified static Text Icons from `data/icons/` when available (currencies, relics, rewards)
    mgr = IconManager.instance()
    if mgr.get_static_icon_path(icon_key) is not None:
        pm_ti = (
            mgr.get_tinted_pixmap(icon_key, size=sz, color_hex=tint_hex)
            if tint_hex
            else mgr.get_text_icon(icon_key, size=sz)
        )
        if not pm_ti.isNull():
            _WS_ICON_CACHE[cache_key] = pm_ti
            return pm_ti
    p = get_worldstate_icon_path(icon_key)
    if not p.is_file():
        return QPixmap()
    pm = QPixmap(str(p))
    if pm.isNull():
        return QPixmap()
    pm = pm.scaled(
        sz,
        sz,
        Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )
    if tint_hex:
        tinted = QPixmap(pm.size())
        tinted.fill(Qt.GlobalColor.transparent)
        painter = QPainter(tinted)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.drawPixmap(0, 0, pm)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
        painter.fillRect(tinted.rect(), QColor(tint_hex))
        painter.end()
        pm = tinted
    _WS_ICON_CACHE[cache_key] = pm
    return pm


def _normalize_faction_key(faction_raw: str) -> str:
    low = (faction_raw or "").strip().lower()
    if "techrot" in low or "科腐" in low:
        return "techrot"
    if "scaldra" in low or "斯卡德拉" in low:
        return "scaldra"
    if "dazannah" in low or "sump" in low or "达赞" in low:
        return "sump_dazannah"
    if "drowner" in low or "fornax" in low or "熔城" in low or "沉溺" in low:
        return "fornax_drowners"
    if "anarch" in low or "叛军" in low or "无政府" in low:
        return "anarchs"
    if "narmer" in low or "纳尔默" in low or "合一众" in low:
        return "narmer"
    if "stalker" in low or "追猎" in low:
        return "stalker"
    if "grineer" in low:
        return "grineer"
    if "corpus" in low:
        return "corpus"
    if "infest" in low:
        return "infested"
    if "orokin" in low or "corrupt" in low:
        return "orokin"
    if "murmur" in low or "低语" in low:
        return "murmur"
    if any(tok in low for tok in ("sentient", "tau", "cleaving glaive")):
        return "sentient"
    if "crossfire" in low:
        return "crossfire"
    return low


class FactionIconWidget(QWidget):
    """Compact icon representing a Warframe enemy faction (13 official PNG emblems + crossed swords for Crossfire)."""

    _FACTION_TINT: Dict[str, str] = {
        "grineer": "#FF6B6B",
        "corpus": "#5CC2FF",
        "infested": "#6EE076",
        "orokin": "#F0D58C",
        "narmer": "#FFB84D",
        "sentient": "#8EE3F5",
        "murmur": "#B8C2CC",
        "stalker": "#E0484B",
        "techrot": "#A8E65C",
        "scaldra": "#A8BA5A",
        "sump_dazannah": "#57B5CC",
        "fornax_drowners": "#FF7E4D",
        "anarchs": "#B994FF",
        "crossfire": "#F59E0B",
    }

    def __init__(
        self,
        faction_raw: str,
        lang: str = "zh_CN",
        size_px: int = 20,
        parent: Optional[QWidget] = None,
        tint_override: Optional[str] = None,
    ) -> None:
        super().__init__(parent)
        self._faction_raw = faction_raw or ""
        self._fkey = _normalize_faction_key(faction_raw)
        self._size = max(16, int(size_px))
        self._tint_override = str(tint_override).strip() if tint_override else None
        self.setFixedSize(self._size, self._size)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

    def paintEvent(self, _event: Any) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w = float(self.width())
        h = float(self.height())
        tint = self._tint_override or self._FACTION_TINT.get(self._fkey, "#CBD5E1")

        # Crossfire: crisp vector crossed twin swords (双剑交叉)
        if self._fkey == "crossfire":
            self._draw_crossed_swords(painter, w, h, QColor(tint))
            painter.end()
            return

        # Faction emblem PNG (orokin / corpus / grineer / infested / murmur / sentient)
        pm = load_worldstate_icon_pixmap(self._fkey, int(self._size - 2), tint_hex=tint)
        if not pm.isNull():
            dx = (self.width() - pm.width()) // 2
            dy = (self.height() - pm.height()) // 2
            painter.drawPixmap(dx, dy, pm)
        else:
            # Fallback minimal badge dot
            painter.setBrush(QBrush(QColor(tint)))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawEllipse(QPointF(w * 0.5, h * 0.5), w * 0.25, h * 0.25)
        painter.end()

    @staticmethod
    def _draw_crossed_swords(painter: QPainter, w: float, h: float, color: QColor) -> None:
        """Draw crisp crossed twin swords for Crossfire (多方交战)."""
        cx, cy = w * 0.5, h * 0.5
        pad = w * 0.16
        # Sword 1: bottom-left hilt -> top-right tip
        blade_pen = QPen(color, max(1.6, w * 0.10), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        guard_pen = QPen(QColor("#FDE68A"), max(1.5, w * 0.09), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)

        painter.setPen(blade_pen)
        painter.drawLine(QPointF(pad, h - pad), QPointF(w - pad, pad))
        painter.drawLine(QPointF(w - pad, h - pad), QPointF(pad, pad))

        # Crossguards near the lower handles
        gx1, gy1 = w * 0.28, h * 0.72
        gx2, gy2 = w * 0.72, h * 0.72
        off = w * 0.11
        painter.setPen(guard_pen)
        painter.drawLine(QPointF(gx1 - off, gy1 - off), QPointF(gx1 + off, gy1 + off))
        painter.drawLine(QPointF(gx2 - off, gy2 + off), QPointF(gx2 + off, gy2 - off))

        # Center clash glint
        painter.setBrush(QBrush(QColor("#FEF08A")))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(QPointF(cx, cy), w * 0.08, h * 0.08)


class CycleStateIconWidget(QWidget):
    """Crisp icon representing an Open-World / Planet cycle state.

    Uses uploaded artwork PNGs for Fass, Vome, Fortuna Warm/Cold, Grineer, and Corpus;
    and crisp anti-aliased vector emblems for Day/Night and Duviri Spirals.
    """

    _STATE_COLORS: Dict[str, Tuple[str, str]] = {
        "day": ("#FBBF24", "#FEF08A"),
        "night": ("#F59E0B", "#FDE68A"),
        "warm": ("#F97316", "#FED7AA"),
        "cold": ("#38BDF8", "#BAE6FD"),
        "fass": ("#F97316", "#FDE047"),
        "vome": ("#60A5FA", "#A5F3FC"),
        "grineer": ("#FF6B6B", "#FCA5A5"),
        "corpus": ("#5CC2FF", "#BAE6FD"),
        "joy": ("#FACC15", "#FEF08A"),
        "anger": ("#F87171", "#FECACA"),
        "envy": ("#34D399", "#A7F3D0"),
        "sorrow": ("#60A5FA", "#BFDBFE"),
        "fear": ("#C084FC", "#E9D5FF"),
    }

    _PNG_ICON_MAP: Dict[str, Tuple[str, str]] = {
        # state_raw -> (png_stem, optional_tint_hex)
        "fass": ("fass", ""),
        "vome": ("vome", ""),
        "warm": ("vallis_warm", ""),
        "cold": ("vallis_cold", ""),
        "grineer": ("grineer", "#FF6B6B"),
        "corpus": ("corpus", "#5CC2FF"),
    }

    def __init__(
        self,
        state_raw: str,
        tooltip_text: str = "",
        size_px: int = 28,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._state = (state_raw or "").strip().lower()
        self._size = max(22, int(size_px))
        self.setFixedSize(self._size, self._size)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

    @classmethod
    def accent_color_for_state(cls, state_raw: str) -> str:
        pair = cls._STATE_COLORS.get((state_raw or "").strip().lower())
        return pair[0] if pair else "#A876FF"

    def paintEvent(self, _event: Any) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w = float(self.width())
        h = float(self.height())
        cx, cy = w * 0.5, h * 0.5
        r = min(w, h) * 0.44

        st = self._state
        primary_hex, light_hex = self._STATE_COLORS.get(st, ("#A876FF", "#DDD6FE"))
        primary = QColor(primary_hex)
        light = QColor(light_hex)

        # 1. Uploaded artwork PNGs (Fass, Vome, Fortuna Warm/Cold, Grineer, Corpus)
        if st in self._PNG_ICON_MAP:
            png_stem, tint = self._PNG_ICON_MAP[st]
            if tint:
                # Monochrome faction icon inside a clean tinted circular medallion
                bg_col = QColor(primary)
                bg_col.setAlpha(42)
                border_col = QColor(primary)
                border_col.setAlpha(185)
                painter.setBrush(QBrush(bg_col))
                painter.setPen(QPen(border_col, 1.3))
                painter.drawEllipse(QRectF(1.2, 1.2, w - 2.4, h - 2.4))
                pm = load_worldstate_icon_pixmap(png_stem, int(self._size - 8), tint_hex=tint)
            elif st in ("fass", "vome", "warm", "cold"):
                # Cambion Drift (Fass/Vome) & Orb Vallis (Warm/Cold) inside unified dark medallion with state border
                painter.setBrush(QBrush(QColor(12, 18, 22, 205)))
                border_col = QColor(primary)
                border_col.setAlpha(190)
                painter.setPen(QPen(border_col, 1.3))
                painter.drawEllipse(QRectF(1.2, 1.2, w - 2.4, h - 2.4))
                draw_sz = max(16, int(self._size - 8)) if st in ("warm", "cold") else max(16, int(self._size - 6))
                pm = load_worldstate_icon_pixmap(png_stem, draw_sz, tint_hex="")
            else:
                pm = load_worldstate_icon_pixmap(png_stem, int(self._size), tint_hex="")
            if not pm.isNull():
                dx = (self.width() - pm.width()) // 2
                dy = (self.height() - pm.height()) // 2
                painter.drawPixmap(dx, dy, pm)
                painter.end()
                return

        # 2. Vector medallion for Day / Night / Duviri Spirals
        bg_col = QColor(primary)
        bg_col.setAlpha(42)
        border_col = QColor(primary)
        border_col.setAlpha(185)
        painter.setBrush(QBrush(bg_col))
        painter.setPen(QPen(border_col, 1.3))
        painter.drawEllipse(QRectF(1.2, 1.2, w - 2.4, h - 2.4))

        if st == "day":
            painter.setPen(QPen(light, 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            for i in range(8):
                ang = i * (math.pi / 4.0)
                painter.drawLine(
                    QPointF(cx + math.cos(ang) * (r * 0.56), cy + math.sin(ang) * (r * 0.56)),
                    QPointF(cx + math.cos(ang) * (r * 0.88), cy + math.sin(ang) * (r * 0.88)),
                )
            painter.setBrush(QBrush(primary))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawEllipse(QPointF(cx, cy), r * 0.42, r * 0.42)
        elif st == "night":
            outer = QPainterPath()
            outer.addEllipse(QPointF(cx - r * 0.05, cy), r * 0.62, r * 0.62)
            cut = QPainterPath()
            cut.addEllipse(QPointF(cx + r * 0.28, cy - r * 0.14), r * 0.52, r * 0.52)
            painter.setBrush(QBrush(light))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawPath(outer.subtracted(cut))
            painter.setBrush(QBrush(primary))
            painter.drawEllipse(QPointF(cx + r * 0.42, cy - r * 0.36), 1.6, 1.6)
        else:
            # Duviri Spiral vortex
            painter.setPen(QPen(primary, 1.9, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawArc(QRectF(cx - r * 0.64, cy - r * 0.64, r * 1.28, r * 1.28), 35 * 16, 250 * 16)
            painter.setPen(QPen(light, 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawArc(QRectF(cx - r * 0.34, cy - r * 0.34, r * 0.68, r * 0.68), 200 * 16, 230 * 16)
            painter.setBrush(QBrush(light))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawEllipse(QPointF(cx, cy), r * 0.14, r * 0.14)

        painter.end()


class WorldstateFetchWorker(QThread):
    """Background worker fetching live WarframeStatus JSON (with optional mirror fallback)."""

    fetched = pyqtSignal(object)  # WorldstateSnapshot
    failed = pyqtSignal(str)

    def __init__(
        self,
        lang: str,
        *,
        cache_path: Optional[str | Path] = None,
        mirror_url: str = "",
        fetcher: Optional[Callable[[str, int], Dict[str, Any]]] = None,
        force_probe: bool = False,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._lang = lang
        self._cache_path = cache_path
        self._mirror_url = mirror_url
        self._fetcher = fetcher
        self._force_probe = bool(force_probe)

    def run(self) -> None:
        try:
            snap = fetch_worldstate(
                lang=self._lang,
                cache_path=self._cache_path,
                mirror_url=self._mirror_url,
                fetcher=self._fetcher,
                force_probe=self._force_probe,
            )
            self.fetched.emit(snap)
        except Exception as exc:
            self.failed.emit(str(exc))


class WorldstateAlertDialog(QDialog):
    """Lightweight popup allowing users to enable/disable & pick high-value tray alert events."""

    def __init__(
        self,
        current_prefs: Dict[str, bool],
        *,
        lang: str = "zh_CN",
        theme_colors: Optional[Dict[str, str]] = None,
        font_px: int = DEFAULT_OVERLAY_FONT_PX,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._lang = lang
        self._font_px = clamp_overlay_font_size(font_px)
        self._prefs = dict(DEFAULT_WORLDSTATE_ALERTS)
        if isinstance(current_prefs, dict):
            for k in self._prefs:
                if k in current_prefs:
                    self._prefs[k] = bool(current_prefs[k])
        self.setWindowTitle(_t(lang, "🔔 高价值事件托盘提醒设置", "🔔 High-Value Worldstate Alerts"))
        self.setMinimumWidth(380)

        c = theme_colors or resolve_theme_colors(DEFAULT_THEME_PRESET)
        f12 = scale_ui_font_px(12, self._font_px)
        f11 = scale_ui_font_px(11, self._font_px)
        self.setStyleSheet(
            f"""
            QDialog {{ background-color: {c.get('bg', '#120C20')}; color: {c.get('text', '#F3ECFF')}; font-size: {f12}px; }}
            QLabel {{ color: {c.get('text', '#F3ECFF')}; background: transparent; font-size: {f12}px; }}
            QCheckBox {{ color: {c.get('text', '#F3ECFF')}; spacing: 8px; font-size: {f12}px; }}
            QPushButton {{ font-size: {f12}px; }}
            """
        )

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)

        hint = QLabel(
            _t(
                lang,
                "默认关闭。开启后将每 3 分钟静默检查一次并仅在事件首次出现时推送右下角系统托盘气泡（同事件不重复打扰）：",
                "Disabled by default. When enabled, checks silently every 3 min and shows one deduplicated tray toast per event:",
            )
        )
        hint.setWordWrap(True)
        hint.setStyleSheet(f"color: #94A3B8; font-size: {f11}px;")
        lay.addWidget(hint)

        self._chk_master = QCheckBox(
            _t(lang, "启用高价值事件托盘气泡提醒（总开关）", "Enable High-Value Tray Alerts (Master Switch)")
        )
        self._chk_master.setChecked(self._prefs["enabled"])
        self._chk_master.setStyleSheet("font-weight: bold;")
        lay.addWidget(self._chk_master)

        self._event_chks: Dict[str, QCheckBox] = {}
        event_specs = (
            ("cetus_night", _t(lang, "🌙 夜灵平野入夜提醒（入夜前 5 分钟 / 入夜，三傻狩猎）", "🌙 Cetus Nightfall (5m before / start, Eidolons)")),
            ("potato_invasion", _t(lang, "★ 稀有入侵奖励（奥罗金催化剂 / 反应堆 / 福马 / 亡魂 / 破坏者）", "★ Rare Invasions (Catalyst / Reactor / Forma / Wraith / Vandal)")),
            ("forma_alert", _t(lang, "🔔 稀有限时警报（Lotus 的馈赠 / 福马 / 土豆警报）", "🔔 Rare Timed Alerts (Gift From The Lotus / Forma / Potatoes)")),
            ("baro_arrived", _t(lang, "💎 虚空商人（奸商）抵达中继站提醒", "💎 Void Trader (Baro Ki'Teer) Arrival")),
        )
        for key, label in event_specs:
            cb = QCheckBox(label)
            cb.setChecked(self._prefs[key])
            cb.setEnabled(self._prefs["enabled"])
            self._event_chks[key] = cb
            lay.addWidget(cb)

        self._chk_master.toggled.connect(self._on_master_toggled)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        btn_cancel = QPushButton(_t(lang, "取消", "Cancel"))
        btn_cancel.setObjectName("SecondaryBtn")
        btn_cancel.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        btn_cancel.clicked.connect(self.reject)
        btn_row.addWidget(btn_cancel)
        btn_save = QPushButton(_t(lang, "保存设置", "Save"))
        btn_save.setObjectName("AccentBtn")
        btn_save.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        btn_save.clicked.connect(self.accept)
        btn_row.addWidget(btn_save)
        lay.addLayout(btn_row)

    def _on_master_toggled(self, checked: bool) -> None:
        for cb in self._event_chks.values():
            cb.setEnabled(bool(checked))

    def result_prefs(self) -> Dict[str, bool]:
        out = {"enabled": self._chk_master.isChecked()}
        for k, cb in self._event_chks.items():
            out[k] = cb.isChecked()
        return out


class RainbowBorderFrame(QFrame):
    """Animated flowing rainbow-gradient border frame for 60% max-valence weapons & T0 Incarnons.

    Animation timer runs ONLY while visible and stops automatically on hideEvent (0% idle CPU).
    """

    def __init__(self, *, radius: float = 7.0, border_width: float = 2.4, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._radius = float(radius)
        self._border_width = float(border_width)
        self._angle: float = 0.0
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self._anim_timer = QTimer(self)
        self._anim_timer.setInterval(55)
        self._anim_timer.timeout.connect(self._advance_angle)

    def _advance_angle(self) -> None:
        self._angle = (self._angle + 8.0) % 360.0
        self.update()

    def showEvent(self, event: Any) -> None:  # noqa: N802
        super().showEvent(event)
        if not self._anim_timer.isActive():
            self._anim_timer.start()

    def hideEvent(self, event: Any) -> None:  # noqa: N802
        if self._anim_timer.isActive():
            self._anim_timer.stop()
        super().hideEvent(event)

    def paintEvent(self, _event: Any) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = QRectF(self.rect()).adjusted(
            self._border_width * 0.5,
            self._border_width * 0.5,
            -self._border_width * 0.5,
            -self._border_width * 0.5,
        )
        # Subtle iridescent dark fill so text stays super readable
        painter.setBrush(QColor(255, 255, 255, 16))
        grad = QConicalGradient(r.center(), self._angle)
        grad.setColorAt(0.00, QColor("#FF4D6D"))
        grad.setColorAt(0.17, QColor("#FFB703"))
        grad.setColorAt(0.33, QColor("#4ADE80"))
        grad.setColorAt(0.50, QColor("#38BDF8"))
        grad.setColorAt(0.67, QColor("#A855F7"))
        grad.setColorAt(0.83, QColor("#F472B6"))
        grad.setColorAt(1.00, QColor("#FF4D6D"))
        painter.setPen(QPen(QBrush(grad), self._border_width))
        painter.drawRoundedRect(r, self._radius, self._radius)
        painter.end()


class _DraggableSubTabButton(QPushButton):
    """Checkable sub-tab pill that supports mouse press-and-drag reordering."""

    MIME_TYPE = "application/x-rivenlens-ws-subtab"
    reorder_requested = pyqtSignal(str, str)  # (src_key, dst_key)

    def __init__(self, subview_key: str, text: str = "", parent: Optional[QWidget] = None) -> None:
        super().__init__(text, parent)
        self.subview_key: str = subview_key
        self._drag_start_pos: Optional[QPoint] = None
        self._did_drag: bool = False
        self.setAcceptDrops(True)

    def _set_drop_highlight(self, active: bool) -> None:
        if bool(self.property("dropTarget")) == active:
            return
        self.setProperty("dropTarget", active)
        self.style().unpolish(self)
        self.style().polish(self)
        self.update()

    def mousePressEvent(self, event: Any) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_start_pos = event.position().toPoint()
            self._did_drag = False
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: Any) -> None:  # noqa: N802
        if (
            self._drag_start_pos is not None
            and (event.buttons() & Qt.MouseButton.LeftButton)
        ):
            pos = event.position().toPoint()
            thresh = max(8, QApplication.startDragDistance())
            if (pos - self._drag_start_pos).manhattanLength() >= thresh:
                self._did_drag = True
                self._drag_start_pos = None
                self.setDown(False)
                drag = QDrag(self)
                mime = QMimeData()
                mime.setData(self.MIME_TYPE, self.subview_key.encode("utf-8"))
                drag.setMimeData(mime)
                pm = self.grab()
                if not pm.isNull():
                    drag.setPixmap(pm)
                    drag.setHotSpot(pos)
                drag.exec(Qt.DropAction.MoveAction)
                self._did_drag = False
                return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: Any) -> None:  # noqa: N802
        self._drag_start_pos = None
        if self._did_drag:
            self._did_drag = False
            self.setDown(False)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def dragEnterEvent(self, event: Any) -> None:  # noqa: N802
        if event.mimeData().hasFormat(self.MIME_TYPE):
            src_key = bytes(event.mimeData().data(self.MIME_TYPE)).decode("utf-8", errors="ignore")
            if src_key and src_key != self.subview_key:
                self._set_drop_highlight(True)
                event.acceptProposedAction()
                return
        event.ignore()

    def dragMoveEvent(self, event: Any) -> None:  # noqa: N802
        if event.mimeData().hasFormat(self.MIME_TYPE):
            src_key = bytes(event.mimeData().data(self.MIME_TYPE)).decode("utf-8", errors="ignore")
            if src_key and src_key != self.subview_key:
                event.acceptProposedAction()
                return
        event.ignore()

    def dragLeaveEvent(self, event: Any) -> None:  # noqa: N802
        self._set_drop_highlight(False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event: Any) -> None:  # noqa: N802
        self._set_drop_highlight(False)
        if event.mimeData().hasFormat(self.MIME_TYPE):
            src_key = bytes(event.mimeData().data(self.MIME_TYPE)).decode("utf-8", errors="ignore")
            if src_key and src_key != self.subview_key:
                self.reorder_requested.emit(src_key, self.subview_key)
                event.acceptProposedAction()
                return
        event.ignore()


def infer_worldstate_alert_target(title: str, body: str = "") -> Tuple[str, str, str]:
    """Infer `(main_tab_key, worldstate_subview_key, expand_section_key)` for a Worldstate toast alert."""
    text = f"{title or ''}\n{body or ''}".lower()
    if any(k in text for k in ("愿望单", "wishlist", "♡", "💝")):
        return ("wishlist", "", "")
    if any(k in text for k in ("入侵", "invasion")):
        return ("worldstate", "invasions", "sec_invasions")
    if any(k in text for k in ("警报", "alert")) and not any(k in text for k in ("高价值世界状态提醒", "high-value worldstate alerts")):
        return ("worldstate", "invasions", "sec_alerts")
    if any(k in text for k in ("活动", "热美亚", "尸鬼", "thermia", "ghoul", "event")):
        return ("worldstate", "invasions", "sec_events")
    if any(k in text for k in ("虚空商人", "奸商", "baro", "瓦奇娅", "varzia", "特惠", "darvo", "终幕", "信条", "coda", "tenet")):
        return ("worldstate", "baro_news", "")
    if any(k in text for k in ("裂缝", "fissure")):
        return ("worldstate", "fissures", "")
    if any(k in text for k in ("突击", "执刑官", "科研", "回廊", "日历", "sortie", "archon", "archimedea", "circuit", "calendar")):
        return ("worldstate", "sortie", "")
    if any(k in text for k in ("电波", "赏金", "nightwave", "bounty")):
        return ("worldstate", "nightwave", "")
    if any(k in text for k in ("夜灵", "希图斯", "奥布", "魔胎", "双衍", "扎里曼", "eidolon", "cetus", "vallis", "cambion")):
        return ("worldstate", "overview", "")
    return ("worldstate", "overview", "")


class WorldstateTabWidget(QWidget):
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

    @property
    def weekly_claims_store(self) -> WeeklyVendorClaimStore:
        return self._weekly_claims

    @property
    def task_completions_store(self) -> WorldstateTaskCompletionStore:
        return self._task_completions

    @staticmethod
    def _build_task_key(prefix: str, item_id: str, expiry_utc: Optional[datetime] = None) -> str:
        exp_part = expiry_utc.astimezone(timezone.utc).strftime("%Y%m%d%H%M") if expiry_utc is not None else ""
        ident = (item_id or "").strip()
        if ident and exp_part:
            return f"{prefix}:{ident}:{exp_part}"
        return f"{prefix}:{ident or exp_part or current_weekly_reset_key()}"

    def _on_mark_task_completed(
        self,
        task_key: str,
        expiry_utc: Optional[datetime] = None,
        *,
        collapse_section_key: str = "",
    ) -> None:
        self._task_completions.mark_completed(
            task_key,
            expiry_utc=expiry_utc,
            now=self._aligned_now_utc(),
        )
        if collapse_section_key:
            self._expanded_sections.discard(collapse_section_key)
            self._emit_state_changed()
        self._render_current_view()

    def _on_unmark_task_completed(
        self,
        task_key: str,
        *,
        expand_section_key: str = "",
    ) -> None:
        self._task_completions.unmark_completed(task_key)
        if expand_section_key:
            self._expanded_sections.add(expand_section_key)
            self._emit_state_changed()
        self._render_current_view()

    def _on_toggle_show_completed_group(self, group_key: str) -> None:
        if group_key in self._show_completed_groups:
            self._show_completed_groups.discard(group_key)
        else:
            self._show_completed_groups.add(group_key)
        self._render_current_view()

    def _make_task_complete_btn(
        self,
        task_key: str,
        *,
        is_done: bool,
        expiry_utc: Optional[datetime] = None,
        section_key: str = "",
    ) -> QPushButton:
        lang = self._lang
        btn = QPushButton(_t(lang, "↩ 恢复", "↩ Undo") if is_done else _t(lang, "✓ 完成", "✓ Done"))
        btn.setObjectName("SecondaryBtn")
        btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setProperty("task_complete_key", task_key)
        if is_done:
            btn.clicked.connect(
                lambda _c=False, tk=task_key, sk=section_key: self._on_unmark_task_completed(
                    tk, expand_section_key=sk
                )
            )
        else:
            btn.clicked.connect(
                lambda _c=False, tk=task_key, exp=expiry_utc, sk=section_key: self._on_mark_task_completed(
                    tk, exp, collapse_section_key=sk
                )
            )
        return btn

    def _make_completed_toggle_bar(self, group_key: str, completed_count: int) -> QFrame:
        lang = self._lang
        shown = group_key in self._show_completed_groups
        card, lay = self._make_card()
        row = QHBoxLayout()
        row.setSpacing(6)
        hint = QLabel(
            _t(
                lang,
                f"已标记完成 {completed_count} 项（重置或过期后自动恢复）",
                f"{completed_count} completed (auto-resets on expiry)",
            )
        )
        hint.setObjectName("WsCardMeta")
        row.addWidget(hint, stretch=1)
        btn = QPushButton(
            _t(
                lang,
                f"{'🙈 隐藏已完成' if shown else '👁 显示已完成'} ({completed_count})",
                f"{'🙈 Hide Done' if shown else '👁 Show Done'} ({completed_count})",
            )
        )
        btn.setObjectName("SecondaryBtn")
        btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setProperty("completed_toggle_group", group_key)
        btn.clicked.connect(lambda _c=False, gk=group_key: self._on_toggle_show_completed_group(gk))
        row.addWidget(btn)
        lay.addLayout(row)
        return card

    def _on_claim_weekly_vendor(self, item_id: str) -> None:
        self._weekly_claims.mark_claimed(item_id, week_key=current_weekly_reset_key(self._aligned_now_utc()))
        self._render_current_view()

    def _on_unclaim_weekly_vendor(self, item_id: str) -> None:
        self._weekly_claims.unmark_claimed(item_id, week_key=current_weekly_reset_key(self._aligned_now_utc()))
        self._render_current_view()

    def _on_toggle_show_claimed_vendors(self) -> None:
        self._show_claimed_vendors = not self._show_claimed_vendors
        self._render_current_view()

    def _on_reset_weekly_claims(self) -> None:
        self._weekly_claims.reset_week(week_key=current_weekly_reset_key(self._aligned_now_utc()))
        self._show_claimed_vendors = False
        self._render_current_view()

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

    _VALID_FISSURE_MODES: Tuple[str, ...] = ("normal", "sp", "storm", "tau")
    _VALID_FISSURE_TIERS: Tuple[str, ...] = ("Lith", "Meso", "Neo", "Axi", "Requiem", "Omnia")

    @classmethod
    def _parse_fissure_modes(cls, ff: Dict[str, Any]) -> Set[str]:
        raw_list = ff.get("modes")
        if isinstance(raw_list, (list, tuple, set)):
            return {str(x).strip() for x in raw_list if str(x).strip() in cls._VALID_FISSURE_MODES}
        single = str(ff.get("mode") or "all").strip()
        return {single} if single in cls._VALID_FISSURE_MODES else set()

    @classmethod
    def _parse_fissure_tiers(cls, ff: Dict[str, Any]) -> Set[str]:
        raw_list = ff.get("tiers")
        if isinstance(raw_list, (list, tuple, set)):
            return {str(x).strip() for x in raw_list if str(x).strip() in cls._VALID_FISSURE_TIERS}
        single = str(ff.get("tier") or "all").strip()
        return {single} if single in cls._VALID_FISSURE_TIERS else set()

    @property
    def _fissure_mode(self) -> str:
        if not self._fissure_modes:
            return "all"
        if len(self._fissure_modes) == 1:
            return next(iter(self._fissure_modes))
        return ",".join(m for m in self._VALID_FISSURE_MODES if m in self._fissure_modes)

    @_fissure_mode.setter
    def _fissure_mode(self, value: str) -> None:
        raw = str(value or "all").strip()
        if raw == "all" or not raw:
            self._fissure_modes = set()
        else:
            parts = [p.strip() for p in raw.split(",") if p.strip() in self._VALID_FISSURE_MODES]
            self._fissure_modes = set(parts)

    @property
    def _fissure_tier(self) -> str:
        if not self._fissure_tiers:
            return "all"
        if len(self._fissure_tiers) == 1:
            return next(iter(self._fissure_tiers))
        return ",".join(t for t in self._VALID_FISSURE_TIERS if t in self._fissure_tiers)

    @_fissure_tier.setter
    def _fissure_tier(self, value: str) -> None:
        raw = str(value or "all").strip()
        if raw == "all" or not raw:
            self._fissure_tiers = set()
        else:
            parts = [p.strip() for p in raw.split(",") if p.strip() in self._VALID_FISSURE_TIERS]
            self._fissure_tiers = set(parts)

    def export_fissure_filters(self) -> Dict[str, Any]:
        return {
            "mode": self._fissure_mode,
            "modes": [m for m in self._VALID_FISSURE_MODES if m in self._fissure_modes],
            "tier": self._fissure_tier,
            "tiers": [t for t in self._VALID_FISSURE_TIERS if t in self._fissure_tiers],
            "fast_only": False,
            "planets": sorted(self._fissure_planets),
            "missions": sorted(self._fissure_missions),
        }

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

    @staticmethod
    def _normalize_invasions_section_order(order: Optional[List[str]]) -> List[str]:
        if not isinstance(order, (list, tuple)) or not order:
            return []
        allowed = set(DEFAULT_WORLDSTATE_INVASIONS_SECTION_ORDER)
        valid = [str(x).strip() for x in order if str(x).strip() in allowed]
        if not valid:
            return []
        return normalize_tab_order(valid, DEFAULT_WORLDSTATE_INVASIONS_SECTION_ORDER)

    @property
    def invasions_section_order(self) -> List[str]:
        return list(self._invasions_section_order)

    def resolve_invasions_section_order(self, counts: Dict[str, int]) -> List[str]:
        """Return active section order for the Invasions/Alerts/Events sub-view.

        When no custom manual order is saved (`[]`), sections with items (> 0) float to the top
        and empty sections (== 0) sink to the bottom while preserving canonical relative order.
        """
        if self._invasions_section_order:
            return list(self._invasions_section_order)
        return sorted(
            DEFAULT_WORLDSTATE_INVASIONS_SECTION_ORDER,
            key=lambda k: (0 if counts.get(k, 0) > 0 else 1, DEFAULT_WORLDSTATE_INVASIONS_SECTION_ORDER.index(k)),
        )

    def move_invasions_section(self, section_key: str, delta: int, current_order: List[str]) -> bool:
        if section_key not in current_order:
            return False
        idx = current_order.index(section_key)
        target = idx + int(delta)
        if target < 0 or target >= len(current_order) or target == idx:
            return False
        new_order = list(current_order)
        new_order[idx], new_order[target] = new_order[target], new_order[idx]
        self._invasions_section_order = self._normalize_invasions_section_order(new_order)
        self.invasions_section_order_changed.emit(list(self._invasions_section_order))
        self._render_current_view()
        return True

    def reset_invasions_section_order(self) -> None:
        if not self._invasions_section_order:
            return
        self._invasions_section_order = []
        self.invasions_section_order_changed.emit([])
        self._render_current_view()

    @staticmethod
    def _normalize_nightwave_section_order(order: Optional[List[str]]) -> List[str]:
        if not isinstance(order, (list, tuple)) or not order:
            return []
        allowed = set(DEFAULT_WORLDSTATE_NIGHTWAVE_SECTION_ORDER)
        valid = [str(x).strip() for x in order if str(x).strip() in allowed]
        if not valid:
            return []
        return normalize_tab_order(valid, DEFAULT_WORLDSTATE_NIGHTWAVE_SECTION_ORDER)

    @staticmethod
    def _normalize_bounty_syndicate_order(order: Optional[List[str]]) -> List[str]:
        if not isinstance(order, (list, tuple)):
            return []
        return list(dict.fromkeys(str(x).strip() for x in order if str(x).strip()))

    @property
    def nightwave_section_order(self) -> List[str]:
        return list(self._nightwave_section_order)

    @property
    def bounty_syndicate_order(self) -> List[str]:
        return list(self._bounty_syndicate_order)

    def resolve_nightwave_section_order(self) -> List[str]:
        if self._nightwave_section_order:
            return list(self._nightwave_section_order)
        return list(DEFAULT_WORLDSTATE_NIGHTWAVE_SECTION_ORDER)

    def move_nightwave_section(self, section_key: str, delta: int) -> bool:
        current_order = self.resolve_nightwave_section_order()
        if section_key not in current_order:
            return False
        idx = current_order.index(section_key)
        target = idx + int(delta)
        if target < 0 or target >= len(current_order) or target == idx:
            return False
        new_order = list(current_order)
        new_order[idx], new_order[target] = new_order[target], new_order[idx]
        self._nightwave_section_order = self._normalize_nightwave_section_order(new_order)
        self.nightwave_section_order_changed.emit(list(self._nightwave_section_order))
        self._render_current_view()
        return True

    def resolve_bounty_syndicates_order(self, syndicates: List[Any]) -> List[Any]:
        """Order open-world/hub syndicates by user preference; append any new unknown hubs at the end."""
        if not syndicates or not self._bounty_syndicate_order:
            return list(syndicates)
        by_key = {s.syndicate: s for s in syndicates}
        ordered: List[Any] = []
        seen: Set[str] = set()
        for key in self._bounty_syndicate_order:
            if key in by_key and key not in seen:
                ordered.append(by_key[key])
                seen.add(key)
        for s in syndicates:
            if s.syndicate not in seen:
                ordered.append(s)
                seen.add(s.syndicate)
        return ordered

    def move_bounty_syndicate(self, syndicate_key: str, delta: int, current_keys: List[str]) -> bool:
        if syndicate_key not in current_keys:
            return False
        idx = current_keys.index(syndicate_key)
        target = idx + int(delta)
        if target < 0 or target >= len(current_keys) or target == idx:
            return False
        new_keys = list(current_keys)
        new_keys[idx], new_keys[target] = new_keys[target], new_keys[idx]
        # Preserve any previously saved syndicate keys not currently in the live snapshot at the tail
        tail = [k for k in self._bounty_syndicate_order if k not in new_keys]
        self._bounty_syndicate_order = self._normalize_bounty_syndicate_order(new_keys + tail)
        self.bounty_syndicate_order_changed.emit(list(self._bounty_syndicate_order))
        self._render_current_view()
        return True

    @property
    def fissure_favorite_nodes(self) -> List[str]:
        return sorted(self._fissure_favorite_nodes)

    @property
    def fissure_disliked_nodes(self) -> List[str]:
        return sorted(self._fissure_disliked_nodes)

    def _emit_fissure_node_prefs(self) -> None:
        self.fissure_node_prefs_changed.emit(
            sorted(self._fissure_favorite_nodes),
            sorted(self._fissure_disliked_nodes),
        )

    def set_fissure_node_favorite(self, node_key: str, is_favorite: bool) -> None:
        key = (node_key or "").strip()
        if not key:
            return
        if is_favorite:
            self._fissure_favorite_nodes.add(key)
            self._fissure_disliked_nodes.discard(key)
        else:
            self._fissure_favorite_nodes.discard(key)
        self._emit_fissure_node_prefs()
        self._render_current_view()

    def set_fissure_node_disliked(self, node_key: str, is_disliked: bool) -> None:
        key = (node_key or "").strip()
        if not key:
            return
        if is_disliked:
            self._fissure_disliked_nodes.add(key)
            self._fissure_favorite_nodes.discard(key)
        else:
            self._fissure_disliked_nodes.discard(key)
        self._emit_fissure_node_prefs()
        self._render_current_view()

    def _toggle_show_hidden_fissures(self) -> None:
        self._show_hidden_fissures = not self._show_hidden_fissures
        self._render_current_view()

    def _build_fissure_context_menu(self, node_key: str, parent: Optional[QWidget] = None) -> QMenu:
        lang = self._lang
        c = self._theme_colors
        f12 = self._fpx(12)
        menu = QMenu(parent or self)
        menu.setStyleSheet(
            f"""
            QMenu {{
                background-color: {c.get('surface', '#1C1430')};
                color: {c.get('text', '#F3ECFF')};
                border: 1px solid {c.get('border', '#5B3FA8')};
                border-radius: 6px;
                padding: 4px 0px;
                font-size: {f12}px;
            }}
            QMenu::item {{
                padding: 6px 16px;
                background-color: transparent;
            }}
            QMenu::item:selected {{
                background-color: {c.get('border_soft', '#352461')};
                color: {c.get('accent', '#C084FC')};
            }}
            """
        )
        is_fav = node_key in self._fissure_favorite_nodes
        is_disliked = node_key in self._fissure_disliked_nodes

        if is_fav:
            act_fav = menu.addAction(_t(lang, "☆ 取消喜爱", "☆ Remove Favorite"))
            act_fav.setData("unfavorite")
            act_fav.triggered.connect(lambda _c=False, nk=node_key: self.set_fissure_node_favorite(nk, False))
        else:
            act_fav = menu.addAction(_t(lang, "★ 设为喜爱地图", "★ Mark as Favorite"))
            act_fav.setData("favorite")
            act_fav.triggered.connect(lambda _c=False, nk=node_key: self.set_fissure_node_favorite(nk, True))

        if is_disliked:
            act_dis = menu.addAction(_t(lang, "👁 取消隐藏", "👁 Unhide Map"))
            act_dis.setData("undislike")
            act_dis.triggered.connect(lambda _c=False, nk=node_key: self.set_fissure_node_disliked(nk, False))
        else:
            act_dis = menu.addAction(_t(lang, "🚫 设为讨厌地图（隐藏）", "🚫 Dislike & Hide Map"))
            act_dis.setData("dislike")
            act_dis.triggered.connect(lambda _c=False, nk=node_key: self.set_fissure_node_disliked(nk, True))

        return menu

    def _show_fissure_context_menu(self, card: QWidget, pos: QPoint, node_key: str) -> None:
        menu = self._build_fissure_context_menu(node_key, parent=self)
        try:
            menu.exec(card.mapToGlobal(pos))
        finally:
            menu.deleteLater()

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

    @staticmethod
    def _blend_hex(c1_hex: str, c2_hex: str, ratio: float) -> str:
        a = QColor(c1_hex)
        b = QColor(c2_hex)
        r = max(0, min(255, int(round(a.red() * (1.0 - ratio) + b.red() * ratio))))
        g = max(0, min(255, int(round(a.green() * (1.0 - ratio) + b.green() * ratio))))
        bl = max(0, min(255, int(round(a.blue() * (1.0 - ratio) + b.blue() * ratio))))
        return f"#{r:02X}{g:02X}{bl:02X}"

    @staticmethod
    def _rgba_str(c_hex: str, alpha: float) -> str:
        c = QColor(c_hex)
        a = max(0, min(255, int(round(alpha * 255))))
        return f"rgba({c.red()}, {c.green()}, {c.blue()}, {a})"

    @staticmethod
    def _contrast_fg(bg_hex: str) -> str:
        c = QColor(bg_hex)
        lum = 0.299 * c.red() + 0.587 * c.green() + 0.114 * c.blue()
        return "#0B0F19" if lum >= 150 else "#FFFFFF"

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

    # ---- Card / Collapsible Section Helpers ----

    def _clear_body(self) -> None:
        self._countdown_entries.clear()
        self._cycle_progress_entries.clear()
        self._current_view_section_keys.clear()
        self._empty_section_keys.clear()
        self._fissure_list_lay = None
        self._baro_items_container = None
        self._baro_items_lay = None
        self._baro_hidden_summary_lbl = None
        self._baro_hide_owned_chk = None
        while self._body_lay.count():
            item = self._body_lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
            elif item.layout() is not None:
                self._clear_sublayout(item.layout())

    def _clear_sublayout(self, lay: Any) -> None:
        while lay.count():
            item = lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
            elif item.layout() is not None:
                self._clear_sublayout(item.layout())

    def _make_card(self, highlight: bool = False) -> Tuple[QFrame, QVBoxLayout]:
        card = QFrame()
        card.setObjectName("WsCardHighlight" if highlight else "WsCard")
        card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(8)
        return card, lay

    def _make_wrapped_label(self, text: str, object_name: str = "WsCardMeta") -> QLabel:
        """Create a word-wrapped QLabel that expands vertically without clipping or overlapping siblings."""
        lbl = QLabel(text)
        lbl.setObjectName(object_name)
        lbl.setWordWrap(True)
        lbl.setMinimumWidth(0)
        lbl.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        return lbl

    def _make_badge_text_row(self, badge: QWidget, text: str, object_name: str = "WsCardMeta") -> QGridLayout:
        """Place a fixed badge beside a wrapped QLabel using QGridLayout so Qt6 heightForWidth never clips/overlaps."""
        grid = QGridLayout()
        grid.setContentsMargins(0, 1, 0, 1)
        grid.setHorizontalSpacing(6)
        grid.setVerticalSpacing(0)
        grid.addWidget(badge, 0, 0, Qt.AlignmentFlag.AlignTop)
        lbl = self._make_wrapped_label(text, object_name)
        lbl.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        grid.addWidget(lbl, 0, 1)
        grid.setColumnStretch(1, 1)
        return grid

    def _make_section_title(self, text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setObjectName("WsSectionTitle")
        return lbl

    def _add_collapsible_section(
        self,
        section_key: str,
        title_text: str,
        populate_fn: Callable[[], None],
        *,
        auto_collapse_empty: bool = False,
        header_extra_builder: Optional[Callable[[QHBoxLayout], None]] = None,
        icon_name: str = "",
    ) -> None:
        """Add a clickable collapsible/expandable section header + optional body."""
        if section_key not in self._current_view_section_keys:
            self._current_view_section_keys.append(section_key)
        if auto_collapse_empty:
            self._empty_section_keys.add(section_key)
        collapsed = self.is_section_collapsed(section_key)
        arrow = "▸" if collapsed else "▾"
        hint = _t(self._lang, "展开" if collapsed else "收起", "Expand" if collapsed else "Collapse")
        btn = QPushButton(f"{arrow} {title_text}   [{hint}]")
        btn.setObjectName("WsSectionToggle")
        btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        if icon_name:
            t = resolve_safe_theme_tokens_from_colors(self._theme_colors or resolve_theme_colors(DEFAULT_THEME_PRESET))
            btn.setIcon(IconManager.instance().get_mono_glyph_icon(icon_name, size=15, color_hex=str(t["text"])))
            btn.setIconSize(QSize(15, 15))
        btn.clicked.connect(lambda _c=False, sk=section_key: self.toggle_section(sk))
        if header_extra_builder is not None:
            hdr_row = QHBoxLayout()
            hdr_row.setContentsMargins(0, 0, 0, 0)
            hdr_row.setSpacing(6)
            btn.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
            hdr_row.addWidget(btn)
            header_extra_builder(hdr_row)
            self._body_lay.addLayout(hdr_row)
        else:
            btn.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            self._body_lay.addWidget(btn)
        if not collapsed:
            populate_fn()

    def _make_countdown_label(
        self,
        target_utc: Optional[datetime],
        *,
        zh_prefix: str = "⏱ ",
        en_prefix: str = "⏱ ",
    ) -> QLabel:
        lbl = QLabel("")
        lbl.setObjectName("WsCountdown")
        pre = zh_prefix if _is_zh_lang(self._lang) else en_prefix
        if target_utc is None:
            lbl.setText(f"{pre}-")
        else:
            now_utc = self._aligned_now_utc()
            lbl.setText(f"{pre}{format_countdown(target_utc, now=now_utc, lang=self._lang)}")
            was_pos = (target_utc - now_utc).total_seconds() > 0
            self._countdown_entries.append([lbl, target_utc, zh_prefix, en_prefix, was_pos])
        return lbl

    def _make_cycle_progress_bar(self, cyc: CycleInfo) -> QProgressBar:
        bar = QProgressBar()
        bar.setRange(0, 1000)
        frac = compute_cycle_progress(cyc, now=self._aligned_now_utc())
        bar.setValue(int(round(frac * 1000.0)))
        bar.setTextVisible(False)
        bar.setFixedHeight(6)
        chunk_hex = CycleStateIconWidget.accent_color_for_state(cyc.state_raw)
        bar.setStyleSheet(
            f"""
            QProgressBar {{
                background-color: rgba(255, 255, 255, 18);
                border: none;
                border-radius: 3px;
            }}
            QProgressBar::chunk {{
                background-color: {chunk_hex};
                border-radius: 3px;
            }}
            """
        )
        bar.setToolTip(
            _t(
                self._lang,
                f"当前阶段进度：{frac * 100.0:.1f}%",
                f"Phase progress: {frac * 100.0:.1f}%",
            )
        )
        self._cycle_progress_entries.append((bar, cyc))
        return bar

    def _make_badge(
        self,
        text: str,
        bg_hex: str,
        fg_hex: str = "#FFFFFF",
        *,
        border_hex: str = "",
    ) -> QLabel:
        b = QLabel(text)
        f11 = self._fpx(11)
        b.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        if is_paper_brutal_theme(self._theme_colors):
            b.setStyleSheet(
                f"QLabel {{ background-color: {bg_hex}; color: {fg_hex}; border: 1px solid #181818; "
                f"border-radius: 2px; padding: 1px 6px; font-size: {f11}px; font-weight: bold; }}"
            )
        else:
            bd_css = f"1px solid {border_hex}" if border_hex else "none"
            b.setStyleSheet(
                f"QLabel {{ background-color: {bg_hex}; color: {fg_hex}; border: {bd_css}; "
                f"border-radius: 4px; padding: 1px 6px; font-size: {f11}px; font-weight: bold; }}"
            )
        return b

    def _make_icon_lbl(self, icon_key: str, tip: str, *, size_px: Optional[int] = None) -> Optional[QLabel]:
        sz = size_px if size_px is not None else max(18, self._fpx(19))
        tint_hex = ""
        if self._is_light_theme():
            if str(icon_key or "").strip().lower() in ("arcane_icon", "arcane"):
                tint_hex = "#181818" if is_paper_brutal_theme(self._theme_colors) else "#374151"
            else:
                tint_hex, _ = resolve_theme_icon_tint(icon_key, self._theme_colors)
        pm = load_worldstate_icon_pixmap(icon_key, sz, tint_hex=tint_hex)
        if pm.isNull():
            return None
        ic = QLabel()
        ic.setObjectName("KuvaIcon" if icon_key == "kuva" else f"ItemIcon_{icon_key}")
        ic.setPixmap(pm)
        ic.setFixedSize(pm.width(), pm.height())
        ic.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ic.setStyleSheet("background: transparent; border: none;")
        if tip:
            ic.setToolTip(tip)
        return ic

    @staticmethod
    def _highlight_reward_rich_text(raw: str, lang: str) -> Tuple[str, bool]:
        """Color-highlight Booster types & Archon Shard colors for instant visual recognition."""
        if not raw:
            return raw, False
        is_zh = _is_zh_lang(lang)
        rules: Tuple[Tuple[str, str], ...]
        if is_zh:
            rules = (
                # Boosters (longest first)
                (r"资源掉落几率(?=加成)", "#FB923C"),
                (r"Mod\s*掉落几率(?=加成)", "#C084FC"),
                (r"经验值?(?=加成)", "#38BDF8"),
                (r"资源数量(?=加成)", "#F59E0B"),
                (r"星币(?=加成)", "#FACC15"),
                # Archon Shards (all 6 colors + Tauforged)
                (r"陶融(?=.*源力石)", "#FDE047"),
                (r"翠绿(?=.*源力石)", "#34D399"),
                (r"(?:深红|赤红)(?=.*源力石)", "#F87171"),
                (r"琥珀(?=.*源力石)", "#FBBF24"),
                (r"蔚蓝(?=.*源力石)", "#38BDF8"),
                (r"黄玉(?=.*源力石)", "#FB923C"),
                (r"紫晶(?=.*源力石)", "#C084FC"),
            )
        else:
            rules = (
                (r"\bResource\s+Drop\s+Chance(?=\s+Booster\b)", "#FB923C"),
                (r"\bMod\s+Drop\s+Chance(?=\s+Booster\b)", "#C084FC"),
                (r"\bAffinity(?=\s+Booster\b)", "#38BDF8"),
                (r"\bResource(?=\s+Booster\b)", "#F59E0B"),
                (r"\bCredit(?=\s+Booster\b)", "#FACC15"),
                (r"\bTauforged(?=\b.*Archon\s+Shard\b)", "#FDE047"),
                (r"\bEmerald(?=\b.*Archon\s+Shard\b)", "#34D399"),
                (r"\bCrimson(?=\b.*Archon\s+Shard\b)", "#F87171"),
                (r"\bAmber(?=\b.*Archon\s+Shard\b)", "#FBBF24"),
                (r"\bAzure(?=\b.*Archon\s+Shard\b)", "#38BDF8"),
                (r"\bTopaz(?=\b.*Archon\s+Shard\b)", "#FB923C"),
                (r"\bViolet(?=\b.*Archon\s+Shard\b)", "#C084FC"),
            )

        pat = "|".join(f"(?P<hl{i}>{p})" for i, (p, _col) in enumerate(rules))
        matches = list(re.finditer(pat, raw, flags=re.IGNORECASE))
        if not matches:
            return raw, False
        parts: List[str] = []
        pos = 0
        for m in matches:
            if m.start() > pos:
                parts.append(_html.escape(raw[pos : m.start()]))
            color = "#FFFFFF"
            for i, (_p, col) in enumerate(rules):
                if m.group(f"hl{i}") is not None:
                    color = col
                    break
            parts.append(f'<span style="color:{color}; font-weight:bold;">{_html.escape(m.group(0))}</span>')
            pos = m.end()
        if pos < len(raw):
            parts.append(_html.escape(raw[pos:]))
        return "".join(parts), True

    def _make_item_icon_widget(
        self,
        text: str,
        *,
        object_name: str = "WsCardTitle",
        strikethrough: bool = False,
        centered: bool = False,
    ) -> QWidget:
        """Render item/reward text with official Warframe icons and Booster/Archon Shard color highlights."""
        raw = str(text or "")
        is_zh = _is_zh_lang(self._lang)
        strike_css = (
            f"text-decoration: line-through; color: #94A3B8; font-size: {self._fpx(12)}px; "
            f"background: transparent; border: none;"
        )

        def _make_text_lbl(
            seg_text: str,
            *,
            allow_wrap: bool = True,
            force_color: str = "",
        ) -> QLabel:
            if strikethrough:
                disp, is_rich = seg_text, False
            elif force_color:
                disp = f'<span style="color:{force_color}; font-weight:bold;">{_html.escape(seg_text)}</span>'
                is_rich = True
            else:
                disp, is_rich = self._highlight_reward_rich_text(seg_text, self._lang)
            lbl = QLabel(disp)
            lbl.setObjectName(object_name)
            if is_rich:
                lbl.setTextFormat(Qt.TextFormat.RichText)
            lbl.setWordWrap(allow_wrap)
            if centered:
                lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            if strikethrough:
                lbl.setStyleSheet(strike_css)
            return lbl

        def _make_icon_row(
            icon_key: str,
            icon_tip: str,
            label_text: str,
            *,
            force_color: str = "",
            icon_px: Optional[int] = None,
        ) -> QWidget:
            box = QWidget()
            box.setStyleSheet("background: transparent; border: none;")
            row = QHBoxLayout(box)
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(5)
            if centered:
                row.addStretch(1)
            ic = self._make_icon_lbl(icon_key, icon_tip, size_px=icon_px or max(20, self._fpx(21)))
            if ic is not None:
                row.addWidget(ic)
            if label_text:
                row.addWidget(
                    _make_text_lbl(
                        label_text,
                        allow_wrap=(len(label_text) > 22),
                        force_color=force_color,
                    )
                )
            row.addStretch(1)
            return box

        # Fast-path compact icon replacements (Arcane Packs, 6 Archon Shards, 7 Adapters, 5 Boosters, Special Formas)
        low = raw.lower()
        if "/" not in raw:
            # 1. 1999 Arcane Packs -> `[arcane_icon.png]` or `[arcane_icon.png] ×2`
            if "1999 赋能双倍包" in raw or "arcane enhancements: double pack" in low:
                return _make_icon_row("arcane_icon", raw, "×2", icon_px=max(22, self._fpx(22)))
            if "1999 赋能随机包" in raw or low == "arcane enhancements":
                return _make_icon_row("arcane_icon", raw, "", icon_px=max(22, self._fpx(22)))

            # 2. All 6 Archon Shards -> `[shard_<color>.png]` + color-styled `源力石` (`Shard`)
            shard_rules = (
                (("翠绿", "emerald", "green"), "shard_emerald", "#34D399"),
                (("深红", "赤红", "crimson", "red"), "shard_crimson", "#F87171"),
                (("琥珀", "amber", "yellow"), "shard_amber", "#FBBF24"),
                (("蔚蓝", "azure", "blue"), "shard_azure", "#38BDF8"),
                (("黄玉", "topaz", "orange"), "shard_topaz", "#FB923C"),
                (("紫晶", "violet"), "shard_violet", "#C084FC"),
            )
            if "源力石" in raw or "archon shard" in low or "archon crystal" in low:
                is_tau = "陶融" in raw or "tauforged" in low or "mythic" in low
                for tokens, skey, scol in shard_rules:
                    if any(tok in raw or tok in low for tok in tokens):
                        short_txt = _t(
                            self._lang,
                            "陶融源力石" if is_tau else "源力石",
                            "Tauforged Shard" if is_tau else "Shard",
                        )
                        return _make_icon_row(skey, raw, short_txt, force_color=scol, icon_px=max(22, self._fpx(22)))
                # Generic / random-color Archon Shard (e.g. Natahgasa weekly shop)
                return _make_icon_row("shard_crimson", raw, raw, icon_px=max(22, self._fpx(22)))

            # 3. 5 Arcane Adapters + 2 Exilus Adapters -> `[adapter_*.png]` + short clear slot name
            adapter_rules = (
                (("主要武器赋能槽", "primary arcane"), "adapter_primary_arcane", _t(self._lang, "主要武器", "Primary")),
                (("次要武器赋能槽", "secondary arcane"), "adapter_secondary_arcane", _t(self._lang, "次要武器", "Secondary")),
                (("近战武器赋能槽", "melee arcane"), "adapter_melee_arcane", _t(self._lang, "近战武器", "Melee")),
                (("增幅器赋能槽", "amp arcane"), "adapter_amp_arcane", _t(self._lang, "增幅器", "Amp")),
                (("空战武器赋能槽", "曲翼枪械赋能槽", "archgun arcane"), "adapter_archgun_arcane", _t(self._lang, "空战武器赋能槽连接器", "Archgun Arcane Adapter")),
                (("武器特殊功能槽", "exilus weapon"), "adapter_exilus_weapon", _t(self._lang, "武器功能槽", "Weapon Exilus")),
                (
                    ("战甲特殊功能器", "exilus adapter"),
                    "adapter_exilus_warframe",
                    _t(self._lang, "战甲特殊功能器", "Exilus Adapter"),
                ),
                (("战甲特殊功能槽", "exilus warframe"), "adapter_exilus_warframe", _t(self._lang, "战甲功能槽", "Warframe Exilus")),
            )
            for tokens, akey, short_lbl in adapter_rules:
                if any(tok in raw or tok in low for tok in tokens):
                    return _make_icon_row(akey, raw, short_lbl, icon_px=max(22, self._fpx(22)))

            # 4. 5 Boosters -> `[booster_*.png]` + color-highlighted booster label
            booster_rules = (
                (("资源掉落几率加成", "resource drop chance booster"), "booster_resource_drop"),
                (("mod 掉落几率加成", "mod drop chance booster"), "booster_mod_drop"),
                (("经验值加成", "经验加成", "affinity booster"), "booster_affinity"),
                (("资源数量加成", "resource booster"), "booster_resource"),
                (("星币加成", "credit booster"), "booster_credit"),
            )
            for tokens, bkey in booster_rules:
                if any(tok in raw or tok in low for tok in tokens):
                    return _make_icon_row(bkey, raw, raw, icon_px=max(20, self._fpx(21)))

        # Inline token replacement map: (regex, icon_key, tooltip, keep_text)
        # keep_text=False replaces the matched word with the icon (compact Kuva/Credits/Endo style);
        # keep_text=True renders the icon immediately before the matched currency/resource name.
        inline_specs = (
            (
                r"熵能赤毒" if is_zh else r"\bEntropic\s+Kuva\b",
                "entropic_kuva",
                _t(self._lang, "熵能赤毒", "Entropic Kuva"),
                True,
            ),
            (
                r"(?<!熵能)赤毒" if is_zh else r"(?<!Entropic )\bKuva\b",
                "kuva",
                _t(self._lang, "赤毒", "Kuva"),
                False,
            ),
            (
                r"星币箱?(?!加成)" if is_zh else r"\bCredits(?:\s+Cache)?\b",
                "credits",
                _t(self._lang, "星币", "Credits"),
                False,
            ),
            (
                r"内融核心" if is_zh else r"\bEndo\b",
                "endo",
                _t(self._lang, "内融核心", "Endo"),
                False,
            ),
            (
                r"裂罅碎(?:片|银)" if is_zh else r"\bRiven\s+Slivers?\b",
                "riven_sliver",
                _t(self._lang, "裂罅碎片", "Riven Sliver"),
                True,
            ),
            (
                r"苦栓" if is_zh else r"\bPathos\s+Clamps?\b",
                "pathos_clamp",
                _t(self._lang, "苦栓", "Pathos Clamp"),
                True,
            ),
            (
                r"蜘蛛壳" if is_zh else r"\bScuttler\s+Husks?\b",
                "scuttler_husk",
                _t(self._lang, "蜘蛛壳", "Scuttler Husk"),
                True,
            ),
            (
                r"虚空羽翎(?:·羽冠)?" if is_zh else r"\bVoidplume\s+Pinions?\b",
                "voidplume_pinion",
                _t(self._lang, "虚空羽翎·羽冠", "Voidplume Pinion"),
                True,
            ),
            (
                r"钢铁精华" if is_zh else r"\bSteel\s+Essence\b",
                "steel_essence",
                _t(self._lang, "钢铁精华", "Steel Essence"),
                True,
            ),
            (
                r"跳动心弦" if is_zh else r"\bBeating\s+Heartstrings?\b",
                "beating_heartstrings",
                _t(self._lang, "跳动心弦", "Beating Heartstrings"),
                True,
            ),
            (
                r"铁离石" if is_zh else r"\bFergolyte\b",
                "fergolyte",
                _t(self._lang, "铁离石", "Fergolyte"),
                True,
            ),
            (
                r"墨痕" if is_zh else r"\bAtramentum\b",
                "atramentum",
                _t(self._lang, "墨痕", "Atramentum"),
                True,
            ),
            (
                r"猩红天赋" if is_zh else r"\bCrimson(?:\s+Talents?)?\b",
                "crimson_talent",
                _t(self._lang, "猩红天赋", "Crimson Talent"),
                True,
            ),
            (
                r"翠绿天赋" if is_zh else r"\bEmerald(?:\s+Talents?)?\b",
                "emerald_talent",
                _t(self._lang, "翠绿天赋", "Emerald Talent"),
                True,
            ),
            (
                r"活体心室" if is_zh else r"\bLive\s+Heartcells?\b",
                "live_heartcell",
                _t(self._lang, "活体心室", "Live Heartcell"),
                True,
            ),
            (
                r"虚空光体" if is_zh else r"\bVoid\s+Traces?\b",
                "void_traces",
                _t(self._lang, "虚空光体", "Void Traces"),
                True,
            ),
            (
                r"提纯拉沙利" if is_zh else r"\bDistilled\s+Lashali\b",
                "distilled_lashali",
                _t(self._lang, "提纯拉沙利", "Distilled Lashali"),
                True,
            ),
        )
        multi_specs = (
            (r"银土豆" if is_zh else r"\bCatalyst\b", "catalyst", _t(self._lang, "奥罗金催化剂", "Orokin Catalyst"), False),
            (r"金土豆" if is_zh else r"\bReactor\b", "reactor", _t(self._lang, "奥罗金反应堆", "Orokin Reactor"), False),
            (r"紫卡" if is_zh else r"\bRiven\b", "riven", _t(self._lang, "裂罅 Mod", "Riven Mod"), False),
        )
        compound_specs = (
            (r"奥罗金催化剂(?:蓝图)?" if is_zh else r"\bOrokin\s+Catalyst(?:\s+Blueprint)?\b", "catalyst", _t(self._lang, "奥罗金催化剂", "Orokin Catalyst"), True),
            (r"奥罗金反应堆(?:蓝图)?" if is_zh else r"\bOrokin\s+Reactor(?:\s+Blueprint)?\b", "reactor", _t(self._lang, "奥罗金反应堆", "Orokin Reactor"), True),
            (r"暗影福马(?:蓝图)?" if is_zh else r"\bUmbra\s+Forma(?:\s+Blueprint)?\b", "forma_umbra", _t(self._lang, "暗影福马", "Umbra Forma"), True),
            (r"全能福马(?:蓝图)?" if is_zh else r"\bOmni\s+Forma(?:\s+Blueprint)?\b", "forma_omni", _t(self._lang, "全能福马", "Omni Forma"), True),
            (r"架式福马(?:蓝图)?" if is_zh else r"\bStance\s+Forma(?:\s+Blueprint)?\b", "forma_stance", _t(self._lang, "架式福马", "Stance Forma"), True),
            (r"(?<!暗影)(?<!全能)(?<!架式)福马(?:蓝图)?" if is_zh else r"(?<!Umbra )(?<!Omni )(?<!Stance )\bForma(?:\s+Blueprint)?\b", "forma", _t(self._lang, "福马", "Forma"), True),
        )
        is_compound_reward = ("+" in raw) or (" vs " in low)
        active_inline = inline_specs + (multi_specs if "/" in raw else ()) + (compound_specs if is_compound_reward else ())

        combined_pat = "|".join(f"(?P<tok{i}>{pat})" for i, (pat, _, _, _) in enumerate(active_inline))
        matches = list(re.finditer(combined_pat, raw, flags=re.IGNORECASE)) if combined_pat else []

        # Prefix icon for single named items (Riven Transmuter, Riven Cipher, Riven Mod, Catalyst, Reactor, 4 Formas)
        prefix_icon_key = ""
        prefix_icon_tip = ""
        if "/" not in raw and not is_compound_reward:
            if "裂罅碎" in raw or "riven sliver" in low:
                prefix_icon_key, prefix_icon_tip = "", ""
            elif "裂罅转换器" in raw or "riven transmuter" in low:
                prefix_icon_key, prefix_icon_tip = "riven_transmuter", _t(self._lang, "裂罅转换器", "Riven Transmuter")
            elif "裂罅破解器" in raw or "riven cipher" in low:
                prefix_icon_key, prefix_icon_tip = "riven_cipher", _t(self._lang, "裂罅破解器", "Veiled Riven Cipher")
            elif "裂罅" in raw or "紫卡" in raw or "riven" in low:
                prefix_icon_key, prefix_icon_tip = "riven", _t(self._lang, "裂罅 Mod", "Riven Mod")
            elif "银土豆" in raw or "催化剂" in raw or "catalyst" in low:
                prefix_icon_key, prefix_icon_tip = "catalyst", _t(self._lang, "奥罗金催化剂", "Orokin Catalyst")
            elif "金土豆" in raw or "反应堆" in raw or "reactor" in low:
                prefix_icon_key, prefix_icon_tip = "reactor", _t(self._lang, "奥罗金反应堆", "Orokin Reactor")
            elif "全能福马" in raw or "全能 forma" in low or "全能forma" in low or "omni forma" in low:
                prefix_icon_key, prefix_icon_tip = "forma_omni", _t(self._lang, "全能福马", "Omni Forma")
            elif "暗影福马" in raw or "暗影 forma" in low or "暗影forma" in low or "umbra forma" in low:
                prefix_icon_key, prefix_icon_tip = "forma_umbra", _t(self._lang, "暗影福马", "Umbra Forma")
            elif "架式福马" in raw or "架式 forma" in low or "架式forma" in low or "stance forma" in low:
                prefix_icon_key, prefix_icon_tip = "forma_stance", _t(self._lang, "架式福马", "Stance Forma")
            elif "福马" in raw or "forma" in low:
                prefix_icon_key, prefix_icon_tip = "forma", _t(self._lang, "福马", "Forma")
            elif "荧尘" in raw or "vosfor" in low:
                prefix_icon_key, prefix_icon_tip = "arcane_icon", _t(self._lang, "荧尘", "Vosfor")
            elif "阿耶" in raw or re.search(r"\baya\b", low):
                prefix_icon_key, prefix_icon_tip = "aya", _t(self._lang, "阿耶精华", "Aya")

        if not matches and not prefix_icon_key:
            return _make_text_lbl(raw, allow_wrap=(not centered or len(raw) > 20))

        box = QWidget()
        box.setStyleSheet("background: transparent; border: none;")
        row = QHBoxLayout(box)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        if centered:
            row.addStretch(1)

        if prefix_icon_key:
            ic_pre = self._make_icon_lbl(prefix_icon_key, prefix_icon_tip, size_px=max(18, self._fpx(19)))
            if ic_pre is not None:
                row.addWidget(ic_pre, 0, Qt.AlignmentFlag.AlignVCenter)

        if matches:
            pos = 0
            for m in matches:
                seg = raw[pos : m.start()].strip()
                if seg:
                    row.addWidget(_make_text_lbl(seg, allow_wrap=False), 0, Qt.AlignmentFlag.AlignVCenter)
                for i, (_pat, ikey, itip, keep_text) in enumerate(active_inline):
                    if m.group(f"tok{i}") is not None:
                        ic = self._make_icon_lbl(ikey, itip, size_px=max(17, self._fpx(18)))
                        if ic is not None:
                            row.addWidget(ic, 0, Qt.AlignmentFlag.AlignVCenter)
                            if keep_text:
                                row.addWidget(_make_text_lbl(m.group(0), allow_wrap=False), 0, Qt.AlignmentFlag.AlignVCenter)
                        else:
                            row.addWidget(_make_text_lbl(m.group(0), allow_wrap=False), 0, Qt.AlignmentFlag.AlignVCenter)
                        break
                pos = m.end()
            tail = raw[pos:].strip()
            if tail:
                row.addWidget(_make_text_lbl(tail, allow_wrap=False), 0, Qt.AlignmentFlag.AlignVCenter)
        else:
            row.addWidget(_make_text_lbl(raw, allow_wrap=(not centered or len(raw) > 20)), 0, Qt.AlignmentFlag.AlignVCenter)

        row.addStretch(1)
        return box

    @staticmethod
    def _clean_reward_wiki_name(raw: str) -> str:
        """Normalize reward/item name (strip quantities/suffixes & reverse-lookup Chinese -> English)."""
        s = str(raw or "").strip()
        if not s:
            return ""
        return normalize_wiki_title(s) or s

    def _infer_reward_icon_category(self, raw_en: str, disp_name: str = "") -> str:
        """Infer the exact Phase 1.7 Text Icon key for an alert/invasion/SP reward string."""
        raw = str(raw_en or "").strip()
        low = raw.lower()
        disp = str(disp_name or "").strip()
        if "catalyst" in low or "催化剂" in disp or "银土豆" in disp:
            return "orokin_catalyst"
        if "reactor" in low or "反应堆" in disp or "金土豆" in disp:
            return "orokin_reactor"
        if "forma" in low or "福马" in disp:
            return "forma"
        if "steel essence" in low or "钢铁精华" in disp:
            return "steel_essence"
        if re.search(r"\baya\b", low) or "阿耶" in disp:
            return "aya"
        if any(
            k in low
            for k in (
                "fieldron",
                "detonite",
                "mutagen",
                "kuva",
                "endo",
                "nitain",
                "orokin cell",
                "argon",
                "neural",
                "neurode",
                "tellurium",
                "plastids",
                "polymer",
                "alloy",
                "ferrite",
                "rubedo",
                "credits",
                "void traces",
                "riven sliver",
            )
        ) or any(k in disp for k in ("电磁力场", "爆燃喷射", "突变原", "赤毒", "内融核心", "泥炭")):
            return "resource"
        clean_en = self._clean_reward_wiki_name(raw)
        cat = infer_item_category_key(en_name=raw or clean_en, zh_name=disp)
        if cat != "default":
            return cat
        if "blueprint" in low or "component" in low or "蓝图" in disp or "部件" in disp:
            return "modular"
        return "resource"

    def _make_reward_box(
        self,
        text: str,
        *,
        object_name: str = "WsCardTitle",
        centered: bool = True,
        tier_border: str = "",
        clickable_icon: Optional[QWidget] = None,
    ) -> QFrame:
        """Wrap an individual reward or option inside a clean centered bordered box (with optional tier border)."""
        tb = (tier_border or "").strip().lower()
        if tb == "rainbow":
            box: QFrame = RainbowBorderFrame(radius=7.0, border_width=2.4)
        else:
            box = QFrame()
        box.setObjectName("WsRewardBox")
        if tb:
            box.setProperty("tier_border", tb)
        tier_css_map = {
            "gold": "QFrame#WsRewardBox { background-color: rgba(245, 197, 66, 20); border: 2px solid #F5C542; border-radius: 7px; }",
            "silver": "QFrame#WsRewardBox { background-color: rgba(203, 213, 225, 15); border: 2px solid #CBD5E1; border-radius: 7px; }",
            "bronze": "QFrame#WsRewardBox { background-color: rgba(205, 127, 50, 18); border: 2px solid #CD7F32; border-radius: 7px; }",
            "gray": "QFrame#WsRewardBox { background-color: rgba(100, 116, 139, 14); border: 1.5px solid #64748B; border-radius: 7px; }",
        }
        if tb in tier_css_map:
            box.setStyleSheet(tier_css_map[tb])
        lay = QHBoxLayout(box)
        lay.setContentsMargins(8, 5, 8, 5)
        lay.setSpacing(6)
        if clickable_icon is not None:
            clickable_icon.setParent(box)
            lay.addWidget(clickable_icon, 0, Qt.AlignmentFlag.AlignVCenter)
        lay.addWidget(self._make_item_icon_widget(text, object_name=object_name, centered=centered), stretch=1)
        return box

    def _on_scroll_range_changed(self, _min_val: int, max_val: int) -> None:
        if self._pending_scroll_restore is not None and max_val > 0:
            target = self._pending_scroll_restore
            self._pending_scroll_restore = None
            self._restore_scroll_value(target)

    def _on_scroll_restore_timeout(self) -> None:
        target = self._scroll_restore_target
        self._scroll_restore_target = None
        if target is not None:
            self._finish_pending_scroll_restore(target)

    def _finish_pending_scroll_restore(self, target_val: int) -> None:
        if self._pending_scroll_restore == target_val:
            self._pending_scroll_restore = None
            self._restore_scroll_value(target_val)

    def _restore_scroll_value(self, target_val: int) -> None:
        if not hasattr(self, "_scroll_area"):
            return
        try:
            sb = self._scroll_area.verticalScrollBar()
            if sb is None:
                return
            clamped = max(sb.minimum(), min(sb.maximum(), int(target_val)))
            sb.setValue(clamped)
        except RuntimeError:
            return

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

    # 1. Overview (All sections collapsible/expandable)
    def _render_overview(self, snap: WorldstateSnapshot) -> None:
        lang = self._lang
        now_utc = self._aligned_now_utc()
        if snap.cycles:
            snap.cycles = [advance_cycle_to_now(c, now=now_utc) for c in snap.cycles]

        # Collapsible Open-World Cycles
        def _build_cycles() -> None:
            if not snap.cycles:
                return
            grid = QGridLayout()
            grid.setSpacing(8)
            for idx, cyc in enumerate(snap.cycles):
                card, lay = self._make_card(highlight=cyc.highlight_alert)
                top = QHBoxLayout()
                top.setSpacing(6)
                title = QLabel(cyc.name_zh if _is_zh_lang(lang) else cyc.name_en)
                title.setObjectName("WsCardTitle")
                top.addWidget(title, stretch=1)

                state_tip = localize_cycle_state(cyc.state_raw, lang)
                icon_w = CycleStateIconWidget(cyc.state_raw, tooltip_text=state_tip, size_px=28)
                top.addWidget(icon_w)
                lay.addLayout(top)

                lay.addWidget(
                    self._make_countdown_label(
                        cyc.expiry_utc,
                        zh_prefix="距离切换：",
                        en_prefix="Next switch: ",
                    )
                )
                lay.addWidget(self._make_cycle_progress_bar(cyc))

                if cyc.highlight_alert:
                    eid_tip = QLabel(_t(lang, "⚡ 夜灵平野夜晚：可狩猎三傻", "⚡ Cetus Night: Eidolon Hunt active"))
                    eid_tip.setWordWrap(True)
                    eid_color = "#B45309" if self._is_light_theme() else "#FDE68A"
                    eid_tip.setStyleSheet(
                        f"color: {eid_color}; font-size: {self._fpx(11)}px; font-weight: 600; background: transparent; border: none;"
                    )
                    lay.addWidget(eid_tip)
                if cyc.extra_note:
                    note = QLabel(cyc.extra_note)
                    note.setWordWrap(True)
                    note.setObjectName("WsCardMeta")
                    lay.addWidget(note)

                grid.addWidget(card, idx // 2, idx % 2)
            self._body_lay.addLayout(grid)

        self._add_collapsible_section(
            "ov_cycles",
            _t(lang, "⏱ 开放世界与星球时间循环", "⏱ Open-World & Planet Cycles"),
            _build_cycles,
        )

        # Collapsible Pinned High-Value Rare Invasions / Alerts (hide completed)
        done_ids = self._task_completions.completed_ids(now=now_utc)
        claimed_ids = self._weekly_claims.claimed_ids(week_key=current_weekly_reset_key(now_utc))

        active_invs = [
            iv for iv in snap.invasions
            if self._build_task_key("invasion", f"{iv.node}:{iv.desc}:{iv.attacker_reward}:{iv.defender_reward}") not in done_ids
        ]
        active_alerts = [
            al for al in snap.alerts
            if not is_expired(al.expiry_utc, now=now_utc)
            and self._build_task_key("alert", f"{al.node}:{al.description}:{al.reward}", al.expiry_utc) not in done_ids
        ]
        rare_invs = [
            iv for iv in active_invs
            if is_high_value_reward(iv.attacker_reward) or is_high_value_reward(iv.defender_reward)
        ]
        rare_alerts = [
            al for al in active_alerts
            if is_high_value_reward(al.reward)
        ]
        if rare_invs or rare_alerts:
            def _build_pinned() -> None:
                pin_card, pin_lay = self._make_card(highlight=True)
                for al in rare_alerts:
                    r_lbl = QLabel(
                        _t(
                            lang,
                            f"🔔 警报：{localize_item_name(al.reward, lang)} · {localize_planet_node(al.node, lang)}",
                            f"🔔 Alert: {al.reward} · {al.node}",
                        )
                    )
                    r_lbl.setWordWrap(True)
                    r_lbl.setObjectName("WsCardTitle")
                    pin_lay.addWidget(r_lbl)
                for iv in rare_invs:
                    att_r = localize_item_name(iv.attacker_reward, lang) or "-"
                    def_r = localize_item_name(iv.defender_reward, lang) or "-"
                    desc = def_r if iv.vs_infested else f"{att_r} vs {def_r}"
                    r_lbl = QLabel(
                        _t(
                            lang,
                            f"🚨 入侵 ({iv.completion_pct:.0f}%)：{desc} · {localize_planet_node(iv.node, lang)}",
                            f"🚨 Invasion ({iv.completion_pct:.0f}%): {desc} · {iv.node}",
                        )
                    )
                    r_lbl.setWordWrap(True)
                    r_lbl.setObjectName("WsCardTitle")
                    pin_lay.addWidget(r_lbl)
                jump_row = QHBoxLayout()
                jump_row.addStretch(1)
                btn_go_inv = QPushButton(_t(lang, "前往入侵与警报 →", "Open Invasions & Alerts →"))
                btn_go_inv.setObjectName("SecondaryBtn")
                btn_go_inv.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                btn_go_inv.clicked.connect(lambda: self.set_subview("invasions"))
                jump_row.addWidget(btn_go_inv)
                pin_lay.addLayout(jump_row)
                self._body_lay.addWidget(pin_card)

            self._add_collapsible_section(
                "ov_pinned",
                _t(lang, "★ 高价值稀有奖励提醒（置顶）", "★ High-Value Rewards (Pinned)"),
                _build_pinned,
            )

        # Collapsible Void Trader Quick Status
        if snap.void_trader is not None:
            vt = snap.void_trader

            def _build_baro_quick() -> None:
                card, lay = self._make_card(highlight=vt.is_active)
                row = QHBoxLayout()
                loc_str = localize_planet_node(vt.location, lang) or "-"
                baro_name = _t(lang, "虚空商人 Baro Ki'Teer", vt.character)
                if vt.is_active:
                    ttl = QLabel(
                        _t(
                            lang,
                            f"✨ {baro_name} 已抵达 · {loc_str}（共 {len(vt.inventory)} 件商品）",
                            f"✨ {baro_name} is HERE · {loc_str} ({len(vt.inventory)} items)",
                        )
                    )
                else:
                    ttl = QLabel(
                        _t(
                            lang,
                            f"🛸 {baro_name} 尚未抵达 · 预定地点：{loc_str}",
                            f"🛸 {baro_name} is away · Next relay: {loc_str}",
                        )
                    )
                ttl.setObjectName("WsCardTitle")
                ttl.setWordWrap(True)
                row.addWidget(ttl, stretch=1)
                btn_baro = QPushButton(_t(lang, "查看详情 →", "Details →"))
                btn_baro.setObjectName("SecondaryBtn")
                btn_baro.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                btn_baro.clicked.connect(lambda: self.set_subview("baro_news"))
                row.addWidget(btn_baro)
                lay.addLayout(row)

                if vt.is_active:
                    lay.addWidget(self._make_countdown_label(vt.expiry_utc, zh_prefix="距离离开：", en_prefix="Departs in: "))
                else:
                    lay.addWidget(self._make_countdown_label(vt.activation_utc, zh_prefix="距离抵达：", en_prefix="Arrives in: "))
                self._body_lay.addWidget(card)

            self._add_collapsible_section(
                "ov_baro",
                _t(lang, "虚空商人（奸商）", "Void Trader (Baro Ki'Teer)"),
                _build_baro_quick,
                icon_name="gem",
            )

        # Collapsible Steel Path Weekly & Darvo Daily Deal (hide if claimed/completed)
        show_sp = bool(snap.steel_path) and ("teshin_featured" not in claimed_ids)
        active_deals = [
            dd for dd in snap.daily_deals
            if self._build_task_key("darvo", dd.item, dd.expiry_utc) not in done_ids
        ]
        show_darvo = bool(active_deals)
        if show_sp or show_darvo:
            def _build_sp_deal() -> None:
                narrow = self._is_deals_narrow()
                self._deals_narrow_layout = narrow
                dual_grid = QGridLayout()
                dual_grid.setSpacing(8)
                deal_cards: List[QWidget] = []
                if show_sp and snap.steel_path:
                    sp = snap.steel_path
                    c_sp, l_sp = self._make_card()
                    sp_hdr = QHBoxLayout()
                    sp_hdr.setSpacing(6)
                    t_sp = QLabel(_t(lang, "泰辛钢铁精华周常", "Teshin Steel Path Weekly"))
                    t_sp.setObjectName("WsCardTitle")
                    t_sp.setWordWrap(True)
                    t_sp.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
                    sp_hdr.addWidget(t_sp, stretch=1)
                    btn_sp_claim = QPushButton(_t(lang, "✓ 已兑换", "✓ Claimed"))
                    btn_sp_claim.setObjectName("SecondaryBtn")
                    btn_sp_claim.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                    btn_sp_claim.setCursor(Qt.CursorShape.PointingHandCursor)
                    btn_sp_claim.setProperty("weekly_item_id", "teshin_featured")
                    btn_sp_claim.clicked.connect(lambda _c=False: self._on_claim_weekly_vendor("teshin_featured"))
                    sp_hdr.addWidget(btn_sp_claim)
                    l_sp.addLayout(sp_hdr)
                    sp_name = localize_item_name(sp.reward_name, lang)
                    sp_row = QHBoxLayout()
                    sp_row.setContentsMargins(0, 0, 0, 0)
                    sp_row.setSpacing(6)
                    sp_clean_en = self._clean_reward_wiki_name(sp.reward_name)
                    sp_ic = IconManager.instance().create_clickable_icon(
                        self._infer_reward_icon_category(sp.reward_name, sp_name),
                        sp_name,
                        wiki_name=sp_clean_en or sp.reward_name,
                        en_name=sp_clean_en or sp.reward_name,
                        zh_name=sp_name,
                        size=20,
                        lang=lang,
                        theme_colors=self._theme_colors,
                    )
                    sp_row.addWidget(sp_ic, 0, Qt.AlignmentFlag.AlignVCenter)
                    v_sp = self._make_item_icon_widget(
                        _t(lang, f"{sp_name}（{sp.cost} 钢铁精华）", f"{sp_name} ({sp.cost} Steel Essence)"),
                        object_name="WsCardMeta",
                        centered=False,
                    )
                    sp_row.addWidget(v_sp, stretch=1)
                    l_sp.addLayout(sp_row)
                    l_sp.addWidget(self._make_countdown_label(sp.expiry_utc, zh_prefix="剩余：", en_prefix="Left: "))
                    deal_cards.append(c_sp)
                if show_darvo and active_deals:
                    dd = active_deals[0]
                    dd_key = self._build_task_key("darvo", dd.item, dd.expiry_utc)
                    rem = max(0, dd.total - dd.sold)
                    c_dd, l_dd = self._make_card()
                    dd_hdr = QHBoxLayout()
                    dd_hdr.setSpacing(6)
                    t_dd = QLabel(_t(lang, f"Darvo 特惠 (-{dd.discount}%)", f"Darvo Deal (-{dd.discount}%)"))
                    t_dd.setObjectName("WsCardTitle")
                    t_dd.setWordWrap(True)
                    t_dd.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
                    dd_hdr.addWidget(t_dd, stretch=1)
                    dd_hdr.addWidget(self._make_task_complete_btn(dd_key, is_done=False, expiry_utc=dd.expiry_utc))
                    l_dd.addLayout(dd_hdr)
                    dd_name = localize_item_name(dd.item, lang)
                    v_dd = QLabel(
                        _t(
                            lang,
                            f"{dd_name} · {dd.sale_price} 白金（原价 {dd.original_price}）· 库存 {rem}/{dd.total}",
                            f"{dd_name} · {dd.sale_price}p (was {dd.original_price}p) · Stock {rem}/{dd.total}",
                        )
                    )
                    v_dd.setWordWrap(True)
                    v_dd.setObjectName("WsCardMeta")
                    l_dd.addWidget(v_dd)
                    l_dd.addWidget(self._make_countdown_label(dd.expiry_utc, zh_prefix="剩余：", en_prefix="Left: "))
                    deal_cards.append(c_dd)
                if narrow or len(deal_cards) <= 1:
                    for row_i, card_w in enumerate(deal_cards):
                        dual_grid.addWidget(card_w, row_i, 0)
                    dual_grid.setColumnStretch(0, 1)
                else:
                    for col_i, card_w in enumerate(deal_cards):
                        dual_grid.addWidget(card_w, 0, col_i)
                        dual_grid.setColumnStretch(col_i, 1)
                self._body_lay.addLayout(dual_grid)

            self._add_collapsible_section(
                "ov_deals",
                _t(lang, "本周钢铁奖励 & 今日特惠", "Steel Path Weekly & Daily Deal"),
                _build_sp_deal,
                icon_name="flame",
            )

        # Collapsible Clickable Quick-Jump Overview Rows (hide completed/claimed items)
        live_fissures = [f for f in snap.fissures if not is_expired(f.expiry_utc, now=now_utc)]
        live_events = [ev for ev in snap.events if not is_expired(ev.expiry_utc, now=now_utc)]
        sp_fissures = sum(1 for f in live_fissures if f.is_hard)

        jump_items: List[Tuple[str, str]] = []
        if live_fissures:
            has_fissure_icon = IconManager.instance().get_static_icon_path("void_fissure") is not None
            jump_items.append(
                (
                    "fissures",
                    _t(
                        lang,
                        f"虚空裂缝：{len(live_fissures)} 个活跃（含钢铁之路 {sp_fissures} 个）  →",
                        f"Void Fissures: {len(live_fissures)} active ({sp_fissures} Steel Path)  →",
                    )
                    if has_fissure_icon
                    else _t(
                        lang,
                        f"✦ 虚空裂缝：{len(live_fissures)} 个活跃（含钢铁之路 {sp_fissures} 个）  →",
                        f"✦ Void Fissures: {len(live_fissures)} active ({sp_fissures} Steel Path)  →",
                    ),
                )
            )
        if active_invs or active_alerts or live_events:
            jump_items.append(
                (
                    "invasions",
                    _t(
                        lang,
                        f"入侵 / 警报 / 活动：{len(active_invs)} 入侵（{len(rare_invs)} 稀有）· {len(active_alerts)} 警报 · {len(live_events)} 活动  →",
                        f"Invasions / Alerts / Events: {len(active_invs)} invasions ({len(rare_invs)} rare) · {len(active_alerts)} alerts · {len(live_events)} events  →",
                    ),
                )
            )

        if snap.sortie or snap.archon_hunt or snap.archimedeas or snap.circuit or snap.calendar:
            parts: List[str] = []
            if snap.sortie:
                s_key = self._build_task_key("sortie", snap.sortie.boss, snap.sortie.expiry_utc)
                if s_key not in done_ids:
                    parts.append(_t(lang, f"突击：{localize_boss(snap.sortie.boss, lang)}", f"Sortie: {snap.sortie.boss}"))
            if snap.archon_hunt:
                a_key = self._build_task_key("archon", snap.archon_hunt.boss, snap.archon_hunt.expiry_utc)
                if a_key not in done_ids:
                    parts.append(_t(lang, f"执刑官：{localize_boss(snap.archon_hunt.boss, lang)}", f"Archon: {snap.archon_hunt.boss}"))
            if snap.circuit:
                c_exp = snap.circuit.expiry_utc or compute_next_weekly_reset_utc(now_utc)
                c_key = self._build_task_key("circuit", current_weekly_reset_key(now_utc), c_exp)
                if c_key not in done_ids:
                    parts.append(_t(lang, "无尽回廊", "Circuit"))
            if snap.calendar:
                cal_exp = snap.calendar.expiry_utc or compute_next_weekly_reset_utc(now_utc)
                cal_ident = f"{snap.calendar.season}_{snap.calendar.year_iteration}"
                cal_key = self._build_task_key("calendar", cal_ident, cal_exp)
                if cal_key not in done_ids:
                    parts.append(_t(lang, "1999日历", "1999 Calendar"))
            if snap.archimedeas:
                rem_arch = [
                    ar for ar in snap.archimedeas
                    if self._build_task_key("archimedea", ar.kind, ar.expiry_utc) not in done_ids
                ]
                if rem_arch:
                    parts.append(_t(lang, f"科研：{len(rem_arch)} 项", f"Archimedea: {len(rem_arch)}"))
            if parts:
                jump_items.append(("sortie", "  ·  ".join(parts) + "  →"))

        if snap.nightwave:
            rem_nw = [
                ch for ch in (snap.nightwave.challenges or [])
                if self._build_task_key("nightwave", ch.title, ch.expiry_utc) not in done_ids
            ]
            if rem_nw:
                jump_items.append(
                    (
                        "nightwave",
                        _t(
                            lang,
                            f"午夜电波与赏金：{len(rem_nw)} 项待完成 · {len(snap.syndicates)} 个赏金枢纽  →",
                            f"Nightwave & Bounties: {len(rem_nw)} remaining · {len(snap.syndicates)} hubs  →",
                        ),
                    )
                )

        if jump_items:
            def _build_summary() -> None:
                icon_mgr = IconManager.instance()
                has_fissure_icon = icon_mgr.get_static_icon_path("void_fissure") is not None
                fissure_col = str(self._theme_colors.get("text", "#F3ECFF"))
                for target_view, text_lbl in jump_items:
                    jb = QPushButton(text_lbl)
                    jb.setObjectName("WsJumpRow")
                    jb.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                    if target_view == "fissures" and has_fissure_icon:
                        px = max(16, self._fpx(16))
                        jb.setIcon(icon_mgr.get_tinted_qicon("void_fissure", size=px, color_hex=fissure_col))
                        jb.setIconSize(QSize(px, px))
                    else:
                        _j_map = {"invasions": "alert", "sortie": "swords", "nightwave": "radio"}
                        _jg = _j_map.get(target_view, "")
                        if _jg:
                            jb.setIcon(icon_mgr.get_mono_glyph_icon(_jg, size=15, color_hex=self._theme_colors.get("text", "#181818")))
                            jb.setIconSize(QSize(15, 15))
                    jb.setCursor(Qt.CursorShape.PointingHandCursor)
                    jb.clicked.connect(lambda _c=False, tv=target_view: self.set_subview(tv))
                    self._body_lay.addWidget(jb)

            self._add_collapsible_section(
                "ov_summary",
                _t(lang, "当前活跃轮换速览（点击直达）", "Active Rotations (Click to Jump)"),
                _build_summary,
                icon_name="pin",
            )

    _COMMON_FISSURE_MISSIONS: Tuple[str, ...] = (
        "Capture",
        "Extermination",
        "Rescue",
        "Sabotage",
        "Defense",
        "Survival",
        "Disruption",
        "Mobile Defense",
        "Interception",
        "Excavation",
        "Spy",
        "Void Cascade",
        "Void Flood",
        "Void Armageddon",
        "Alchemy",
        "Mirror Defense",
        "Skirmish",
        "Volatile",
        "Orphix",
        "Assault",
        "Convoy_defense",
    )

    @staticmethod
    def _canonical_fissure_mission(mission_type: str) -> str:
        raw = str(mission_type or "").strip()
        low = raw.lower()
        if low in ("exterminate", "extermination"):
            return "Extermination"
        if low in ("convoy_defense", "convoy defense"):
            return "Convoy_defense"
        return raw

    def _active_fissure_filter_tags(self) -> List[str]:
        """Collect concise human-readable tags for all currently active fissure filters."""
        lang = self._lang
        tags: List[str] = []
        mode_labels = {
            "normal": _t(lang, "普通星图", "Normal"),
            "sp": _t(lang, "钢铁之路", "Steel Path"),
            "storm": _t(lang, "虚空风暴", "Void Storm"),
            "tau": _t(lang, "Tau", "Tau"),
        }
        for mkey in self._VALID_FISSURE_MODES:
            if mkey in self._fissure_modes and mkey in mode_labels:
                tags.append(mode_labels[mkey])
        for tkey in self._VALID_FISSURE_TIERS:
            if tkey in self._fissure_tiers:
                tags.append(localize_tier(tkey, lang))
        for ms in sorted(self._fissure_missions):
            tags.append(localize_mission_type(ms, lang))
        if self._fissure_search.strip():
            tags.append(f'"{self._fissure_search.strip()}"')
        return tags

    # 2. Void Fissures (Multi-select mode / tier / mission chips + collapsible filter panel + faction icons)
    def _render_fissures(self, snap: WorldstateSnapshot) -> None:
        lang = self._lang
        now_utc = self._aligned_now_utc()
        live_fissures = [f for f in snap.fissures if not is_expired(f.expiry_utc, now=now_utc)]
        hidden_expired = len(snap.fissures) - len(live_fissures)

        active_tags = self._active_fissure_filter_tags()
        fissure_box_collapsed = self.is_section_collapsed("fissure_filter_box")
        sel_tag = ""
        total_active_chips = len(self._fissure_modes) + len(self._fissure_tiers) + len(self._fissure_missions)
        if not fissure_box_collapsed and total_active_chips > 0:
            sel_tag = _t(
                lang,
                f"（已选 {total_active_chips} 项）",
                f" ({total_active_chips} selected)",
            )

        def _build_fissure_filters() -> None:
            filt_card, filt_lay = self._make_card()

            # Row 1: Multi-select Mode pills + Reset button (empty set = All)
            mode_row = QHBoxLayout()
            mode_row.setSpacing(5)
            btn_all_mode = QPushButton(_t(lang, "全部", "All"))
            btn_all_mode.setObjectName("WsFilterPill")
            btn_all_mode.setProperty("fissure_filter_group", "mode")
            btn_all_mode.setCheckable(True)
            btn_all_mode.setChecked(not self._fissure_modes)
            btn_all_mode.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn_all_mode.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_all_mode.clicked.connect(lambda _c=False: self._set_fissure_mode("all"))
            mode_row.addWidget(btn_all_mode)

            modes = (
                ("normal", _t(lang, "普通星图", "Normal")),
                ("sp", _t(lang, "钢铁之路", "Steel Path")),
                ("storm", _t(lang, "虚空风暴", "Void Storm")),
                ("tau", _t(lang, "Tau", "Tau")),
            )
            for mkey, mlabel in modes:
                b = QPushButton(mlabel)
                b.setObjectName("WsFilterPill")
                b.setProperty("fissure_filter_group", "mode")
                b.setCheckable(True)
                b.setChecked(mkey in self._fissure_modes)
                b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                b.setCursor(Qt.CursorShape.PointingHandCursor)
                b.clicked.connect(lambda _c=False, k=mkey: self._toggle_fissure_mode(k))
                mode_row.addWidget(b)

            mode_row.addStretch(1)
            btn_reset = QPushButton(_t(lang, "↺ 重置", "↺ Reset"))
            btn_reset.setObjectName("SecondaryBtn")
            btn_reset.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn_reset.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_reset.setToolTip(_t(lang, "重置全部裂缝筛选条件", "Reset all fissure filters"))
            btn_reset.clicked.connect(self._reset_fissure_filters)
            mode_row.addWidget(btn_reset)
            filt_lay.addLayout(mode_row)

            # Row 2: Multi-select Tier pills (empty set = All Tiers)
            tier_row = QHBoxLayout()
            tier_row.setSpacing(5)
            btn_all_tier = QPushButton(_t(lang, "全部纪元", "All Tiers"))
            btn_all_tier.setObjectName("WsFilterPill")
            btn_all_tier.setProperty("fissure_filter_group", "tier")
            btn_all_tier.setCheckable(True)
            btn_all_tier.setChecked(not self._fissure_tiers)
            btn_all_tier.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn_all_tier.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_all_tier.clicked.connect(lambda _c=False: self._set_fissure_tier("all"))
            tier_row.addWidget(btn_all_tier)

            for tkey in self._VALID_FISSURE_TIERS:
                tb = QPushButton(localize_tier(tkey, lang))
                tb.setObjectName("WsFilterPill")
                tb.setProperty("fissure_filter_group", "tier")
                tb.setCheckable(True)
                tb.setChecked(tkey in self._fissure_tiers)
                tb.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                tb.setCursor(Qt.CursorShape.PointingHandCursor)
                tb.clicked.connect(lambda _c=False, k=tkey: self._toggle_fissure_tier(k))
                tier_row.addWidget(tb)
            tier_row.addStretch(1)
            filt_lay.addLayout(tier_row)

            # Row 3: Live keyword search
            inp_search = QLineEdit(self._fissure_search)
            inp_search.setClearButtonEnabled(True)
            inp_search.setMinimumWidth(80)
            inp_search.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            inp_search.setPlaceholderText(
                _t(lang, "搜索节点 / 星系 / 任务 / 派系（如 捕获、虚空）…", "Search node, planet, mission...")
            )
            inp_search.textEdited.connect(self._on_fissure_search_edited)
            self._inp_fissure_search = inp_search
            filt_lay.addWidget(inp_search)

            avail_missions: List[str] = list(self._COMMON_FISSURE_MISSIONS)
            seen_canon = {self._canonical_fissure_mission(m) for m in avail_missions}
            extra_missions = sorted(
                {f.mission_type for f in live_fissures if f.mission_type} | self._fissure_missions
            )
            for ms in extra_missions:
                canon = self._canonical_fissure_mission(ms)
                if canon not in seen_canon:
                    seen_canon.add(canon)
                    avail_missions.append(canon)

            # Row 4: Collapsible Mission Types Multi-Select Chips
            if "fissure_missions" not in self._current_view_section_keys:
                self._current_view_section_keys.append("fissure_missions")
            m_collapsed = self.is_section_collapsed("fissure_missions")
            m_hdr = QHBoxLayout()
            m_btn = QPushButton(
                _t(
                    lang,
                    f"{'▸' if m_collapsed else '▾'} 任务类型（可多选，不勾选=全部）",
                    f"{'▸' if m_collapsed else '▾'} Mission Types (multi-select, none = All)",
                )
            )
            m_btn.setObjectName("WsMiniLink")
            m_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            m_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            m_btn.clicked.connect(lambda: self.toggle_section("fissure_missions"))
            m_hdr.addWidget(m_btn)
            m_hdr.addStretch(1)
            if self._fissure_missions:
                btn_clr_m = QPushButton(_t(lang, "清空任务", "Clear missions"))
                btn_clr_m.setObjectName("WsMiniLink")
                btn_clr_m.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                btn_clr_m.setCursor(Qt.CursorShape.PointingHandCursor)
                btn_clr_m.clicked.connect(self._clear_fissure_missions)
                m_hdr.addWidget(btn_clr_m)
            filt_lay.addLayout(m_hdr)

            if not m_collapsed:
                selected_canon = {self._canonical_fissure_mission(m) for m in self._fissure_missions}
                m_cols = 3 if (0 < self.width() < 640) else 4
                m_grid = QGridLayout()
                m_grid.setHorizontalSpacing(5)
                m_grid.setVerticalSpacing(5)
                for idx, ms in enumerate(avail_missions):
                    mb = QPushButton(localize_mission_type(ms, lang))
                    mb.setObjectName("WsFilterPill")
                    mb.setProperty("fissure_filter_group", "mission")
                    mb.setCheckable(True)
                    mb.setChecked(self._canonical_fissure_mission(ms) in selected_canon)
                    mb.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                    mb.setCursor(Qt.CursorShape.PointingHandCursor)
                    mb.clicked.connect(lambda checked=False, m=ms: self._toggle_fissure_mission(m, checked))
                    m_grid.addWidget(mb, idx // m_cols, idx % m_cols)
                filt_lay.addLayout(m_grid)

            self._body_lay.addWidget(filt_card)

        def _build_collapsed_fissure_reset(hdr_row: QHBoxLayout) -> None:
            hdr_row.addStretch(1)
            btn_quick_reset = QPushButton(_t(lang, "↺ 重置", "↺ Reset"))
            btn_quick_reset.setObjectName("WsMiniResetBtn")
            btn_quick_reset.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            btn_quick_reset.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn_quick_reset.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_quick_reset.setToolTip(_t(lang, "重置全部裂缝筛选条件", "Reset all fissure filters"))
            btn_quick_reset.clicked.connect(self._reset_fissure_filters)
            hdr_row.addWidget(btn_quick_reset, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        self._add_collapsible_section(
            "fissure_filter_box",
            _t(lang, f"裂缝筛选条件{sel_tag}", f"Fissure Filters{sel_tag}"),
            _build_fissure_filters,
            header_extra_builder=_build_collapsed_fissure_reset if (fissure_box_collapsed and active_tags) else None,
            icon_name="search",
        )

        if fissure_box_collapsed and active_tags:
            shown = active_tags[:6]
            extra_n = len(active_tags) - len(shown)
            chip_txt = " ".join(f"[{t}]" for t in shown)
            if extra_n > 0:
                chip_txt += f" +{extra_n}"
            tag_row_w = QWidget()
            tag_row_w.setStyleSheet("QWidget { background: transparent; border: none; }")
            tag_row_l = QHBoxLayout(tag_row_w)
            tag_row_l.setContentsMargins(4, 2, 4, 2)
            tag_row_l.setSpacing(6)
            lbl_tags = QLabel(_t(lang, f"已选：{chip_txt}", f"Active: {chip_txt}"))
            lbl_tags.setObjectName("WsActiveFilterTags")
            lbl_tags.setWordWrap(True)
            lbl_tags.setMinimumWidth(0)
            lbl_tags.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
            lbl_tags.setToolTip(" · ".join(active_tags))
            tag_row_l.addWidget(lbl_tags, stretch=1)
            self._body_lay.addWidget(tag_row_w)

        self._fissure_list_container = QWidget()
        self._fissure_list_lay = QVBoxLayout(self._fissure_list_container)
        self._fissure_list_lay.setContentsMargins(0, 0, 0, 0)
        self._fissure_list_lay.setSpacing(8)
        self._body_lay.addWidget(self._fissure_list_container)
        self._populate_fissure_list(live_fissures, hidden_expired)

    def _populate_fissure_list(self, live_fissures: List[FissureInfo], hidden_expired: int = 0) -> None:
        lang = self._lang
        while self._fissure_list_lay.count():
            item = self._fissure_list_lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        self._countdown_entries.clear()

        filtered = self._filter_fissures(live_fissures)
        fav_fissures: List[FissureInfo] = []
        normal_fissures: List[FissureInfo] = []
        hidden_fissures: List[FissureInfo] = []
        for f in filtered:
            nk = (f.node or "").strip()
            if nk in self._fissure_favorite_nodes:
                fav_fissures.append(f)
            elif nk in self._fissure_disliked_nodes:
                hidden_fissures.append(f)
            else:
                normal_fissures.append(f)

        visible_count = len(fav_fissures) + len(normal_fissures)
        exp_note = (
            _t(lang, f" · 已自动过滤 {hidden_expired} 条过期", f" · {hidden_expired} expired hidden")
            if hidden_expired > 0
            else ""
        )
        hdr_widget = QWidget()
        hdr_widget.setStyleSheet("QWidget { background: transparent; border: none; }")
        hdr_row = QHBoxLayout(hdr_widget)
        hdr_row.setContentsMargins(0, 8, 0, 2)
        hdr_row.setSpacing(6)
        vt_ic = self._make_icon_lbl("void_traces", _t(lang, "虚空光体", "Void Traces"), size_px=max(18, self._fpx(18)))
        if vt_ic is not None:
            hdr_row.addWidget(vt_ic, 0, Qt.AlignmentFlag.AlignVCenter)
        title_lbl = self._make_section_title(
            _t(
                lang,
                f"当前匹配裂缝（{visible_count} / {len(live_fissures)}{exp_note}）",
                f"Matching Fissures ({visible_count} / {len(live_fissures)}{exp_note})",
            )
        )
        title_lbl.setWordWrap(True)
        title_lbl.setMinimumWidth(0)
        title_lbl.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        hdr_row.addWidget(title_lbl, stretch=1)
        if hidden_fissures:
            btn_toggle_hidden = QPushButton(
                _t(
                    lang,
                    f"🙈 隐藏讨厌地图 ({len(hidden_fissures)})" if self._show_hidden_fissures else f"👁 显示已隐藏 ({len(hidden_fissures)})",
                    f"🙈 Hide Disliked ({len(hidden_fissures)})" if self._show_hidden_fissures else f"👁 Show Hidden ({len(hidden_fissures)})",
                )
            )
            btn_toggle_hidden.setObjectName("WsMiniResetBtn")
            btn_toggle_hidden.setProperty("toggle_hidden_fissures", True)
            btn_toggle_hidden.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            btn_toggle_hidden.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn_toggle_hidden.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_toggle_hidden.clicked.connect(self._toggle_show_hidden_fissures)
            hdr_row.addWidget(btn_toggle_hidden, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self._fissure_list_lay.addWidget(hdr_widget)

        display_rows: List[Tuple[FissureInfo, bool, bool]] = (
            [(f, True, False) for f in fav_fissures]
            + [(f, False, False) for f in normal_fissures]
            + ([(f, False, True) for f in hidden_fissures] if self._show_hidden_fissures else [])
        )

        if not display_rows:
            c, l = self._make_card()
            if hidden_fissures:
                empty_txt = _t(
                    lang,
                    f"当前筛选条件下的 {len(hidden_fissures)} 条裂缝均为讨厌地图并已隐藏，可点击右上角「👁 显示已隐藏」查看或恢复。",
                    f"All {len(hidden_fissures)} matching fissures are hidden as disliked maps. Click 'Show Hidden' to view or restore.",
                )
            else:
                empty_txt = _t(
                    lang,
                    "当前筛选条件下暂无活跃虚空裂缝，可点击「↺ 重置」放宽条件。",
                    "No active fissures match the current filters. Click Reset to widen.",
                )
            empty = QLabel(empty_txt)
            empty.setWordWrap(True)
            empty.setObjectName("WsCardMeta")
            l.addWidget(empty)
            if not hidden_fissures:
                btn_rst = QPushButton(_t(lang, "↺ 清空筛选", "↺ Clear Filters"))
                btn_rst.setObjectName("SecondaryBtn")
                btn_rst.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                btn_rst.setCursor(Qt.CursorShape.PointingHandCursor)
                btn_rst.clicked.connect(self._reset_fissure_filters)
                l.addWidget(btn_rst, 0, Qt.AlignmentFlag.AlignLeft)
            self._fissure_list_lay.addWidget(c)
            return

        # Theme-adaptive tier & mode capsules: soft light fills on light/paper themes, restrained dark fills on dark themes
        is_brutal = is_paper_brutal_theme(self._theme_colors)
        _bg_col = QColor((self._theme_colors or {}).get("bg", "#120C20"))
        is_light = is_brutal or (
            (0.299 * _bg_col.red() + 0.587 * _bg_col.green() + 0.114 * _bg_col.blue()) / 255.0 >= 0.55
        )
        if is_light:
            tier_palette: Dict[str, Tuple[str, str, str]] = {
                "Lith": ("#FEF3C7", "#92400E", "rgba(180, 83, 9, 0.35)"),
                "Meso": ("#E0F2FE", "#0369A1", "rgba(3, 105, 161, 0.35)"),
                "Neo": ("#E0E7FF", "#3730A3", "rgba(55, 48, 163, 0.35)"),
                "Axi": ("#FEF9C3", "#854D0E", "rgba(161, 98, 7, 0.38)"),
                "Requiem": ("#FFE4E6", "#9F1239", "rgba(159, 18, 57, 0.35)"),
                "Omnia": ("#F3E8FF", "#6B21A8", "rgba(107, 33, 168, 0.35)"),
            }
            tier_default = ("#F1F5F9", "#334155", "rgba(51, 65, 85, 0.28)")
            sp_style = ("rgba(214, 40, 40, 0.12)", "#D62828" if is_brutal else "#B91C1C", "rgba(214, 40, 40, 0.45)")
            storm_style = ("rgba(2, 132, 199, 0.12)", "#0369A1", "rgba(2, 132, 199, 0.40)")
            tau_style = ("rgba(13, 148, 136, 0.12)", "#0F766E", "rgba(13, 148, 136, 0.40)")
            disliked_style = ("#E2E8F0", "#64748B", "rgba(100, 116, 139, 0.30)")
        else:
            tier_palette = {
                "Lith": ("#2A2620", "#EAD8B1", ""),
                "Meso": ("#1F2A2E", "#BAE6FD", ""),
                "Neo": ("#232536", "#C7D2FE", ""),
                "Axi": ("#2E271B", "#FDE68A", ""),
                "Requiem": ("#301E24", "#FECDD3", ""),
                "Omnia": ("#292136", "#E9D5FF", ""),
            }
            tier_default = ("#272E38", "#E2E8F0", "")
            sp_style = ("rgba(244, 63, 94, 0.18)", "#FDA4AF", "rgba(244, 63, 94, 0.38)")
            storm_style = ("#173A54", "#7DD3FC", "")
            tau_style = ("#14403B", "#5EEAD4", "")
            disliked_style = ("#475569", "#CBD5E1", "")
        f14 = self._fpx(14)
        for f, is_fav, is_disliked in display_rows:
            node_key = (f.node or "").strip()
            card, lay = self._make_card(highlight=False)
            card.setProperty("fissure_node_key", node_key)
            card.setProperty("fissure_is_favorite", is_fav)
            card.setProperty("fissure_is_disliked", is_disliked)
            card.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            card.customContextMenuRequested.connect(
                lambda pos, c=card, nk=node_key: self._show_fissure_context_menu(c, pos, nk)
            )
            if is_disliked:
                card.setStyleSheet(
                    "QFrame#WsCard { background-color: rgba(148, 163, 184, 18); "
                    "border: 1px dashed rgba(148, 163, 184, 90); border-radius: 8px; }"
                )
            lay.setContentsMargins(12, 10, 12, 10)
            lay.setSpacing(6)
            top = QHBoxLayout()
            top.setContentsMargins(0, 0, 0, 0)
            top.setSpacing(6)

            tier_icon_map = {
                "Lith": "relic_lith",
                "Meso": "relic_meso",
                "Neo": "relic_neo",
                "Axi": "relic_axi",
                "Requiem": "relic_requiem",
                "Omnia": "relic_axi",
            }
            tier_ic_key = tier_icon_map.get(f.tier, "")
            if tier_ic_key:
                top.addWidget(
                    IconManager.instance().create_static_icon_label(
                        tier_ic_key,
                        size=20,
                        tooltip=localize_tier(f.tier, lang),
                        color_hex="#181818" if is_brutal else None,
                    )
                )
            t_bg, t_fg, t_bd = tier_palette.get(f.tier, tier_default)
            d_bg, d_fg, d_bd = disliked_style
            top.addWidget(
                self._make_badge(
                    localize_tier(f.tier, lang),
                    d_bg if is_disliked else t_bg,
                    d_fg if is_disliked else t_fg,
                    border_hex=d_bd if is_disliked else t_bd,
                )
            )
            if f.is_hard:
                sp_bg, sp_fg, sp_bd = sp_style
                top.addWidget(
                    self._make_badge(
                        _t(lang, "钢铁", "SP"),
                        d_bg if is_disliked else sp_bg,
                        d_fg if is_disliked else sp_fg,
                        border_hex=d_bd if is_disliked else sp_bd,
                    )
                )
            if f.is_storm:
                st_bg, st_fg, st_bd = storm_style
                top.addWidget(
                    self._make_badge(
                        _t(lang, "风暴", "Storm"),
                        d_bg if is_disliked else st_bg,
                        d_fg if is_disliked else st_fg,
                        border_hex=d_bd if is_disliked else st_bd,
                    )
                )
            if f.is_tau:
                ta_bg, ta_fg, ta_bd = tau_style
                top.addWidget(
                    self._make_badge(
                        "Tau",
                        d_bg if is_disliked else ta_bg,
                        d_fg if is_disliked else ta_fg,
                        border_hex=d_bd if is_disliked else ta_bd,
                    )
                )

            # Faction emblem icon (Grineer / Corpus / Infested / Orokin / Murmur / Sentient / Crossfire crossed swords)
            if f.enemy:
                top.addWidget(
                    FactionIconWidget(
                        f.enemy,
                        lang=lang,
                        size_px=20,
                        tint_override="#181818" if is_brutal else None,
                    )
                )

            top.addStretch(1)
            if is_fav:
                star_lbl = QLabel("★")
                star_lbl.setObjectName("FissureFavoriteStar")
                star_lbl.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
                star_lbl.setStyleSheet(
                    f"QLabel {{ color: #FACC15; font-size: {f14}px; font-weight: bold; background: transparent; }}"
                )
                star_lbl.setToolTip(_t(lang, "喜爱地图（已置顶 · 右键可取消）", "Favorite map (pinned · right-click to remove)"))
                top.addWidget(star_lbl, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            elif is_disliked:
                dis_lbl = QLabel("🚫")
                dis_lbl.setObjectName("FissureDislikedBadge")
                dis_lbl.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
                dis_lbl.setStyleSheet("QLabel { background: transparent; }")
                dis_lbl.setToolTip(_t(lang, "讨厌地图（已隐藏 · 右键可取消隐藏）", "Disliked map (hidden · right-click to unhide)"))
                top.addWidget(dis_lbl, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            cd_lbl = self._make_countdown_label(f.expiry_utc, zh_prefix="", en_prefix="")
            cd_lbl.setWordWrap(False)
            cd_lbl.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            cd_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            top.addWidget(cd_lbl, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            lay.addLayout(top)

            m_title = QLabel(format_mission_node_title(f.mission_type, f.node, lang))
            m_title.setObjectName("WsCardMeta" if is_disliked else "WsCardTitle")
            m_title.setProperty("fissureMission", True)
            m_title.setWordWrap(True)
            m_title.setMinimumWidth(0)
            m_title.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
            m_title.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            lay.addWidget(m_title)
            self._fissure_list_lay.addWidget(card)

    @staticmethod
    def _fissure_matches_any_mode(f: FissureInfo, modes: Set[str]) -> bool:
        if not modes:
            return True
        for m in modes:
            if m == "normal" and not f.is_hard and not f.is_storm:
                return True
            if m == "sp" and f.is_hard:
                return True
            if m == "storm" and f.is_storm:
                return True
            if m == "tau" and f.is_tau:
                return True
        return False

    def _filter_fissures(self, fissures: List[FissureInfo]) -> List[FissureInfo]:
        q = self._fissure_search.strip().lower()
        selected_missions = (
            {self._canonical_fissure_mission(m) for m in self._fissure_missions}
            if self._fissure_missions
            else set()
        )
        out: List[FissureInfo] = []
        for f in fissures:
            # 组内 OR：模式集合非空时满足任一选中模式即可
            if not self._fissure_matches_any_mode(f, self._fissure_modes):
                continue
            # Favorite maps in the active mode(s) are always pinned and never filtered out by tier/mission/search
            if (f.node or "").strip() in self._fissure_favorite_nodes:
                out.append(f)
                continue
            # 组内 OR + 组间 AND：纪元集合非空时满足任一选中纪元
            if self._fissure_tiers and f.tier not in self._fissure_tiers:
                continue
            # 组内 OR + 组间 AND：任务类型集合非空时满足任一选中任务类型
            if selected_missions and self._canonical_fissure_mission(f.mission_type) not in selected_missions:
                continue
            if q:
                haystack = " ".join(
                    [
                        f.node,
                        localize_planet_node(f.node, "zh_CN"),
                        f.mission_type,
                        localize_mission_type(f.mission_type, "zh_CN"),
                        f.tier,
                        localize_tier(f.tier, "zh_CN"),
                        f.enemy,
                        localize_faction(f.enemy, "zh_CN"),
                    ]
                ).lower()
                if q not in haystack:
                    continue
            out.append(f)
        return out

    def _set_fissure_mode(self, mode: str) -> None:
        self._fissure_mode = mode
        self._emit_preferences()
        self._render_current_view(preserve_scroll=True)

    def _toggle_fissure_mode(self, mode: str) -> None:
        if mode not in self._VALID_FISSURE_MODES:
            return
        if mode in self._fissure_modes:
            self._fissure_modes.discard(mode)
        else:
            self._fissure_modes.add(mode)
        self._emit_preferences()
        self._render_current_view(preserve_scroll=True)

    def _set_fissure_tier(self, tier: str) -> None:
        self._fissure_tier = tier
        self._emit_preferences()
        self._render_current_view(preserve_scroll=True)

    def _toggle_fissure_tier(self, tier: str) -> None:
        if tier not in self._VALID_FISSURE_TIERS:
            return
        if tier in self._fissure_tiers:
            self._fissure_tiers.discard(tier)
        else:
            self._fissure_tiers.add(tier)
        self._emit_preferences()
        self._render_current_view(preserve_scroll=True)

    def _toggle_fissure_planet(self, planet: str, checked: bool) -> None:
        if checked:
            self._fissure_planets.add(planet)
        else:
            self._fissure_planets.discard(planet)
        self._emit_preferences()
        self._render_current_view(preserve_scroll=True)

    def _toggle_fissure_mission(self, mission: str, checked: bool) -> None:
        if checked:
            self._fissure_missions.add(mission)
        else:
            self._fissure_missions.discard(mission)
        self._emit_preferences()
        self._render_current_view(preserve_scroll=True)

    def _clear_fissure_planets(self) -> None:
        self._fissure_planets.clear()
        self._emit_preferences()
        self._render_current_view(preserve_scroll=True)

    def _clear_fissure_missions(self) -> None:
        self._fissure_missions.clear()
        self._emit_preferences()
        self._render_current_view(preserve_scroll=True)

    def get_active_search_input(self) -> Optional[QLineEdit]:
        """Return the visible search QLineEdit for the active Worldstate sub-view (Fissures or Baro)."""
        for attr in ("_inp_fissure_search", "_inp_baro_search"):
            w = getattr(self, attr, None)
            if isinstance(w, QLineEdit):
                try:
                    if w.isVisible():
                        return w
                except RuntimeError:
                    pass
        return None

    def clear_active_search(self) -> bool:
        inp = self.get_active_search_input()
        if inp is None or not inp.text().strip():
            return False
        inp.clear()
        if inp is getattr(self, "_inp_fissure_search", None):
            self._on_fissure_search_edited("")
        elif inp is getattr(self, "_inp_baro_search", None):
            self._on_baro_search_edited("")
        return True

    def _reset_fissure_filters(self) -> None:
        self._fissure_modes.clear()
        self._fissure_tiers.clear()
        self._fissure_planets.clear()
        self._fissure_missions.clear()
        self._fissure_search = ""
        self._emit_preferences()
        self._render_current_view(preserve_scroll=True)

    def _on_fissure_search_edited(self, text: str) -> None:
        self._fissure_search = text
        if self._snapshot is not None and getattr(self, "_fissure_list_lay", None) is not None:
            now_utc = self._aligned_now_utc()
            live = [f for f in self._snapshot.fissures if not is_expired(f.expiry_utc, now=now_utc)]
            try:
                self._populate_fissure_list(live, len(self._snapshot.fissures) - len(live))
            except RuntimeError:
                self._fissure_list_lay = None

    def set_sp_incursion_types(
        self,
        allowed_types: Optional[List[str]],
        *,
        emit_change: bool = True,
    ) -> None:
        """Update Steel Path Daily Incursion mission-type filter (`None` = all selected)."""
        all_keys = [k for k, _, _ in SP_INCURSION_FILTER_TYPES]
        if allowed_types is None:
            new_val: Optional[List[str]] = None
        else:
            valid = set(all_keys)
            cleaned = [k for k in all_keys if k in set(allowed_types) and k in valid]
            new_val = None if len(cleaned) == len(all_keys) else cleaned
        if self._sp_incursion_types == new_val:
            return
        self._sp_incursion_types = new_val
        if emit_change:
            self.sp_incursion_types_changed.emit(None if new_val is None else list(new_val))
        if self._snapshot is not None and self._active_subview == "sortie":
            self._render_current_view()

    def _open_sp_incursion_filter_menu(self, anchor: QPushButton) -> None:
        """Open a compact dark-theme checkbox menu for filtering Steel Path Daily Incursions."""
        lang = self._lang
        all_keys = [k for k, _, _ in SP_INCURSION_FILTER_TYPES]
        selected_set = set(all_keys) if self._sp_incursion_types is None else set(self._sp_incursion_types)

        menu = QMenu(self)
        menu.setObjectName("WsIncursionFilterMenu")
        menu.aboutToHide.connect(menu.deleteLater)

        bg_hex = self._theme_colors.get("bg", "#141824")
        border_hex = self._theme_colors.get("border", "#2D3954")
        accent_hex = self._theme_colors.get("accent", "#FFD54F")
        text_hex = self._theme_colors.get("text", "#F0F4FC")
        menu.setStyleSheet(
            f"""
            QMenu#WsIncursionFilterMenu {{
                background: {bg_hex};
                border: 1px solid {border_hex};
                border-radius: 7px;
                padding: 6px;
            }}
            QCheckBox {{
                color: {text_hex};
                spacing: 5px;
                padding: 2px 4px;
            }}
            QCheckBox::indicator {{
                width: 14px;
                height: 14px;
                border: 1px solid {border_hex};
                border-radius: 3px;
                background: rgba(0, 0, 0, 80);
            }}
            QCheckBox::indicator:checked {{
                background: {accent_hex};
                border: 1px solid {accent_hex};
            }}
            QPushButton#WsIncursionMenuBtn {{
                background: rgba(255, 255, 255, 16);
                color: {text_hex};
                border: 1px solid {border_hex};
                border-radius: 5px;
                padding: 3px 10px;
                font-weight: 600;
            }}
            QPushButton#WsIncursionMenuBtn:hover {{
                border: 1px solid {accent_hex};
                color: {accent_hex};
            }}
            """
        )

        panel = QWidget(menu)
        p_lay = QVBoxLayout(panel)
        p_lay.setContentsMargins(6, 4, 6, 6)
        p_lay.setSpacing(6)

        act_row = QHBoxLayout()
        act_row.setSpacing(6)
        btn_all = QPushButton(_t(lang, "✓ 全选", "✓ Select All"), panel)
        btn_all.setObjectName("WsIncursionMenuBtn")
        btn_all.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        btn_all.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_clear = QPushButton(_t(lang, "✕ 清空", "✕ Clear"), panel)
        btn_clear.setObjectName("WsIncursionMenuBtn")
        btn_clear.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        btn_clear.setCursor(Qt.CursorShape.PointingHandCursor)
        act_row.addWidget(btn_all)
        act_row.addWidget(btn_clear)
        act_row.addStretch(1)
        p_lay.addLayout(act_row)

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(4)
        checkboxes: Dict[str, QCheckBox] = {}
        syncing = {"flag": False}

        def _commit_from_boxes() -> None:
            if syncing["flag"]:
                return
            chosen = [k for k, cb in checkboxes.items() if cb.isChecked()]
            self.set_sp_incursion_types(chosen, emit_change=True)

        for idx, (key, zh_lbl, en_lbl) in enumerate(SP_INCURSION_FILTER_TYPES):
            cb = QCheckBox(_t(lang, zh_lbl, en_lbl), panel)
            cb.setChecked(key in selected_set)
            cb.toggled.connect(lambda _checked=False: _commit_from_boxes())
            checkboxes[key] = cb
            grid.addWidget(cb, idx // 3, idx % 3)
        p_lay.addLayout(grid)

        def _select_all() -> None:
            syncing["flag"] = True
            try:
                for cb in checkboxes.values():
                    cb.setChecked(True)
            finally:
                syncing["flag"] = False
            self.set_sp_incursion_types(None, emit_change=True)

        def _clear_all() -> None:
            syncing["flag"] = True
            try:
                for cb in checkboxes.values():
                    cb.setChecked(False)
            finally:
                syncing["flag"] = False
            self.set_sp_incursion_types([], emit_change=True)

        btn_all.clicked.connect(_select_all)
        btn_clear.clicked.connect(_clear_all)

        wa = QWidgetAction(menu)
        wa.setDefaultWidget(panel)
        menu.addAction(wa)
        menu.popup(anchor.mapToGlobal(QPoint(0, anchor.height() + 4)))

    # 3. Sortie & Archon Hunt (Collapsible + Faction Icon + Full Boss/Modifier Translation)
    def _render_sortie_and_archon(self, snap: WorldstateSnapshot) -> None:
        lang = self._lang
        now_utc = self._aligned_now_utc()
        done_ids = self._task_completions.completed_ids(now=now_utc)
        done_tag = _t(lang, " · ✓ 已完成", " · ✓ Done")

        # Collect (is_done, section_key, title, builder) so completed Daily/Weekly sections sort to the bottom
        sections_to_add: List[Tuple[bool, str, str, Any]] = []

        sortie_key = (
            self._build_task_key("sortie", snap.sortie.boss, snap.sortie.expiry_utc)
            if snap.sortie
            else ""
        )
        sortie_done = bool(sortie_key and sortie_key in done_ids)

        def _build_sortie() -> None:
            if snap.sortie:
                so = snap.sortie
                card, lay = self._make_card()
                hdr = QHBoxLayout()
                hdr.setSpacing(6)
                if sortie_done:
                    hdr.addWidget(self._make_badge(_t(lang, "✓ 已完成", "✓ Done"), "#059669", "#FFFFFF"))
                ttl = QLabel(f"{localize_boss(so.boss, lang)} · {localize_faction(so.faction, lang)}")
                ttl.setObjectName("WsCardMeta" if sortie_done else "WsCardTitle")
                hdr.addWidget(ttl, stretch=1)
                hdr.addWidget(self._make_countdown_label(so.expiry_utc, zh_prefix="重置：", en_prefix="Resets: "))
                hdr.addWidget(
                    self._make_task_complete_btn(
                        sortie_key,
                        is_done=sortie_done,
                        expiry_utc=so.expiry_utc,
                        section_key="sec_sortie",
                    )
                )
                lay.addLayout(hdr)
                if not sortie_done:
                    for idx, st in enumerate(so.steps, start=1):
                        box = QFrame()
                        box.setObjectName("WsBountyBox")
                        box.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
                        b_lay = QVBoxLayout(box)
                        b_lay.setContentsMargins(8, 6, 8, 6)
                        b_lay.setSpacing(4)

                        m_hdr = QHBoxLayout()
                        m_hdr.setSpacing(6)
                        m_hdr.addWidget(self._make_badge(f"#{idx}", "#334155", "#F8FAFC"), 0, Qt.AlignmentFlag.AlignTop)
                        m_hdr.addWidget(self._make_badge(localize_mission_type(st.mission_type, lang), "#7C3AED"), 0, Qt.AlignmentFlag.AlignTop)
                        node_lbl = self._make_wrapped_label(localize_planet_node(st.node, lang), "WsCardTitle")
                        m_hdr.addWidget(node_lbl, stretch=1)
                        b_lay.addLayout(m_hdr)

                        mod_txt = localize_modifier(st.modifier, lang)
                        if mod_txt:
                            b_lay.addLayout(
                                self._make_badge_text_row(
                                    self._make_badge(_t(lang, "突击条件", "Condition"), "#0284C7"),
                                    mod_txt,
                                    "WsCardMeta",
                                )
                            )

                        lay.addWidget(box)
                self._body_lay.addWidget(card)
            else:
                c, l = self._make_card()
                l.addWidget(QLabel(_t(lang, "暂无突击数据。", "No Sortie data available.")))
                self._body_lay.addWidget(c)

        sections_to_add.append(
            (
                sortie_done,
                "sec_sortie",
                _t(lang, "每日突击", "Daily Sortie") + (done_tag if sortie_done else ""),
                _build_sortie,
            )
        )

        # Steel Path Daily Incursions (browse.wf/sp-incursions.txt, resets 00:00 UTC)
        def _build_sp_incursions() -> None:
            card, lay = self._make_card()
            hdr = QHBoxLayout()
            hdr.setSpacing(6)
            ttl = QLabel(_t(lang, "钢铁之路每日侵袭", "Steel Path Daily Incursions"))
            ttl.setObjectName("WsCardTitle")
            hdr.addWidget(ttl, stretch=1)
            if snap.sp_incursions_reset_utc is not None:
                hdr.addWidget(
                    self._make_countdown_label(
                        snap.sp_incursions_reset_utc,
                        zh_prefix="重置：",
                        en_prefix="Resets: ",
                    )
                )
            btn_filter = QPushButton(_t(lang, "筛选任务类型", "Filter Types"))
            btn_filter.setObjectName("WsTinyBtn")
            btn_filter.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn_filter.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_filter.clicked.connect(lambda _=False, b=btn_filter: self._open_sp_incursion_filter_menu(b))
            hdr.addWidget(btn_filter)
            lay.addLayout(hdr)

            all_inc = list(snap.sp_incursions or [])
            if not all_inc:
                empty_lbl = self._make_wrapped_label(
                    _t(lang, "暂未获取到今日钢铁侵袭数据（请点击刷新重试）。", "No Steel Path Incursion data yet. Click Refresh."),
                    "WsCardMeta",
                )
                lay.addWidget(empty_lbl)
            else:
                visible_inc = filter_sp_incursions(all_inc, self._sp_incursion_types)
                hidden_cnt = max(0, len(all_inc) - len(visible_inc))
                if not visible_inc:
                    empty_lbl = self._make_wrapped_label(
                        _t(
                            lang,
                            f"今日无符合筛选条件的侵袭任务（已隐藏 {hidden_cnt} 项）",
                            f"No incursions match your filter ({hidden_cnt} hidden)",
                        ),
                        "WsCardMeta",
                    )
                    lay.addWidget(empty_lbl)
                else:
                    for inc in visible_inc:
                        box = QFrame()
                        box.setObjectName("WsBountyBox")
                        box.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
                        b_lay = QHBoxLayout(box)
                        b_lay.setContentsMargins(8, 6, 8, 6)
                        b_lay.setSpacing(6)

                        mtype_disp = (
                            localize_mission_type(inc.mission_type, lang)
                            if inc.mission_type
                            else _t(lang, "任务", "Mission")
                        )
                        b_lay.addWidget(self._make_badge(mtype_disp, "#7C3AED"))
                        node_lbl = self._make_wrapped_label(
                            localize_planet_node(inc.node, lang),
                            "WsCardTitle",
                        )
                        b_lay.addWidget(node_lbl, stretch=1)
                        b_lay.addWidget(
                            self._make_badge(
                                _t(lang, "+5 钢铁精华", "+5 Steel Essence"),
                                "#B45309",
                                "#FEF3C7",
                            )
                        )
                        lay.addWidget(box)

            if all_inc:
                visible_cnt = len(filter_sp_incursions(all_inc, self._sp_incursion_types))
                hidden_cnt = max(0, len(all_inc) - visible_cnt)
                if hidden_cnt > 0 and visible_cnt > 0:
                    foot = QHBoxLayout()
                    foot.setSpacing(6)
                    foot.addStretch(1)
                    hid_lbl = QLabel(_t(lang, f"已隐藏 {hidden_cnt} 项", f"{hidden_cnt} hidden"))
                    hid_lbl.setObjectName("WsCardMeta")
                    foot.addWidget(hid_lbl)
                    lay.addLayout(foot)
            self._body_lay.addWidget(card)

        sections_to_add.append(
            (
                False,
                "sec_sp_incursions",
                _t(lang, "钢铁之路每日侵袭", "Steel Path Daily Incursions"),
                _build_sp_incursions,
            )
        )

        archon_key = (
            self._build_task_key("archon", snap.archon_hunt.boss, snap.archon_hunt.expiry_utc)
            if snap.archon_hunt
            else ""
        )
        archon_done = bool(archon_key and archon_key in done_ids)

        def _build_archon() -> None:
            if snap.archon_hunt:
                ah = snap.archon_hunt
                card, lay = self._make_card(highlight=not archon_done)
                hdr = QHBoxLayout()
                hdr.setSpacing(6)
                if archon_done:
                    hdr.addWidget(self._make_badge(_t(lang, "✓ 已完成", "✓ Done"), "#059669", "#FFFFFF"))
                if ah.shard_key:
                    pm_sh = load_worldstate_icon_pixmap(f"shard_{ah.shard_key}", 24)
                    if not pm_sh.isNull():
                        sh_icon = QLabel()
                        sh_icon.setObjectName("ArchonShardIcon")
                        sh_icon.setFixedSize(24, 24)
                        sh_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
                        sh_icon.setStyleSheet("background: transparent; border: none;")
                        sh_icon.setPixmap(pm_sh)
                        hdr.addWidget(sh_icon)
                ttl = QLabel(localize_boss(ah.boss, lang))
                ttl.setObjectName("WsCardMeta" if archon_done else "WsCardTitle")
                hdr.addWidget(ttl, stretch=1)
                hdr.addWidget(self._make_countdown_label(ah.expiry_utc, zh_prefix="重置：", en_prefix="Resets: "))
                hdr.addWidget(
                    self._make_task_complete_btn(
                        archon_key,
                        is_done=archon_done,
                        expiry_utc=ah.expiry_utc,
                        section_key="sec_archon",
                    )
                )
                lay.addLayout(hdr)
                if not archon_done:
                    total_steps = len(ah.steps)
                    for idx, st in enumerate(ah.steps, start=1):
                        box = QFrame()
                        box.setObjectName("WsBountyBox")
                        b_lay = QVBoxLayout(box)
                        b_lay.setContentsMargins(8, 6, 8, 6)
                        b_lay.setSpacing(4)

                        is_showdown = (idx == total_steps and total_steps >= 3) or ("assassination" in (st.mission_type or "").lower())
                        m_hdr = QHBoxLayout()
                        m_hdr.setSpacing(6)
                        m_hdr.addWidget(self._make_badge(f"#{idx}", "#334155", "#F8FAFC"))
                        m_hdr.addWidget(
                            self._make_badge(
                                localize_mission_type(st.mission_type, lang),
                                "#991B1B" if is_showdown else "#7C3AED",
                            )
                        )
                        node_lbl = QLabel(localize_planet_node(st.node, lang))
                        node_lbl.setObjectName("WsCardTitle")
                        node_lbl.setWordWrap(True)
                        m_hdr.addWidget(node_lbl, stretch=1)
                        if is_showdown:
                            m_hdr.addWidget(self._make_badge(_t(lang, "执刑官决战", "Showdown"), "#D97706"))
                        b_lay.addLayout(m_hdr)

                        lay.addWidget(box)
                self._body_lay.addWidget(card)
            else:
                c, l = self._make_card()
                l.addWidget(QLabel(_t(lang, "暂无执刑官猎杀数据。", "No Archon Hunt data available.")))
                self._body_lay.addWidget(c)

        sections_to_add.append(
            (
                archon_done,
                "sec_archon",
                _t(lang, "每周执刑官猎杀", "Weekly Archon Hunt") + (done_tag if archon_done else ""),
                _build_archon,
            )
        )

        # Weekly Archimedea (深层科研 Deep Archimedea + 时光科研 Temporal Archimedea)
        if snap.archimedeas:
            for ar in snap.archimedeas:
                ar_title = ar.title_zh if _is_zh_lang(lang) else ar.title_en
                ar_key = self._build_task_key("archimedea", ar.kind, ar.expiry_utc)
                ar_done = ar_key in done_ids
                ar_sec_key = f"sec_archimedea_{ar.kind}"

                def _build_one_archimedea(arch_item=ar, a_key=ar_key, a_done=ar_done, a_sec=ar_sec_key) -> None:
                    card, lay = self._make_card()
                    hdr = QHBoxLayout()
                    hdr.setSpacing(6)
                    if a_done:
                        hdr.addWidget(self._make_badge(_t(lang, "✓ 已完成", "✓ Done"), "#059669", "#FFFFFF"))
                    sub_ttl = self._make_wrapped_label(
                        _t(
                            lang,
                            "3 阶段连续任务（含普通与精英科研风险变量）",
                            "3-stage weekly gauntlet (Normal & Elite risk variables)",
                        ),
                        "WsCardMeta",
                    )
                    hdr.addWidget(sub_ttl, stretch=1)
                    hdr.addWidget(self._make_countdown_label(arch_item.expiry_utc, zh_prefix="重置：", en_prefix="Resets: "))
                    hdr.addWidget(
                        self._make_task_complete_btn(
                            a_key,
                            is_done=a_done,
                            expiry_utc=arch_item.expiry_utc or compute_next_weekly_reset_utc(now_utc),
                            section_key=a_sec,
                        )
                    )
                    lay.addLayout(hdr)

                    if not a_done:
                        # 3 framed mission boxes
                        for idx, ms in enumerate(arch_item.missions, start=1):
                            box = QFrame()
                            box.setObjectName("WsBountyBox")
                            box.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
                            b_lay = QVBoxLayout(box)
                            b_lay.setContentsMargins(8, 6, 8, 6)
                            b_lay.setSpacing(5)

                            m_hdr = QGridLayout()
                            m_hdr.setContentsMargins(0, 0, 0, 0)
                            m_hdr.setHorizontalSpacing(6)
                            m_hdr.setVerticalSpacing(0)
                            m_hdr.addWidget(self._make_badge(f"#{idx}", "#334155", "#F8FAFC"), 0, 0, Qt.AlignmentFlag.AlignTop)
                            m_hdr.addWidget(
                                self._make_badge(localize_mission_type(ms.mission_type, lang), "#7C3AED"),
                                0,
                                1,
                                Qt.AlignmentFlag.AlignTop,
                            )
                            if ms.deviation is not None:
                                dev_lbl = self._make_wrapped_label(
                                    _t(lang, f"偏差：{ms.deviation.name}", f"Deviation: {ms.deviation.name}"),
                                    "WsCardTitle",
                                )
                                m_hdr.addWidget(dev_lbl, 0, 2, Qt.AlignmentFlag.AlignTop)
                            m_hdr.setColumnStretch(2, 1)
                            b_lay.addLayout(m_hdr)

                            if ms.deviation is not None and ms.deviation.description:
                                dd = self._make_wrapped_label(f"  {ms.deviation.description}", "WsCardMeta")
                                b_lay.addWidget(dd)

                            for rk in ms.risks:
                                rk_badge = (
                                    self._make_badge(_t(lang, "精英风险", "Elite Risk"), "#991B1B")
                                    if rk.is_hard
                                    else self._make_badge(_t(lang, "风险变量", "Risk"), "#0284C7")
                                )
                                sep = "：" if _is_zh_lang(lang) else ": "
                                r_txt = f"{rk.name}{sep}{rk.description}" if rk.description else rk.name
                                b_lay.addLayout(self._make_badge_text_row(rk_badge, r_txt, "WsCardMeta"))

                            lay.addWidget(box)

                        # Personal Modifiers framed box
                        if arch_item.personal_modifiers:
                            pm_box = QFrame()
                            pm_box.setObjectName("WsBountyBox")
                            pm_box.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
                            pm_lay = QVBoxLayout(pm_box)
                            pm_lay.setContentsMargins(8, 6, 8, 6)
                            pm_lay.setSpacing(4)
                            pm_hdr = QLabel(_t(lang, "⚠ 个人限制条件", "⚠ Personal Modifiers"))
                            pm_hdr.setObjectName("WsCardTitle")
                            pm_lay.addWidget(pm_hdr)
                            sep = "：" if _is_zh_lang(lang) else ": "
                            for pm in arch_item.personal_modifiers:
                                p_txt = f"• {pm.name}{sep}{pm.description}" if pm.description else f"• {pm.name}"
                                p_lbl = self._make_wrapped_label(p_txt, "WsCardMeta")
                                pm_lay.addWidget(p_lbl)
                            lay.addWidget(pm_box)

                    self._body_lay.addWidget(card)

                sections_to_add.append(
                    (
                        ar_done,
                        ar_sec_key,
                        ar_title + (done_tag if ar_done else ""),
                        _build_one_archimedea,
                    )
                )

        # Weekly Duviri Circuit (无尽回廊 — Normal Warframes + Steel Path Incarnon Genesis)
        circuit_exp = (snap.circuit.expiry_utc if snap.circuit else None) or compute_next_weekly_reset_utc(now_utc)
        circuit_key = self._build_task_key("circuit", current_weekly_reset_key(now_utc), circuit_exp)
        circuit_done = circuit_key in done_ids

        def _build_circuit() -> None:
            ci = snap.circuit
            if ci is None or (not ci.normal_frames and not ci.steel_path_incarnons):
                c, l = self._make_card()
                lbl = QLabel(_t(lang, "暂无本周无尽回廊轮换数据。", "No Duviri Circuit rotation data available."))
                lbl.setObjectName("WsCardMeta")
                l.addWidget(lbl)
                self._body_lay.addWidget(c)
                return

            card, lay = self._make_card()
            tier = self._layout_tier()
            is_narrow = tier == "narrow"
            hdr = QHBoxLayout()
            hdr.setSpacing(6)
            if circuit_done:
                hdr.addWidget(self._make_badge(_t(lang, "✓ 已完成", "✓ Done"), "#059669", "#FFFFFF"))
            sub_ttl = QLabel(
                _t(lang, "双衍王境每周奖励轮换（普通 3 选 1 战甲 · 钢铁 5 选 2 灵化之源）", "Weekly Duviri rewards (Normal: pick 1 Frame · Steel Path: pick 2 Incarnons)")
            )
            sub_ttl.setObjectName("WsCardMeta")
            sub_ttl.setWordWrap(True)
            hdr.addWidget(sub_ttl, stretch=1)
            circ_cd = self._make_countdown_label(circuit_exp, zh_prefix="重置：", en_prefix="Resets: ")
            if not is_narrow:
                hdr.addWidget(circ_cd)
            hdr.addWidget(
                self._make_task_complete_btn(
                    circuit_key,
                    is_done=circuit_done,
                    expiry_utc=circuit_exp,
                    section_key="sec_circuit",
                )
            )
            lay.addLayout(hdr)
            if is_narrow:
                circ_cd.setWordWrap(True)
                lay.addWidget(circ_cd)

            norm_cols = 2 if is_narrow else 3
            sp_cols = 2 if is_narrow else (5 if tier == "wide" else 3)
            if not circuit_done:
                if ci.normal_frames:
                    norm_box = QFrame()
                    norm_box.setObjectName("WsBountyBox")
                    nb_lay = QVBoxLayout(norm_box)
                    nb_lay.setContentsMargins(8, 6, 8, 6)
                    nb_lay.setSpacing(6)
                    norm_badge = self._make_badge(_t(lang, "普通难度 · 战甲 3 选 1", "Normal · Pick 1 Warframe"), "#0284C7")
                    wf_leg = QLabel(_t(lang, "获取难度：高(金) · 中(银) · 低(铜)", "Farm: High(Gold) · Mid(Silver) · Low(Bronze)"))
                    wf_leg.setObjectName("WsCardMeta")
                    if is_narrow:
                        nh_v = QVBoxLayout()
                        nh_v.setSpacing(3)
                        nh_v.addWidget(norm_badge, 0, Qt.AlignmentFlag.AlignLeft)
                        wf_leg.setWordWrap(True)
                        nh_v.addWidget(wf_leg)
                        nb_lay.addLayout(nh_v)
                    else:
                        nh_h = QHBoxLayout()
                        nh_h.setSpacing(6)
                        nh_h.addWidget(norm_badge)
                        nh_h.addStretch(1)
                        nh_h.addWidget(wf_leg)
                        nb_lay.addLayout(nh_h)
                    ng = QGridLayout()
                    ng.setHorizontalSpacing(6)
                    ng.setVerticalSpacing(5)
                    for _c in range(norm_cols):
                        ng.setColumnStretch(_c, 1)
                    wf_tiers = rank_circuit_warframes(ci.normal_frames)
                    try:
                        from src.wishlist_store import WishlistStore as _WLStore
                        _wl_circ = _WLStore.instance()
                    except Exception:
                        _wl_circ = None
                    for idx, wf in enumerate(ci.normal_frames):
                        wf_tier = wf_tiers[idx]
                        wf_en = (
                            ci.normal_frames_en[idx]
                            if idx < len(ci.normal_frames_en) and ci.normal_frames_en[idx]
                            else (self._clean_reward_wiki_name(wf) or wf)
                        )
                        wl_hit = (
                            _wl_circ is not None
                            and _wl_circ.match_circuit_reward(is_steel_path=False, name_en=wf_en, name_zh=wf) is not None
                        )
                        wf_ic = IconManager.instance().create_clickable_icon(
                            "warframe",
                            wf,
                            wiki_name=wf_en,
                            en_name=wf_en,
                            zh_name=wf,
                            size=20,
                            lang=lang,
                            theme_colors=self._theme_colors,
                        )
                        wf_lbl_txt = f"★ {wf} · {_t(lang, '本周可刷', 'This Week')}" if wl_hit else wf
                        ng.addWidget(
                            self._make_reward_box(
                                wf_lbl_txt,
                                object_name="WsCardTitle",
                                centered=True,
                                tier_border="gold" if wl_hit else wf_tier,
                                clickable_icon=wf_ic,
                            ),
                            idx // norm_cols,
                            idx % norm_cols,
                        )
                    nb_lay.addLayout(ng)
                    lay.addWidget(norm_box)

                if ci.steel_path_incarnons:
                    sp_box = QFrame()
                    sp_box.setObjectName("WsBountyBox")
                    sb_lay = QVBoxLayout(sp_box)
                    sb_lay.setContentsMargins(8, 6, 8, 6)
                    sb_lay.setSpacing(6)
                    sp_badge = self._make_badge(_t(lang, "钢铁之路 · 灵化之源 5 选 2", "Steel Path · Pick 2 Incarnon Adapters"), "#991B1B")
                    inc_leg = QLabel(
                        _t(
                            lang,
                            "热门排名：1(彩) · 2(金) · 3(银) · 4(铜) · 5(灰)",
                            "Meta Rank: 1(Rainbow) · 2(Gold) · 3(Silver) · 4(Bronze) · 5(Gray)",
                        )
                    )
                    inc_leg.setObjectName("WsCardMeta")
                    if is_narrow:
                        sh_v = QVBoxLayout()
                        sh_v.setSpacing(3)
                        sh_v.addWidget(sp_badge, 0, Qt.AlignmentFlag.AlignLeft)
                        inc_leg.setWordWrap(True)
                        sh_v.addWidget(inc_leg)
                        sb_lay.addLayout(sh_v)
                    else:
                        sh_h = QHBoxLayout()
                        sh_h.setSpacing(6)
                        sh_h.addWidget(sp_badge)
                        sh_h.addStretch(1)
                        sh_h.addWidget(inc_leg)
                        sb_lay.addLayout(sh_h)
                    sg = QGridLayout()
                    sg.setHorizontalSpacing(6)
                    sg.setVerticalSpacing(5)
                    for _c in range(sp_cols):
                        sg.setColumnStretch(_c, 1)
                    inc_tiers = rank_circuit_incarnons(ci.steel_path_incarnons)
                    try:
                        from src.wishlist_store import WishlistStore as _WLStore
                        _wl_sp = _WLStore.instance()
                    except Exception:
                        _wl_sp = None
                    for idx, inc in enumerate(ci.steel_path_incarnons):
                        inc_tier = inc_tiers[idx]
                        inc_en = (
                            ci.steel_path_incarnons_en[idx]
                            if idx < len(ci.steel_path_incarnons_en) and ci.steel_path_incarnons_en[idx]
                            else (self._clean_reward_wiki_name(inc) or inc)
                        )
                        wl_hit = (
                            _wl_sp is not None
                            and _wl_sp.match_circuit_reward(is_steel_path=True, name_en=inc_en, name_zh=inc) is not None
                        )
                        inc_cat = infer_item_category_key(en_name=inc_en, zh_name=inc)
                        if inc_cat == "default":
                            inc_cat = "rifle"
                        inc_ic = IconManager.instance().create_clickable_icon(
                            inc_cat,
                            inc,
                            wiki_name=inc_en,
                            en_name=inc_en,
                            zh_name=inc,
                            size=20,
                            lang=lang,
                            theme_colors=self._theme_colors,
                        )
                        inc_lbl_txt = f"★ {inc} · {_t(lang, '本周可刷', 'This Week')}" if wl_hit else inc
                        sg.addWidget(
                            self._make_reward_box(
                                inc_lbl_txt,
                                object_name="WsCardTitle",
                                centered=True,
                                tier_border="gold" if wl_hit else inc_tier,
                                clickable_icon=inc_ic,
                            ),
                            idx // sp_cols,
                            idx % sp_cols,
                        )
                    sb_lay.addLayout(sg)
                    lay.addWidget(sp_box)

            self._body_lay.addWidget(card)

        sections_to_add.append(
            (
                circuit_done,
                "sec_circuit",
                _t(lang, "无尽回廊", "Duviri Circuit") + (done_tag if circuit_done else ""),
                _build_circuit,
            )
        )

        # Weekly 1999 POM-2 Calendar (1999 日历 — 季节与本周 2 选 1 奖励)
        cal_season_raw = (
            localize_calendar_season(snap.calendar.season, lang)
            if snap.calendar and snap.calendar.season
            else ""
        )
        cal_base_lbl = _t(lang, "1999 日历", "1999 Calendar")
        cal_title = (
            f"{cal_base_lbl} · {cal_season_raw}"
            if (cal_season_raw and cal_season_raw != cal_base_lbl)
            else cal_base_lbl
        )
        cal_exp = (snap.calendar.expiry_utc if snap.calendar else None) or compute_next_weekly_reset_utc(now_utc)
        cal_ident = (
            f"{snap.calendar.season}_{snap.calendar.year_iteration}"
            if snap.calendar
            else current_weekly_reset_key(now_utc)
        )
        cal_key = self._build_task_key("calendar", cal_ident, cal_exp)
        cal_done = cal_key in done_ids

        def _build_calendar() -> None:
            cal = snap.calendar
            if cal is None or not cal.days:
                c, l = self._make_card()
                lbl = QLabel(_t(lang, "暂无 1999 日历数据。", "No 1999 Calendar data available."))
                lbl.setObjectName("WsCardMeta")
                l.addWidget(lbl)
                self._body_lay.addWidget(c)
                return

            card, lay = self._make_card()
            hdr = QHBoxLayout()
            hdr.setSpacing(6)
            if cal_done:
                hdr.addWidget(self._make_badge(_t(lang, "✓ 已完成", "✓ Done"), "#059669", "#FFFFFF"))
            hdr.addWidget(self._make_badge(cal_season_raw or cal_base_lbl, "#0D9488"))
            if cal.year_iteration > 0:
                hdr.addWidget(self._make_badge(_t(lang, f"第 {cal.year_iteration} 轮", f"Cycle {cal.year_iteration}"), "#334155", "#F8FAFC"))
            hdr.addStretch(1)
            hdr.addWidget(self._make_countdown_label(cal_exp, zh_prefix="换季重置：", en_prefix="Season resets: "))
            hdr.addWidget(
                self._make_task_complete_btn(
                    cal_key,
                    is_done=cal_done,
                    expiry_utc=cal_exp,
                    section_key="sec_calendar",
                )
            )
            lay.addLayout(hdr)

            if not cal_done:
                prizes_groups: List[List[str]] = []
                for d in cal.days:
                    day_prizes: List[str] = []
                    for ev in d.events:
                        if ev.event_type == "Big Prize!":
                            day_prizes.append(ev.reward or ev.title)
                    if day_prizes:
                        prizes_groups.append(day_prizes)

                if prizes_groups:
                    p_box = QFrame()
                    p_box.setObjectName("WsBountyBox")
                    pl = QVBoxLayout(p_box)
                    pl.setContentsMargins(8, 6, 8, 6)
                    pl.setSpacing(6)
                    ph = QHBoxLayout()
                    ph.addWidget(self._make_badge(_t(lang, "🎁 本周奖励（每组 2 选 1）", "🎁 Big Prizes (Pick 1 of 2)"), "#D97706"))
                    ph.addStretch(1)
                    pl.addLayout(ph)
                    or_txt = _t(lang, "或", "or")
                    for idx, opts in enumerate(prizes_groups, start=1):
                        row_l = QHBoxLayout()
                        row_l.setSpacing(6)
                        num_b = self._make_badge(f"#{idx}", "#334155", "#F8FAFC")
                        row_l.addWidget(num_b)
                        for o_idx, opt in enumerate(opts):
                            if o_idx > 0:
                                or_lbl = QLabel(or_txt)
                                or_lbl.setObjectName("WsCardMeta")
                                row_l.addWidget(or_lbl)
                            row_l.addWidget(self._make_reward_box(opt, object_name="WsCardTitle", centered=True), stretch=1)
                        pl.addLayout(row_l)
                    lay.addWidget(p_box)

            self._body_lay.addWidget(card)

        sections_to_add.append(
            (
                cal_done,
                "sec_calendar",
                cal_title + (done_tag if cal_done else ""),
                _build_calendar,
            )
        )

        # Stable sort: incomplete sections first, completed sections automatically pushed to the bottom
        _dw_icon_map = {
            "sec_sortie": "swords",
            "sec_sp_incursions": "shield",
            "sec_archon": "target",
            "sec_archimedea_CT_LAB": "flask",
            "sec_archimedea_CT_HEX": "hourglass",
            "sec_circuit": "fissure",
            "sec_calendar": "calendar",
        }
        sections_to_add.sort(key=lambda item: 1 if item[0] else 0)
        for _is_done, sec_key, sec_title, sec_builder in sections_to_add:
            ic_name = _dw_icon_map.get(sec_key, "flask" if sec_key.startswith("sec_archimedea_") else "")
            self._add_collapsible_section(sec_key, sec_title, sec_builder, icon_name=ic_name)

    # 4. Invasions, Alerts & Timed Events (Smart/Manual Ordering + Full Localization + Check-ins)
    def _render_invasions_alerts_events(self, snap: WorldstateSnapshot) -> None:
        lang = self._lang
        now_utc = self._aligned_now_utc()
        done_ids = self._task_completions.completed_ids(now=now_utc)

        live_events = [ev for ev in snap.events if not is_expired(ev.expiry_utc, now=now_utc)]
        event_pairs = [
            (
                ev,
                self._build_task_key(
                    "event",
                    ev.event_id or f"{ev.description}:{ev.node}:{ev.rewards}",
                    ev.expiry_utc,
                ),
            )
            for ev in live_events
        ]
        events_done_count = sum(1 for _, tk in event_pairs if tk in done_ids)
        events_rem_count = len(event_pairs) - events_done_count
        show_done_events = "events" in self._show_completed_groups

        def _build_events() -> None:
            if event_pairs:
                if events_done_count > 0:
                    self._body_lay.addWidget(self._make_completed_toggle_bar("events", events_done_count))
                shown_events = [
                    (ev, tk, tk in done_ids)
                    for ev, tk in event_pairs
                    if show_done_events or (tk not in done_ids)
                ]
                if not shown_events:
                    c, l = self._make_card()
                    lbl = QLabel(_t(lang, "🎉 当前进行中的限时活动已全部完成！", "🎉 All active timed events completed!"))
                    lbl.setObjectName("WsCardMeta")
                    l.addWidget(lbl)
                    self._body_lay.addWidget(c)
                    return
                for ev, tk, is_done in shown_events:
                    card, lay = self._make_card(highlight=not is_done)
                    hdr = QHBoxLayout()
                    hdr.setSpacing(6)
                    if is_done:
                        hdr.addWidget(self._make_badge(_t(lang, "✓ 已完成", "✓ Done"), "#059669", "#FFFFFF"))
                    desc_loc = localize_event_desc(ev.description, lang)
                    ttl = QLabel(f"<s>{_html.escape(desc_loc)}</s>" if is_done else desc_loc)
                    if is_done:
                        ttl.setTextFormat(Qt.TextFormat.RichText)
                    ttl.setObjectName("WsCardMeta" if is_done else "WsCardTitle")
                    ttl.setWordWrap(True)
                    ttl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
                    hdr.addWidget(ttl, stretch=1)
                    hdr.addWidget(self._make_countdown_label(ev.expiry_utc))
                    hdr.addWidget(self._make_task_complete_btn(tk, is_done=is_done, expiry_utc=ev.expiry_utc))
                    lay.addLayout(hdr)
                    parts: List[str] = []
                    if ev.node:
                        parts.append(localize_planet_node(ev.node, lang))
                    if ev.rewards:
                        rew_raw = localize_item_name(ev.rewards, lang) if _is_zh_lang(lang) else ev.rewards
                        rew_clean = " + ".join(dedupe_reward_tokens([rew_raw]))
                        if rew_clean:
                            lay.addWidget(
                                self._make_item_icon_widget(
                                    _t(lang, f"奖励：{rew_clean}", f"Rewards: {rew_clean}"),
                                    object_name="WsCardMeta",
                                    centered=False,
                                )
                            )
                    if ev.tooltip and ev.tooltip != ev.description:
                        tip_loc = localize_event_desc(ev.tooltip, lang)
                        if tip_loc and tip_loc != desc_loc:
                            if not (_is_zh_lang(lang) and is_untranslated_english(tip_loc)):
                                parts.append(tip_loc)
                    if parts:
                        m = QLabel(" · ".join(parts))
                        m.setWordWrap(True)
                        m.setObjectName("WsCardMeta")
                        lay.addWidget(m)
                    self._body_lay.addWidget(card)
            else:
                c, l = self._make_card()
                lbl = QLabel(_t(lang, "当前暂无进行中的限时活动。", "No active timed events right now."))
                lbl.setObjectName("WsCardMeta")
                l.addWidget(lbl)
                self._body_lay.addWidget(c)

        events_sec_title = (
            _t(
                lang,
                f"限时活动（待完成 {events_rem_count}/{len(event_pairs)}）",
                f"Timed Events ({events_rem_count}/{len(event_pairs)} left)",
            )
            if events_done_count > 0
            else _t(lang, f"限时活动（{len(live_events)}）", f"Timed Events ({len(live_events)})")
        )

        live_alerts = [al for al in snap.alerts if not is_expired(al.expiry_utc, now=now_utc)]
        alert_pairs = [
            (al, self._build_task_key("alert", f"{al.node}:{al.description}:{al.reward}", al.expiry_utc))
            for al in live_alerts
        ]
        alerts_done_count = sum(1 for _, tk in alert_pairs if tk in done_ids)
        alerts_rem_count = len(alert_pairs) - alerts_done_count
        show_done_alerts = "alerts" in self._show_completed_groups

        def _build_alerts() -> None:
            if alert_pairs:
                if alerts_done_count > 0:
                    self._body_lay.addWidget(self._make_completed_toggle_bar("alerts", alerts_done_count))
                shown_alerts = [
                    (al, tk, tk in done_ids)
                    for al, tk in alert_pairs
                    if show_done_alerts or (tk not in done_ids)
                ]
                if not shown_alerts:
                    c, l = self._make_card()
                    lbl = QLabel(_t(lang, "🎉 当前活跃警报任务已全部完成！", "🎉 All active alerts completed!"))
                    lbl.setObjectName("WsCardMeta")
                    l.addWidget(lbl)
                    self._body_lay.addWidget(c)
                    return
                for al, tk, is_done in shown_alerts:
                    high = is_high_value_reward(al.reward) and not is_done
                    card, lay = self._make_card(highlight=high)
                    hdr = QHBoxLayout()
                    hdr.setSpacing(6)
                    if is_done:
                        hdr.addWidget(self._make_badge(_t(lang, "✓ 已完成", "✓ Done"), "#059669", "#FFFFFF"))
                    elif high:
                        hdr.addWidget(self._make_badge(_t(lang, "★ 稀有", "★ Rare"), "#D97706"))
                    if al.faction:
                        hdr.addWidget(
                            FactionIconWidget(
                                al.faction,
                                lang=lang,
                                size_px=18,
                                tint_override="#181818" if is_paper_brutal_theme(self._theme_colors) else None,
                            )
                        )
                    desc_loc = localize_event_desc(al.description, lang)
                    ttl_txt = f"[{localize_mission_type(al.mission_type, lang)}] {localize_planet_node(al.node, lang)} — {desc_loc}"
                    ttl = QLabel(f"<s>{_html.escape(ttl_txt)}</s>" if is_done else ttl_txt)
                    if is_done:
                        ttl.setTextFormat(Qt.TextFormat.RichText)
                    ttl.setObjectName("WsCardMeta" if is_done else "WsCardTitle")
                    ttl.setWordWrap(True)
                    ttl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
                    hdr.addWidget(ttl, stretch=1)
                    hdr.addWidget(self._make_countdown_label(al.expiry_utc))
                    hdr.addWidget(self._make_task_complete_btn(tk, is_done=is_done, expiry_utc=al.expiry_utc))
                    lay.addLayout(hdr)
                    if al.reward:
                        rew_disp = localize_item_name(al.reward, lang)
                        al_rew_row = QHBoxLayout()
                        al_rew_row.setContentsMargins(0, 0, 0, 0)
                        al_rew_row.setSpacing(6)
                        al_clean_en = self._clean_reward_wiki_name(al.reward)
                        al_ic = IconManager.instance().create_clickable_icon(
                            self._infer_reward_icon_category(al.reward, rew_disp),
                            rew_disp,
                            wiki_name=al_clean_en or al.reward,
                            en_name=al_clean_en or al.reward,
                            zh_name=rew_disp,
                            size=20,
                            lang=lang,
                            theme_colors=self._theme_colors,
                        )
                        al_rew_row.addWidget(al_ic, 0, Qt.AlignmentFlag.AlignVCenter)
                        al_rew_row.addWidget(
                            self._make_item_icon_widget(
                                _t(lang, f"奖励：{rew_disp}", f"Reward: {rew_disp}"),
                                object_name="WsCardMeta",
                                centered=False,
                            ),
                            stretch=1,
                        )
                        lay.addLayout(al_rew_row)
                    self._body_lay.addWidget(card)
            else:
                c, l = self._make_card()
                lbl = QLabel(_t(lang, "当前暂无活跃警报任务。", "No active alerts right now."))
                lbl.setObjectName("WsCardMeta")
                l.addWidget(lbl)
                self._body_lay.addWidget(c)

        alerts_sec_title = (
            _t(lang, f"警报任务（待完成 {alerts_rem_count}/{len(alert_pairs)}）", f"Alerts ({alerts_rem_count}/{len(alert_pairs)} left)")
            if alerts_done_count > 0
            else _t(lang, f"警报任务（{len(live_alerts)}）", f"Alerts ({len(live_alerts)})")
        )

        inv_pairs = [
            (iv, self._build_task_key("invasion", f"{iv.node}:{iv.desc}:{iv.attacker_reward}:{iv.defender_reward}"))
            for iv in snap.invasions
        ]
        inv_done_count = sum(1 for _, tk in inv_pairs if tk in done_ids)
        inv_rem_count = len(inv_pairs) - inv_done_count
        show_done_invs = "invasions" in self._show_completed_groups

        def _build_invasions() -> None:
            if inv_pairs:
                if inv_done_count > 0:
                    self._body_lay.addWidget(self._make_completed_toggle_bar("invasions", inv_done_count))
                shown_invs = [
                    (iv, tk, tk in done_ids)
                    for iv, tk in inv_pairs
                    if show_done_invs or (tk not in done_ids)
                ]
                if not shown_invs:
                    c, l = self._make_card()
                    lbl = QLabel(_t(lang, "🎉 当前进行中的入侵任务已全部完成！", "🎉 All active invasions completed!"))
                    lbl.setObjectName("WsCardMeta")
                    l.addWidget(lbl)
                    self._body_lay.addWidget(c)
                    return
                for iv, tk, is_done in shown_invs:
                    high = (is_high_value_reward(iv.attacker_reward) or is_high_value_reward(iv.defender_reward)) and not is_done
                    card, lay = self._make_card(highlight=high)
                    hdr = QHBoxLayout()
                    hdr.setSpacing(6)
                    if is_done:
                        hdr.addWidget(self._make_badge(_t(lang, "✓ 已完成", "✓ Done"), "#059669", "#FFFFFF"))
                    elif high:
                        hdr.addWidget(self._make_badge(_t(lang, "★ 高价值奖励", "★ High Value"), "#D97706"))

                    ttl_txt = f"{localize_planet_node(iv.node, lang)} · {localize_event_desc(iv.desc, lang)}"
                    ttl = QLabel(f"<s>{_html.escape(ttl_txt)}</s>" if is_done else ttl_txt)
                    if is_done:
                        ttl.setTextFormat(Qt.TextFormat.RichText)
                    ttl.setObjectName("WsCardMeta" if is_done else "WsCardTitle")
                    ttl.setWordWrap(True)
                    ttl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
                    hdr.addWidget(ttl, stretch=1)

                    att_faction = iv.attacker_faction or ("Infested" if iv.vs_infested else "")
                    def_faction = iv.defender_faction or ""
                    _inv_tint = "#181818" if is_paper_brutal_theme(self._theme_colors) else None
                    if att_faction:
                        att_ic = FactionIconWidget(att_faction, lang=lang, size_px=18, tint_override=_inv_tint)
                        att_ic.setObjectName("InvasionAttackerIcon")
                        att_ic.setToolTip(localize_faction(att_faction, lang))
                        hdr.addWidget(att_ic)
                    if att_faction or def_faction:
                        clash_ic = FactionIconWidget("crossfire", lang=lang, size_px=16, tint_override=_inv_tint)
                        clash_ic.setObjectName("InvasionClashIcon")
                        clash_ic.setToolTip(_t(lang, "交战", "vs"))
                        hdr.addWidget(clash_ic)
                    if def_faction:
                        def_ic = FactionIconWidget(def_faction, lang=lang, size_px=18, tint_override=_inv_tint)
                        def_ic.setObjectName("InvasionDefenderIcon")
                        def_ic.setToolTip(localize_faction(def_faction, lang))
                        hdr.addWidget(def_ic)

                    pct_lbl = QLabel(f"{iv.completion_pct:.1f}%")
                    pct_lbl.setObjectName("WsCountdown")
                    hdr.addWidget(pct_lbl)
                    hdr.addWidget(self._make_task_complete_btn(tk, is_done=is_done, expiry_utc=None))
                    lay.addLayout(hdr)

                    att_r = (
                        " + ".join(dedupe_reward_tokens([localize_item_name(iv.attacker_reward, lang)]))
                        if iv.attacker_reward
                        else ""
                    )
                    def_r = (
                        " + ".join(dedupe_reward_tokens([localize_item_name(iv.defender_reward, lang)]))
                        if iv.defender_reward
                        else ""
                    )
                    inv_sides: List[Tuple[str, str]] = []
                    if iv.vs_infested:
                        if def_r:
                            inv_sides.append((iv.defender_reward, def_r))
                        elif att_r:
                            inv_sides.append((iv.attacker_reward, att_r))
                    else:
                        if att_r:
                            inv_sides.append((iv.attacker_reward, att_r))
                        if def_r:
                            inv_sides.append((iv.defender_reward, def_r))

                    if inv_sides:
                        inv_rew_row = QHBoxLayout()
                        inv_rew_row.setContentsMargins(0, 0, 0, 0)
                        inv_rew_row.setSpacing(6)
                        for s_idx, (raw_rew, disp_rew) in enumerate(inv_sides):
                            if s_idx > 0:
                                vs_lbl = QLabel("vs")
                                vs_lbl.setObjectName("WsCardMeta")
                                inv_rew_row.addWidget(vs_lbl, 0, Qt.AlignmentFlag.AlignVCenter)
                            clean_en = self._clean_reward_wiki_name(raw_rew)
                            rew_ic = IconManager.instance().create_clickable_icon(
                                self._infer_reward_icon_category(raw_rew, disp_rew),
                                disp_rew,
                                wiki_name=clean_en or raw_rew,
                                en_name=clean_en or raw_rew,
                                zh_name=disp_rew,
                                size=20,
                                lang=lang,
                                theme_colors=self._theme_colors,
                            )
                            inv_rew_row.addWidget(rew_ic, 0, Qt.AlignmentFlag.AlignVCenter)
                            inv_rew_row.addWidget(
                                self._make_item_icon_widget(
                                    disp_rew,
                                    object_name="WsCardMeta",
                                    centered=False,
                                )
                            )
                        inv_rew_row.addStretch(1)
                        lay.addLayout(inv_rew_row)
                    else:
                        lay.addWidget(self._make_item_icon_widget("-", object_name="WsCardMeta", centered=False))

                    bar = QProgressBar()
                    bar.setRange(0, 100)
                    bar.setValue(int(round(iv.completion_pct)))
                    bar.setTextVisible(False)
                    bar.setFixedHeight(7)
                    lay.addWidget(bar)
                    self._body_lay.addWidget(card)
            else:
                c, l = self._make_card()
                lbl = QLabel(_t(lang, "当前暂无进行中的入侵任务。", "No active invasions right now."))
                lbl.setObjectName("WsCardMeta")
                l.addWidget(lbl)
                self._body_lay.addWidget(c)

        inv_sec_title = (
            _t(lang, f"入侵任务（待完成 {inv_rem_count}/{len(inv_pairs)}）", f"Invasions ({inv_rem_count}/{len(inv_pairs)} left)")
            if inv_done_count > 0
            else _t(lang, f"入侵任务（{len(snap.invasions)}）", f"Invasions ({len(snap.invasions)})")
        )

        section_specs: Dict[str, Tuple[str, Callable[[], None], int]] = {
            "sec_events": (events_sec_title, _build_events, len(live_events)),
            "sec_invasions": (inv_sec_title, _build_invasions, len(snap.invasions)),
            "sec_alerts": (alerts_sec_title, _build_alerts, len(live_alerts)),
        }
        section_counts = {k: spec[2] for k, spec in section_specs.items()}
        ordered_keys = self.resolve_invasions_section_order(section_counts)

        if self._invasions_section_order:
            order_bar = QHBoxLayout()
            order_bar.setContentsMargins(0, 0, 0, 0)
            order_bar.setSpacing(6)
            order_bar.addStretch(1)
            lbl_ord = QLabel(_t(lang, "已启用手动区块排序", "Custom section order active"))
            lbl_ord.setObjectName("WsCardMeta")
            order_bar.addWidget(lbl_ord)
            btn_reset_ord = QPushButton(_t(lang, "↺ 恢复默认智能排序", "↺ Reset Smart Order"))
            btn_reset_ord.setObjectName("WsMiniResetBtn")
            btn_reset_ord.setProperty("reset_invasions_order", True)
            btn_reset_ord.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn_reset_ord.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_reset_ord.clicked.connect(self.reset_invasions_section_order)
            order_bar.addWidget(btn_reset_ord)
            self._body_lay.addLayout(order_bar)

        total_secs = len(ordered_keys)
        for idx, sec_key in enumerate(ordered_keys):
            sec_title, sec_builder, sec_count = section_specs[sec_key]

            def _make_order_controls(
                hdr_row: QHBoxLayout,
                *,
                _sk: str = sec_key,
                _idx: int = idx,
                _order: List[str] = list(ordered_keys),
            ) -> None:
                hdr_row.addStretch(1)
                btn_up = QPushButton("↑")
                btn_up.setObjectName("WsSectionOrderBtn")
                btn_up.setProperty("section_move_key", _sk)
                btn_up.setProperty("section_move_dir", -1)
                btn_up.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                btn_up.setCursor(Qt.CursorShape.PointingHandCursor)
                btn_up.setMinimumHeight(max(22, self._fpx(12) + 10))
                btn_up.setToolTip(_t(lang, "上移该区块", "Move section up"))
                btn_up.setEnabled(_idx > 0)
                btn_up.clicked.connect(lambda _c=False, sk=_sk, cur=_order: self.move_invasions_section(sk, -1, cur))
                hdr_row.addWidget(btn_up)

                btn_dn = QPushButton("↓")
                btn_dn.setObjectName("WsSectionOrderBtn")
                btn_dn.setProperty("section_move_key", _sk)
                btn_dn.setProperty("section_move_dir", 1)
                btn_dn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                btn_dn.setCursor(Qt.CursorShape.PointingHandCursor)
                btn_dn.setMinimumHeight(max(22, self._fpx(12) + 10))
                btn_dn.setToolTip(_t(lang, "下移该区块", "Move section down"))
                btn_dn.setEnabled(_idx < total_secs - 1)
                btn_dn.clicked.connect(lambda _c=False, sk=_sk, cur=_order: self.move_invasions_section(sk, 1, cur))
                hdr_row.addWidget(btn_dn)

            _iae_icons = {"sec_invasions": "alert", "sec_alerts": "bell", "sec_events": "star"}
            self._add_collapsible_section(
                sec_key,
                sec_title,
                sec_builder,
                auto_collapse_empty=(sec_count == 0),
                header_extra_builder=_make_order_controls,
                icon_name=_iae_icons.get(sec_key, ""),
            )

    # 5. Nightwave & Syndicates (Collapsible + Localized Titles/Descriptions/Bounties)
    def _render_nightwave_and_syndicates(self, snap: WorldstateSnapshot) -> None:
        lang = self._lang
        now_utc = self._aligned_now_utc()
        done_ids = self._task_completions.completed_ids(now=now_utc)
        nw = snap.nightwave
        nw_pairs = [
            (ch, self._build_task_key("nightwave", ch.title, ch.expiry_utc))
            for ch in (nw.challenges if nw and nw.challenges else [])
        ]
        nw_done_count = sum(1 for _, tk in nw_pairs if tk in done_ids)
        nw_rem_count = len(nw_pairs) - nw_done_count
        show_done_nw = "nightwave" in self._show_completed_groups

        nw_base_title = (
            _t(lang, f"午夜电波 · 第 {nw.season} 季", f"Nightwave · Season {nw.season}")
            if nw and nw.season > 0
            else _t(lang, "午夜电波 (Nightwave)", "Nightwave")
        )
        nw_title = (
            nw_base_title + _t(lang, f"（待完成 {nw_rem_count}/{len(nw_pairs)}）", f" ({nw_rem_count}/{len(nw_pairs)} left)")
            if nw_done_count > 0
            else nw_base_title
        )

        def _build_nightwave() -> None:
            if nw_pairs:
                if nw_done_count > 0:
                    self._body_lay.addWidget(self._make_completed_toggle_bar("nightwave", nw_done_count))
                shown_nw = [
                    (ch, tk, tk in done_ids)
                    for ch, tk in nw_pairs
                    if show_done_nw or (tk not in done_ids)
                ]
                if not shown_nw:
                    c, l = self._make_card()
                    lbl = QLabel(_t(lang, "🎉 本期午夜电波挑战已全部完成！", "🎉 All Nightwave challenges completed!"))
                    lbl.setObjectName("WsCardMeta")
                    l.addWidget(lbl)
                    self._body_lay.addWidget(c)
                    return
                for ch, tk, is_done in shown_nw:
                    card, lay = self._make_card(highlight=ch.is_elite and not is_done)
                    hdr = QHBoxLayout()
                    hdr.setSpacing(6)
                    if is_done:
                        hdr.addWidget(self._make_badge(_t(lang, "✓ 已完成", "✓ Done"), "#059669", "#FFFFFF"))
                    if ch.is_elite:
                        hdr.addWidget(
                            self._make_badge(
                                f"★ {ch.reputation:,}",
                                "#475569" if is_done else "#D97706",
                                "#CBD5E1" if is_done else "#FFFFFF",
                            )
                        )
                    elif ch.is_daily:
                        hdr.addWidget(
                            self._make_badge(
                                f"{ch.reputation:,}",
                                "#475569" if is_done else "#0284C7",
                                "#CBD5E1" if is_done else "#FFFFFF",
                            )
                        )
                    else:
                        hdr.addWidget(
                            self._make_badge(
                                f"{ch.reputation:,}",
                                "#475569" if is_done else "#7C3AED",
                                "#CBD5E1" if is_done else "#FFFFFF",
                            )
                        )
                    ttl_txt = localize_nightwave_title(ch.title, lang, unique_name=ch.unique_name)
                    ttl = QLabel(f"<s>{_html.escape(ttl_txt)}</s>" if is_done else ttl_txt)
                    if is_done:
                        ttl.setTextFormat(Qt.TextFormat.RichText)
                    ttl.setObjectName("WsCardMeta" if is_done else "WsCardTitle")
                    ttl.setWordWrap(True)
                    if _is_zh_lang(lang) and ttl_txt != ch.title:
                        ttl.setToolTip(ch.title)
                    hdr.addWidget(ttl, stretch=1)
                    hdr.addWidget(self._make_countdown_label(ch.expiry_utc, zh_prefix="", en_prefix=""))
                    hdr.addWidget(self._make_task_complete_btn(tk, is_done=is_done, expiry_utc=ch.expiry_utc))
                    lay.addLayout(hdr)
                    if ch.desc:
                        d = QLabel(localize_nightwave_desc(ch.desc, lang, unique_name=ch.unique_name))
                        d.setWordWrap(True)
                        d.setObjectName("WsCardMeta")
                        if _is_zh_lang(lang) and d.text() != ch.desc:
                            d.setToolTip(ch.desc)
                        lay.addWidget(d)
                    self._body_lay.addWidget(card)
            else:
                c, l = self._make_card()
                lbl = QLabel(_t(lang, "当前暂无午夜电波挑战数据。", "No Nightwave challenges available."))
                lbl.setObjectName("WsCardMeta")
                l.addWidget(lbl)
                self._body_lay.addWidget(c)

        def _build_syndicates() -> None:
            ordered_syns = self.resolve_bounty_syndicates_order(list(snap.syndicates))
            if ordered_syns:
                cur_syn_keys = [s.syndicate for s in ordered_syns]
                total_syns = len(ordered_syns)
                for syn_idx, syn in enumerate(ordered_syns):
                    hub_key = f"bounty_hub_{syn.syndicate}"
                    if hub_key not in self._current_view_section_keys:
                        self._current_view_section_keys.append(hub_key)
                    hub_collapsed = self.is_section_collapsed(hub_key)
                    card, lay = self._make_card()
                    hdr = QHBoxLayout()
                    hdr.setSpacing(6)
                    arrow = "▸" if hub_collapsed else "▾"
                    hub_title = localize_syndicate(syn.syndicate, lang)
                    if syn.jobs:
                        hub_title = f"{hub_title}  ({len(syn.jobs)})"
                    btn_hub = QPushButton(f"{arrow} {hub_title}")
                    btn_hub.setObjectName("WsMiniLink")
                    btn_hub.setProperty("bounty_hub_key", syn.syndicate)
                    btn_hub.setCursor(Qt.CursorShape.PointingHandCursor)
                    btn_hub.clicked.connect(lambda _c=False, hk=hub_key: self.toggle_section(hk))
                    hdr.addWidget(btn_hub)
                    hdr.addStretch(1)
                    hdr.addWidget(self._make_countdown_label(syn.expiry_utc, zh_prefix="重置：", en_prefix="Resets: "))

                    btn_hub_up = QPushButton("↑")
                    btn_hub_up.setObjectName("WsSectionOrderBtn")
                    btn_hub_up.setProperty("bounty_move_key", syn.syndicate)
                    btn_hub_up.setProperty("bounty_move_dir", -1)
                    btn_hub_up.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                    btn_hub_up.setCursor(Qt.CursorShape.PointingHandCursor)
                    btn_hub_up.setMinimumHeight(max(22, self._fpx(12) + 10))
                    btn_hub_up.setToolTip(_t(lang, "上移该赏金集团", "Move bounty hub up"))
                    btn_hub_up.setEnabled(syn_idx > 0)
                    btn_hub_up.clicked.connect(
                        lambda _c=False, sk=syn.syndicate, cur=list(cur_syn_keys): self.move_bounty_syndicate(sk, -1, cur)
                    )
                    hdr.addWidget(btn_hub_up)

                    btn_hub_dn = QPushButton("↓")
                    btn_hub_dn.setObjectName("WsSectionOrderBtn")
                    btn_hub_dn.setProperty("bounty_move_key", syn.syndicate)
                    btn_hub_dn.setProperty("bounty_move_dir", 1)
                    btn_hub_dn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                    btn_hub_dn.setCursor(Qt.CursorShape.PointingHandCursor)
                    btn_hub_dn.setMinimumHeight(max(22, self._fpx(12) + 10))
                    btn_hub_dn.setToolTip(_t(lang, "下移该赏金集团", "Move bounty hub down"))
                    btn_hub_dn.setEnabled(syn_idx < total_syns - 1)
                    btn_hub_dn.clicked.connect(
                        lambda _c=False, sk=syn.syndicate, cur=list(cur_syn_keys): self.move_bounty_syndicate(sk, 1, cur)
                    )
                    hdr.addWidget(btn_hub_dn)
                    lay.addLayout(hdr)

                    if not hub_collapsed:
                        if not syn.jobs:
                            pending_lbl = QLabel(
                                _t(
                                    lang,
                                    "当前集团轮换倒计时已实时同步；具体赏金任务列表待上游开放后自动展示。",
                                    "Rotation timer is synced live; detailed bounty list will appear automatically once available.",
                                )
                            )
                            pending_lbl.setObjectName("WsCardMeta")
                            pending_lbl.setWordWrap(True)
                            lay.addWidget(pending_lbl)
                        for bj in syn.jobs:
                            box = QFrame()
                            box.setObjectName("WsBountyBox")
                            b_lay = QVBoxLayout(box)
                            b_lay.setContentsMargins(8, 6, 8, 6)
                            b_lay.setSpacing(3)

                            top_r = QHBoxLayout()
                            top_r.setSpacing(5)
                            # Difficulty badges: Normal / Steel Path (omitted for Zariman/Cavia/1999 where Normal & SP share the same mission)
                            if bj.difficulty == "sp":
                                top_r.addWidget(self._make_badge(_t(lang, "钢铁", "SP"), "#991B1B"))
                            elif bj.difficulty == "normal":
                                top_r.addWidget(self._make_badge(_t(lang, "普通", "Normal"), "#0284C7"))

                            # Explicit mission-type badge (Zariman / Cavia / 1999)
                            if bj.mission_type:
                                top_r.addWidget(
                                    self._make_badge(localize_mission_type(bj.mission_type, lang), "#7C3AED")
                                )

                            t_lbl = QLabel(localize_bounty_job(bj.title, lang))
                            t_lbl.setObjectName("WsCardTitle")
                            t_lbl.setWordWrap(True)
                            top_r.addWidget(t_lbl, stretch=1)

                            if bj.level_range:
                                lv_lbl = QLabel(bj.level_range)
                                lv_lbl.setObjectName("WsCardMeta")
                                top_r.addWidget(lv_lbl)
                            if bj.standing_reward:
                                top_r.addWidget(self._make_badge(bj.standing_reward, "#334155", "#FDE68A"))
                            b_lay.addLayout(top_r)

                            if bj.challenge_hint or bj.ally:
                                sub_r = QHBoxLayout()
                                sub_r.setSpacing(6)
                                if bj.challenge_hint:
                                    c_lbl = QLabel(bj.challenge_hint)
                                    c_lbl.setWordWrap(True)
                                    c_lbl.setObjectName("WsCardMeta")
                                    sub_r.addWidget(c_lbl, stretch=1)
                                else:
                                    sub_r.addStretch(1)
                                if bj.ally:
                                    sub_r.addWidget(self._make_badge(bj.ally, "#1E3A5F", "#BAE6FD"))
                                b_lay.addLayout(sub_r)

                            lay.addWidget(box)
                    self._body_lay.addWidget(card)
            else:
                c, l = self._make_card()
                lbl = QLabel(_t(lang, "暂无赏金任务数据。", "No bounty missions available."))
                lbl.setObjectName("WsCardMeta")
                l.addWidget(lbl)
                self._body_lay.addWidget(c)

        nw_section_specs: Dict[str, Tuple[str, Callable[[], None]]] = {
            "sec_nightwave": (nw_title, _build_nightwave),
            "sec_syndicates": (
                _t(
                    lang,
                    f"开放世界与枢纽赏金（{len(snap.syndicates)}）",
                    f"🏛 Open-World & Hub Bounties ({len(snap.syndicates)})",
                ),
                _build_syndicates,
            ),
        }
        ordered_nw_secs = self.resolve_nightwave_section_order()
        total_nw_secs = len(ordered_nw_secs)
        for sec_idx, sec_key in enumerate(ordered_nw_secs):
            sec_title, sec_builder = nw_section_specs[sec_key]

            def _make_nw_order_controls(
                hdr_row: QHBoxLayout,
                *,
                _sk: str = sec_key,
                _idx: int = sec_idx,
            ) -> None:
                hdr_row.addStretch(1)
                btn_up = QPushButton("↑")
                btn_up.setObjectName("WsSectionOrderBtn")
                btn_up.setProperty("nw_section_move_key", _sk)
                btn_up.setProperty("nw_section_move_dir", -1)
                btn_up.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                btn_up.setCursor(Qt.CursorShape.PointingHandCursor)
                btn_up.setMinimumHeight(max(22, self._fpx(12) + 10))
                btn_up.setToolTip(_t(lang, "上移该区块", "Move section up"))
                btn_up.setEnabled(_idx > 0)
                btn_up.clicked.connect(lambda _c=False, sk=_sk: self.move_nightwave_section(sk, -1))
                hdr_row.addWidget(btn_up)

                btn_dn = QPushButton("↓")
                btn_dn.setObjectName("WsSectionOrderBtn")
                btn_dn.setProperty("nw_section_move_key", _sk)
                btn_dn.setProperty("nw_section_move_dir", 1)
                btn_dn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                btn_dn.setCursor(Qt.CursorShape.PointingHandCursor)
                btn_dn.setMinimumHeight(max(22, self._fpx(12) + 10))
                btn_dn.setToolTip(_t(lang, "下移该区块", "Move section down"))
                btn_dn.setEnabled(_idx < total_nw_secs - 1)
                btn_dn.clicked.connect(lambda _c=False, sk=_sk: self.move_nightwave_section(sk, 1))
                hdr_row.addWidget(btn_dn)

            _nw_icons = {"sec_nightwave": "radio", "sec_syndicates": "landmark", "sec_bounties": "landmark"}
            self._add_collapsible_section(
                sec_key,
                sec_title,
                sec_builder,
                header_extra_builder=_make_nw_order_controls,
                icon_name=_nw_icons.get(sec_key, ""),
            )

    # 6. Void Trader, Daily Deals & Official News (All Collapsible)
    def _render_baro_deals_news(self, snap: WorldstateSnapshot) -> None:
        lang = self._lang

        def _build_baro_full() -> None:
            vt = snap.void_trader
            if vt is None:
                c, l = self._make_card()
                l.addWidget(QLabel(_t(lang, "暂无虚空商人数据。", "No Void Trader data.")))
                self._body_lay.addWidget(c)
                return
            card, lay = self._make_card(highlight=vt.is_active)
            hdr = QHBoxLayout()
            loc = localize_planet_node(vt.location, lang) or "-"
            baro_name = _t(lang, "虚空商人 Baro Ki'Teer", vt.character)
            ttl = QLabel(f"{baro_name} · {loc}")
            ttl.setObjectName("WsCardTitle")
            hdr.addWidget(ttl, stretch=1)
            if vt.is_active:
                hdr.addWidget(self._make_countdown_label(vt.expiry_utc, zh_prefix="离开倒计时：", en_prefix="Departs: "))
            else:
                hdr.addWidget(self._make_countdown_label(vt.activation_utc, zh_prefix="抵达倒计时：", en_prefix="Arrives: "))
            lay.addLayout(hdr)

            if vt.is_active and vt.inventory:
                inp_baro = QLineEdit(self._baro_search)
                inp_baro.setClearButtonEnabled(True)
                inp_baro.setPlaceholderText(
                    _t(lang, "搜索奸商商品（支持中英文，如 持久力 / Primed / 棱晶）…", "Filter Baro inventory...")
                )
                inp_baro.textEdited.connect(self._on_baro_search_edited)
                self._inp_baro_search = inp_baro
                lay.addWidget(inp_baro)

                ctrl_lay = QHBoxLayout()
                ctrl_lay.setContentsMargins(0, 2, 0, 0)
                ctrl_lay.setSpacing(10)
                chk_hide = QCheckBox(_t(lang, "隐藏已拥有", "Hide owned"))
                chk_hide.setObjectName("WsBaroHideOwnedChk")
                chk_hide.setChecked(self._baro_hide_owned)
                chk_hide.setCursor(Qt.CursorShape.PointingHandCursor)
                chk_hide.toggled.connect(self._on_baro_hide_owned_toggled)
                self._baro_hide_owned_chk = chk_hide
                ctrl_lay.addWidget(chk_hide)

                lbl_hidden = QLabel("")
                lbl_hidden.setObjectName("WsBaroHiddenSummary")
                lbl_hidden.setStyleSheet(
                    f"QLabel {{ font-size: {self._fpx(11)}px; color: rgba(148, 163, 184, 210); background: transparent; }}"
                )
                lbl_hidden.hide()
                self._baro_hidden_summary_lbl = lbl_hidden
                ctrl_lay.addWidget(lbl_hidden)
                ctrl_lay.addStretch(1)
                lay.addLayout(ctrl_lay)

                self._baro_items_container = QWidget()
                self._baro_items_lay = QVBoxLayout(self._baro_items_container)
                self._baro_items_lay.setContentsMargins(0, 4, 0, 0)
                self._baro_items_lay.setSpacing(4)
                lay.addWidget(self._baro_items_container)
                self._populate_baro_inventory(vt.inventory, preserve_scroll=False)
            else:
                away_lbl = QLabel(
                    _t(
                        lang,
                        "虚空商人目前正在虚空中旅途，抵达中继站后将在此展示完整商品清单与杜卡德价格。",
                        "Baro Ki'Teer is currently away. Full inventory & Ducat prices will appear here once he arrives.",
                    )
                )
                away_lbl.setWordWrap(True)
                away_lbl.setObjectName("WsCardMeta")
                lay.addWidget(away_lbl)
            self._body_lay.addWidget(card)

        self._add_collapsible_section(
            "sec_baro",
            _t(lang, "虚空商人（奸商）到访与商品", "Void Trader (Baro Ki'Teer)"),
            _build_baro_full,
            icon_name="gem",
        )

        # Weekly-Limited Vendor Exchanges (auto-resets every Monday 00:00 UTC)
        teshin_rew_en = snap.steel_path.reward_name if snap.steel_path else ""
        teshin_rew_zh = localize_item_name(teshin_rew_en, "zh_CN") if teshin_rew_en else ""
        teshin_cost = snap.steel_path.cost if snap.steel_path else 0
        has_live_acrithis = bool(snap.acrithis_items)
        all_weekly_items = build_weekly_vendor_items(
            teshin_reward_zh=teshin_rew_zh,
            teshin_reward_en=teshin_rew_en,
            teshin_cost=teshin_cost,
            acrithis_items=snap.acrithis_items,
            natahgasa_items=snap.natahgasa_items,
            bird3_shard_key=snap.bird3_shard_key,
        )
        now_aligned = self._aligned_now_utc()
        claimed_ids = self._weekly_claims.claimed_ids(week_key=current_weekly_reset_key(now_aligned))
        claimed_count = sum(1 for it in all_weekly_items if it.item_id in claimed_ids)
        remaining_count = len(all_weekly_items) - claimed_count

        def _build_weekly_vendors() -> None:
            is_narrow_v = self._layout_tier() == "narrow"
            ctrl_card, ctrl_lay = self._make_card()
            cd_weekly = self._make_countdown_label(
                compute_next_weekly_reset_utc(now_aligned),
                zh_prefix="下周一刷新：",
                en_prefix="Next Monday reset: ",
            )

            ctrl_row = QHBoxLayout()
            ctrl_row.setSpacing(6)
            if is_narrow_v:
                cd_weekly.setWordWrap(True)
                ctrl_lay.addWidget(cd_weekly)
                ctrl_row.addStretch(1)
            else:
                ctrl_row.addWidget(cd_weekly)
                ctrl_row.addStretch(1)

            btn_show_claimed = QPushButton(
                _t(
                    lang,
                    f"{'🙈 隐藏已兑换' if self._show_claimed_vendors else '👁 显示已兑换'} ({claimed_count})",
                    f"{'🙈 Hide Claimed' if self._show_claimed_vendors else '👁 Show Claimed'} ({claimed_count})",
                )
            )
            btn_show_claimed.setObjectName("SecondaryBtn")
            btn_show_claimed.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn_show_claimed.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            btn_show_claimed.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_show_claimed.clicked.connect(self._on_toggle_show_claimed_vendors)
            ctrl_row.addWidget(btn_show_claimed)

            if claimed_count > 0:
                btn_reset_claims = QPushButton(_t(lang, "↺ 全部恢复", "↺ Reset All"))
                btn_reset_claims.setObjectName("SecondaryBtn")
                btn_reset_claims.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                btn_reset_claims.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
                btn_reset_claims.setCursor(Qt.CursorShape.PointingHandCursor)
                btn_reset_claims.clicked.connect(self._on_reset_weekly_claims)
                ctrl_row.addWidget(btn_reset_claims)

            ctrl_lay.addLayout(ctrl_row)
            tip_lbl = QLabel(
                _t(
                    lang,
                    "点击任意兑换项右侧「✓ 已兑换」即可隐藏直至下周一 00:00 UTC 自动恢复；误点可点上方「👁 显示已兑换」恢复。",
                    "Click '✓ Claimed' to hide an exchange until the next Monday 00:00 UTC reset. Toggle 'Show Claimed' above to restore.",
                )
            )
            tip_lbl.setWordWrap(True)
            tip_lbl.setObjectName("WsCardMeta")
            ctrl_lay.addWidget(tip_lbl)
            self._body_lay.addWidget(ctrl_card)

            # Group by vendor preserving deterministic order (user's 5 named vendors first)
            vendor_groups: List[Tuple[str, List[Any]]] = []
            vendor_idx_map: Dict[str, int] = {}
            for it in all_weekly_items:
                if it.vendor_key not in vendor_idx_map:
                    vendor_idx_map[it.vendor_key] = len(vendor_groups)
                    vendor_groups.append((it.vendor_key, []))
                vendor_groups[vendor_idx_map[it.vendor_key]][1].append(it)

            # If Acrithis has not updated for this week yet, insert an explicit `未更新` slot right after Iron Wake
            if not has_live_acrithis and "acrithis" not in vendor_idx_map:
                insert_pos = 1 if (vendor_groups and vendor_groups[0][0] == "ironwake") else 0
                vendor_groups.insert(insert_pos, ("acrithis_unupdated", []))

            visible_vendor_cards = 0
            for vkey, items in vendor_groups:
                if vkey == "acrithis_unupdated":
                    visible_vendor_cards += 1
                    vcard, vlay = self._make_card()
                    vhdr = QHBoxLayout()
                    vhdr.setSpacing(6)
                    v_name = QLabel(_t(lang, "言录使", "Acrithis"))
                    v_name.setObjectName("WsCardTitle")
                    vhdr.addWidget(v_name)
                    vhdr.addWidget(self._make_badge(_t(lang, "未更新", "Not Updated"), "#475569", "#F8FAFC"))
                    vhdr.addStretch(1)
                    v_loc = QLabel(_t(lang, "双衍王境 / 居住舱", "Duviri / Dormizone"))
                    v_loc.setObjectName("WsCardMeta")
                    vhdr.addWidget(v_loc)
                    vlay.addLayout(vhdr)
                    self._body_lay.addWidget(vcard)
                    continue

                shown_items = [
                    it for it in items
                    if self._show_claimed_vendors or (it.item_id not in claimed_ids)
                ]
                if not shown_items:
                    continue
                visible_vendor_cards += 1
                first = shown_items[0]
                vcard, vlay = self._make_card()
                v_name = QLabel(first.vendor_zh if _is_zh_lang(lang) else first.vendor_en)
                v_name.setObjectName("WsCardTitle")
                v_loc = QLabel(first.location_zh if _is_zh_lang(lang) else first.location_en)
                v_loc.setObjectName("WsCardMeta")
                if is_narrow_v:
                    vhdr_v = QVBoxLayout()
                    vhdr_v.setSpacing(2)
                    v_name.setWordWrap(True)
                    v_loc.setWordWrap(True)
                    vhdr_v.addWidget(v_name)
                    vhdr_v.addWidget(v_loc)
                    vlay.addLayout(vhdr_v)
                else:
                    vhdr_h = QHBoxLayout()
                    vhdr_h.setSpacing(6)
                    vhdr_h.addWidget(v_name, stretch=1)
                    vhdr_h.addWidget(v_loc)
                    vlay.addLayout(vhdr_h)

                for it in shown_items:
                    is_done = it.item_id in claimed_ids
                    box = QFrame()
                    box.setObjectName("WsBountyBox")
                    bl = QHBoxLayout(box)
                    bl.setContentsMargins(8, 5, 8, 5)
                    bl.setSpacing(8)

                    info_col = QVBoxLayout()
                    info_col.setSpacing(2)
                    top_r = QHBoxLayout()
                    top_r.setSpacing(6)
                    lim_txt = it.limit_zh if _is_zh_lang(lang) else it.limit_en
                    top_r.addWidget(
                        self._make_badge(
                            lim_txt,
                            "#475569" if is_done else "#7C3AED",
                            "#CBD5E1" if is_done else "#FFFFFF",
                        )
                    )
                    it_text = it.item_zh if _is_zh_lang(lang) else it.item_en
                    it_widget = self._make_item_icon_widget(
                        it_text,
                        object_name="WsCardMeta" if is_done else "WsCardTitle",
                        strikethrough=is_done,
                        centered=False,
                    )
                    top_r.addWidget(it_widget, stretch=1)
                    info_col.addLayout(top_r)

                    cost_txt = it.cost_zh if _is_zh_lang(lang) else it.cost_en
                    c_widget = self._make_item_icon_widget(
                        _t(lang, f"兑换消耗：{cost_txt}", f"Cost: {cost_txt}"),
                        object_name="WsCardMeta",
                        centered=False,
                    )
                    info_col.addWidget(c_widget)
                    bl.addLayout(info_col, stretch=1)

                    if is_done:
                        btn_act = QPushButton(_t(lang, "↩ 恢复", "↩ Restore"))
                        btn_act.setObjectName("SecondaryBtn")
                        btn_act.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                        btn_act.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
                        btn_act.setCursor(Qt.CursorShape.PointingHandCursor)
                        btn_act.setProperty("weekly_item_id", it.item_id)
                        btn_act.clicked.connect(lambda _c=False, iid=it.item_id: self._on_unclaim_weekly_vendor(iid))
                    else:
                        btn_act = QPushButton(_t(lang, "✓ 已兑换", "✓ Claimed"))
                        btn_act.setObjectName("SecondaryBtn")
                        btn_act.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                        btn_act.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
                        btn_act.setCursor(Qt.CursorShape.PointingHandCursor)
                        btn_act.setToolTip(
                            _t(lang, "标记已兑换并隐藏，下周一 00:00 UTC 自动刷新恢复", "Hide until next Monday 00:00 UTC reset")
                        )
                        btn_act.setProperty("weekly_item_id", it.item_id)
                        btn_act.clicked.connect(lambda _c=False, iid=it.item_id: self._on_claim_weekly_vendor(iid))
                    bl.addWidget(btn_act, 0, Qt.AlignmentFlag.AlignVCenter)
                    vlay.addWidget(box)

                self._body_lay.addWidget(vcard)

            if visible_vendor_cards == 0:
                done_card, done_lay = self._make_card(highlight=True)
                done_lbl = QLabel(
                    _t(
                        lang,
                        "🎉 本周全部限购兑换均已完成！将于下周一 00:00 UTC 自动刷新并恢复显示。",
                        "🎉 All weekly-limited vendor exchanges claimed! They will reappear next Monday at 00:00 UTC.",
                    )
                )
                done_lbl.setWordWrap(True)
                done_lbl.setObjectName("WsCardTitle")
                done_lay.addWidget(done_lbl)
                self._body_lay.addWidget(done_card)

        self._add_collapsible_section(
            "sec_weekly_vendors",
            _t(
                lang,
                f"每周限购兑换（待换 {remaining_count}/{len(all_weekly_items)}）",
                f"Weekly-Limited Vendors ({remaining_count}/{len(all_weekly_items)} left)",
            ),
            _build_weekly_vendors,
            icon_name="cart",
        )

        # Coda (Eleanor) & Tenet (Ergo Glast) Valence % Weapons
        def _build_coda_tenet() -> None:
            for rot in (snap.coda_rotation, snap.tenet_rotation):
                if rot is not None:
                    self._render_valence_shop_card(rot)

        self._add_collapsible_section(
            "sec_coda_tenet",
            _t(lang, "终幕武器 & 信条武器（当前属性 %）", "Coda / Tenet Weapons (Valence %)"),
            _build_coda_tenet,
            icon_name="swords",
        )

        def _build_deals() -> None:
            now_d = self._aligned_now_utc()
            done_d = self._task_completions.completed_ids(now=now_d)
            if snap.daily_deals:
                for dd in snap.daily_deals:
                    dd_key = self._build_task_key("darvo", dd.item, dd.expiry_utc)
                    dd_done = dd_key in done_d
                    rem = max(0, dd.total - dd.sold)
                    card, lay = self._make_card()
                    hdr = QHBoxLayout()
                    hdr.setSpacing(6)
                    if dd_done:
                        hdr.addWidget(self._make_badge(_t(lang, "✓ 已完成", "✓ Done"), "#059669", "#FFFFFF"))
                    dd_name = localize_item_name(dd.item, lang)
                    ttl = QLabel(f"{dd_name}  (-{dd.discount}%)")
                    ttl.setObjectName("WsCardMeta" if dd_done else "WsCardTitle")
                    hdr.addWidget(ttl, stretch=1)
                    hdr.addWidget(self._make_countdown_label(dd.expiry_utc))
                    hdr.addWidget(self._make_task_complete_btn(dd_key, is_done=dd_done, expiry_utc=dd.expiry_utc))
                    lay.addLayout(hdr)
                    meta = QLabel(
                        _t(
                            lang,
                            f"现价 {dd.sale_price} 白金（原价 {dd.original_price} 白金）· 剩余库存 {rem} / {dd.total}",
                            f"Sale: {dd.sale_price}p (Original: {dd.original_price}p) · Stock: {rem} / {dd.total}",
                        )
                    )
                    meta.setObjectName("WsCardMeta")
                    lay.addWidget(meta)
                    if dd.total > 0:
                        bar = QProgressBar()
                        bar.setRange(0, dd.total)
                        bar.setValue(rem)
                        bar.setTextVisible(False)
                        bar.setFixedHeight(7)
                        lay.addWidget(bar)
                    self._body_lay.addWidget(card)
            else:
                c, l = self._make_card()
                lbl = QLabel(_t(lang, "暂无每日特惠数据。", "No Daily Deal data available."))
                lbl.setObjectName("WsCardMeta")
                l.addWidget(lbl)
                self._body_lay.addWidget(c)

        self._add_collapsible_section(
            "sec_deals",
            _t(lang, "每日特惠 · 达尔沃", "Daily Deals (Darvo)"),
            _build_deals,
            icon_name="tag",
        )

        def _build_news() -> None:
            if snap.news:
                for n in snap.news:
                    card, lay = self._make_card(highlight=n.priority)
                    row = QHBoxLayout()
                    row.setSpacing(8)
                    col = QVBoxLayout()
                    col.setSpacing(2)
                    prefix = "📌 " if n.priority else "• "
                    msg_lbl = QLabel(f"{prefix}{n.message}")
                    msg_lbl.setWordWrap(True)
                    msg_lbl.setObjectName("WsCardTitle" if n.priority else "WsCardMeta")
                    col.addWidget(msg_lbl)
                    if n.date_utc is not None:
                        dt_str = n.date_utc.astimezone().strftime("%Y-%m-%d %H:%M")
                        d_lbl = QLabel(dt_str)
                        d_lbl.setStyleSheet(
                            f"color: #94A3B8; font-size: {self._fpx(10)}px; background: transparent; border: none;"
                        )
                        col.addWidget(d_lbl)
                    row.addLayout(col, stretch=1)

                    if n.link.startswith(("http://", "https://")):
                        btn_open = QPushButton(_t(lang, "🔗 打开", "🔗 Open"))
                        btn_open.setObjectName("SecondaryBtn")
                        btn_open.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                        btn_open.clicked.connect(lambda _c=False, u=n.link: self.open_url_requested.emit(u))
                        row.addWidget(btn_open)
                    lay.addLayout(row)
                    self._body_lay.addWidget(card)
            else:
                c, l = self._make_card()
                lbl = QLabel(_t(lang, "暂无新闻数据。", "No news items available."))
                lbl.setObjectName("WsCardMeta")
                l.addWidget(lbl)
                self._body_lay.addWidget(c)

        self._add_collapsible_section(
            "sec_news",
            _t(lang, f"官方新闻与公告（{len(snap.news)}）", f"Official News ({len(snap.news)})"),
            _build_news,
            icon_name="news",
        )

    def _render_valence_shop_card(self, rot: ValenceShopRotation) -> None:
        lang = self._lang
        is_zh = _is_zh_lang(lang)
        # Highlight individual weapon boxes instead of the entire shop card
        card, lay = self._make_card(highlight=False)

        vendor_txt = str(rot.vendor_zh if is_zh else rot.vendor_en or "").strip()
        m_vendor = re.match(r"^\s*(.+?)\s*[（(](.+?)[）)]\s*$", vendor_txt)
        if m_vendor:
            title_txt, sub_txt = m_vendor.group(1).strip(), m_vendor.group(2).strip()
        else:
            title_txt, sub_txt = vendor_txt, ""

        is_narrow_val = self._layout_tier() == "narrow"
        hdr_box = QVBoxLayout()
        hdr_box.setContentsMargins(0, 0, 0, 0)
        hdr_box.setSpacing(2)

        hdr = QHBoxLayout()
        hdr.setContentsMargins(0, 0, 0, 0)
        hdr.setSpacing(6)
        ttl = QLabel(title_txt)
        ttl.setObjectName("WsCardTitle")
        ttl.setWordWrap(False)
        ttl.setStyleSheet(
            f"font-size: {self._fpx(13)}px; font-weight: bold; background: transparent; border: none;"
        )
        hdr.addWidget(ttl, 0, Qt.AlignmentFlag.AlignVCenter)
        if sub_txt and not is_narrow_val:
            sub_inline = QLabel(f"· {sub_txt}")
            sub_inline.setObjectName("WsCardMeta")
            sub_inline.setWordWrap(False)
            sub_inline.setStyleSheet(f"font-size: {self._fpx(11)}px; background: transparent; border: none;")
            hdr.addWidget(sub_inline, 0, Qt.AlignmentFlag.AlignVCenter)
        hdr.addStretch(1)

        batch_txt = rot.batch_label_zh if is_zh else rot.batch_label_en
        if batch_txt:
            hdr.addWidget(self._make_badge(batch_txt, "#7C3AED"), 0, Qt.AlignmentFlag.AlignVCenter)

        cd_lbl = self._make_countdown_label(
            rot.expiry_utc,
            zh_prefix="重置：",
            en_prefix="Resets: ",
        )
        cd_lbl.setWordWrap(False)
        cd_lbl.setStyleSheet(
            f"font-family: Consolas, 'Cascadia Mono', 'Segoe UI', monospace; "
            f"font-size: {self._fpx(11)}px; background: transparent; border: none;"
        )
        hdr.addWidget(cd_lbl, 0, Qt.AlignmentFlag.AlignVCenter)
        hdr_box.addLayout(hdr)

        if sub_txt and is_narrow_val:
            sub_lbl = QLabel(sub_txt)
            sub_lbl.setObjectName("WsCardMeta")
            sub_lbl.setWordWrap(True)
            sub_lbl.setStyleSheet(f"font-size: {self._fpx(11)}px; background: transparent; border: none;")
            hdr_box.addWidget(sub_lbl)

        lay.addLayout(hdr_box)

        if not rot.has_live_pct:
            note = QLabel(
                _t(
                    lang,
                    "暂未获取到 Wiki 实时属性 %，以下为当前 4 天周期固定轮换武器（刷新后自动补全 %）：",
                    "Live Wiki % currently unavailable; showing deterministic 4-day roster (refresh to sync %):",
                )
            )
            note.setWordWrap(True)
            note.setObjectName("WsCardMeta")
            lay.addWidget(note)

        try:
            from src.wishlist_store import WishlistStore as _WLStore
            _wl_val = _WLStore.instance()
        except Exception:
            _wl_val = None

        # Sort wishlisted weapons to the top while preserving relative order
        def _val_sort_key(w_obj: Any) -> int:
            if _wl_val is None:
                return 1
            m_it, m_ok = _wl_val.match_valence_weapon(
                rot.shop_key,
                weapon_en=w_obj.weapon_en,
                weapon_zh=w_obj.weapon_zh,
                element_en=w_obj.element_en,
                bonus_pct=w_obj.bonus_pct,
            )
            if m_it is not None and m_ok:
                return 0
            if m_it is not None:
                return 1
            return 2

        sorted_weapons = sorted(rot.weapons, key=_val_sort_key)

        for w in sorted_weapons:
            pct_val: Optional[float] = float(w.bonus_pct) if w.bonus_pct is not None else None
            wl_item, wl_meets = (
                _wl_val.match_valence_weapon(
                    rot.shop_key,
                    weapon_en=w.weapon_en,
                    weapon_zh=w.weapon_zh,
                    element_en=w.element_en,
                    bonus_pct=pct_val,
                )
                if _wl_val is not None
                else (None, False)
            )
            if pct_val is not None and pct_val >= 60.0:
                box: QFrame = RainbowBorderFrame(radius=7.0, border_width=2.4)
                box.setObjectName("WsValenceMaxBox")
                box.setProperty("valence_tier", "max")
            elif wl_meets or (pct_val is not None and pct_val >= 55.0):
                box = QFrame()
                box.setObjectName("WsValenceGoldBox")
                box.setProperty("valence_tier", "gold")
                box.setStyleSheet(
                    "QFrame#WsValenceGoldBox { "
                    "background-color: rgba(245, 197, 66, 0.14); "
                    "border: 2px solid #F5C542; border-radius: 7px; }"
                )
            else:
                box = QFrame()
                box.setObjectName("WsBountyBox")
                box.setProperty("valence_tier", "normal")

            row = QHBoxLayout(box)
            row.setContentsMargins(8, 5, 8, 5)
            row.setSpacing(8)

            w_name = w.weapon_zh if is_zh else w.weapon_en
            w_cat = infer_item_category_key(en_name=w.weapon_en, zh_name=w.weapon_zh)
            if w_cat == "default":
                w_cat = "rifle"
            w_ic = IconManager.instance().create_clickable_icon(
                w_cat,
                w_name,
                wiki_name=w.weapon_en,
                en_name=w.weapon_en,
                zh_name=w.weapon_zh,
                size=20,
                lang=lang,
                theme_colors=self._theme_colors,
                parent=box,
            )
            row.addWidget(w_ic, 0, Qt.AlignmentFlag.AlignVCenter)

            nm_lbl = QLabel(w_name)
            nm_lbl.setObjectName("WsCardTitle")
            nm_lbl.setWordWrap(True)
            row.addWidget(nm_lbl, stretch=1)

            if wl_item is not None:
                wl_b_txt = _t(lang, "★ 愿望单达标", "★ Wishlist Hit") if wl_meets else _t(lang, "♥ 愿望单", "♥ Wishlist")
                row.addWidget(self._make_badge(wl_b_txt, "#D97706" if wl_meets else "#7C3AED", "#FFFFFF"))

            if w.element_en:
                el_txt = w.element_zh if is_zh else w.element_en.capitalize()
                row.addWidget(self._make_badge(el_txt, w.element_bg, w.element_fg))

            if pct_val is not None:
                pct_str = f"{pct_val:.0f}%" if abs(pct_val - round(pct_val)) < 0.05 else f"{pct_val:.1f}%"
                if pct_val >= 60.0:
                    badge_txt = _t(lang, f"★ {pct_str} 满值", f"★ {pct_str} MAX")
                    row.addWidget(self._make_badge(badge_txt, "#D97706", "#FFFFFF"))
                elif pct_val >= 55.0:
                    row.addWidget(self._make_badge(f"★ {pct_str}", "#D97706", "#FFFFFF"))
                elif pct_val >= 50.0:
                    row.addWidget(self._make_badge(f"★ {pct_str}", "#059669", "#FFFFFF"))
                else:
                    row.addWidget(self._make_badge(pct_str, "#334155", "#F8FAFC"))
            else:
                row.addWidget(self._make_badge("--%", "#334155", "#94A3B8"))

            wl_btn = QPushButton("♥" if wl_item is not None else "♡", box)
            wl_btn.setFixedSize(22, 22)
            wl_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            wl_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            wl_btn.setStyleSheet(
                "QPushButton { background: transparent; border: none; color: #FB7185; font-size: 13px; font-weight: bold; }"
                if wl_item is not None
                else "QPushButton { background: transparent; border: none; color: #94A3B8; font-size: 13px; }"
            )
            wl_btn.setToolTip(_t(lang, "移出愿望单" if wl_item else "加入愿望单", "Remove from Wishlist" if wl_item else "Add to Wishlist"))
            def _toggle_val_wl(_c=False, _sk=rot.shop_key, _wen=w.weapon_en, _wzh=w.weapon_zh) -> None:
                from src.wishlist_store import WishlistStore as _WS
                st = _WS.instance()
                ex, _ok = st.match_valence_weapon(_sk, weapon_en=_wen, weapon_zh=_wzh)
                if ex is not None:
                    st.remove_item(ex.id)
                else:
                    st.add_rotation_item(_sk, _wen, _wzh, min_bonus_pct=50.0)
                self._render_current_view()
            wl_btn.clicked.connect(_toggle_val_wl)
            row.addWidget(wl_btn, 0, Qt.AlignmentFlag.AlignVCenter)

            lay.addWidget(box)

        self._body_lay.addWidget(card)

    def set_baro_owned_prefs(
        self,
        owned_items: Optional[Sequence[str]],
        hide_owned: bool,
        *,
        emit_change: bool = False,
    ) -> None:
        self._baro_owned_items = {str(x).strip() for x in (owned_items or []) if str(x).strip()}
        self._baro_hide_owned = bool(hide_owned)
        if not self._baro_hide_owned:
            self._baro_expanded_hidden_groups.clear()
        if self._baro_hide_owned_chk is not None:
            try:
                self._baro_hide_owned_chk.blockSignals(True)
                self._baro_hide_owned_chk.setChecked(self._baro_hide_owned)
                self._baro_hide_owned_chk.blockSignals(False)
            except RuntimeError:
                self._baro_hide_owned_chk = None
        if emit_change:
            self.baro_owned_prefs_changed.emit(sorted(self._baro_owned_items), self._baro_hide_owned)
        if (
            self._snapshot is not None
            and self._snapshot.void_trader is not None
            and getattr(self, "_baro_items_lay", None) is not None
        ):
            try:
                self._populate_baro_inventory(self._snapshot.void_trader.inventory)
            except RuntimeError:
                self._baro_items_lay = None

    def _is_baro_row_owned(self, row: Dict[str, Any]) -> bool:
        iid = str(row.get("item_id") or "").strip()
        nen = str(row.get("norm_en") or "").strip()
        return (bool(iid) and iid in self._baro_owned_items) or (bool(nen) and nen in self._baro_owned_items)

    def _toggle_baro_item_owned(self, item_id: str, norm_en: str, owned: bool) -> None:
        iid = str(item_id or "").strip()
        nen = str(norm_en or "").strip()
        if owned:
            if iid:
                self._baro_owned_items.add(iid)
            elif nen:
                self._baro_owned_items.add(nen)
        else:
            if iid:
                self._baro_owned_items.discard(iid)
            if nen:
                self._baro_owned_items.discard(nen)
        self.baro_owned_prefs_changed.emit(sorted(self._baro_owned_items), self._baro_hide_owned)
        if (
            self._snapshot is not None
            and self._snapshot.void_trader is not None
            and getattr(self, "_baro_items_lay", None) is not None
        ):
            try:
                self._populate_baro_inventory(self._snapshot.void_trader.inventory)
            except RuntimeError:
                self._baro_items_lay = None

    def _on_baro_hide_owned_toggled(self, checked: bool) -> None:
        self._baro_hide_owned = bool(checked)
        if not self._baro_hide_owned:
            self._baro_expanded_hidden_groups.clear()
        self.baro_owned_prefs_changed.emit(sorted(self._baro_owned_items), self._baro_hide_owned)
        if (
            self._snapshot is not None
            and self._snapshot.void_trader is not None
            and getattr(self, "_baro_items_lay", None) is not None
        ):
            try:
                self._populate_baro_inventory(self._snapshot.void_trader.inventory)
            except RuntimeError:
                self._baro_items_lay = None

    def _on_baro_group_header_clicked(self, cat_key: str) -> None:
        if cat_key in self._baro_collapsed_groups:
            self._baro_collapsed_groups.discard(cat_key)
        else:
            self._baro_collapsed_groups.add(cat_key)
        if (
            self._snapshot is not None
            and self._snapshot.void_trader is not None
            and getattr(self, "_baro_items_lay", None) is not None
        ):
            try:
                self._populate_baro_inventory(self._snapshot.void_trader.inventory)
            except RuntimeError:
                self._baro_items_lay = None

    def _on_baro_expand_hidden_clicked(self, cat_key: str) -> None:
        if cat_key in self._baro_expanded_hidden_groups:
            self._baro_expanded_hidden_groups.discard(cat_key)
        else:
            self._baro_expanded_hidden_groups.add(cat_key)
        if (
            self._snapshot is not None
            and self._snapshot.void_trader is not None
            and getattr(self, "_baro_items_lay", None) is not None
        ):
            try:
                self._populate_baro_inventory(self._snapshot.void_trader.inventory)
            except RuntimeError:
                self._baro_items_lay = None

    def _on_baro_scroll_restore_timeout(self) -> None:
        target = self._baro_scroll_restore_target
        self._baro_scroll_restore_target = None
        if target is not None:
            self._restore_scroll_value(target)

    def _populate_baro_inventory(self, inventory: List[Any], *, preserve_scroll: bool = True) -> None:
        lang = self._lang
        if not preserve_scroll:
            self._populate_baro_inventory_inner(inventory, lang)
            return

        saved_scroll = (
            self._scroll_area.verticalScrollBar().value()
            if hasattr(self, "_scroll_area") and self._scroll_area.verticalScrollBar() is not None
            else 0
        )
        # Clear focus only if the focused widget is inside `_baro_items_container` (being rebuilt),
        # so Qt never transfers focus to the top search input and jumps the scroll area to top,
        # while keeping focus intact if the user is actively typing in the search box.
        fw = QApplication.focusWidget()
        baro_container = getattr(self, "_baro_items_container", None)
        if fw is not None and baro_container is not None:
            try:
                if baro_container.isAncestorOf(fw):
                    fw.clearFocus()
            except RuntimeError:
                self._baro_items_container = None

        if saved_scroll > 0:
            self._pending_scroll_restore = saved_scroll

        if hasattr(self, "_scroll_body"):
            self._scroll_body.setUpdatesEnabled(False)
        try:
            self._populate_baro_inventory_inner(inventory, lang)
        finally:
            if hasattr(self, "_scroll_body"):
                self._scroll_body.setUpdatesEnabled(True)
            if saved_scroll > 0:
                self._restore_scroll_value(saved_scroll)
                self._baro_scroll_restore_target = saved_scroll
                self._baro_scroll_restore_timer.start()
                self._scroll_restore_target = saved_scroll
                self._scroll_restore_timer.start()

    def _populate_baro_inventory_inner(self, inventory: List[Any], lang: str) -> None:
        while self._baro_items_lay.count():
            item = self._baro_items_lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
            elif item.layout() is not None:
                self._clear_sublayout(item.layout())

        groups = group_and_sort_baro_inventory(inventory, query=self._baro_search, lang=lang)
        if not groups:
            if self._baro_hidden_summary_lbl is not None:
                try:
                    self._baro_hidden_summary_lbl.setText("")
                    self._baro_hidden_summary_lbl.hide()
                except RuntimeError:
                    self._baro_hidden_summary_lbl = None
            empty = QLabel(_t(lang, "未找到匹配的奸商商品。", "No matching Baro items found."))
            empty.setObjectName("WsCardMeta")
            self._baro_items_lay.addWidget(empty)
            if self._baro_search:
                btn_clr = QPushButton(_t(lang, "✕ 清空筛选", "✕ Clear Filters"))
                btn_clr.setObjectName("SecondaryBtn")
                btn_clr.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                btn_clr.setCursor(Qt.CursorShape.PointingHandCursor)
                btn_clr.clicked.connect(self._clear_baro_search)
                self._baro_items_lay.addWidget(btn_clr, 0, Qt.AlignmentFlag.AlignLeft)
            return

        cat_tinted_icons = {
            "mod": "mod",
            "weapon": "rifle",
        }
        cat_mono_icons = {
            "utility": "key",
            "cosmetic": "sparkle",
        }
        f11 = self._fpx(11)
        f12 = self._fpx(12)
        icon_sz = max(15, self._fpx(15))
        duc_w = max(46, int(round(f12 * 3.8)))
        cr_w = max(84, int(round(f12 * 7.2)))
        own_col_w = 24

        is_light = self._is_light_theme()
        is_brutal = is_paper_brutal_theme(self._theme_colors)
        badge_rad = "2px" if is_brutal else "4px"
        if is_light:
            badge_styles = {
                "must_buy": (
                    f"QLabel {{ background-color: #FEF3C7; color: #92400E; "
                    f"border: 1px solid #D97706; border-radius: {badge_rad}; "
                    f"padding: 1px 5px; font-size: {max(10, f11 - 1)}px; font-weight: bold; }}"
                ),
                "recommended": (
                    f"QLabel {{ background-color: #E0F2FE; color: #0369A1; "
                    f"border: 1px solid #0284C7; border-radius: {badge_rad}; "
                    f"padding: 1px 5px; font-size: {max(10, f11 - 1)}px; font-weight: bold; }}"
                ),
                "avoid": (
                    f"QLabel {{ background-color: #FEE2E2; color: #B91C1C; "
                    f"border: 1px solid #DC2626; border-radius: {badge_rad}; "
                    f"padding: 1px 5px; font-size: {max(10, f11 - 1)}px; }}"
                ),
            }
            wl_badge_style = (
                f"QLabel {{ background-color: #FEF3C7; color: #92400E; "
                f"border: 1px solid #D97706; border-radius: {badge_rad}; "
                f"padding: 1px 5px; font-size: {max(10, f11 - 1)}px; font-weight: bold; }}"
            )
            num_style_active = (
                f"QLabel {{ font-family: Consolas, 'Cascadia Mono', 'Segoe UI', monospace; "
                f"font-size: {f12}px; font-weight: bold; color: #B45309; background: transparent; }}"
            )
            num_style_cr = (
                f"QLabel {{ font-family: Consolas, 'Cascadia Mono', 'Segoe UI', monospace; "
                f"font-size: {f12}px; color: #334155; background: transparent; }}"
            )
            num_style_zero = (
                f"QLabel {{ font-family: Consolas, 'Cascadia Mono', 'Segoe UI', monospace; "
                f"font-size: {f12}px; color: #94A3B8; background: transparent; }}"
            )
            own_btn_style = (
                "QPushButton#WsBaroOwnedBtn { "
                "background-color: #FFFFFF; "
                "border: 1px solid rgba(24, 24, 24, 120); "
                f"border-radius: {badge_rad}; color: transparent; font-size: 12px; font-weight: bold; padding: 0px; }}"
                "QPushButton#WsBaroOwnedBtn:hover { "
                "border-color: #059669; background-color: #ECFDF5; }"
                "QPushButton#WsBaroOwnedBtn:checked { "
                "background-color: #D1FAE5; "
                "border: 1px solid #059669; color: #047857; }"
                "QPushButton#WsBaroOwnedBtn:checked:hover { "
                "background-color: #A7F3D0; border-color: #047857; }"
            )
            expand_btn_style = (
                f"QPushButton#WsBaroExpandHiddenBtn {{ "
                f"background-color: rgba(0, 0, 0, 8); "
                f"border: 1px dashed rgba(24, 24, 24, 95); "
                f"border-radius: {badge_rad}; color: #475569; "
                f"font-size: {f11}px; text-align: left; padding: 3px 8px; }}"
                f"QPushButton#WsBaroExpandHiddenBtn:hover {{ "
                f"background-color: rgba(0, 0, 0, 16); "
                f"border-color: #181818; color: #181818; }}"
            )
            grp_hdr_style = (
                f"QFrame#WsBaroGroupHeader {{ background-color: rgba(0, 0, 0, 12); "
                f"border-left: 3px solid {'#D62828' if is_brutal else '#0284C7'}; border-radius: {badge_rad}; }}"
                f"QFrame#WsBaroGroupHeader:hover {{ background-color: rgba(0, 0, 0, 22); }}"
            )
            grp_btn_fg = "#181818"
            wl_heart_on = "#E11D48"
            wl_heart_off = "#64748B"
        else:
            badge_styles = {
                "must_buy": (
                    f"QLabel {{ background-color: rgba(245, 158, 11, 52); color: #FDE68A; "
                    f"border: 1px solid rgba(251, 191, 36, 175); border-radius: 4px; "
                    f"padding: 1px 5px; font-size: {max(10, f11 - 1)}px; font-weight: bold; }}"
                ),
                "recommended": (
                    f"QLabel {{ background-color: rgba(14, 165, 233, 45); color: #7DD3FC; "
                    f"border: 1px solid rgba(56, 189, 248, 155); border-radius: 4px; "
                    f"padding: 1px 5px; font-size: {max(10, f11 - 1)}px; font-weight: bold; }}"
                ),
                "avoid": (
                    f"QLabel {{ background-color: rgba(153, 27, 27, 52); color: #FCA5A5; "
                    f"border: 1px solid rgba(248, 113, 113, 135); border-radius: 4px; "
                    f"padding: 1px 5px; font-size: {max(10, f11 - 1)}px; }}"
                ),
            }
            wl_badge_style = (
                f"QLabel {{ background-color: rgba(245, 158, 11, 65); color: #FDE68A; "
                f"border: 1px solid #F5C542; border-radius: 4px; "
                f"padding: 1px 5px; font-size: {max(10, f11 - 1)}px; font-weight: bold; }}"
            )
            num_style_active = (
                f"QLabel {{ font-family: Consolas, 'Cascadia Mono', 'Segoe UI', monospace; "
                f"font-size: {f12}px; font-weight: bold; color: #FDE68A; background: transparent; }}"
            )
            num_style_cr = (
                f"QLabel {{ font-family: Consolas, 'Cascadia Mono', 'Segoe UI', monospace; "
                f"font-size: {f12}px; color: #CBD5E1; background: transparent; }}"
            )
            num_style_zero = (
                f"QLabel {{ font-family: Consolas, 'Cascadia Mono', 'Segoe UI', monospace; "
                f"font-size: {f12}px; color: #64748B; background: transparent; }}"
            )
            own_btn_style = (
                "QPushButton#WsBaroOwnedBtn { "
                "background-color: rgba(0, 0, 0, 50); "
                "border: 1px solid rgba(148, 163, 184, 115); "
                "border-radius: 4px; color: transparent; font-size: 12px; font-weight: bold; padding: 0px; }"
                "QPushButton#WsBaroOwnedBtn:hover { "
                "border-color: #34D399; background-color: rgba(52, 211, 153, 28); }"
                "QPushButton#WsBaroOwnedBtn:checked { "
                "background-color: rgba(16, 185, 129, 75); "
                "border: 1px solid #34D399; color: #6EE7B7; }"
                "QPushButton#WsBaroOwnedBtn:checked:hover { "
                "background-color: rgba(16, 185, 129, 105); border-color: #6EE7B7; }"
            )
            expand_btn_style = (
                f"QPushButton#WsBaroExpandHiddenBtn {{ "
                f"background-color: rgba(255, 255, 255, 8); "
                f"border: 1px dashed rgba(148, 163, 184, 80); "
                f"border-radius: 4px; color: rgba(148, 163, 184, 220); "
                f"font-size: {f11}px; text-align: left; padding: 3px 8px; }}"
                f"QPushButton#WsBaroExpandHiddenBtn:hover {{ "
                f"background-color: rgba(255, 255, 255, 16); "
                f"border-color: rgba(56, 189, 248, 150); color: #E2E8F0; }}"
            )
            grp_hdr_style = (
                "QFrame#WsBaroGroupHeader { background-color: rgba(255, 255, 255, 14); "
                "border-left: 3px solid #38BDF8; border-radius: 4px; }"
                "QFrame#WsBaroGroupHeader:hover { background-color: rgba(255, 255, 255, 22); }"
            )
            grp_btn_fg = "#F8FAFC"
            wl_heart_on = "#FB7185"
            wl_heart_off = "#94A3B8"

        try:
            from src.wishlist_store import WishlistStore as _BaroWL
            _baro_wl = _BaroWL.instance()
        except Exception:
            _baro_wl = None

        def _append_baro_row(r: Dict[str, Any], *, cat_key: str, is_owned: bool, dimmed: bool) -> None:
            wl_match = (
                _baro_wl.match_baro_item(
                    item_id=r["item_id"],
                    raw_en=r["raw_en"],
                    en_clean=r["en_clean"],
                    display_name=r["display_name"],
                )
                if _baro_wl is not None
                else None
            )
            row_w = QWidget()
            row_w.setProperty("baro_item_en", r["raw_en"])
            row_w.setProperty("baro_item_id", r["item_id"])
            row_w.setProperty("baro_category", cat_key)
            row_w.setProperty("baro_rec_tier", r["rec_tier"])
            row_w.setProperty("baro_owned", is_owned)
            row_w.setProperty("baro_dimmed", dimmed)
            if wl_match is not None and not dimmed:
                row_w.setStyleSheet(
                    "QWidget { background-color: rgba(245, 197, 66, 0.12); border-radius: 5px; }"
                )
            irow = QHBoxLayout(row_w)
            irow.setContentsMargins(6, 2, 4, 2)
            irow.setSpacing(6)

            # Left: localized item name + optional recommendation badge (adaptive single-line on wide windows)
            left_box = QWidget()
            left_box.setMinimumWidth(0)
            left_box.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
            left_lay = QHBoxLayout(left_box)
            left_lay.setContentsMargins(0, 0, 0, 0)
            left_lay.setSpacing(6)

            baro_cat_key = infer_item_category_key(
                en_name=r["en_clean"] or r["raw_en"],
                zh_name=r["display_name"],
                baro_category=cat_key,
            )
            baro_ic = IconManager.instance().create_clickable_icon(
                baro_cat_key,
                r["display_name"],
                wiki_name=r["en_clean"] or r["raw_en"],
                en_name=r["en_clean"] or r["raw_en"],
                zh_name=r["display_name"],
                size=20,
                lang=lang,
                theme_colors=self._theme_colors,
                parent=left_box,
            )
            left_lay.addWidget(baro_ic, 0, Qt.AlignmentFlag.AlignVCenter)

            nm = _AdaptiveWrapLabel(r["display_name"])
            nm.setObjectName("WsCardMeta")
            nm.setProperty("baro_item_name_lbl", True)
            if _is_zh_lang(lang) and r["display_name"] != r["raw_en"]:
                nm.setToolTip(r["en_clean"] if r["en_clean"] != r["raw_en"] else r["raw_en"])
            left_lay.addWidget(nm, 0, Qt.AlignmentFlag.AlignVCenter)

            if wl_match is not None:
                wl_badge = QLabel(_t(lang, "★ 愿望单", "★ Wishlist"))
                wl_badge.setStyleSheet(wl_badge_style)
                left_lay.addWidget(wl_badge, 0, Qt.AlignmentFlag.AlignVCenter)

            if r["rec_tier"]:
                badge = QLabel(r["rec_label"])
                badge.setObjectName("WsBaroRecBadge")
                badge.setProperty("baro_rec_tier", r["rec_tier"])
                badge.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
                badge.setStyleSheet(badge_styles.get(r["rec_tier"], ""))
                if r["rec_reason"]:
                    badge.setToolTip(r["rec_reason"])
                left_lay.addWidget(badge, 0, Qt.AlignmentFlag.AlignVCenter)

            left_lay.addStretch(1)
            if dimmed:
                eff_l = QGraphicsOpacityEffect(left_box)
                eff_l.setOpacity(0.45)
                left_box.setGraphicsEffect(eff_l)
            irow.addWidget(left_box, stretch=1)

            # Right: strictly aligned two-column Ducats + Credits with icons
            price_box = QWidget()
            price_box.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            p_lay = QHBoxLayout(price_box)
            p_lay.setContentsMargins(0, 0, 0, 0)
            p_lay.setSpacing(4)

            duc_lbl = QLabel(f"{r['ducats']:,}")
            duc_lbl.setObjectName("WsBaroDucatsNum")
            duc_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            duc_lbl.setFixedWidth(duc_w)
            duc_lbl.setStyleSheet(num_style_active if r["ducats"] > 0 else num_style_zero)
            p_lay.addWidget(duc_lbl)

            duc_ic = self._make_icon_lbl("ducats", _t(lang, "杜卡德金币", "Ducats"), size_px=icon_sz)
            if duc_ic is not None:
                duc_ic.setFixedSize(icon_sz, icon_sz)
                p_lay.addWidget(duc_ic, 0, Qt.AlignmentFlag.AlignVCenter)

            p_lay.addSpacing(8)

            cr_lbl = QLabel(f"{r['credits']:,}")
            cr_lbl.setObjectName("WsBaroCreditsNum")
            cr_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            cr_lbl.setFixedWidth(cr_w)
            cr_lbl.setStyleSheet(num_style_cr if r["credits"] > 0 else num_style_zero)
            p_lay.addWidget(cr_lbl)

            cr_ic = self._make_icon_lbl("credits", _t(lang, "星币", "Credits"), size_px=icon_sz)
            if cr_ic is not None:
                cr_ic.setFixedSize(icon_sz, icon_sz)
                p_lay.addWidget(cr_ic, 0, Qt.AlignmentFlag.AlignVCenter)

            if dimmed:
                eff_p = QGraphicsOpacityEffect(price_box)
                eff_p.setOpacity(0.45)
                price_box.setGraphicsEffect(eff_p)
            irow.addWidget(price_box, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

            # Far right: wishlist heart + fixed-width compact "Mark as owned" checkbox button
            wl_btn = QPushButton("♥" if wl_match is not None else "♡")
            wl_btn.setFixedSize(20, 18)
            wl_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            wl_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            wl_btn.setStyleSheet(
                f"QPushButton {{ background: transparent; border: none; color: {wl_heart_on}; font-size: 13px; font-weight: bold; padding: 0px; }}"
                if wl_match is not None
                else f"QPushButton {{ background: transparent; border: none; color: {wl_heart_off}; font-size: 13px; padding: 0px; }}"
            )
            wl_btn.setToolTip(
                _t(lang, "移出愿望单" if wl_match else "加入愿望单", "Remove from Wishlist" if wl_match else "Add to Wishlist")
            )
            def _toggle_baro_wl(_c=False, _r=r) -> None:
                from src.wishlist_store import WishlistStore as _WS
                st = _WS.instance()
                ex = st.match_baro_item(
                    item_id=_r["item_id"], raw_en=_r["raw_en"], en_clean=_r["en_clean"], display_name=_r["display_name"]
                )
                if ex is not None:
                    st.remove_item(ex.id)
                else:
                    st.add_rotation_item(
                        "baro",
                        _r["en_clean"] or _r["raw_en"],
                        _r["display_name"],
                        baro_key=_r["item_id"] or _r["norm_en"] or _r["raw_en"],
                        ducats=int(_r.get("ducats") or 0),
                        credits=int(_r.get("credits") or 0),
                    )
                if self._snapshot is not None and self._snapshot.void_trader is not None:
                    self._populate_baro_inventory(self._snapshot.void_trader.inventory)
            wl_btn.clicked.connect(_toggle_baro_wl)
            irow.addWidget(wl_btn, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

            own_slot = QWidget()
            own_slot.setFixedWidth(own_col_w)
            own_slot.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            own_lay = QHBoxLayout(own_slot)
            own_lay.setContentsMargins(4, 0, 0, 0)
            own_lay.setSpacing(0)

            own_btn = QPushButton("✓" if is_owned else "")
            own_btn.setObjectName("WsBaroOwnedBtn")
            own_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            own_btn.setProperty("baro_item_id", r["item_id"])
            own_btn.setProperty("baro_item_en", r["raw_en"])
            own_btn.setCheckable(True)
            own_btn.setChecked(is_owned)
            own_btn.setFixedSize(18, 18)
            own_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            own_btn.setToolTip(
                _t(lang, "已拥有（点击取消标记）", "Owned (click to unmark)")
                if is_owned
                else _t(lang, "标记为已拥有", "Mark as owned")
            )
            own_btn.setStyleSheet(own_btn_style)
            own_btn.clicked.connect(
                lambda checked, iid=r["item_id"], nen=r["norm_en"]: self._toggle_baro_item_owned(
                    iid, nen, bool(checked)
                )
            )
            own_lay.addWidget(own_btn, 0, Qt.AlignmentFlag.AlignCenter)
            irow.addWidget(own_slot, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

            self._baro_items_lay.addWidget(row_w)

        total_hidden = 0
        for grp_idx, (cat_key, rows) in enumerate(groups):
            zh_lbl, en_lbl = BARO_CATEGORY_LABELS.get(cat_key, (cat_key, cat_key))
            unowned_rows = [r for r in rows if not self._is_baro_row_owned(r)]
            if _baro_wl is not None:
                unowned_rows.sort(
                    key=lambda r: 0
                    if _baro_wl.match_baro_item(
                        item_id=r["item_id"],
                        raw_en=r["raw_en"],
                        en_clean=r["en_clean"],
                        display_name=r["display_name"],
                    )
                    is not None
                    else 1
                )
            owned_rows = [r for r in rows if self._is_baro_row_owned(r)]
            total_cnt = len(rows)
            hidden_cnt = len(owned_rows) if self._baro_hide_owned else 0
            shown_cnt = len(unowned_rows) if self._baro_hide_owned else total_cnt
            total_hidden += hidden_cnt

            is_collapsed = cat_key in self._baro_collapsed_groups
            arrow = "▶" if is_collapsed else "▼"
            if hidden_cnt > 0:
                hdr_text = _t(
                    lang,
                    f"{arrow} {zh_lbl} (显示 {shown_cnt} / {total_cnt} · 已隐藏 {hidden_cnt} 项)",
                    f"{arrow} {en_lbl} (Showing {shown_cnt} / {total_cnt} · {hidden_cnt} hidden)",
                )
            else:
                hdr_text = f"{arrow} {_t(lang, zh_lbl, en_lbl)} ({total_cnt})"

            hdr_w = QFrame()
            hdr_w.setObjectName("WsBaroGroupHeader")
            hdr_w.setProperty("baro_group_key", cat_key)
            hdr_w.setStyleSheet(grp_hdr_style)
            hdr_lay = QHBoxLayout(hdr_w)
            hdr_lay.setContentsMargins(6, 2, 8, 2)
            hdr_lay.setSpacing(6)

            hdr_btn = QPushButton(hdr_text)
            hdr_btn.setObjectName("WsBaroGroupToggleBtn")
            hdr_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            hdr_btn.setProperty("baro_group_key", cat_key)
            hdr_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            hdr_btn.setIconSize(QSize(15, 15))
            if cat_key in cat_tinted_icons:
                hdr_btn.setIcon(
                    IconManager.instance().get_tinted_qicon(
                        cat_tinted_icons[cat_key], size=15, color_hex=grp_btn_fg
                    )
                )
            else:
                hdr_btn.setIcon(
                    IconManager.instance().get_mono_glyph_icon(
                        cat_mono_icons.get(cat_key, "pin"), size=15, color_hex=grp_btn_fg
                    )
                )
            hdr_btn.setStyleSheet(
                f"QPushButton#WsBaroGroupToggleBtn {{ background: transparent; border: none; "
                f"color: {grp_btn_fg}; font-size: {f12}px; font-weight: bold; text-align: left; padding: 1px 2px; }}"
            )
            hdr_btn.clicked.connect(lambda _checked=False, ck=cat_key: self._on_baro_group_header_clicked(ck))
            hdr_lay.addWidget(hdr_btn, stretch=1)

            if grp_idx > 0:
                spacer_wrap = QWidget()
                sw_lay = QVBoxLayout(spacer_wrap)
                sw_lay.setContentsMargins(0, 6, 0, 0)
                sw_lay.setSpacing(0)
                sw_lay.addWidget(hdr_w)
                self._baro_items_lay.addWidget(spacer_wrap)
            else:
                self._baro_items_lay.addWidget(hdr_w)

            if is_collapsed:
                continue

            if self._baro_hide_owned:
                for r in unowned_rows:
                    _append_baro_row(r, cat_key=cat_key, is_owned=False, dimmed=False)
                if hidden_cnt > 0:
                    expanded = cat_key in self._baro_expanded_hidden_groups
                    if expanded:
                        for r in owned_rows:
                            _append_baro_row(r, cat_key=cat_key, is_owned=True, dimmed=True)
                    toggle_lbl = (
                        _t(lang, f"− 收起 {hidden_cnt} 项已隐藏物品", f"− Collapse {hidden_cnt} hidden items")
                        if expanded
                        else _t(lang, f"+ 展开 {hidden_cnt} 项已隐藏物品", f"+ Show {hidden_cnt} hidden items")
                    )
                    exp_btn = QPushButton(toggle_lbl)
                    exp_btn.setObjectName("WsBaroExpandHiddenBtn")
                    exp_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                    exp_btn.setProperty("baro_expand_group", cat_key)
                    exp_btn.setCursor(Qt.CursorShape.PointingHandCursor)
                    exp_btn.setStyleSheet(expand_btn_style)
                    exp_btn.clicked.connect(
                        lambda _checked=False, ck=cat_key: self._on_baro_expand_hidden_clicked(ck)
                    )
                    self._baro_items_lay.addWidget(exp_btn)
            else:
                for r in rows:
                    owned = self._is_baro_row_owned(r)
                    _append_baro_row(r, cat_key=cat_key, is_owned=owned, dimmed=owned)

        if self._baro_hidden_summary_lbl is not None:
            try:
                if total_hidden > 0:
                    self._baro_hidden_summary_lbl.setText(
                        _t(lang, f"已隐藏 {total_hidden} 项", f"{total_hidden} hidden")
                    )
                    self._baro_hidden_summary_lbl.show()
                else:
                    self._baro_hidden_summary_lbl.setText("")
                    self._baro_hidden_summary_lbl.hide()
            except RuntimeError:
                self._baro_hidden_summary_lbl = None

    def _on_baro_search_edited(self, text: str) -> None:
        self._baro_search = text
        if (
            self._snapshot is not None
            and self._snapshot.void_trader is not None
            and getattr(self, "_baro_items_lay", None) is not None
        ):
            try:
                self._populate_baro_inventory(self._snapshot.void_trader.inventory)
            except RuntimeError:
                self._baro_items_lay = None

    def _clear_baro_search(self) -> None:
        self._baro_search = ""
        self._on_baro_search_edited("")
        self._render_current_view(preserve_scroll=True)
