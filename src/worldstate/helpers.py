"""Shared constants, helper functions, custom widgets, and widget-builder mixin for Worldstate UI."""

from __future__ import annotations

import html as _html
import math
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from PyQt6.QtCore import QMimeData, QPoint, QPointF, QRectF, QSize, Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import QBrush, QColor, QConicalGradient, QDrag, QPainter, QPainterPath, QPen, QPixmap
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from src.icon_manager import IconManager, infer_item_category_key, normalize_wiki_title, resolve_theme_icon_tint
from src.settings_manager import (
    DEFAULT_OVERLAY_FONT_PX,
    DEFAULT_THEME_PRESET,
    DEFAULT_WORLDSTATE_ALERTS,
    clamp_overlay_font_size,
    is_paper_brutal_theme,
    resolve_safe_theme_tokens_from_colors,
    resolve_theme_colors,
    scale_ui_font_px,
)
from src.worldstate_client import (
    CycleInfo,
    compute_cycle_progress,
    fetch_worldstate,
    format_countdown,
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
    base = Path(__file__).resolve().parent.parent.parent / "assets" / "icons"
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


class WorldstateWidgetHelpersMixin:
    """Shared widget-builder, color, reward-icon, and scroll-restore helpers for `WorldstateTabWidget`."""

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
