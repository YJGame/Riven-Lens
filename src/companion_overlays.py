"""Independent draggable, click-through PyQt6 companion overlay windows.

Provides reusable `DraggableOverlayBase` and three dedicated independent HUD windows
that each maintain their own saved relative screen position in `data/user_settings.json`:
  1. `WMPriceOverlayWindow` (`window_key="wm"`): F9 Warframe.market exact-stat price & top-5 listings.
  2. `RerollSynergyPopupWindow` (`window_key="synergy"`): High-potential reroll (`3+1-` / `2+1-` + S-grade)
     & compound-element synergy popup.
  3. `RelicRewardsOverlayWindow` (`window_key="relic"`): Void Relic 1~4 independent row-cards pricing.
"""

from __future__ import annotations

import ctypes
import html
import sys
from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from PyQt6.QtCore import QEvent, QPoint, QRect, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QGuiApplication, QImage, QMouseEvent, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from src.evaluator import RerollSynergyAlert
from src.focus_watcher import clamp_window_to_screen, get_target_screen
from src.i18n import I18N, SUPPORTED_LANGS
from src.settings_manager import (
    DEFAULT_OVERLAY_FONT_PX,
    DEFAULT_THEME_PRESET,
    THEME_PRESETS,
    clamp_overlay_font_size,
    hex_to_rgba,
    resolve_safe_theme_tokens_from_colors,
    resolve_theme_colors,
)
from src.wm_client import WMMarketReport


def _ui_font_family(lang: str) -> str:
    if sys.platform != "win32":
        if lang in ("zh_CN", "zh_TW"):
            return "Noto Sans CJK SC"
        if lang == "ja_JP":
            return "Noto Sans CJK JP"
        if lang == "ko_KR":
            return "Noto Sans CJK KR"
        return "Noto Sans"
    if lang in ("zh_CN", "zh_TW"):
        return "Microsoft YaHei UI"
    if lang == "ja_JP":
        return "Yu Gothic UI"
    if lang == "ko_KR":
        return "Malgun Gothic"
    if lang == "th_TH":
        return "Leelawadee UI"
    return "Segoe UI"


def _make_px_font(
    family: str,
    px: int,
    weight: QFont.Weight = QFont.Weight.Normal,
) -> QFont:
    font = QFont(family)
    font.setPixelSize(max(8, int(px)))
    font.setWeight(weight)
    return font


_CURRENCY_PIXMAP_CACHE: Dict[Tuple[str, int], QPixmap] = {}


def get_currency_icon_path(kind: str) -> Path:
    """Resolve `assets/icons/platinum.png` or `assets/icons/ducats.png` (supports PyInstaller `_MEIPASS`)."""
    fname = "platinum.png" if kind == "platinum" else "ducats.png"
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        cand = Path(meipass) / "assets" / "icons" / fname
        if cand.is_file():
            return cand
    return Path(__file__).resolve().parent.parent / "assets" / "icons" / fname


def get_relic_rank_icon_path(rank: int) -> Path:
    """Resolve `assets/icons/relic_rank1_gold.png` or `relic_rank2_silver.png` (supports PyInstaller `_MEIPASS`)."""
    fname = "relic_rank1_gold.png" if int(rank) == 1 else "relic_rank2_silver.png"
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        cand = Path(meipass) / "assets" / "icons" / fname
        if cand.is_file():
            return cand
    return Path(__file__).resolve().parent.parent / "assets" / "icons" / fname


def load_relic_rank_pixmap(rank: int, size_px: int = 18) -> QPixmap:
    """Load and smoothly scale the Gold (rank 1) or Silver (rank 2) recommendation icon (cached)."""
    r = 1 if int(rank) == 1 else 2
    sz = max(14, int(size_px))
    key = (f"relic_rank_{r}", sz)
    cached = _CURRENCY_PIXMAP_CACHE.get(key)
    if cached is not None and not cached.isNull():
        return cached
    p = get_relic_rank_icon_path(r)
    pm = QPixmap(str(p)) if p.is_file() else QPixmap()
    if not pm.isNull():
        pm = pm.scaled(
            sz,
            sz,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        _CURRENCY_PIXMAP_CACHE[key] = pm
    return pm


def make_relic_rank_icon_label(rank: int, size_px: int = 18) -> QLabel:
    """Create a fixed QLabel displaying the Gold (rank 1) or Silver (rank 2) recommendation emblem."""
    r = 1 if int(rank) == 1 else 2
    sz = max(14, int(size_px))
    lbl = QLabel()
    lbl.setObjectName("RelicRankStar")
    lbl.setFixedSize(sz, sz)
    lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
    lbl.setStyleSheet("background: transparent; border: none;")
    pm = load_relic_rank_pixmap(r, sz)
    if not pm.isNull():
        lbl.setPixmap(pm)
    else:
        lbl.setText("★")
        color = "#F5C542" if r == 1 else "#C0C8D4"
        lbl.setStyleSheet(f"color: {color}; background: transparent; border: none;")
    return lbl


def get_vaulted_chest_icon_path() -> Path:
    """Resolve `assets/vaulted_chest.png` (supports PyInstaller `_MEIPASS`)."""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        cand = Path(meipass) / "assets" / "vaulted_chest.png"
        if cand.is_file():
            return cand
    return Path(__file__).resolve().parent.parent / "assets" / "vaulted_chest.png"


def load_vaulted_chest_pixmap(size_px: int = 18) -> QPixmap:
    """Load and smoothly scale `assets/vaulted_chest.png` (default 18x18px, cached)."""
    sz = max(12, int(size_px))
    key = ("vaulted_chest", sz)
    cached = _CURRENCY_PIXMAP_CACHE.get(key)
    if cached is not None and not cached.isNull():
        return cached
    p = get_vaulted_chest_icon_path()
    pm = QPixmap(str(p)) if p.is_file() else QPixmap()
    if not pm.isNull():
        pm = pm.scaled(
            sz,
            sz,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        _CURRENCY_PIXMAP_CACHE[key] = pm
    return pm


def make_vaulted_chest_label(size_px: int = 18) -> QLabel:
    """Create a fixed 18x18 QLabel displaying the vaulted chest icon."""
    sz = max(12, int(size_px))
    lbl = QLabel()
    lbl.setObjectName("VaultedChestIcon")
    lbl.setFixedSize(sz, sz)
    lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
    lbl.setStyleSheet("background: transparent; border: none;")
    pm = load_vaulted_chest_pixmap(sz)
    if not pm.isNull():
        lbl.setPixmap(pm)
    return lbl


def load_currency_pixmap(kind: str, size_px: int) -> QPixmap:
    """Load and smoothly scale the Platinum or Ducats icon pixmap (cached in memory)."""
    sz = max(12, int(size_px))
    key = (kind, sz)
    cached = _CURRENCY_PIXMAP_CACHE.get(key)
    if cached is not None and not cached.isNull():
        return cached
    p = get_currency_icon_path(kind)
    pm = QPixmap(str(p)) if p.is_file() else QPixmap()
    if not pm.isNull():
        pm = pm.scaled(
            sz,
            sz,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        _CURRENCY_PIXMAP_CACHE[key] = pm
    return pm


def make_currency_icon_label(kind: str, size_px: int) -> QLabel:
    """Create a crisp fixed-size `QLabel` displaying the Platinum or Ducats icon."""
    sz = max(12, int(size_px))
    lbl = QLabel()
    lbl.setFixedSize(sz, sz)
    lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
    lbl.setStyleSheet("background: transparent; border: none;")
    pm = load_currency_pixmap(kind, sz)
    if not pm.isNull():
        lbl.setPixmap(pm)
    return lbl


SNAP_THRESHOLD_PX = 16
SNAP_SCREEN_MARGIN_PX = 8
SNAP_SIBLING_GAP_PX = 6
RESIZE_MARGIN_PX = 12


def detect_resize_edges(pos: QPoint, rect: QRect, margin: int = RESIZE_MARGIN_PX) -> str:
    """Return active resize edge code ('', 'l', 'r', 't', 'b', 'tl', 'tr', 'bl', 'br')."""
    x, y = pos.x(), pos.y()
    m = max(6, int(margin))
    left = x <= rect.left() + m
    right = x >= rect.right() - m
    top = y <= rect.top() + m
    bottom = y >= rect.bottom() - m
    edges = ""
    if top:
        edges += "t"
    elif bottom:
        edges += "b"
    if left:
        edges += "l"
    elif right:
        edges += "r"
    return edges


def cursor_for_resize_edges(edges: str) -> Qt.CursorShape:
    if edges in ("tl", "br"):
        return Qt.CursorShape.SizeFDiagCursor
    if edges in ("tr", "bl"):
        return Qt.CursorShape.SizeBDiagCursor
    if edges in ("l", "r"):
        return Qt.CursorShape.SizeHorCursor
    if edges in ("t", "b"):
        return Qt.CursorShape.SizeVerCursor
    return Qt.CursorShape.OpenHandCursor


def draw_resize_corner_grips(painter: QPainter, rect: QRect, color_hex: str = "#FFD166") -> None:
    """Draw crisp corner resize grip indicators in Drag Mode so users know edges are resizable."""
    col = QColor(color_hex)
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    pen = QPen(col, 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
    painter.setPen(pen)
    r = rect.adjusted(3, 3, -3, -3)
    arm = 10
    # Four subtle corner L-brackets
    painter.drawLine(r.left(), r.top() + arm, r.left(), r.top())
    painter.drawLine(r.left(), r.top(), r.left() + arm, r.top())
    painter.drawLine(r.right() - arm, r.top(), r.right(), r.top())
    painter.drawLine(r.right(), r.top(), r.right(), r.top() + arm)
    painter.drawLine(r.left(), r.bottom() - arm, r.left(), r.bottom())
    painter.drawLine(r.left(), r.bottom(), r.left() + arm, r.bottom())
    painter.drawLine(r.right() - arm, r.bottom(), r.right(), r.bottom())
    painter.drawLine(r.right(), r.bottom() - arm, r.right(), r.bottom())
    # Extra diagonal grip ticks in bottom-right corner
    pen_thin = QPen(col, 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
    painter.setPen(pen_thin)
    for d in (6, 10, 14):
        painter.drawLine(r.right() - d, r.bottom() - 2, r.right() - 2, r.bottom() - d)
    painter.restore()


_WORKING_GIF_CACHE: Dict[int, List[Tuple[QPixmap, int]]] = {}


def get_working_spinner_gif_path() -> Path:
    """Resolve optional `assets/icons/working_spinner.gif` (supports PyInstaller `_MEIPASS`)."""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        cand = Path(meipass) / "assets" / "icons" / "working_spinner.gif"
        if cand.is_file():
            return cand
    return Path(__file__).resolve().parent.parent / "assets" / "icons" / "working_spinner.gif"


def _load_working_gif_frames(size_px: int) -> List[Tuple[QPixmap, int]]:
    sz = max(14, int(size_px))
    if sz in _WORKING_GIF_CACHE:
        return _WORKING_GIF_CACHE[sz]
    path = get_working_spinner_gif_path()
    frames: List[Tuple[QPixmap, int]] = []
    if path.is_file():
        try:
            from PIL import Image, ImageSequence

            with Image.open(path) as im:
                for frame in ImageSequence.Iterator(im):
                    rgba = frame.convert("RGBA")
                    dur = int(frame.info.get("duration") or 55)
                    dur = max(25, min(250, dur))
                    data = rgba.tobytes("raw", "RGBA")
                    qimg = QImage(data, rgba.width, rgba.height, rgba.width * 4, QImage.Format.Format_RGBA8888).copy()
                    pm = QPixmap.fromImage(qimg).scaled(
                        sz, sz, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
                    )
                    if not pm.isNull():
                        frames.append((pm, dur))
        except Exception:
            frames = []
    _WORKING_GIF_CACHE[sz] = frames
    return frames


class WorkingSpinnerWidget(QWidget):
    """Warframe-styled rotating white working indicator (plays custom GIF if present, else crisp vector arcs).

    Automatically stops its animation timer on hide (0% idle CPU).
    """

    def __init__(self, size_px: int = 22, parent: Optional[QWidget] = None, color_hex: str = "#F8FAFC") -> None:
        super().__init__(parent)
        self._color = QColor(color_hex)
        self._size_px = max(14, int(size_px))
        self.setFixedSize(self._size_px, self._size_px)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._angle_deg: float = 0.0
        self._gif_frames: List[Tuple[QPixmap, int]] = _load_working_gif_frames(self._size_px)
        self._gif_index: int = 0

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._on_tick)

    def set_color(self, color_hex: str) -> None:
        self._color = QColor(color_hex)
        self.update()

    def set_icon_size(self, size_px: int) -> None:
        sz = max(14, int(size_px))
        if sz == self._size_px:
            return
        self._size_px = sz
        self.setFixedSize(sz, sz)
        self._gif_frames = _load_working_gif_frames(sz)
        self._gif_index = 0
        self.update()

    def start(self) -> None:
        self.show()
        if self._gif_frames:
            self._gif_index = 0
            self._timer.start(self._gif_frames[0][1])
        else:
            self._timer.start(25)  # smooth ~40 FPS vector rotation
        self.update()

    def stop(self) -> None:
        if self._timer.isActive():
            self._timer.stop()

    @property
    def is_spinning(self) -> bool:
        return self._timer.isActive()

    def _on_tick(self) -> None:
        if self._gif_frames:
            self._gif_index = (self._gif_index + 1) % len(self._gif_frames)
            self._timer.setInterval(self._gif_frames[self._gif_index][1])
        else:
            self._angle_deg = (self._angle_deg + 9.0) % 360.0
        self.update()

    def hideEvent(self, event) -> None:  # noqa: N802
        self.stop()
        super().hideEvent(event)

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if self._gif_frames:
            pm = self._gif_frames[self._gif_index % len(self._gif_frames)][0]
            x = (self.width() - pm.width()) // 2
            y = (self.height() - pm.height()) // 2
            painter.drawPixmap(x, y, pm)
            painter.end()
            return

        # Iconic Warframe Research-in-Progress white rotating concentric rings & center diamond
        w = float(self.width())
        h = float(self.height())
        cx, cy = w / 2.0, h / 2.0
        outer_r = min(w, h) * 0.42
        inner_r = min(w, h) * 0.25

        # Outer 3 rotating crisp white arcs (clockwise)
        c_outer = QColor(self._color)
        c_outer.setAlpha(240)
        c_inner = QColor(self._color)
        c_inner.setAlpha(180)
        c_dot = QColor(self._color)
        c_dot.setAlpha(235)
        pen_outer = QPen(c_outer, max(1.8, w * 0.095), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        painter.setPen(pen_outer)
        outer_rect = QRectF(cx - outer_r, cy - outer_r, outer_r * 2.0, outer_r * 2.0)
        for i in range(3):
            start_deg = -(self._angle_deg + i * 120.0)
            painter.drawArc(outer_rect, int(start_deg * 16), int(76 * 16))

        # Inner 2 counter-rotating translucent white arcs
        pen_inner = QPen(c_inner, max(1.3, w * 0.068), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        painter.setPen(pen_inner)
        inner_rect = QRectF(cx - inner_r, cy - inner_r, inner_r * 2.0, inner_r * 2.0)
        for i in range(2):
            start_deg = (self._angle_deg * 1.45) + i * 180.0
            painter.drawArc(inner_rect, int(start_deg * 16), int(105 * 16))

        # Center bright white pulse dot
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(c_dot)
        dot_r = max(1.6, min(w, h) * 0.085)
        painter.drawEllipse(QRectF(cx - dot_r, cy - dot_r, dot_r * 2.0, dot_r * 2.0))
        painter.end()


def snap_window_position(
    x: int,
    y: int,
    width: int,
    height: int,
    screen_geo: QRect,
    sibling_rects: Sequence[QRect] = (),
    *,
    threshold: int = SNAP_THRESHOLD_PX,
    screen_margin: int = SNAP_SCREEN_MARGIN_PX,
    sibling_gap: int = SNAP_SIBLING_GAP_PX,
) -> Tuple[int, int]:
    """Magnetic edge snapping against screen boundaries, screen center, and sibling overlays."""
    best_x = int(x)
    best_dx = threshold + 1

    # Screen X snap targets: left edge, right edge, horizontal center
    x_targets: List[int] = [
        screen_geo.left() + screen_margin,
        screen_geo.right() - width + 1 - screen_margin,
        screen_geo.left() + (screen_geo.width() - width) // 2,
    ]
    # Sibling X snap targets: align left/right edges, or dock cleanly left/right of sibling
    for sib in sibling_rects:
        x_targets.extend(
            [
                sib.left(),
                sib.right() - width + 1,
                sib.left() - width - sibling_gap,
                sib.right() + 1 + sibling_gap,
            ]
        )

    for tx in x_targets:
        dx = abs(int(x) - tx)
        if dx <= threshold and dx < best_dx:
            best_dx = dx
            best_x = tx

    best_y = int(y)
    best_dy = threshold + 1

    # Screen Y snap targets: top edge, bottom edge
    y_targets: List[int] = [
        screen_geo.top() + screen_margin,
        screen_geo.bottom() - height + 1 - screen_margin,
    ]
    # Sibling Y snap targets: align top/bottom edges, or dock cleanly above/below sibling
    for sib in sibling_rects:
        y_targets.extend(
            [
                sib.top(),
                sib.bottom() - height + 1,
                sib.top() - height - sibling_gap,
                sib.bottom() + 1 + sibling_gap,
            ]
        )

    for ty in y_targets:
        dy = abs(int(y) - ty)
        if dy <= threshold and dy < best_dy:
            best_dy = dy
            best_y = ty

    # Final clamp inside available screen geometry
    max_x = max(screen_geo.left(), screen_geo.right() - width + 1)
    max_y = max(screen_geo.top(), screen_geo.bottom() - height + 1)
    return (
        max(screen_geo.left(), min(best_x, max_x)),
        max(screen_geo.top(), min(best_y, max_y)),
    )


class DraggableOverlayBase(QWidget):
    """Shared base for click-through translucent overlays with independent drag, edge-resize & geometry memory."""

    position_changed = pyqtSignal(float, float)             # (rx, ry)
    window_position_changed = pyqtSignal(str, float, float) # (window_key, rx, ry)
    window_size_changed = pyqtSignal(str, float, float)     # (window_key, rw, rh)

    def __init__(
        self,
        window_key: str,
        *,
        click_through: bool = True,
        lang: str = "zh_CN",
        font_size_px: int = DEFAULT_OVERLAY_FONT_PX,
        pos_x_ratio: Optional[float] = None,
        pos_y_ratio: Optional[float] = None,
        width_ratio: Optional[float] = None,
        height_ratio: Optional[float] = None,
        default_anchor: Tuple[float, float] = (0.04, 0.08),
        drag_banner_key: str = "drag_banner",
        theme_colors: Optional[Dict[str, str]] = None,
    ) -> None:
        super().__init__()
        self._window_key = window_key
        self._click_through = click_through
        self._drag_unlocked = False
        self._dragging = False
        self._resizing_edges: str = ""
        self._resize_start_global = QPoint(0, 0)
        self._resize_start_geo = QRect()
        self._drag_offset = QPoint(0, 0)
        self._lang = lang
        self._font_size_px = clamp_overlay_font_size(font_size_px)
        self._pos_x_ratio = pos_x_ratio
        self._pos_y_ratio = pos_y_ratio
        self._size_w_ratio: Optional[float] = width_ratio
        self._size_h_ratio: Optional[float] = height_ratio
        self._min_resize_w: int = 240
        self._max_resize_w: int = 1600
        self._min_resize_h: int = 48
        self._max_resize_h: int = 900
        self._default_anchor = default_anchor
        self._drag_banner_key = drag_banner_key
        self._theme_colors = resolve_theme_colors(DEFAULT_THEME_PRESET, theme_colors)
        self._tokens = resolve_safe_theme_tokens_from_colors(self._theme_colors)
        self._snap_siblings_provider: Optional[Callable[[], Sequence[QRect]]] = None

        self.setMouseTracking(True)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self._init_window_flags()
        title_map = {
            "wm": "RivenLensWM",
            "synergy": "RivenLensSynergy",
            "relic": "RivenLensRelic",
        }
        self.setWindowTitle(title_map.get(window_key, f"RivenLens_{window_key}"))
        self._build_base_shell()

    def set_snap_siblings_provider(self, provider: Callable[[], Sequence[QRect]]) -> None:
        self._snap_siblings_provider = provider

    @property
    def window_key(self) -> str:
        return self._window_key

    @property
    def is_drag_unlocked(self) -> bool:
        return self._drag_unlocked

    def set_theme_colors(self, colors: Dict[str, str]) -> None:
        self._theme_colors = resolve_theme_colors("custom", colors)
        self._tokens = resolve_safe_theme_tokens_from_colors(self._theme_colors)
        self._apply_drag_banner_style()
        if self._drag_unlocked:
            self._apply_drag_shell_style()

    def _apply_drag_banner_style(self) -> None:
        t = self._tokens
        rad = "2px" if t["is_paper_brutal"] else "7px"
        self._drag_banner.setStyleSheet(
            f"""
            QLabel {{
                color: {t['accent_fg']};
                background-color: {t['accent']};
                border: 1.5px solid {t['border']};
                border-radius: {rad};
                padding: 4px 10px;
            }}
            """
        )

    def _apply_drag_shell_style(self) -> None:
        t = self._tokens
        rad = "4px" if t["is_paper_brutal"] else "14px"
        self._shell_frame.setStyleSheet(
            f"""
            QFrame#CompanionShell {{
                background-color: {hex_to_rgba(t['bg_canvas'], 165)};
                border: 2px dashed {t['accent_text']};
                border-radius: {rad};
            }}
            """
        )

    @property
    def saved_position_ratio(self) -> Tuple[Optional[float], Optional[float]]:
        return self._pos_x_ratio, self._pos_y_ratio

    def _init_window_flags(self) -> None:
        self._apply_interaction_flags(click_through=self._click_through)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)

    def _apply_interaction_flags(self, click_through: bool) -> None:
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, click_through)
        flags = (
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        if click_through:
            flags |= Qt.WindowType.WindowTransparentForInput
        self.setWindowFlags(flags)
        if self.windowHandle() is not None:
            self.windowHandle().setFlag(Qt.WindowType.WindowTransparentForInput, click_through)
        self._apply_win32_exstyle(click_through=click_through)
        self._apply_macos_style(click_through=click_through)

    def _apply_macos_style(self, click_through: bool) -> None:
        if sys.platform != "darwin":
            return
        try:
            from src.macos_support import apply_macos_overlay_window_style

            apply_macos_overlay_window_style(int(self.winId()), click_through=click_through)
        except Exception:
            pass

    def _apply_win32_exstyle(self, click_through: bool) -> None:
        if sys.platform != "win32":
            return
        try:
            hwnd = int(self.winId())
            user32 = ctypes.windll.user32
            GWL_EXSTYLE = -20
            WS_EX_TRANSPARENT = 0x00000020
            WS_EX_LAYERED = 0x00080000
            SWP_NOMOVE = 0x0002
            SWP_NOSIZE = 0x0001
            SWP_NOZORDER = 0x0004
            SWP_NOACTIVATE = 0x0010
            SWP_FRAMECHANGED = 0x0020

            ex = int(user32.GetWindowLongW(ctypes.c_void_p(hwnd), GWL_EXSTYLE))
            if click_through:
                ex |= WS_EX_LAYERED | WS_EX_TRANSPARENT
            else:
                ex &= ~WS_EX_TRANSPARENT
            user32.SetWindowLongW(ctypes.c_void_p(hwnd), GWL_EXSTYLE, ex)
            user32.SetWindowPos(
                ctypes.c_void_p(hwnd),
                None,
                0,
                0,
                0,
                0,
                SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED,
            )
        except Exception:
            pass

    def force_topmost(self) -> None:
        self.show()
        self.raise_()
        if sys.platform == "darwin":
            self._apply_macos_style(click_through=(self._click_through and not self._drag_unlocked))
            return
        if sys.platform == "win32":
            try:
                hwnd = int(self.winId())
                user32 = ctypes.windll.user32
                HWND_TOPMOST = -1
                SWP_NOSIZE = 0x0001
                SWP_NOMOVE = 0x0002
                SWP_NOACTIVATE = 0x0010
                SWP_SHOWWINDOW = 0x0040
                user32.SetWindowPos(
                    ctypes.c_void_p(hwnd),
                    ctypes.c_void_p(HWND_TOPMOST),
                    0,
                    0,
                    0,
                    0,
                    SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW,
                )
            except Exception:
                pass

    def _build_base_shell(self) -> None:
        self._outer = QVBoxLayout(self)
        self._outer.setContentsMargins(0, 0, 0, 0)
        self._outer.setSpacing(0)

        self._shell_frame = QFrame()
        self._shell_frame.setObjectName("CompanionShell")
        self._shell_frame.setMouseTracking(True)
        self._shell_frame.setStyleSheet(
            "QFrame#CompanionShell { background: transparent; border: none; }"
        )
        self._outer.addWidget(self._shell_frame)

        self._shell_layout = QVBoxLayout(self._shell_frame)
        self._shell_layout.setContentsMargins(0, 0, 0, 0)
        self._shell_layout.setSpacing(5)

        self._drag_banner = QLabel(I18N.t(self._drag_banner_key, self._lang))
        self._drag_banner.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._drag_banner.setWordWrap(True)
        self._apply_drag_banner_style()
        self._drag_banner.hide()
        self._shell_layout.addWidget(self._drag_banner)

    def set_drag_unlocked(self, unlocked: bool) -> None:
        target = bool(unlocked)
        was_visible = self.isVisible()
        self._drag_unlocked = target
        self._dragging = False
        accent = self._theme_colors["accent"]
        if target:
            self._drag_banner.setText(I18N.t(self._drag_banner_key, self._lang))
            self._drag_banner.setFont(
                _make_px_font(_ui_font_family(self._lang), max(9, self._font_size_px - 1), QFont.Weight.Bold)
            )
            self._drag_banner.show()
            self._apply_drag_banner_style()
            self._apply_drag_shell_style()
            self._shell_layout.setContentsMargins(7, 7, 7, 7)
            self.setCursor(Qt.CursorShape.OpenHandCursor)
        else:
            self._drag_banner.hide()
            self._shell_frame.setStyleSheet(
                "QFrame#CompanionShell { background: transparent; border: none; }"
            )
            self._shell_layout.setContentsMargins(0, 0, 0, 0)
            self.unsetCursor()

        self._apply_interaction_flags(click_through=(self._click_through and not target))
        if was_visible:
            self.apply_position()
            self.force_topmost()

    def set_saved_position_ratio(
        self,
        x_ratio: Optional[float],
        y_ratio: Optional[float],
    ) -> None:
        if x_ratio is None or y_ratio is None:
            self._pos_x_ratio = None
            self._pos_y_ratio = None
        else:
            self._pos_x_ratio = max(0.0, min(1.0, float(x_ratio)))
            self._pos_y_ratio = max(0.0, min(1.0, float(y_ratio)))
        if self.isVisible():
            self.apply_position()

    def set_saved_size_ratio(
        self,
        w_ratio: Optional[float],
        h_ratio: Optional[float] = None,
    ) -> None:
        if w_ratio is None:
            self._size_w_ratio = None
            self._size_h_ratio = None
            self._on_size_reset()
        else:
            self._size_w_ratio = max(0.08, min(0.98, float(w_ratio)))
            self._size_h_ratio = None if (h_ratio is None or float(h_ratio) <= 0.0) else max(0.03, min(0.95, float(h_ratio)))
        if self.isVisible():
            self.apply_position()

    def _resolved_custom_size_px(self) -> Tuple[Optional[int], Optional[int]]:
        if self._size_w_ratio is None:
            return None, None
        screen = get_target_screen() or self.screen()
        avail = screen.availableGeometry() if screen is not None else QRect(0, 0, 1920, 1080)
        cw = max(self._min_resize_w, min(int(round(self._size_w_ratio * avail.width())), avail.width() - 16))
        ch = (
            max(self._min_resize_h, min(int(round(self._size_h_ratio * avail.height())), avail.height() - 16))
            if (self._size_h_ratio is not None and self._size_h_ratio > 0.0)
            else None
        )
        return cw, ch

    def _apply_custom_size_px(self, target_w: int, target_h: Optional[int] = None) -> None:
        """Subclass hook to resize inner content cleanly when the user drags edges/corners."""
        pass

    def _on_size_reset(self) -> None:
        """Subclass hook invoked when saved custom size is cleared back to defaults."""
        pass

    def reset_position(self) -> None:
        self._pos_x_ratio = None
        self._pos_y_ratio = None
        self._size_w_ratio = None
        self._size_h_ratio = None
        self._on_size_reset()
        if self.isVisible():
            self.apply_position()

    def apply_position(self) -> None:
        self._shell_layout.activate()
        self._outer.activate()
        self._shell_frame.adjustSize()
        self.adjustSize()
        hint = self.sizeHint()
        if hint.isValid():
            self.resize(hint)

        screen = get_target_screen() or self.screen()
        if screen is not None:
            geo = screen.availableGeometry()
            if self._pos_x_ratio is not None and self._pos_y_ratio is not None:
                rx, ry = self._pos_x_ratio, self._pos_y_ratio
            else:
                rx, ry = self._default_anchor
            x = geo.left() + int(round(rx * geo.width()))
            y = geo.top() + int(round(ry * geo.height()))
            x, y = self._clamp_to_screen(x, y, screen=screen)
            self.move(x, y)

    def _clamp_to_screen(self, x: int, y: int, screen: Optional[object] = None) -> Tuple[int, int]:
        target_sc = screen or get_target_screen() or self.screen()
        return clamp_window_to_screen(self, target_sc, x, y)

    def _compute_current_ratios(self) -> Tuple[float, float]:
        screen = QGuiApplication.screenAt(self.frameGeometry().center()) or self.screen()
        if screen is None:
            return self._default_anchor
        geo = screen.availableGeometry()
        w = max(1, geo.width())
        h = max(1, geo.height())
        rx = max(0.0, min(1.0, round((self.x() - geo.left()) / float(w), 5)))
        ry = max(0.0, min(1.0, round((self.y() - geo.top()) / float(h), 5)))
        return rx, ry

    def event(self, ev) -> bool:
        if (
            self._drag_unlocked
            and not self._dragging
            and not self._resizing_edges
            and ev.type() == QEvent.Type.HoverMove
        ):
            edges = detect_resize_edges(ev.position().toPoint(), self.rect(), RESIZE_MARGIN_PX)
            self.setCursor(cursor_for_resize_edges(edges))
        return super().event(ev)

    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)
        if self._drag_unlocked:
            painter = QPainter(self)
            draw_resize_corner_grips(painter, self.rect(), self._tokens["accent_text"])
            painter.end()

    def _compute_current_size_ratios(self, include_height: bool = False) -> Tuple[float, float]:
        screen = self.screen()
        geo = screen.availableGeometry() if screen is not None else QRect(0, 0, 1920, 1080)
        rw = max(0.08, min(0.98, round(self.width() / float(max(1, geo.width())), 5)))
        if include_height:
            rh = max(0.03, min(0.95, round(self.height() / float(max(1, geo.height())), 5)))
        else:
            rh = float(self._size_h_ratio or 0.0)
        return rw, rh

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._drag_unlocked and event.button() == Qt.MouseButton.LeftButton:
            pos = event.position().toPoint()
            edges = detect_resize_edges(pos, self.rect(), RESIZE_MARGIN_PX)
            if edges:
                self._resizing_edges = edges
                self._dragging = False
                self._resize_start_global = event.globalPosition().toPoint()
                self._resize_start_geo = QRect(self.frameGeometry())
                self.setCursor(cursor_for_resize_edges(edges))
                event.accept()
                return
            self._resizing_edges = ""
            self._dragging = True
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._drag_unlocked and self._resizing_edges and (event.buttons() & Qt.MouseButton.LeftButton):
            cur = event.globalPosition().toPoint()
            dx = cur.x() - self._resize_start_global.x()
            dy = cur.y() - self._resize_start_global.y()
            g = QRect(self._resize_start_geo)
            screen = self.screen()
            avail = screen.availableGeometry() if screen is not None else QRect(0, 0, 1920, 1080)
            max_w = min(self._max_resize_w, avail.width() - 16)
            max_h = min(self._max_resize_h, avail.height() - 16)

            new_left, new_right = g.left(), g.right()
            new_top, new_bottom = g.top(), g.bottom()

            if "r" in self._resizing_edges:
                new_right = g.left() + max(self._min_resize_w, min(g.width() + dx, max_w)) - 1
            elif "l" in self._resizing_edges:
                w_clamped = max(self._min_resize_w, min(g.width() - dx, max_w))
                new_left = g.right() - w_clamped + 1

            resized_v = ("t" in self._resizing_edges) or ("b" in self._resizing_edges)
            if "b" in self._resizing_edges:
                new_bottom = g.top() + max(self._min_resize_h, min(g.height() + dy, max_h)) - 1
            elif "t" in self._resizing_edges:
                h_clamped = max(self._min_resize_h, min(g.height() - dy, max_h))
                new_top = g.bottom() - h_clamped + 1

            new_w = max(self._min_resize_w, new_right - new_left + 1)
            new_h = max(self._min_resize_h, new_bottom - new_top + 1) if resized_v else None
            self._apply_custom_size_px(new_w, new_h)
            self._shell_layout.activate()
            self._outer.activate()
            self.adjustSize()
            final_h = max(new_h, self.sizeHint().height()) if new_h is not None else self.sizeHint().height()
            self.resize(new_w, final_h)
            cx, cy = self._clamp_to_screen(new_left, new_top)
            self.move(cx, cy)
            event.accept()
            return

        if self._drag_unlocked and self._dragging and (event.buttons() & Qt.MouseButton.LeftButton):
            target = event.globalPosition().toPoint() - self._drag_offset
            drag_center = QPoint(target.x() + self.width() // 2, target.y() + self.height() // 2)
            screen = QGuiApplication.screenAt(drag_center) or self.screen()
            if screen is not None:
                siblings = self._snap_siblings_provider() if self._snap_siblings_provider else ()
                cx, cy = snap_window_position(
                    target.x(),
                    target.y(),
                    self.width(),
                    self.height(),
                    screen.availableGeometry(),
                    siblings,
                )
            else:
                cx, cy = self._clamp_to_screen(target.x(), target.y())
            self.move(cx, cy)
            event.accept()
            return

        if self._drag_unlocked and not (event.buttons() & Qt.MouseButton.LeftButton):
            edges = detect_resize_edges(event.position().toPoint(), self.rect(), RESIZE_MARGIN_PX)
            self.setCursor(cursor_for_resize_edges(edges))
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._drag_unlocked and self._resizing_edges and event.button() == Qt.MouseButton.LeftButton:
            edges = self._resizing_edges
            self._resizing_edges = ""
            resized_v = ("t" in edges) or ("b" in edges)
            rw, rh = self._compute_current_size_ratios(include_height=resized_v)
            self._size_w_ratio = rw
            self._size_h_ratio = rh if rh > 0.0 else None
            self.window_size_changed.emit(self._window_key, rw, rh)
            # Also save position because dragging left/top edge shifts top-left anchor!
            rx, ry = self._compute_current_ratios()
            self._pos_x_ratio = rx
            self._pos_y_ratio = ry
            self.position_changed.emit(rx, ry)
            self.window_position_changed.emit(self._window_key, rx, ry)
            self.setCursor(cursor_for_resize_edges(detect_resize_edges(event.position().toPoint(), self.rect(), RESIZE_MARGIN_PX)))
            event.accept()
            return

        if self._drag_unlocked and self._dragging and event.button() == Qt.MouseButton.LeftButton:
            self._dragging = False
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            rx, ry = self._compute_current_ratios()
            self._pos_x_ratio = rx
            self._pos_y_ratio = ry
            self.position_changed.emit(rx, ry)
            self.window_position_changed.emit(self._window_key, rx, ry)
            event.accept()
            return
        super().mouseReleaseEvent(event)


class WMPriceOverlayWindow(DraggableOverlayBase):
    """Independent draggable Warframe.market price comparison & top-5 listings window."""

    def __init__(
        self,
        *,
        click_through: bool = True,
        lang: str = "zh_CN",
        font_size_px: int = DEFAULT_OVERLAY_FONT_PX,
        pos_x_ratio: Optional[float] = None,
        pos_y_ratio: Optional[float] = None,
        width_ratio: Optional[float] = None,
        height_ratio: Optional[float] = None,
        theme_colors: Optional[Dict[str, str]] = None,
    ) -> None:
        super().__init__(
            window_key="wm",
            click_through=click_through,
            lang=lang,
            font_size_px=font_size_px,
            pos_x_ratio=pos_x_ratio,
            pos_y_ratio=pos_y_ratio,
            width_ratio=width_ratio,
            height_ratio=height_ratio,
            default_anchor=(0.56, 0.56),
            drag_banner_key="drag_banner_wm",
            theme_colors=theme_colors,
        )
        self._min_resize_w = 280
        self._max_resize_w = 960
        self._min_resize_h = 80
        self._last_report: Optional[WMMarketReport] = None
        self._last_weapon_display: Optional[str] = None
        self._is_drag_preview: bool = False
        self._build_wm_ui()
        self._apply_fonts()

    def _build_wm_ui(self) -> None:
        self._wm_panel = QFrame()
        self._wm_panel.setObjectName("WMPanel")
        self._wm_panel.setMinimumWidth(360)
        self._wm_panel.setMaximumWidth(520)
        wm_lay = QVBoxLayout(self._wm_panel)
        wm_lay.setContentsMargins(14, 10, 14, 10)
        wm_lay.setSpacing(4)

        wm_title_row = QHBoxLayout()
        wm_title_row.setContentsMargins(0, 0, 0, 0)
        wm_title_row.setSpacing(7)
        self._wm_spinner = WorkingSpinnerWidget(size_px=18)
        self._wm_spinner.hide()
        wm_title_row.addWidget(self._wm_spinner, alignment=Qt.AlignmentFlag.AlignVCenter)

        self._wm_title = QLabel("")
        self._wm_title.setWordWrap(True)
        wm_title_row.addWidget(self._wm_title, stretch=1)
        wm_lay.addLayout(wm_title_row)

        self._wm_body = QLabel("")
        self._wm_body.setWordWrap(True)
        wm_lay.addWidget(self._wm_body)

        self._wm_price = QLabel("")
        self._wm_price.setTextFormat(Qt.TextFormat.RichText)
        self._wm_price.setWordWrap(True)
        wm_lay.addWidget(self._wm_price)

        self._wm_listings = QLabel("")
        self._wm_listings.setWordWrap(True)
        self._wm_listings.hide()
        wm_lay.addWidget(self._wm_listings)

        self._wm_hint = QLabel("")
        self._wm_hint.setWordWrap(True)
        self._wm_hint.hide()
        wm_lay.addWidget(self._wm_hint)

        self._shell_layout.addWidget(self._wm_panel)
        self._wm_theme_mode = "normal"
        self._apply_wm_theme()

    def _apply_wm_theme(self, mode: Optional[str] = None) -> None:
        if mode is not None:
            self._wm_theme_mode = mode
        mode = getattr(self, "_wm_theme_mode", "normal")
        t = self._tokens
        is_brutal = bool(t["is_paper_brutal"])
        border_col = t["warning_text"] if mode == "warning" else t["border"]
        if is_brutal:
            border_css = (
                f"border: 2px solid {border_col}; border-right: 4px solid {border_col}; "
                f"border-bottom: 4px solid {border_col}; border-radius: 2px;"
            )
        else:
            border_css = f"border: 1.5px solid {border_col}; border-radius: 10px;"
        self._wm_panel.setStyleSheet(
            f"""
            QFrame#WMPanel {{
                background-color: {hex_to_rgba(t['bg_card'], 246)};
                {border_css}
            }}
            QLabel {{ color: {t['text']}; background: transparent; border: none; }}
            """
        )
        title_col = t["warning_text"] if mode == "warning" else t["accent_text"]
        self._wm_title.setStyleSheet(f"color: {title_col}; background: transparent; border: none;")
        self._wm_body.setStyleSheet(f"color: {t['text']}; background: transparent; border: none;")
        self._wm_price.setStyleSheet(f"color: {t['warning_text']}; background: transparent; border: none;")
        self._wm_listings.setStyleSheet(
            f"""
            QLabel {{
                color: {t['text']};
                background-color: {hex_to_rgba(t['bg_elevated'], 235)};
                border: 1px solid {t['border_card']};
                border-radius: {'2px' if is_brutal else '6px'};
                padding: 5px 8px;
            }}
            """
        )
        self._wm_hint.setStyleSheet(f"color: {t['text_muted']}; background: transparent; border: none;")
        self._wm_spinner.set_color(t["text"])

    def _apply_fonts(self) -> None:
        fam = _ui_font_family(self._lang)
        base_px = self._font_size_px
        note_px = max(9, base_px - 1)
        scale = base_px / float(DEFAULT_OVERLAY_FONT_PX)
        screen = get_target_screen() or self.screen()
        avail_w = screen.availableGeometry().width() if screen is not None else 1920
        cw, ch = self._resolved_custom_size_px()
        if cw is not None:
            pad_w = 14 if self._drag_unlocked else 0
            inner_w = max(self._min_resize_w - pad_w, cw - pad_w)
            self._wm_panel.setMinimumWidth(inner_w)
            self._wm_panel.setMaximumWidth(inner_w)
        else:
            max_w = max(320, min(int(round(520 * scale)), avail_w - 48))
            min_w = max(280, min(int(round(360 * scale)), max_w))
            self._wm_panel.setMinimumWidth(min_w)
            self._wm_panel.setMaximumWidth(max_w)
        self._wm_panel.setMinimumHeight(max(0, ch - (44 if self._drag_unlocked else 0)) if ch is not None else 0)
        self._wm_spinner.set_icon_size(max(16, base_px + 5))
        self._drag_banner.setFont(_make_px_font(fam, note_px, QFont.Weight.Bold))
        self._wm_title.setFont(_make_px_font(fam, base_px, QFont.Weight.Bold))
        self._wm_body.setFont(_make_px_font(fam, note_px))
        self._wm_price.setFont(_make_px_font(fam, note_px, QFont.Weight.DemiBold))
        self._wm_listings.setFont(_make_px_font("Consolas", max(9, base_px - 2)))
        self._wm_hint.setFont(_make_px_font(fam, max(8, base_px - 2)))

    def set_theme_colors(self, colors: Dict[str, str]) -> None:
        super().set_theme_colors(colors)
        self._apply_wm_theme()
        if self.isVisible() and self._wm_panel.isVisible():
            if self._is_drag_preview:
                self.show_drag_preview()
            elif self._last_report is not None:
                self.show_wm_report(self._last_report, weapon_display=self._last_weapon_display)

    def set_language(self, lang: str) -> None:
        if lang in SUPPORTED_LANGS:
            self._lang = lang
            self._drag_banner.setText(I18N.t(self._drag_banner_key, lang))
            self._apply_fonts()
            if self.isVisible() and self._last_report is not None:
                self.show_wm_report(self._last_report, weapon_display=self._last_weapon_display)

    def set_font_size(self, px: int) -> None:
        self._font_size_px = clamp_overlay_font_size(px)
        self._apply_fonts()
        if self.isVisible():
            self.apply_position()

    def _apply_custom_size_px(self, target_w: int, target_h: Optional[int] = None) -> None:
        pad_w = 14 if self._drag_unlocked else 0
        inner_w = max(260, int(target_w) - pad_w)
        self._wm_panel.setMinimumWidth(inner_w)
        self._wm_panel.setMaximumWidth(inner_w)
        if target_h is not None:
            banner_h = (self._drag_banner.sizeHint().height() + 20) if self._drag_unlocked else 0
            self._wm_panel.setMinimumHeight(max(60, int(target_h) - banner_h))

    def _on_size_reset(self) -> None:
        self._wm_panel.setMinimumHeight(0)
        self._apply_fonts()

    def clear_wm_panel(self) -> None:
        self._last_report = None
        self._is_drag_preview = False
        self._wm_spinner.stop()
        self._wm_spinner.hide()
        self._wm_panel.hide()
        self.hide()

    def show_drag_preview(self) -> None:
        """Display a realistic sample WM price card during Drag Mode without overwriting live data."""
        from src.wm_client import WMMatchingListing

        saved_rep = self._last_report
        saved_disp = self._last_weapon_display
        sample = WMMarketReport(
            weapon_name="托里德",
            weapon_slug="torid",
            weapon_class="rifle",
            min_price=650,
            median_price=820,
            sample_count=12,
            online_count=5,
            match_level="exact_3_neg",
            match_label_zh="精准匹配 3正+1负",
            match_label_en="Exact 3+1- Match",
            top_listings=[
                WMMatchingListing(
                    price=650,
                    seller_status="ingame",
                    is_online=True,
                    rerolls=18,
                    positives=["暴击几率", "暴击伤害", "多重射击"],
                    negatives=["变焦"],
                ),
                WMMatchingListing(
                    price=820,
                    seller_status="online",
                    is_online=True,
                    rerolls=42,
                    positives=["暴击几率", "暴击伤害", "多重射击"],
                    negatives=["冲击伤害"],
                ),
            ],
        )
        self.show_wm_report(sample, weapon_display="托里德" if self._lang in ("zh_CN", "zh_TW") else "Torid")
        self._last_report = saved_rep
        self._last_weapon_display = saved_disp
        self._is_drag_preview = True

    def clear_drag_preview(self) -> None:
        if self._is_drag_preview:
            self._is_drag_preview = False
            if self._last_report is not None:
                self.show_wm_report(self._last_report, weapon_display=self._last_weapon_display)
            else:
                self._wm_panel.hide()
                self.hide()

    def show_wm_loading(self, weapon_display: str) -> None:
        lang = self._lang
        self._apply_fonts()
        self._apply_wm_theme("normal")
        self._wm_title.setText(I18N.t("wm_loading_title", lang, weapon=weapon_display))
        self._wm_spinner.start()
        self._wm_body.setText(I18N.t("wm_loading_body", lang))
        self._wm_body.show()
        self._wm_price.hide()
        self._wm_listings.hide()
        self._wm_hint.hide()
        self._wm_panel.show()
        self.apply_position()
        self.force_topmost()

    def show_wm_report(self, report: WMMarketReport, weapon_display: Optional[str] = None) -> None:
        self._last_report = report
        self._last_weapon_display = weapon_display
        self._is_drag_preview = False
        self._wm_spinner.stop()
        self._wm_spinner.hide()
        lang = self._lang
        self._apply_fonts()
        self._apply_wm_theme("normal")
        synced = I18N.t("wm_synced_tag", lang) if report.saved_to_local else ""
        w_label = weapon_display or report.weapon_name
        self._wm_title.setText(
            I18N.t(
                "wm_title",
                lang,
                match=report.match_label(lang),
                weapon=w_label,
                samples=report.sample_count,
                online=report.online_count,
                synced=synced,
            )
        )

        # WM price overlay intentionally omits hot pos/neg stats (shown via 5s rotation on Riven card instead)
        self._wm_body.clear()
        self._wm_body.hide()

        plat_path = get_currency_icon_path("platinum")
        price_icon_sz = max(13, self._font_size_px + 1)
        plat_img_after = (
            f'&nbsp;<img src="{plat_path.as_uri()}" width="{price_icon_sz}" height="{price_icon_sz}" '
            f'style="vertical-align: middle;">'
            if plat_path.is_file()
            else ""
        )

        def _fmt_plat_html(prefix_zh: str, prefix_en: str, val: int) -> str:
            lbl = prefix_zh if lang in ("zh_CN", "zh_TW") else prefix_en
            return f"{html.escape(lbl)} {int(val)}{plat_img_after}"

        price_parts: List[str] = []
        if report.min_price is not None:
            price_parts.append(_fmt_plat_html("最低", "Min", report.min_price))
        if report.median_price is not None:
            price_parts.append(_fmt_plat_html("均价中位", "Med", report.median_price))
        if report.high_tier_median is not None and (
            report.median_price is None or report.high_tier_median > report.median_price * 1.2
        ):
            price_parts.append(_fmt_plat_html("高配中位", "High-Tier", report.high_tier_median))
        price_html = (
            " · ".join(price_parts)
            if price_parts
            else html.escape(I18N.t("wm_price_none", lang))
        )
        self._wm_price.setTextFormat(Qt.TextFormat.RichText)
        self._wm_price.setText(f"{html.escape(I18N.t('wm_price_prefix', lang))}: {price_html}")
        self._wm_price.show()

        ignored_notice = ""
        if report.ignored_unknown_stats:
            skipped_str = "、".join(I18N.stat_name(s, lang) for s in report.ignored_unknown_stats)
            ignored_notice = I18N.t("wm_ignored_unknown_stats", lang, stats=skipped_str)

        if report.top_listings:
            header_line = html.escape(I18N.t("wm_listings_header", lang, n=len(report.top_listings)))
            list_icon_sz = max(12, self._font_size_px)
            list_plat_img = (
                f'&nbsp;<img src="{plat_path.as_uri()}" width="{list_icon_sz}" height="{list_icon_sz}" '
                f'style="vertical-align: middle;">'
                if plat_path.is_file()
                else ""
            )
            rows: List[str] = []
            for lst in report.top_listings[:5]:
                raw_ln = lst.format_line(lang)
                # Strip trailing 'p' after leading price number and place Platinum icon right after price
                prefix_tok = f"{lst.price}p"
                if raw_ln.startswith(prefix_tok):
                    rest = html.escape(raw_ln[len(prefix_tok) :])
                    rows.append(f"• {lst.price}{list_plat_img}{rest}")
                else:
                    rows.append(f"• {html.escape(raw_ln)}")
            self._wm_listings.setTextFormat(Qt.TextFormat.RichText)
            self._wm_listings.setText("<br>".join([header_line] + rows))
            self._wm_listings.show()
        else:
            self._wm_listings.hide()

        # Omit verbose 'open in browser' tip; only display warning if unknown stats were skipped
        if ignored_notice:
            self._wm_hint.setText(ignored_notice)
            self._wm_hint.show()
        else:
            self._wm_hint.clear()
            self._wm_hint.hide()

        self._wm_panel.show()
        self.apply_position()
        self.force_topmost()

    def show_wm_notice(self, message: str, is_warning: bool = True, auto_hide_ms: int = 3500) -> None:
        self._wm_spinner.stop()
        self._wm_spinner.hide()
        lang = self._lang
        self._apply_fonts()
        self._apply_wm_theme("warning" if is_warning else "normal")
        self._wm_title.setText(f"{I18N.t('wm_notice_prefix', lang)}{message}")
        self._wm_body.hide()
        self._wm_price.hide()
        self._wm_listings.hide()
        self._wm_hint.hide()
        self._wm_panel.show()
        self.apply_position()
        self.force_topmost()
        if auto_hide_ms > 0:
            QTimer.singleShot(auto_hide_ms, self._hide_if_notice_only)

    def _hide_if_notice_only(self) -> None:
        if self._drag_unlocked:
            return
        if self._last_report is None and self.isVisible():
            self.hide()


class RerollSynergyPopupWindow(DraggableOverlayBase):
    """Independent draggable popup triggered in `reroll` mode on `3+1-`/`2+1-` + S-grade positive stat."""

    def __init__(
        self,
        *,
        click_through: bool = True,
        lang: str = "zh_CN",
        font_size_px: int = DEFAULT_OVERLAY_FONT_PX,
        pos_x_ratio: Optional[float] = None,
        pos_y_ratio: Optional[float] = None,
        width_ratio: Optional[float] = None,
        height_ratio: Optional[float] = None,
        theme_colors: Optional[Dict[str, str]] = None,
    ) -> None:
        super().__init__(
            window_key="synergy",
            click_through=click_through,
            lang=lang,
            font_size_px=font_size_px,
            pos_x_ratio=pos_x_ratio,
            pos_y_ratio=pos_y_ratio,
            width_ratio=width_ratio,
            height_ratio=height_ratio,
            default_anchor=(0.03, 0.08),
            drag_banner_key="drag_banner_synergy",
            theme_colors=theme_colors,
        )
        self._min_resize_w = 260
        self._max_resize_w = 880
        self._min_resize_h = 90
        self._last_alert: Optional[RerollSynergyAlert] = None
        self._is_drag_preview: bool = False
        self._build_synergy_ui()

    def _build_synergy_ui(self) -> None:
        self._card = QFrame()
        self._card.setObjectName("SynergyPopupCard")
        self._card.setMinimumWidth(320)
        self._card.setMaximumWidth(450)
        lay = QVBoxLayout(self._card)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(6)

        self._title_lbl = QLabel("")
        self._title_lbl.setWordWrap(True)
        lay.addWidget(self._title_lbl)

        self._meta_lbl = QLabel("")
        self._meta_lbl.setWordWrap(True)
        lay.addWidget(self._meta_lbl)

        self._s_header_lbl = QLabel("")
        lay.addWidget(self._s_header_lbl)

        self._s_stats_lbl = QLabel("")
        self._s_stats_lbl.setWordWrap(True)
        lay.addWidget(self._s_stats_lbl)

        self._tips_header_lbl = QLabel("")
        lay.addWidget(self._tips_header_lbl)

        self._tips_lbl = QLabel("")
        self._tips_lbl.setWordWrap(True)
        lay.addWidget(self._tips_lbl)

        self._shell_layout.addWidget(self._card)
        self._apply_synergy_theme()

    def _apply_synergy_theme(self) -> None:
        t = self._tokens
        is_brutal = bool(t["is_paper_brutal"])
        if is_brutal:
            border_css = (
                f"border: 2px solid {t['border']}; border-right: 4px solid {t['border']}; "
                f"border-bottom: 4px solid {t['border']}; border-radius: 2px;"
            )
        else:
            border_css = f"border: 2px solid {t['accent']}; border-radius: 12px;"
        self._card.setStyleSheet(
            f"""
            QFrame#SynergyPopupCard {{
                background-color: {hex_to_rgba(t['bg_card'], 246)};
                {border_css}
            }}
            QLabel {{ color: {t['text']}; background: transparent; border: none; }}
            """
        )
        self._title_lbl.setStyleSheet(f"color: {t['accent_text']}; background: transparent; border: none;")
        self._meta_lbl.setStyleSheet(
            f"""
            QLabel {{
                color: {t['accent_fg']};
                background-color: {t['accent']};
                border: none;
                border-radius: {'2px' if is_brutal else '6px'};
                padding: 2px 8px;
            }}
            """
        )
        self._s_header_lbl.setStyleSheet(f"color: {t['warning_text']}; background: transparent; border: none;")
        self._s_stats_lbl.setStyleSheet(
            f"""
            QLabel {{
                color: {t['warning_text']};
                background-color: {hex_to_rgba(t['bg_elevated'], 235)};
                border: 1px solid {t['warning_text']};
                border-radius: {'2px' if is_brutal else '7px'};
                padding: 5px 8px;
            }}
            """
        )
        self._tips_header_lbl.setStyleSheet(f"color: {t['info_text']}; background: transparent; border: none;")
        self._tips_lbl.setStyleSheet(f"color: {t['text']}; background: transparent; border: none;")

    def _apply_fonts(self) -> None:
        fam = _ui_font_family(self._lang)
        base_px = self._font_size_px
        note_px = max(9, base_px - 1)
        scale = base_px / float(DEFAULT_OVERLAY_FONT_PX)
        screen = get_target_screen() or self.screen()
        avail_w = screen.availableGeometry().width() if screen is not None else 1920
        cw, ch = self._resolved_custom_size_px()
        if cw is not None:
            pad_w = 14 if self._drag_unlocked else 0
            inner_w = max(self._min_resize_w - pad_w, cw - pad_w)
            self._card.setMinimumWidth(inner_w)
            self._card.setMaximumWidth(inner_w)
        else:
            max_w = max(300, min(int(round(450 * scale)), avail_w - 48))
            min_w = max(260, min(int(round(320 * scale)), max_w))
            self._card.setMinimumWidth(min_w)
            self._card.setMaximumWidth(max_w)
        self._card.setMinimumHeight(max(0, ch - (44 if self._drag_unlocked else 0)) if ch is not None else 0)
        self._drag_banner.setFont(_make_px_font(fam, note_px, QFont.Weight.Bold))
        self._title_lbl.setFont(_make_px_font(fam, base_px + 1, QFont.Weight.Bold))
        self._meta_lbl.setFont(_make_px_font(fam, note_px, QFont.Weight.Bold))
        self._s_header_lbl.setFont(_make_px_font(fam, note_px, QFont.Weight.Bold))
        self._s_stats_lbl.setFont(_make_px_font(fam, base_px, QFont.Weight.Bold))
        self._tips_header_lbl.setFont(_make_px_font(fam, note_px, QFont.Weight.Bold))
        self._tips_lbl.setFont(_make_px_font(fam, note_px))

    def set_theme_colors(self, colors: Dict[str, str]) -> None:
        super().set_theme_colors(colors)
        self._apply_synergy_theme()

    def set_language(self, lang: str) -> None:
        if lang in SUPPORTED_LANGS:
            self._lang = lang
            self._drag_banner.setText(I18N.t(self._drag_banner_key, lang))
            if self.isVisible() and self._last_alert is not None:
                self.show_alert(self._last_alert)

    def set_font_size(self, px: int) -> None:
        self._font_size_px = clamp_overlay_font_size(px)
        self._apply_fonts()
        if self.isVisible():
            self.apply_position()

    def show_alert(self, alert: RerollSynergyAlert) -> None:
        self._last_alert = alert
        self._is_drag_preview = False
        lang = self._lang
        self._apply_fonts()
        combo_txt = alert.combo_label_zh if lang in ("zh_CN", "zh_TW") else alert.combo_label_en
        tips = alert.synergy_tips_zh if lang in ("zh_CN", "zh_TW") else alert.synergy_tips_en

        self._title_lbl.setText(I18N.t("synergy_popup_title", lang))
        self._meta_lbl.setText(f"{alert.source_side_label} {alert.weapon_name} · {combo_txt}")
        self._s_header_lbl.setText(I18N.t("synergy_s_stats_header", lang))
        self._s_stats_lbl.setText("\n".join(f"★ {ln}" for ln in alert.s_grade_stats))
        self._tips_header_lbl.setText(I18N.t("synergy_tips_header", lang))
        self._tips_lbl.setText("\n".join(f"• {tp}" for tp in tips))

        self.apply_position()
        self.force_topmost()

    def _apply_custom_size_px(self, target_w: int, target_h: Optional[int] = None) -> None:
        pad_w = 14 if self._drag_unlocked else 0
        inner_w = max(240, int(target_w) - pad_w)
        self._card.setMinimumWidth(inner_w)
        self._card.setMaximumWidth(inner_w)
        if target_h is not None:
            banner_h = (self._drag_banner.sizeHint().height() + 20) if self._drag_unlocked else 0
            self._card.setMinimumHeight(max(70, int(target_h) - banner_h))

    def _on_size_reset(self) -> None:
        self._card.setMinimumHeight(0)
        self._apply_fonts()

    def clear_alert(self) -> None:
        self._last_alert = None
        self._is_drag_preview = False
        self.hide()

    def show_drag_preview(self) -> None:
        """Display a realistic sample reroll synergy alert during Drag Mode."""
        saved_alert = self._last_alert
        sample = RerollSynergyAlert(
            source_side_label="[新循环]" if self._lang in ("zh_CN", "zh_TW") else "[New Roll]",
            weapon_name="托里德" if self._lang in ("zh_CN", "zh_TW") else "Torid",
            combo_label_zh="三正一负",
            combo_label_en="3 Pos + 1 Neg",
            s_grade_stats=["+196.4% 暴击几率 (96%)", "+156.8% 暴击伤害 (95%)"],
            synergy_tips_zh=["暴击几率 + 暴击伤害：双暴核心熔接组合"],
            synergy_tips_en=["Crit Chance + Crit Damage: Core crit splice pair"],
        )
        self.show_alert(sample)
        self._last_alert = saved_alert
        self._is_drag_preview = True

    def clear_drag_preview(self) -> None:
        if self._is_drag_preview:
            self._is_drag_preview = False
            if self._last_alert is not None:
                self.show_alert(self._last_alert)
            else:
                self.hide()


class RelicRewardsOverlayWindow(DraggableOverlayBase):
    """Independent draggable Void Relic (开核桃) horizontal price strip floated ABOVE reward items.

    Displays ONLY compact Platinum & Ducat prices (with icons placed AFTER numbers,
    no 'P'/'D' suffixes and no blocking headers/item lists) directly above the
    1~4 reward selection cards so the player can pick rewards unobstructed.
    """

    def __init__(
        self,
        *,
        click_through: bool = True,
        lang: str = "zh_CN",
        font_size_px: int = DEFAULT_OVERLAY_FONT_PX,
        pos_x_ratio: Optional[float] = None,
        pos_y_ratio: Optional[float] = None,
        width_ratio: Optional[float] = None,
        height_ratio: Optional[float] = None,
        theme_colors: Optional[Dict[str, str]] = None,
    ) -> None:
        super().__init__(
            window_key="relic",
            click_through=click_through,
            lang=lang,
            font_size_px=font_size_px,
            pos_x_ratio=pos_x_ratio,
            pos_y_ratio=pos_y_ratio,
            width_ratio=width_ratio,
            height_ratio=height_ratio,
            default_anchor=(0.24, 0.14),
            drag_banner_key="drag_banner_relic",
            theme_colors=theme_colors,
        )
        self._min_resize_w = 240
        self._max_resize_w = 1860
        self._min_resize_h = 46
        self._max_resize_h = 260
        self._last_items: List[object] = []
        self._last_elapsed_ms: Optional[float] = None
        self._anchor_ratios: Optional[Tuple[float, float, float, float]] = None
        self._row_widgets: List[QFrame] = []
        self._last_full_4card_width: int = 0
        self._loading_spinner: Optional[WorkingSpinnerWidget] = None
        self._is_drag_preview: bool = False
        self._build_relic_ui()

    def _build_relic_ui(self) -> None:
        self._box = QFrame()
        self._box.setObjectName("RelicStrip")
        self._box.setStyleSheet(
            f"""
            QFrame#RelicStrip {{
                background: transparent;
                border: none;
            }}
            QLabel {{ color: {self._tokens['text']}; background: transparent; border: none; }}
            """
        )
        self._rows_container = QHBoxLayout(self._box)
        self._rows_container.setContentsMargins(0, 0, 0, 0)
        self._rows_container.setSpacing(12)
        self._shell_layout.addWidget(self._box)

    def _clear_rows(self) -> None:
        if self._loading_spinner is not None:
            self._loading_spinner.stop()
            self._loading_spinner = None
        self._row_widgets.clear()
        while self._rows_container.count():
            item = self._rows_container.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()

    def _apply_custom_size_px(self, target_w: int, target_h: Optional[int] = None) -> None:
        pad_w = 14 if self._drag_unlocked else 0
        inner_w = max(220, int(target_w) - pad_w)
        self._box.setMinimumWidth(inner_w)
        self._box.setMaximumWidth(inner_w)
        if target_h is not None:
            banner_h = (self._drag_banner.sizeHint().height() + 20) if self._drag_unlocked else 0
            card_h = max(34, int(target_h) - banner_h)
            for cw in self._row_widgets:
                cw.setMinimumHeight(card_h)

    def _on_size_reset(self) -> None:
        self._box.setMinimumWidth(0)
        self._box.setMaximumWidth(16777215)
        for cw in self._row_widgets:
            cw.setMinimumHeight(0)

    def show_relic_loading(
        self,
        anchor_ratios: Optional[Tuple[float, float, float, float]] = None,
        is_auto: bool = False,
    ) -> None:
        """Display animated Warframe working spinner immediately after capture while OCR runs."""
        if anchor_ratios is not None:
            self._anchor_ratios = anchor_ratios
        self._is_drag_preview = False
        self._clear_rows()
        lang = self._lang
        fam = _ui_font_family(lang)
        base_px = self._font_size_px
        t = self._tokens
        is_brutal = bool(t["is_paper_brutal"])
        bg_card = hex_to_rgba(t["bg_card"], 244)
        border = t["border"]

        self._box.setMinimumWidth(0)
        self._box.setMaximumWidth(520)
        card = QFrame()
        card.setObjectName("RelicLoadingCard")
        card.setStyleSheet(
            f"""
            QFrame#RelicLoadingCard {{
                background-color: {bg_card};
                border: {'2px' if is_brutal else '1.5px'} solid {border};
                border-radius: {'2px' if is_brutal else '9px'};
            }}
            """
        )
        lay = QHBoxLayout(card)
        lay.setContentsMargins(14, 8, 14, 8)
        lay.setSpacing(9)
        spinner = WorkingSpinnerWidget(size_px=max(18, base_px + 7), color_hex=t["text"])
        self._loading_spinner = spinner
        lay.addWidget(spinner)
        lbl = QLabel(I18N.t("f9_working_relic_auto" if is_auto else "f9_working_relic", lang))
        lbl.setFont(_make_px_font(fam, base_px, QFont.Weight.DemiBold))
        lbl.setStyleSheet(f"color: {t['text']}; background: transparent; border: none;")
        lay.addWidget(lbl)
        self._rows_container.addWidget(card)
        spinner.start()
        self.apply_position()
        self.force_topmost()

    @property
    def row_count(self) -> int:
        return len(self._row_widgets)

    def set_theme_colors(self, colors: Dict[str, str]) -> None:
        super().set_theme_colors(colors)
        self._box.setStyleSheet(
            f"""
            QFrame#RelicStrip {{
                background: transparent;
                border: none;
            }}
            QLabel {{ color: {self._tokens['text']}; background: transparent; border: none; }}
            """
        )
        if self.isVisible():
            if self._is_drag_preview:
                self.show_drag_preview()
            elif self._last_items is not None:
                self.show_relic_rewards(
                    self._last_items,
                    elapsed_ms=self._last_elapsed_ms,
                    anchor_ratios=self._anchor_ratios,
                )

    def set_language(self, lang: str) -> None:
        if lang in SUPPORTED_LANGS:
            self._lang = lang
            self._drag_banner.setText(I18N.t(self._drag_banner_key, lang))
            if self.isVisible() and self._last_items is not None:
                self.show_relic_rewards(
                    self._last_items,
                    elapsed_ms=self._last_elapsed_ms,
                    anchor_ratios=self._anchor_ratios,
                )

    def set_font_size(self, px: int) -> None:
        self._font_size_px = clamp_overlay_font_size(px)
        if self.isVisible():
            self.show_relic_rewards(
                self._last_items,
                elapsed_ms=self._last_elapsed_ms,
                anchor_ratios=self._anchor_ratios,
            )

    def clear_relic(self) -> None:
        self._is_drag_preview = False
        self._clear_rows()
        self.hide()

    def show_drag_preview(self) -> None:
        """Display a realistic 4-item Void Relic price strip during Drag Mode."""
        from src.relic_prices import RelicRewardMatch

        saved_items = list(self._last_items)
        saved_elapsed = self._last_elapsed_ms
        saved_anchor = self._anchor_ratios
        sample_items = [
            RelicRewardMatch(raw_text="Glaive Prime Blueprint", matched_zh="战刃 Prime 蓝图", matched_en="Glaive Prime Blueprint", plat_price=95, ducats=100, is_vaulted=True, recommend_rank=1),
            RelicRewardMatch(raw_text="Wisp Prime Chassis", matched_zh="Wisp Prime 机体", matched_en="Wisp Prime Chassis", plat_price=28, ducats=45, is_vaulted=False, recommend_rank=2),
            RelicRewardMatch(raw_text="Burston Prime Receiver", matched_zh="伯斯顿 Prime 枪机", matched_en="Burston Prime Receiver", plat_price=12, ducats=45, is_vaulted=False),
            RelicRewardMatch(raw_text="Forma Blueprint", matched_zh="Forma 蓝图", matched_en="Forma Blueprint", plat_price=None, ducats=0, is_forma=True),
        ]
        self.show_relic_rewards(sample_items)
        self._last_items = saved_items
        self._last_elapsed_ms = saved_elapsed
        self._anchor_ratios = saved_anchor
        self._is_drag_preview = True

    def clear_drag_preview(self) -> None:
        if self._is_drag_preview:
            self._is_drag_preview = False
            if self._last_items:
                self.show_relic_rewards(
                    self._last_items,
                    elapsed_ms=self._last_elapsed_ms,
                    anchor_ratios=self._anchor_ratios,
                )
            else:
                self._clear_rows()
                self.hide()

    def apply_position(self) -> None:
        """Align horizontally with the Void Relic ROI and float directly ABOVE the reward cards."""
        self._shell_layout.activate()
        self._outer.activate()
        self._shell_frame.adjustSize()
        self.adjustSize()
        hint = self.sizeHint()
        if hint.isValid():
            self.resize(hint)

        screen = get_target_screen() or self.screen()
        if screen is None:
            return

        # If user manually dragged & saved a custom position, respect it.
        # When <= 3 reward cards are detected, automatically center the narrower strip
        # around the saved 4-card horizontal center so it aligns over Warframe's centered cards!
        n_cards = len(self._row_widgets)
        if self._pos_x_ratio is not None and self._pos_y_ratio is not None:
            geo = screen.availableGeometry()
            saved_x = geo.left() + int(round(self._pos_x_ratio * geo.width()))
            y = geo.top() + int(round(self._pos_y_ratio * geo.height()))
            if not self._drag_unlocked and 1 <= n_cards <= 3:
                if self._last_full_4card_width > 0:
                    ref_4_w = self._last_full_4card_width
                else:
                    custom_w, _ = self._resolved_custom_size_px()
                    ref_4_w = custom_w if custom_w is not None else int(round(self.width() * (4.0 / n_cards)))
                saved_center_x = saved_x + ref_4_w // 2
                x = saved_center_x - self.width() // 2
            else:
                x = saved_x
            x, y = self._clamp_to_screen(x, y, screen=screen)
            self.move(x, y)
            return

        # Default: anchor directly ABOVE the calibrated `relic_rewards` ROI without blocking items!
        # Automatically scales width & horizontal centering for 1, 2, 3, or 4 recognized relics!
        if self._anchor_ratios is not None:
            geo = screen.geometry()
            rx, ry, rw, rh = self._anchor_ratios
            roi_x = geo.left() + int(round(rx * geo.width()))
            roi_y = geo.top() + int(round(ry * geo.height()))
            roi_w = max(240, int(round(rw * geo.width())))
            roi_h = max(40, int(round(rh * geo.height())))

            clamped_n = max(1, min(4, n_cards)) if n_cards > 0 else 1
            # Warframe keeps each reward card a fixed ~1/4 of the 4-slot ROI width whether N=1,2,3, or 4
            single_slot_w = roi_w / 4.0
            items_top = roi_y if roi_h >= single_slot_w * 0.65 else (roi_y + roi_h - int(round(single_slot_w * 1.05)))

            desired_w = int(round(single_slot_w * clamped_n)) if self._row_widgets else min(460, roi_w)
            target_w = max(self.sizeHint().width(), min(desired_w, roi_w, geo.width() - 24))
            if target_w != self.width():
                self.setFixedWidth(target_w)
                self.adjustSize()
                self.setMinimumWidth(0)
                self.setMaximumWidth(16777215)
                self.resize(target_w, self.sizeHint().height())

            # Align horizontally over the exact recognized relic columns (1, 2, 3, or 4 centered)
            col_ratios = [
                float(getattr(it, "column_center_x_ratio"))
                for it in self._last_items[:4]
                if getattr(it, "column_center_x_ratio", None) is not None
            ]
            if col_ratios:
                mid_ratio = (min(col_ratios) + max(col_ratios)) / 2.0
                if 1 <= n_cards <= 3 and abs(mid_ratio - 0.5) <= 0.08:
                    center_x = roi_x + roi_w // 2
                else:
                    center_x = roi_x + int(round(mid_ratio * roi_w))
            else:
                center_x = roi_x + roi_w // 2

            x = center_x - self.width() // 2
            y = items_top - self.height() - 10
            x, y = self._clamp_to_screen(x, y, screen=screen)
            self.move(x, y)
            return

        # Fallback without custom pos or ROI anchor: always center horizontally on screen!
        geo = screen.availableGeometry()
        x = geo.left() + (geo.width() - self.width()) // 2
        y = geo.top() + int(round(self._default_anchor[1] * geo.height()))
        x, y = self._clamp_to_screen(x, y, screen=screen)
        self.move(x, y)

    def show_relic_rewards(
        self,
        reward_items: Sequence[object],
        elapsed_ms: Optional[float] = None,
        anchor_ratios: Optional[Tuple[float, float, float, float]] = None,
    ) -> None:
        from src.relic_prices import RelicRewardMatch

        self._last_items = list(reward_items)
        self._last_elapsed_ms = elapsed_ms
        self._is_drag_preview = False
        if anchor_ratios is not None:
            self._anchor_ratios = anchor_ratios
        lang = self._lang
        fam = _ui_font_family(lang)
        base_px = self._font_size_px
        note_px = max(9, base_px - 1)
        icon_sz = max(15, base_px + 4)

        self._drag_banner.setFont(_make_px_font(fam, note_px, QFont.Weight.Bold))
        self._clear_rows()

        matches: List[RelicRewardMatch] = []
        for item in reward_items:
            if isinstance(item, RelicRewardMatch):
                matches.append(item)
            elif isinstance(item, str) and item.strip():
                matches.append(
                    RelicRewardMatch(
                        raw_text=item.strip(),
                        matched_zh=item.strip(),
                        matched_en=item.strip(),
                        plat_price=None,
                        ducats=0,
                    )
                )

        # Compute target strip width: honor user-resized custom width first, else calibrated ROI or screen baseline,
        # scaling proportionally (1/4, 2/4, 3/4, 4/4) so <=3 cards automatically shrink & center cleanly!
        screen = get_target_screen() or self.screen()
        target_strip_w: Optional[int] = None
        custom_w, custom_h = self._resolved_custom_size_px()
        avail_max_w = (screen.availableGeometry().width() - 24) if screen is not None else 1860
        if matches:
            n_cards = max(1, min(4, len(matches)))
            pad_w = 14 if self._drag_unlocked else 0
            if custom_w is not None:
                full_4_w = max(220, custom_w - pad_w)
            elif self._anchor_ratios is not None and screen is not None:
                full_4_w = max(240, int(round(self._anchor_ratios[2] * screen.geometry().width())))
            elif screen is not None:
                full_4_w = max(480, int(round(screen.availableGeometry().width() * 0.60)))
            else:
                full_4_w = 720
            eff_4_w = min(avail_max_w, max(130 * 4, full_4_w))
            self._last_full_4card_width = eff_4_w
            prop_w = int(round(eff_4_w * (n_cards / 4.0)))
            target_strip_w = max(130 * n_cards, min(prop_w, avail_max_w))

        if matches:
            self._box.setMinimumWidth(target_strip_w if target_strip_w else 0)
            self._box.setMaximumWidth(target_strip_w if target_strip_w else 16777215)

            # Determine effective Rank 1 (Gold) & Rank 2 (Silver) if caller did not pre-assign ranks
            top_matches = matches[:4]
            if any(m.recommend_rank > 0 for m in top_matches):
                eff_ranks = [m.recommend_rank for m in top_matches]
            else:
                eff_ranks = [0] * len(top_matches)
                valued_idxs = [
                    idx
                    for idx, m in enumerate(top_matches)
                    if not m.is_forma and ((m.plat_price is not None and m.plat_price > 0) or m.ducats > 0)
                ]
                if valued_idxs:
                    ranked = sorted(
                        valued_idxs,
                        key=lambda i: (
                            float(top_matches[i].plat_price or 0.0),
                            int(top_matches[i].ducats or 0),
                            -i,
                        ),
                        reverse=True,
                    )
                    eff_ranks[ranked[0]] = 1
                    if len(ranked) >= 2:
                        rem = ranked[1:]
                        r2 = rem[0]
                        if not any((top_matches[i].plat_price or 0.0) > 0 for i in rem):
                            r2 = max(rem, key=lambda i: (int(top_matches[i].ducats or 0), -i))
                        eff_ranks[r2] = 2

            try:
                from src.wishlist_store import WishlistStore
                _wl_store: Optional[Any] = WishlistStore.instance()
            except Exception:
                _wl_store = None

            for idx, m in enumerate(top_matches):
                rank = eff_ranks[idx]
                wl_hit = False
                if _wl_store is not None and not m.is_forma:
                    try:
                        wl_hit = (
                            _wl_store.match_missing_prime_part(
                                slug=str(getattr(m, "slug", "") or ""),
                                en_name=str(m.matched_en or ""),
                                zh_name=str(m.matched_zh or ""),
                            )
                            is not None
                        )
                    except Exception:
                        wl_hit = False

                card = QFrame()
                card.setObjectName("RelicRewardCard")
                card.setProperty("wishlist_hit", wl_hit)
                t = self._tokens
                is_light = bool(t["is_light"])
                is_brutal = bool(t["is_paper_brutal"])
                rad = "2px" if is_brutal else "9px"
                bg_card = hex_to_rgba(t["bg_card"], 244)

                def _card_css(bg: str, col: str, w: str = "2px", hard_w: str = "3px") -> str:
                    hard = f"border-right: {hard_w} solid {col}; border-bottom: {hard_w} solid {col};" if is_brutal else ""
                    return (
                        f"QFrame#RelicRewardCard {{ background-color: {bg}; "
                        f"border: {w} solid {col}; {hard} border-radius: {rad}; }}"
                    )

                if wl_hit:
                    if is_light:
                        card.setStyleSheet(_card_css("rgba(254, 243, 199, 248)", "#B45309", "2.5px"))
                    else:
                        card.setStyleSheet(_card_css("rgba(48, 36, 10, 242)", "#FFD700", "2.5px"))
                elif rank == 1:
                    card.setStyleSheet(_card_css(bg_card, "#D97706" if is_light else "#F5C542"))
                elif rank == 2:
                    card.setStyleSheet(_card_css(bg_card, "#64748B" if is_light else "#C0C8D4"))
                else:
                    card.setStyleSheet(
                        _card_css(
                            hex_to_rgba(t["bg_card"], 238),
                            t["border"] if is_brutal else "#334155",
                            "2px" if is_brutal else "1px",
                        )
                    )

                # Strict left-to-right horizontal layout (Wishlist badge takes top visual priority):
                c_lay = QHBoxLayout(card)
                c_lay.setContentsMargins(10, 6, 10, 6)
                c_lay.setSpacing(5)
                c_lay.addStretch(1)

                if wl_hit:
                    wl_badge = QLabel("★ 愿望单缺件" if lang in ("zh_CN", "zh_TW") else "★ WISHLIST")
                    wl_badge.setObjectName("RelicWishlistBadge")
                    wl_badge.setFont(_make_px_font(fam, max(9, base_px - 2), QFont.Weight.Bold))
                    wl_badge.setStyleSheet(
                        (
                            "QLabel#RelicWishlistBadge { background-color: #B45309; color: #FFFFFF; "
                            f"border: none; border-radius: {'2px' if is_brutal else '4px'}; padding: 1px 5px; }}"
                        )
                        if is_light
                        else (
                            "QLabel#RelicWishlistBadge { background-color: #FFD700; color: #1A1200; "
                            f"border: none; border-radius: {'2px' if is_brutal else '4px'}; padding: 1px 5px; }}"
                        )
                    )
                    c_lay.addWidget(wl_badge)
                elif rank in (1, 2):
                    c_lay.addWidget(make_relic_rank_icon_label(rank, icon_sz))

                # Slot 2: Platinum average price number + Platinum icon (no 'p'/'P' letter)
                if not m.is_forma and m.plat_price is not None and m.plat_price > 0:
                    plat_str = f"{m.plat_price:g}"
                    plat_color = t["warning_text"] if rank == 1 else t["text"]
                else:
                    plat_str = "-"
                    plat_color = t["text_muted"]
                plat_lbl = QLabel(plat_str)
                plat_lbl.setObjectName("RelicPlatLabel")
                plat_lbl.setFont(_make_px_font("Consolas", base_px + 1, QFont.Weight.Bold))
                plat_lbl.setStyleSheet(f"color: {plat_color}; background: transparent; border: none;")
                c_lay.addWidget(plat_lbl)
                plat_icon = make_currency_icon_label("platinum", icon_sz)
                plat_icon.setObjectName("RelicPlatIcon")
                c_lay.addWidget(plat_icon)

                # Slot 3: Thin divider | + Ducat value number + Ducat icon (no 'D' letter)
                sep = QLabel("|")
                sep.setObjectName("RelicDivider")
                sep.setFont(_make_px_font("Consolas", base_px, QFont.Weight.Normal))
                sep.setStyleSheet(f"color: {t['text_muted']}; background: transparent; border: none;")
                c_lay.addWidget(sep)

                if not m.is_forma and m.ducats > 0:
                    from src.relic_prices import should_convert_to_ducats

                    duc_str = f"{m.ducats}"
                    is_high_duc_ratio = should_convert_to_ducats(
                        m.ducats,
                        m.plat_price,
                        is_vaulted=bool(m.is_vaulted),
                        is_evergreen=bool(getattr(m, "is_evergreen_junk", False)),
                    )
                    duc_color = (
                        t["warning_text"] if is_high_duc_ratio else (t["accent_text"] if m.is_best_ducats else t["text"])
                    )
                else:
                    duc_str = "-"
                    duc_color = t["text_muted"]
                duc_lbl = QLabel(duc_str)
                duc_lbl.setObjectName("RelicDucatLabel")
                duc_lbl.setFont(_make_px_font("Consolas", base_px, QFont.Weight.Bold))
                duc_lbl.setStyleSheet(f"color: {duc_color}; background: transparent; border: none;")
                c_lay.addWidget(duc_lbl)
                duc_icon = make_currency_icon_label("ducats", icon_sz)
                duc_icon.setObjectName("RelicDucatIcon")
                c_lay.addWidget(duc_icon)

                # Slot 4: Vaulted closed chest icon (18x18 at default font, scales up cleanly with larger fonts)
                if not m.is_forma and m.is_vaulted:
                    c_lay.addWidget(make_vaulted_chest_label(max(18, base_px + 5)))

                c_lay.addStretch(1)
                if custom_h is not None:
                    banner_h = (self._drag_banner.sizeHint().height() + 20) if self._drag_unlocked else 0
                    card.setMinimumHeight(max(34, custom_h - banner_h))
                self._rows_container.addWidget(card, stretch=1)
                self._row_widgets.append(card)
        else:
            self._box.setMinimumWidth(0)
            self._box.setMaximumWidth(520)
            t = self._tokens
            empty_card = QFrame()
            empty_card.setStyleSheet(
                f"""
                QFrame {{
                    background-color: {hex_to_rgba(t['bg_card'], 242)};
                    border: 1.5px solid {t['warning_text']};
                    border-radius: {'2px' if t['is_paper_brutal'] else '9px'};
                }}
                """
            )
            e_lay = QHBoxLayout(empty_card)
            e_lay.setContentsMargins(12, 7, 12, 7)
            empty_lbl = QLabel(I18N.t("relic_empty", lang))
            empty_lbl.setFont(_make_px_font(fam, note_px, QFont.Weight.DemiBold))
            empty_lbl.setStyleSheet(f"color: {t['warning_text']}; background: transparent; border: none;")
            e_lay.addWidget(empty_lbl)
            self._rows_container.addWidget(empty_card)

        self.apply_position()
        self.force_topmost()


class WhisperPopupWindow(QWidget):
    """Non-focus-stealing topmost floating popup for Warframe whispers, trade translation,
    public WM anti-tamper price checks, and squad/dojo notifications.

    Anchored cleanly at the bottom-right corner above the taskbar with 1-click copy buttons
    for `/w <Player>` and `/invite <Player>` (hidden for pure-info Squad Join notifications),
    auto-dismissing after 10s (paused on hover).
    """

    dismissed = pyqtSignal(object)

    def __init__(
        self,
        *,
        lang: str = "zh_CN",
        font_size_px: int = DEFAULT_OVERLAY_FONT_PX,
        theme_colors: Optional[Dict[str, str]] = None,
        auto_hide_ms: int = 10000,
        managed: bool = False,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._lang = lang if lang in SUPPORTED_LANGS else "zh_CN"
        self._font_size_px = clamp_overlay_font_size(font_size_px)
        self._theme_colors = resolve_theme_colors(DEFAULT_THEME_PRESET, theme_colors)
        self._tokens = resolve_safe_theme_tokens_from_colors(self._theme_colors)
        self._auto_hide_ms = max(2000, int(auto_hide_ms))
        self._managed: bool = bool(managed)
        self._mode: str = "whisper"  # "whisper" | "invite_received" | "player_joined" | "dojo_joined" | "arbitration_fav" | "worldstate" | "market_alert" | "wishlist" | "info" | "system" | "warning" | "error"
        self._current_player: str = ""
        self._current_time_str: str = ""
        self._custom_badge: str = ""
        self._custom_detail: str = ""
        self._custom_actions: List[Tuple[str, Callable[[], None]]] = []
        self._active_duration_ms: Optional[int] = None
        self._raw_message: str = ""
        self._parsed_trade: Optional[object] = None
        self._price_check: Optional[object] = None
        self._slang_notes: List[Tuple[str, str]] = []
        self._verify_request_id: int = 0
        self._hovered: bool = False

        self.setWindowTitle("RivenLensWhisper")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)

        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self._on_auto_hide_timeout)

        self._copy_reset_timer = QTimer(self)
        self._copy_reset_timer.setSingleShot(True)
        self._copy_reset_timer.timeout.connect(self._refresh_labels)

        self._build_ui()
        self._apply_theme()

    @property
    def current_player(self) -> str:
        return self._current_player

    @property
    def current_mode(self) -> str:
        return self._mode

    @property
    def current_price_check(self) -> Optional[object]:
        return self._price_check

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(6, 6, 6, 6)
        self._card = QFrame()
        self._card.setObjectName("WhisperPopupCard")
        lay = QVBoxLayout(self._card)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(6)

        hdr = QHBoxLayout()
        hdr.setSpacing(8)
        self._badge_lbl = QLabel("")
        self._badge_lbl.setObjectName("WhisperBadge")
        hdr.addWidget(self._badge_lbl)

        self._time_lbl = QLabel("")
        self._time_lbl.setObjectName("WhisperTime")
        hdr.addWidget(self._time_lbl)
        hdr.addStretch(1)

        self._btn_close = QPushButton("✕")
        self._btn_close.setObjectName("WhisperCloseBtn")
        self._btn_close.setFixedSize(22, 22)
        self._btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_close.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_close.clicked.connect(self.dismiss)
        hdr.addWidget(self._btn_close)
        lay.addLayout(hdr)

        self._player_lbl = QLabel("")
        self._player_lbl.setObjectName("WhisperPlayer")
        self._player_lbl.setWordWrap(True)
        lay.addWidget(self._player_lbl)

        # Structured WM trade box (ZH official name, EN original name, direction & platinum)
        self._trade_box = QFrame()
        self._trade_box.setObjectName("WhisperTradeBox")
        t_lay = QVBoxLayout(self._trade_box)
        t_lay.setContentsMargins(9, 6, 9, 6)
        t_lay.setSpacing(3)

        t_top = QHBoxLayout()
        t_top.setSpacing(8)
        self._trade_item_zh_lbl = QLabel("")
        self._trade_item_zh_lbl.setObjectName("WhisperTradeItemZh")
        self._trade_item_zh_lbl.setWordWrap(True)
        t_top.addWidget(self._trade_item_zh_lbl, stretch=1)

        self._trade_price_lbl = QLabel("")
        self._trade_price_lbl.setObjectName("WhisperTradePrice")
        t_top.addWidget(self._trade_price_lbl)
        t_lay.addLayout(t_top)

        self._trade_item_en_lbl = QLabel("")
        self._trade_item_en_lbl.setObjectName("WhisperTradeItemEn")
        self._trade_item_en_lbl.setWordWrap(True)
        t_lay.addWidget(self._trade_item_en_lbl)

        self._trade_box.hide()
        lay.addWidget(self._trade_box)

        # Public WM anti-tamper price verification banner + optional multi-rank reference
        self._price_check_lbl = QLabel("")
        self._price_check_lbl.setObjectName("WhisperPriceCheck")
        self._price_check_lbl.setWordWrap(True)
        self._price_check_lbl.hide()
        lay.addWidget(self._price_check_lbl)

        self._rank_ref_lbl = QLabel("")
        self._rank_ref_lbl.setObjectName("WhisperRankRef")
        self._rank_ref_lbl.setWordWrap(True)
        self._rank_ref_lbl.hide()
        lay.addWidget(self._rank_ref_lbl)

        # Raw non-template message / local slang translation line
        self._msg_lbl = QLabel("")
        self._msg_lbl.setObjectName("WhisperMessage")
        self._msg_lbl.setWordWrap(True)
        self._msg_lbl.hide()
        lay.addWidget(self._msg_lbl)

        self._slang_lbl = QLabel("")
        self._slang_lbl.setObjectName("WhisperSlang")
        self._slang_lbl.setWordWrap(True)
        self._slang_lbl.hide()
        lay.addWidget(self._slang_lbl)

        self._hint_lbl = QLabel("")
        self._hint_lbl.setObjectName("WhisperHint")
        self._hint_lbl.setWordWrap(True)
        lay.addWidget(self._hint_lbl)

        self._action_row = QWidget()
        self._action_row.setStyleSheet("background: transparent; border: none;")
        btn_row = QHBoxLayout(self._action_row)
        btn_row.setContentsMargins(0, 0, 0, 0)
        btn_row.setSpacing(6)
        self._btn_copy_w = QPushButton("")
        self._btn_copy_w.setObjectName("WhisperActionBtn")
        self._btn_copy_w.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_copy_w.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_copy_w.clicked.connect(self._copy_whisper_cmd)
        btn_row.addWidget(self._btn_copy_w, stretch=1)

        self._btn_copy_inv = QPushButton("")
        self._btn_copy_inv.setObjectName("WhisperActionBtn")
        self._btn_copy_inv.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_copy_inv.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_copy_inv.clicked.connect(self._copy_invite_cmd)
        btn_row.addWidget(self._btn_copy_inv, stretch=1)
        lay.addWidget(self._action_row)

        # Quick English trade reply buttons (clipboard-only, zero simulated input)
        self._quick_reply_row = QWidget()
        self._quick_reply_row.setStyleSheet("background: transparent; border: none;")
        qr_row = QHBoxLayout(self._quick_reply_row)
        qr_row.setContentsMargins(0, 0, 0, 0)
        qr_row.setSpacing(5)

        self._btn_qr_busy = QPushButton("")
        self._btn_qr_busy.setObjectName("WhisperActionBtn")
        self._btn_qr_busy.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_qr_busy.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_qr_busy.clicked.connect(
            lambda: self._copy_quick_reply("in mission, 2 min pls", self._btn_qr_busy)
        )
        qr_row.addWidget(self._btn_qr_busy, stretch=1)

        self._btn_qr_inv = QPushButton("")
        self._btn_qr_inv.setObjectName("WhisperActionBtn")
        self._btn_qr_inv.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_qr_inv.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_qr_inv.clicked.connect(
            lambda: self._copy_quick_reply("invited, dojo", self._btn_qr_inv)
        )
        qr_row.addWidget(self._btn_qr_inv, stretch=1)

        self._btn_qr_ty = QPushButton("")
        self._btn_qr_ty.setObjectName("WhisperActionBtn")
        self._btn_qr_ty.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_qr_ty.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_qr_ty.clicked.connect(
            lambda: self._copy_quick_reply("ty, have a great day!", self._btn_qr_ty)
        )
        qr_row.addWidget(self._btn_qr_ty, stretch=1)
        lay.addWidget(self._quick_reply_row)

        # Optional lightweight action bar for general notifications (auto-hidden when empty)
        self._custom_action_row = QWidget(self._card)
        self._custom_action_row.setStyleSheet("background: transparent; border: none;")
        self._custom_action_lay = QHBoxLayout(self._custom_action_row)
        self._custom_action_lay.setContentsMargins(0, 2, 0, 0)
        self._custom_action_lay.setSpacing(6)
        self._custom_action_btns: List[QPushButton] = []
        self._custom_action_row.hide()
        lay.addWidget(self._custom_action_row)

        outer.addWidget(self._card)

    def _apply_theme(self) -> None:
        t = self._tokens
        is_light = bool(t["is_light"])
        is_brutal = bool(t["is_paper_brutal"])
        bg = hex_to_rgba(t["bg_card"], 246)
        border = t["border"]
        accent = t["accent"]
        text = t["text"]
        fam = _ui_font_family(self._lang)
        base_px = self._font_size_px
        meta_px = max(10, base_px - 1)
        small_px = max(9, base_px - 2)
        scale = base_px / float(DEFAULT_OVERLAY_FONT_PX)
        min_w = max(300, int(round(340 * scale)))
        max_w = max(min_w + 50, int(round(440 * scale)))
        self._card.setMinimumWidth(min_w)
        self._card.setMaximumWidth(max_w)

        is_tamper = bool(
            self._price_check is not None
            and getattr(self._price_check, "status", "") == "mismatch"
        )
        sem_fg = "#FFFFFF" if is_light else "#181818"
        violet = "#6D28D9" if is_light else "#A78BFA"
        if is_tamper or self._mode in ("warning", "error"):
            badge_bg, badge_fg, card_border = t["danger_text"], sem_fg, t["danger_text"]
        elif self._mode in ("invite_received", "player_joined", "dojo_joined", "info", "system"):
            badge_bg, badge_fg, card_border = t["info_text"], sem_fg, t["info_text"]
        elif self._mode == "arbitration_fav":
            badge_bg, badge_fg, card_border = t["success_text"], sem_fg, t["success_text"]
        elif self._mode == "worldstate":
            badge_bg, badge_fg, card_border = violet, sem_fg, violet
        elif self._mode in ("market_alert", "wishlist"):
            badge_bg, badge_fg, card_border = t["warning_text"], sem_fg, t["warning_text"]
        else:
            badge_bg, badge_fg = accent, t["accent_fg"]
            card_border = border if is_brutal else accent

        if is_brutal:
            card_border_css = (
                f"border: 2px solid {card_border}; border-right: 4px solid {border}; "
                f"border-bottom: 4px solid {border}; border-radius: 2px;"
            )
        else:
            card_border_css = f"border: 1.5px solid {card_border}; border-radius: 12px;"
        box_rad = "2px" if is_brutal else "8px"
        small_rad = "2px" if is_brutal else "6px"

        muted_time = t["text_muted"]
        hint_color = t["text_muted"]
        btn_fill = hex_to_rgba(t["bg_elevated"], 235)
        btn_border = t["border_card"]
        btn_pressed = t["border_card"]
        close_hover = text
        slang_fg = t["info_text"]

        self._card.setStyleSheet(
            f"""
            QLabel {{ border: none; }}
            QFrame#WhisperPopupCard {{
                background-color: {bg};
                {card_border_css}
            }}
            QLabel#WhisperBadge {{
                background-color: {badge_bg};
                color: {badge_fg};
                border-radius: 10px;
                padding: 2px 9px;
                font-weight: bold;
            }}
            QLabel#WhisperTime {{
                color: {muted_time};
                background: transparent;
            }}
            QLabel#WhisperPlayer {{
                color: {text};
                background: transparent;
            }}
            QFrame#WhisperTradeBox {{
                background-color: {btn_fill};
                border: 1px solid {btn_border};
                border-radius: {box_rad};
            }}
            QLabel#WhisperTradeItemZh {{
                color: {text};
                background: transparent;
            }}
            QLabel#WhisperTradeItemEn {{
                color: {muted_time};
                background: transparent;
            }}
            QLabel#WhisperTradePrice {{
                color: {t['accent_text']};
                background: transparent;
            }}
            QLabel#WhisperRankRef {{
                color: {hint_color};
                background: transparent;
                padding-left: 2px;
            }}
            QLabel#WhisperMessage {{
                color: {text};
                background-color: {btn_fill};
                border-radius: 6px;
                padding: 4px 8px;
            }}
            QLabel#WhisperSlang {{
                color: {slang_fg};
                background-color: {hex_to_rgba(slang_fg, 24)};
                border: 1px solid {hex_to_rgba(slang_fg, 135)};
                border-radius: {small_rad};
                padding: 3px 8px;
            }}
            QLabel#WhisperHint {{
                color: {hint_color};
                background: transparent;
            }}
            QPushButton#WhisperActionBtn {{
                background-color: {btn_fill};
                color: {text};
                border: 1px solid {btn_border};
                border-radius: {small_rad};
                padding: 4px 10px;
                font-weight: 600;
                outline: none;
            }}
            QPushButton#WhisperActionBtn:hover {{
                background-color: {accent};
                border-color: {border};
                color: {t['accent_fg']};
            }}
            QPushButton#WhisperActionBtn:pressed {{
                background-color: {btn_pressed};
            }}
            QPushButton#WhisperCloseBtn {{
                background: transparent;
                color: {muted_time};
                border: none;
                border-radius: 6px;
                font-weight: bold;
                outline: none;
            }}
            QPushButton#WhisperCloseBtn:hover {{
                color: {close_hover};
                background-color: {btn_fill};
            }}
            """
        )
        self._badge_lbl.setFont(_make_px_font(fam, meta_px, QFont.Weight.Bold))
        self._time_lbl.setFont(_make_px_font("Consolas", meta_px))
        self._player_lbl.setFont(_make_px_font(fam, base_px + 2, QFont.Weight.Bold))
        self._trade_item_zh_lbl.setFont(_make_px_font(fam, base_px + 1, QFont.Weight.Bold))
        self._trade_price_lbl.setFont(_make_px_font("Consolas", base_px + 2, QFont.Weight.Bold))
        self._trade_item_en_lbl.setFont(_make_px_font(fam, small_px))
        self._price_check_lbl.setFont(_make_px_font(fam, meta_px, QFont.Weight.Bold))
        self._rank_ref_lbl.setFont(_make_px_font(fam, small_px))
        self._msg_lbl.setFont(_make_px_font(fam, meta_px))
        self._slang_lbl.setFont(_make_px_font(fam, small_px, QFont.Weight.DemiBold))
        self._hint_lbl.setFont(_make_px_font(fam, meta_px))
        self._btn_copy_w.setFont(_make_px_font(fam, meta_px, QFont.Weight.DemiBold))
        self._btn_copy_inv.setFont(_make_px_font(fam, meta_px, QFont.Weight.DemiBold))
        for qb in (self._btn_qr_busy, self._btn_qr_inv, self._btn_qr_ty):
            qb.setFont(_make_px_font(fam, small_px, QFont.Weight.DemiBold))
        for cb_btn in self._custom_action_btns:
            cb_btn.setFont(_make_px_font(fam, meta_px, QFont.Weight.DemiBold))
        self._apply_price_check_style()

    def _apply_price_check_style(self) -> None:
        if self._price_check is None:
            return
        st = str(getattr(self._price_check, "status", "") or "")
        t = self._tokens
        is_light = bool(t["is_light"])
        rad = "2px" if t["is_paper_brutal"] else "7px"
        if st == "mismatch":
            fg, fill, bd, bw, pad = t["danger_text"], hex_to_rgba(t["danger_text"], 26 if is_light else 48), t["danger_text"], "1.5px", "5px 8px"
        elif st in ("match", "favorable"):
            fg, fill, bd, bw, pad = t["success_text"], hex_to_rgba(t["success_text"], 24 if is_light else 44), t["success_text"], "1.2px", "4px 8px"
        else:
            fg, fill, bd, bw, pad = t["text"], hex_to_rgba(t["bg_elevated"], 235), t["border_card"], "1px", "4px 8px"
        self._price_check_lbl.setStyleSheet(
            f"""
            QLabel#WhisperPriceCheck {{
                color: {fg};
                background-color: {fill};
                border: {bw} solid {bd};
                border-radius: {rad};
                padding: {pad};
            }}
            """
        )

    def _refresh_labels(self) -> None:
        is_zh = self._lang in ("zh_CN", "zh_TW")
        self._time_lbl.setText(self._current_time_str)
        self._player_lbl.setText(self._current_player or "-")
        self._btn_copy_w.setText("📋 复制 /w 玩家" if is_zh else "📋 Copy /w")
        self._btn_copy_inv.setText("📨 复制邀请" if is_zh else "📨 Copy /invite")
        self._btn_qr_busy.setText("⏳ 副本稍等" if is_zh else "⏳ In mission")
        self._btn_qr_busy.setToolTip("/w <player> in mission, 2 min pls")
        self._btn_qr_inv.setText("⛩ 已邀道场" if is_zh else "⛩ Invited")
        self._btn_qr_inv.setToolTip("/w <player> invited, dojo")
        self._btn_qr_ty.setText("🙏 谢谢交易" if is_zh else "🙏 Ty gl")
        self._btn_qr_ty.setToolTip("/w <player> ty, have a great day!")

        # 1. Non-whisper notification modes (Squad / Dojo / Arbitration / Worldstate / Market / Wishlist / Info)
        if self._mode != "whisper":
            self._quick_reply_row.hide()
            self._trade_box.hide()
            self._price_check_lbl.hide()
            self._rank_ref_lbl.hide()
            self._msg_lbl.hide()
            self._slang_lbl.hide()
            if self._mode == "invite_received":
                self._badge_lbl.setText("🤝 收到组队邀请" if is_zh else "🤝 Squad Invite")
                self._hint_lbl.setText(
                    "玩家向你发送了组队邀请，请注意游戏内接受："
                    if is_zh
                    else "This player invited you to a squad."
                )
                self._action_row.show()
                self._btn_copy_w.show()
                self._btn_copy_inv.show()
                self._custom_action_row.hide()
                self._hint_lbl.show()
            elif self._mode == "dojo_joined":
                self._badge_lbl.setText("⛩ 访客进入道场" if is_zh else "⛩ Visitor in Dojo")
                self._hint_lbl.setText(
                    "玩家已进入你的道场，可以发起交易："
                    if is_zh
                    else "Player entered your Dojo and is ready to trade."
                )
                self._action_row.show()
                self._btn_copy_w.show()
                self._btn_copy_inv.show()
                self._custom_action_row.hide()
                self._hint_lbl.show()
            elif self._mode == "player_joined":
                # Pure informational Squad Join toast — no copy buttons or copy interaction
                self._badge_lbl.setText("👥 玩家加入小队" if is_zh else "👥 Joined Squad")
                self._hint_lbl.setText(
                    "玩家已加入你的当前小队。"
                    if is_zh
                    else "Player joined your current squad."
                )
                self._action_row.hide()
                self._btn_copy_w.hide()
                self._btn_copy_inv.hide()
                self._custom_action_row.hide()
                self._hint_lbl.show()
            else:
                default_badges = {
                    "arbitration_fav": ("★ 喜爱仲裁提醒", "★ Favorite Arbitration"),
                    "worldstate": ("🌐 世界状态提醒", "🌐 Worldstate Alert"),
                    "market_alert": ("🔔 盯盘到价提醒", "🔔 Market Price Alert"),
                    "wishlist": ("♡ 愿望单提醒", "♡ Wishlist Alert"),
                    "warning": ("⚠ 提示", "⚠ Notice"),
                    "error": ("⚠ 异常提醒", "⚠ Alert"),
                    "info": ("ℹ 系统提示", "ℹ Notification"),
                    "system": ("ℹ 系统提示", "ℹ Notification"),
                }
                zh_def, en_def = default_badges.get(self._mode, ("ℹ 系统提示", "ℹ Notification"))
                badge_txt = self._custom_badge or (zh_def if is_zh else en_def)
                detail_txt = self._custom_detail or ""
                self._badge_lbl.setText(badge_txt)
                self._hint_lbl.setText(detail_txt)
                self._hint_lbl.setVisible(bool(detail_txt))
                self._action_row.hide()
                self._btn_copy_w.hide()
                self._btn_copy_inv.hide()
                self._custom_action_row.setVisible(bool(self._custom_action_btns))
            return

        # 2. Trade / Whisper mode
        self._custom_action_row.hide()
        self._action_row.show()
        self._btn_copy_w.show()
        self._btn_copy_inv.show()
        self._quick_reply_row.show()
        trade = self._parsed_trade
        if trade is not None:
            direction = str(getattr(trade, "direction", "buy"))
            if direction == "buy":
                self._badge_lbl.setText("💰 买家求购 (WTB)" if is_zh else "💰 Buyer (WTB)")
            else:
                self._badge_lbl.setText("🛒 卖家出售 (WTS)" if is_zh else "🛒 Seller (WTS)")

            zh_name = str(getattr(trade, "item_name_zh", "") or "").strip()
            en_name = str(getattr(trade, "item_name_en", "") or "").strip()
            req_rank = getattr(trade, "requested_rank", None)
            req_sub = str(getattr(trade, "requested_subtype", "") or "").strip()
            qty = int(getattr(trade, "quantity", 1) or 1)
            offer = int(getattr(trade, "offer_platinum", 0) or 0)

            tags: List[str] = []
            if req_rank is not None:
                tags.append(f"R{req_rank}")
            if req_sub:
                tags.append(req_sub.capitalize())
            if qty > 1:
                tags.append(f"×{qty}")
            tag_suffix = f"  [{' · '.join(tags)}]" if tags else ""

            primary_name = (zh_name or en_name) if is_zh else (en_name or zh_name)
            self._trade_item_zh_lbl.setText(f"{primary_name}{tag_suffix}")
            self._trade_price_lbl.setText(f"{offer}p")
            if zh_name and en_name and zh_name.lower() != en_name.lower():
                secondary_name = en_name if is_zh else zh_name
                self._trade_item_en_lbl.setText(secondary_name)
                self._trade_item_en_lbl.show()
            else:
                self._trade_item_en_lbl.hide()
            self._trade_box.show()
            self._msg_lbl.hide()
            self._hint_lbl.hide()
        else:
            self._badge_lbl.setText("💬 收到私聊" if is_zh else "💬 Incoming Whisper")
            self._trade_box.hide()
            if self._raw_message:
                self._msg_lbl.setText(self._raw_message[:220])
                self._msg_lbl.show()
                self._hint_lbl.hide()
            else:
                self._msg_lbl.hide()
                self._hint_lbl.setText(
                    "玩家向你发起了游戏内私聊，点击下方快捷复制指令："
                    if is_zh
                    else "A player opened a private chat with you. Quick-copy commands:"
                )
                self._hint_lbl.show()

        # Price verification banner
        if self._price_check is not None:
            summary = (
                str(getattr(self._price_check, "summary_zh", "") or "")
                if is_zh
                else str(getattr(self._price_check, "summary_en", "") or "")
            )
            if summary:
                self._price_check_lbl.setText(summary)
                self._apply_price_check_style()
                self._price_check_lbl.show()
            else:
                self._price_check_lbl.hide()
            rref = (
                str(getattr(self._price_check, "rank_reference_zh", "") or "")
                if is_zh
                else str(getattr(self._price_check, "rank_reference_en", "") or "")
            )
            if rref:
                self._rank_ref_lbl.setText(rref)
                self._rank_ref_lbl.show()
            else:
                self._rank_ref_lbl.hide()
        else:
            self._price_check_lbl.hide()
            self._rank_ref_lbl.hide()

        # High-frequency trade slang notes
        if self._slang_notes:
            parts = [f"{tok} → {zh}" for tok, zh in self._slang_notes[:5]]
            prefix = "🔤 译注：" if is_zh else "🔤 Notes: "
            self._slang_lbl.setText(prefix + " · ".join(parts))
            self._slang_lbl.show()
        else:
            self._slang_lbl.hide()

    def set_theme_colors(self, colors: Dict[str, str]) -> None:
        self._theme_colors = resolve_theme_colors("custom", colors)
        self._tokens = resolve_safe_theme_tokens_from_colors(self._theme_colors)
        self._apply_theme()

    def set_font_size(self, px: int) -> None:
        self._font_size_px = clamp_overlay_font_size(px)
        self._apply_theme()
        if self.isVisible():
            self.adjustSize()
            if not self._managed:
                self._position_bottom_right()

    def set_language(self, lang: str) -> None:
        if lang in SUPPORTED_LANGS:
            self._lang = lang
            self._apply_theme()
            self._refresh_labels()
            if self.isVisible():
                self.adjustSize()
                if not self._managed:
                    self._position_bottom_right()

    def _present_popup(self) -> None:
        self._apply_theme()
        self._refresh_labels()
        self.adjustSize()
        if not self._managed:
            self._position_bottom_right()
        self.show()
        self.raise_()
        if sys.platform == "win32":
            try:
                user32 = ctypes.windll.user32
                hwnd = ctypes.c_void_p(int(self.winId()))
                user32.SetWindowPos(hwnd, ctypes.c_void_p(-1), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010 | 0x0040)
            except Exception:
                pass
        elif sys.platform == "darwin":
            try:
                from src.macos_support import apply_macos_overlay_window_style

                apply_macos_overlay_window_style(int(self.winId()), click_through=False)
            except Exception:
                pass
        if not self._hovered:
            # Give slightly longer visibility when a tamper warning is displayed
            is_tamper = bool(
                self._price_check is not None
                and getattr(self._price_check, "status", "") == "mismatch"
            )
            base_dur = self._active_duration_ms if self._active_duration_ms is not None else self._auto_hide_ms
            dur = max(base_dur, 15000) if is_tamper else max(2000, int(base_dur))
            self._hide_timer.start(dur)

    def _rebuild_custom_actions(self, actions: Sequence[Tuple[str, Callable[[], None]]]) -> None:
        self._custom_action_row.setUpdatesEnabled(False)
        try:
            for old_btn in self._custom_action_btns:
                old_btn.hide()
                self._custom_action_lay.removeWidget(old_btn)
                old_btn.setParent(None)
                old_btn.deleteLater()
            self._custom_action_btns.clear()
            self._custom_actions = []
            fam = _ui_font_family(self._lang)
            meta_px = max(10, self._font_size_px - 1)
            for label, cb in list(actions)[:2]:
                clean_lbl = str(label or "").strip()
                if not clean_lbl or not callable(cb):
                    continue
                self._custom_actions.append((clean_lbl, cb))
                btn = QPushButton(clean_lbl, self._custom_action_row)
                btn.setObjectName("WhisperActionBtn")
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                btn.setFont(_make_px_font(fam, meta_px, QFont.Weight.DemiBold))
                btn.clicked.connect(lambda _checked=False, _cb=cb: _cb())
                self._custom_action_lay.addWidget(btn, stretch=1)
                self._custom_action_btns.append(btn)
            self._custom_action_row.setVisible(bool(self._custom_action_btns))
        finally:
            self._custom_action_row.setUpdatesEnabled(True)

    def show_whisper(
        self,
        player_name: str,
        *,
        timestamp_str: Optional[str] = None,
        raw_message: str = "",
        parsed_trade: Optional[object] = None,
        price_check: Optional[object] = None,
        slang_notes: Sequence[Tuple[str, str]] = (),
        verify_request_id: int = 0,
    ) -> None:
        cleaned = (player_name or "").strip()
        if not cleaned:
            return
        self._mode = "whisper"
        self._active_duration_ms = None
        self._rebuild_custom_actions(())
        self._current_player = cleaned
        self._current_time_str = timestamp_str or datetime.now().strftime("%H:%M:%S")
        self._raw_message = (raw_message or "").strip()
        self._parsed_trade = parsed_trade
        self._price_check = price_check
        self._slang_notes = list(slang_notes) if slang_notes else (
            list(getattr(parsed_trade, "slang_notes", ())) if parsed_trade is not None else []
        )
        self._verify_request_id = int(verify_request_id)
        self._present_popup()

    def update_price_check(self, request_id: int, price_check: object) -> bool:
        """Silently refresh price verification status in-place after async WM order sync."""
        if int(request_id) != self._verify_request_id or self._mode != "whisper" or not self.isVisible():
            return False
        self._price_check = price_check
        self._apply_theme()
        self._refresh_labels()
        self.adjustSize()
        if not self._managed:
            self._position_bottom_right()
        return True

    def show_notification(
        self,
        title: str,
        detail: str = "",
        *,
        category: str = "info",
        badge_text: str = "",
        duration_ms: Optional[int] = None,
        actions: Sequence[Tuple[str, Callable[[], None]]] = (),
        timestamp_str: Optional[str] = None,
    ) -> None:
        """Display a unified dark-themed non-focus-stealing bottom-right notification toast."""
        cleaned_title = (title or "").strip()
        if not cleaned_title:
            return
        cat = (category or "info").strip().lower()
        valid_cats = {
            "arbitration_fav",
            "worldstate",
            "market_alert",
            "wishlist",
            "info",
            "system",
            "warning",
            "error",
        }
        self._mode = cat if cat in valid_cats else "info"
        if duration_ms is not None:
            self._active_duration_ms = max(2000, int(duration_ms))
        elif self._mode in ("arbitration_fav", "worldstate", "market_alert", "wishlist"):
            self._active_duration_ms = 8000
        else:
            self._active_duration_ms = 6500
        self._current_player = cleaned_title
        self._custom_badge = (badge_text or "").strip()
        self._custom_detail = (detail or "").strip()
        self._current_time_str = timestamp_str or datetime.now().strftime("%H:%M:%S")
        self._raw_message = ""
        self._parsed_trade = None
        self._price_check = None
        self._slang_notes = []
        self._verify_request_id = 0
        self._rebuild_custom_actions(actions)
        self._present_popup()

    def show_arbitration_alert(
        self,
        title: str,
        detail: str,
        *,
        badge_text: str = "",
        duration_ms: Optional[int] = None,
        actions: Sequence[Tuple[str, Callable[[], None]]] = (),
        timestamp_str: Optional[str] = None,
    ) -> None:
        """Display a non-focus-stealing bottom-right desktop popup for a favorite Arbitration."""
        self.show_notification(
            title,
            detail,
            category="arbitration_fav",
            badge_text=badge_text,
            duration_ms=duration_ms,
            actions=actions,
            timestamp_str=timestamp_str,
        )

    def show_squad_event(
        self,
        kind: str,
        player_name: str,
        *,
        timestamp_str: Optional[str] = None,
    ) -> None:
        """Display a lightweight bottom-right toast for squad invite / squad join / dojo visitor."""
        cleaned = (player_name or "").strip()
        if not cleaned:
            return
        self._mode = kind if kind in ("invite_received", "player_joined", "dojo_joined") else "player_joined"
        self._active_duration_ms = None
        self._rebuild_custom_actions(())
        self._current_player = cleaned
        self._current_time_str = timestamp_str or datetime.now().strftime("%H:%M:%S")
        self._raw_message = ""
        self._parsed_trade = None
        self._price_check = None
        self._slang_notes = []
        self._verify_request_id = 0
        self._present_popup()

    def _position_bottom_right(self) -> None:
        self.adjustSize()
        screen = get_target_screen()
        if screen is None:
            return
        geo = screen.availableGeometry()
        margin = 18
        x, y = clamp_window_to_screen(
            self,
            screen,
            geo.right() - self.width() - margin,
            geo.bottom() - self.height() - margin,
        )
        self.move(x, y)

    def _copy_to_clipboard(self, text: str, btn: QPushButton) -> None:
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(text)
        is_zh = self._lang in ("zh_CN", "zh_TW")
        btn.setText("✓ 已复制" if is_zh else "✓ Copied")
        self._copy_reset_timer.start(1400)

    def _copy_whisper_cmd(self) -> None:
        if self._mode == "player_joined":
            return
        if self._current_player:
            self._copy_to_clipboard(f"/w {self._current_player} ", self._btn_copy_w)

    def _copy_invite_cmd(self) -> None:
        if self._mode == "player_joined":
            return
        if self._current_player:
            self._copy_to_clipboard(f"/invite {self._current_player}", self._btn_copy_inv)

    def _copy_quick_reply(self, phrase: str, btn: QPushButton) -> None:
        if self._mode != "whisper" or not self._current_player:
            return
        self._copy_to_clipboard(f"/w {self._current_player} {phrase}", btn)

    def _on_auto_hide_timeout(self) -> None:
        if not self._hovered:
            was_vis = self.isVisible()
            self.hide()
            if was_vis:
                self.dismissed.emit(self)

    def dismiss(self) -> None:
        self._hide_timer.stop()
        self._copy_reset_timer.stop()
        was_vis = self.isVisible()
        self.hide()
        if was_vis:
            self.dismissed.emit(self)

    def enterEvent(self, event: QEvent) -> None:  # noqa: N802
        self._hovered = True
        self._hide_timer.stop()
        super().enterEvent(event)

    def leaveEvent(self, event: QEvent) -> None:  # noqa: N802
        self._hovered = False
        if self.isVisible():
            base_dur = self._active_duration_ms if self._active_duration_ms is not None else self._auto_hide_ms
            self._hide_timer.start(min(4000, max(2000, int(base_dur))))
        super().leaveEvent(event)


class WhisperPopupManager:
    """Vertical-stacking manager for simultaneous Whisper / Squad / Dojo floating popups.

    Prevents overlapping notifications by allocating an independent `WhisperPopupWindow`
    per live event and stacking them upward from the bottom-right corner with `8px` spacing.
    When any popup expires or is manually dismissed, remaining active popups reflow smoothly
    to fill the gap without overlap.
    """

    STACK_GAP_PX: int = 8
    SCREEN_MARGIN_PX: int = 18
    MAX_ACTIVE_POPUPS: int = 6

    def __init__(
        self,
        *,
        lang: str = "zh_CN",
        font_size_px: int = DEFAULT_OVERLAY_FONT_PX,
        theme_colors: Optional[Dict[str, str]] = None,
        auto_hide_ms: int = 10000,
        parent: Optional[QWidget] = None,
    ) -> None:
        self._lang = lang if lang in SUPPORTED_LANGS else "zh_CN"
        self._font_size_px = clamp_overlay_font_size(font_size_px)
        self._theme_colors = resolve_theme_colors(DEFAULT_THEME_PRESET, theme_colors)
        self._auto_hide_ms = max(2000, int(auto_hide_ms))
        self._parent = parent
        self._active_popups: List[WhisperPopupWindow] = []

    @property
    def active_popups(self) -> List[WhisperPopupWindow]:
        return [p for p in self._active_popups if p.isVisible()]

    @property
    def current_player(self) -> str:
        alive = self.active_popups
        return alive[-1].current_player if alive else ""

    @property
    def current_mode(self) -> str:
        alive = self.active_popups
        return alive[-1].current_mode if alive else "whisper"

    def isVisible(self) -> bool:  # noqa: N802
        return any(p.isVisible() for p in self._active_popups)

    def _spawn_popup(self) -> WhisperPopupWindow:
        self._prune_hidden()
        while len(self._active_popups) >= self.MAX_ACTIVE_POPUPS:
            oldest = self._active_popups.pop(0)
            try:
                oldest.dismissed.disconnect(self._on_popup_dismissed)
            except Exception:
                pass
            oldest.dismiss()
            oldest.deleteLater()
        pop = WhisperPopupWindow(
            lang=self._lang,
            font_size_px=self._font_size_px,
            theme_colors=self._theme_colors,
            auto_hide_ms=self._auto_hide_ms,
            managed=True,
            parent=self._parent,
        )
        # Pre-position near bottom-right of target screen before first show() to avoid a 1-frame (0, 0) flash
        screen = get_target_screen()
        geo = screen.availableGeometry() if screen is not None else QRect(0, 0, 1920, 1080)
        pop.move(
            max(geo.left() + 8, geo.right() - 420 - self.SCREEN_MARGIN_PX),
            max(geo.top() + 8, geo.bottom() - 140 - self.SCREEN_MARGIN_PX),
        )
        pop.dismissed.connect(self._on_popup_dismissed)
        self._active_popups.append(pop)
        return pop

    def _prune_hidden(self) -> None:
        kept: List[WhisperPopupWindow] = []
        for p in self._active_popups:
            if p.isVisible():
                kept.append(p)
            else:
                p.deleteLater()
        self._active_popups = kept

    def _on_popup_dismissed(self, pop: object) -> None:
        if isinstance(pop, WhisperPopupWindow):
            if pop in self._active_popups:
                self._active_popups.remove(pop)
            pop.deleteLater()
        self._relayout_stack()

    def _relayout_stack(self) -> None:
        self._prune_hidden()
        if not self._active_popups:
            return
        screen = get_target_screen()
        geo = screen.availableGeometry() if screen is not None else QRect(0, 0, 1920, 1080)
        avail_h = max(120, geo.height() - self.SCREEN_MARGIN_PX - 8)

        # Measure every visible popup and evict oldest (FIFO) if total height would overflow screen top
        while len(self._active_popups) > 1:
            total_h = 0
            for idx, pop in enumerate(self._active_popups):
                pop.adjustSize()
                total_h += max(1, pop.height()) + (self.STACK_GAP_PX if idx > 0 else 0)
            if total_h <= avail_h:
                break
            oldest = self._active_popups.pop(0)
            try:
                oldest.dismissed.disconnect(self._on_popup_dismissed)
            except Exception:
                pass
            oldest.dismiss()
            oldest.deleteLater()

        cur_bottom = geo.bottom() - self.SCREEN_MARGIN_PX
        for pop in self._active_popups:
            pop.adjustSize()
            w = max(1, pop.width())
            h = max(1, pop.height())
            x = max(geo.left() + 8, geo.right() - w - self.SCREEN_MARGIN_PX)
            y = max(geo.top() + 8, cur_bottom - h)
            pop.move(x, y)
            cur_bottom = y - self.STACK_GAP_PX

    def show_whisper(
        self,
        player_name: str,
        *,
        timestamp_str: Optional[str] = None,
        raw_message: str = "",
        parsed_trade: Optional[object] = None,
        price_check: Optional[object] = None,
        slang_notes: Sequence[Tuple[str, str]] = (),
        verify_request_id: int = 0,
    ) -> Optional[WhisperPopupWindow]:
        cleaned = (player_name or "").strip()
        if not cleaned:
            return None
        pop = self._spawn_popup()
        pop.show_whisper(
            cleaned,
            timestamp_str=timestamp_str,
            raw_message=raw_message,
            parsed_trade=parsed_trade,
            price_check=price_check,
            slang_notes=slang_notes,
            verify_request_id=verify_request_id,
        )
        self._relayout_stack()
        return pop

    def show_notification(
        self,
        title: str,
        detail: str = "",
        *,
        category: str = "info",
        badge_text: str = "",
        duration_ms: Optional[int] = None,
        actions: Sequence[Tuple[str, Callable[[], None]]] = (),
        timestamp_str: Optional[str] = None,
    ) -> Optional[WhisperPopupWindow]:
        """Display any unified notification toast stacked in the bottom-right corner."""
        cleaned_title = (title or "").strip()
        if not cleaned_title:
            return None
        pop = self._spawn_popup()
        pop.show_notification(
            cleaned_title,
            detail,
            category=category,
            badge_text=badge_text,
            duration_ms=duration_ms,
            actions=actions,
            timestamp_str=timestamp_str,
        )
        self._relayout_stack()
        return pop

    def show_arbitration_alert(
        self,
        title: str,
        detail: str,
        *,
        badge_text: str = "",
        duration_ms: Optional[int] = None,
        actions: Sequence[Tuple[str, Callable[[], None]]] = (),
        timestamp_str: Optional[str] = None,
    ) -> Optional[WhisperPopupWindow]:
        return self.show_notification(
            title,
            detail,
            category="arbitration_fav",
            badge_text=badge_text,
            duration_ms=duration_ms,
            actions=actions,
            timestamp_str=timestamp_str,
        )

    def show_squad_event(
        self,
        kind: str,
        player_name: str,
        *,
        timestamp_str: Optional[str] = None,
    ) -> Optional[WhisperPopupWindow]:
        cleaned = (player_name or "").strip()
        if not cleaned:
            return None
        target_low = cleaned.lower()
        join_modes = ("player_joined", "dojo_joined")
        for existing in reversed(self._active_popups):
            if not existing.isVisible():
                continue
            ex_player = (existing.current_player or "").strip().lower()
            ex_mode = getattr(existing, "_mode", "")
            if ex_player == target_low and (
                ex_mode == kind or (ex_mode in join_modes and kind in join_modes)
            ):
                existing.show_squad_event(kind, cleaned, timestamp_str=timestamp_str)
                self._relayout_stack()
                return existing
        pop = self._spawn_popup()
        pop.show_squad_event(kind, cleaned, timestamp_str=timestamp_str)
        self._relayout_stack()
        return pop

    def update_price_check(self, request_id: int, price_check: object) -> bool:
        for pop in reversed(self._active_popups):
            if pop.update_price_check(request_id, price_check):
                self._relayout_stack()
                return True
        return False

    def set_theme_colors(self, colors: Dict[str, str]) -> None:
        self._theme_colors = resolve_theme_colors(DEFAULT_THEME_PRESET, colors)
        for pop in self._active_popups:
            pop.set_theme_colors(self._theme_colors)
        self._relayout_stack()

    def set_font_size(self, px: int) -> None:
        self._font_size_px = clamp_overlay_font_size(px)
        for pop in self._active_popups:
            pop.set_font_size(self._font_size_px)
        self._relayout_stack()

    def set_language(self, lang: str) -> None:
        if lang in SUPPORTED_LANGS:
            self._lang = lang
            for pop in self._active_popups:
                pop.set_language(lang)
            self._relayout_stack()

    def dismiss(self) -> None:
        popups = list(self._active_popups)
        self._active_popups.clear()
        for pop in popups:
            try:
                pop.dismissed.disconnect(self._on_popup_dismissed)
            except Exception:
                pass
            pop.dismiss()
            pop.setParent(None)
            pop.deleteLater()

    def shutdown(self) -> None:
        """Cleanly dismiss and release all active toast popups on app exit."""
        self.dismiss()


class SnipPricePopupWindow(QWidget):
    """Persistent click-through floating HUD displaying Platinum & Ducat prices directly below each item's text.

    Stays visible indefinitely until dismissed via `ESC` (no auto-hide timer).
    When OCR bounding boxes (`box_norm_rect`) are available, each item's compact price badge
    is anchored directly underneath that item's text on screen; otherwise falls back to a
    compact card directly below the snipped rectangle.
    """

    def __init__(
        self,
        *,
        lang: str = "zh_CN",
        font_size_px: int = DEFAULT_OVERLAY_FONT_PX,
        theme_colors: Optional[Dict[str, str]] = None,
        hide_hotkey: str = "ESC",
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._lang = lang if lang in SUPPORTED_LANGS else "zh_CN"
        self._font_size_px = clamp_overlay_font_size(font_size_px)
        self._theme_colors = resolve_theme_colors(DEFAULT_THEME_PRESET, theme_colors)
        self._tokens = resolve_safe_theme_tokens_from_colors(self._theme_colors)
        self._hide_hotkey: str = self._format_hide_hotkey(hide_hotkey)
        self._last_matches: List[object] = []
        self._last_anchor_rect: Optional[QRect] = None
        self._last_elapsed_ms: float = 0.0
        self._last_error: Optional[str] = None
        self._is_loading: bool = False
        self._badge_widgets: List[QWidget] = []
        self._loading_spinner: Optional[WorkingSpinnerWidget] = None
        self._footer_lbl = QLabel("")
        self._footer_lbl.hide()

        self.setWindowTitle("RivenLensSnip")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
            | Qt.WindowType.WindowTransparentForInput
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    @property
    def item_count(self) -> int:
        return len(self._last_matches)

    @property
    def badge_widgets(self) -> List[QWidget]:
        return list(self._badge_widgets)

    def _clear_children(self) -> None:
        if self._loading_spinner is not None:
            self._loading_spinner.stop()
            self._loading_spinner = None
        for w in self._badge_widgets:
            w.hide()
            w.setParent(None)
            w.deleteLater()
        self._badge_widgets.clear()

    def _make_price_badge(
        self,
        m: object,
        *,
        multi: bool,
        include_name: bool = False,
    ) -> QFrame:
        t = self._tokens
        is_light = bool(t["is_light"])
        is_brutal = bool(t["is_paper_brutal"])
        bg = hex_to_rgba(t["bg_card"], 244)
        border = t["border"]
        text = t["text"]
        fam = _ui_font_family(self._lang)
        base_px = self._font_size_px
        icon_sz = max(13, base_px + 1)
        rank = int(getattr(m, "recommend_rank", 0) or 0)
        is_forma = bool(getattr(m, "is_forma", False))
        is_vaulted = bool(getattr(m, "is_vaulted", False))
        plat = getattr(m, "plat_price", None)
        duc = int(getattr(m, "ducats", 0) or 0)
        item_cat = str(getattr(m, "item_category", "prime") or "prime").lower()
        wm_status = str(getattr(m, "wm_price_status", "") or "").lower()
        wm_live = getattr(m, "wm_live_price", None)
        wm_rmax = getattr(m, "wm_max_rank_price", None)
        max_rank = getattr(m, "max_rank", None)
        relic_sub = str(getattr(m, "relic_subtype", "") or "").lower()
        is_zh = self._lang in ("zh_CN", "zh_TW")

        bd_col = (
            ("#D97706" if is_light else "#F5C542")
            if (multi and rank == 1)
            else (("#64748B" if is_light else "#CBD5E1") if (multi and rank == 2) else border)
        )
        if is_brutal:
            badge_border_css = (
                f"border: 2px solid {bd_col}; border-right: 3px solid {bd_col}; "
                f"border-bottom: 3px solid {bd_col}; border-radius: 2px;"
            )
        else:
            bd_w = "1.8px" if (multi and rank in (1, 2)) else "1.2px"
            badge_border_css = f"border: {bd_w} solid {bd_col}; border-radius: 7px;"

        badge = QFrame(self)
        badge.setObjectName("SnipPriceBadge")
        badge.setStyleSheet(
            f"""
            QFrame#SnipPriceBadge {{
                background-color: {bg};
                {badge_border_css}
            }}
            QLabel {{
                color: {text};
                background: transparent;
                border: none;
            }}
            """
        )
        rl = QHBoxLayout(badge)
        rl.setContentsMargins(7, 3, 7, 3)
        rl.setSpacing(5)

        if multi and rank in (1, 2):
            rl.addWidget(make_relic_rank_icon_label(rank, max(14, base_px + 2)))

        if include_name:
            disp = m.display_name(self._lang) if hasattr(m, "display_name") else str(m)
            nm_lbl = QLabel(disp)
            nm_lbl.setObjectName("SnipItemName")
            nm_lbl.setFont(_make_px_font(fam, max(10, base_px - 1), QFont.Weight.DemiBold))
            rl.addWidget(nm_lbl)

        # Non-Prime categories: Relic / Mod / Arcane (live Warframe.market pricing, no Ducats column)
        if item_cat in ("relic", "mod", "arcane"):
            if item_cat == "relic":
                sub_zh = {"radiant": "光辉", "flawless": "无暇", "exceptional": "优良"}.get(relic_sub, "遗物")
                sub_en = {"radiant": "Rad", "flawless": "Flaw", "exceptional": "Exc"}.get(relic_sub, "Relic")
                tag_txt, tag_col = (sub_zh if is_zh else sub_en), ("#6D28D9" if is_light else "#A78BFA")
            elif item_cat == "arcane":
                tag_txt, tag_col = ("赋能" if is_zh else "Arc"), t["success_text"]
            else:
                tag_txt, tag_col = "MOD", t["warning_text"]

            tag_lbl = QLabel(tag_txt)
            tag_lbl.setObjectName("SnipCatTag")
            tag_lbl.setFont(_make_px_font(fam, max(9, base_px - 2), QFont.Weight.Bold))
            tag_lbl.setStyleSheet(f"color: {tag_col}; background: transparent; border: none;")
            rl.addWidget(tag_lbl)

            if wm_status == "loading":
                st_lbl = QLabel("WM...")
                st_lbl.setObjectName("SnipPlatLabel")
                st_lbl.setFont(_make_px_font("Consolas", max(10, base_px - 1), QFont.Weight.DemiBold))
                st_lbl.setStyleSheet(f"color: {t['text_muted']}; background: transparent; border: none;")
                rl.addWidget(st_lbl)
            elif wm_status == "rate_limited":
                st_lbl = QLabel("限流" if is_zh else "429")
                st_lbl.setObjectName("SnipPlatLabel")
                st_lbl.setFont(_make_px_font(fam, max(10, base_px - 1)))
                st_lbl.setStyleSheet(f"color: {t['warning_text']}; background: transparent; border: none;")
                rl.addWidget(st_lbl)
            elif wm_status in ("no_orders", "error"):
                st_lbl = QLabel("无挂单" if (is_zh and wm_status == "no_orders") else "-")
                st_lbl.setObjectName("SnipPlatLabel")
                st_lbl.setFont(_make_px_font(fam, max(10, base_px - 1)))
                st_lbl.setStyleSheet(f"color: {t['text_muted']}; background: transparent; border: none;")
                rl.addWidget(st_lbl)
            else:
                p_col = t["warning_text"] if (multi and rank == 1) else t["info_text"]
                has_both_ranks = (
                    item_cat in ("mod", "arcane")
                    and isinstance(max_rank, int)
                    and max_rank > 0
                    and wm_live is not None
                    and wm_rmax is not None
                )
                if has_both_ranks:
                    rl.setContentsMargins(5, 2, 5, 2)
                    rl.setSpacing(3)
                    dual_px = max(9, base_px - 2) if multi else max(10, base_px - 1)
                    dual_icon = max(12, icon_sz - 1) if multi else icon_sz
                    r0_lbl = QLabel(f"{'0级' if is_zh else 'R0'}{'' if multi else ' '}{int(round(wm_live))}")
                    r0_lbl.setObjectName("SnipPlatLabel")
                    r0_lbl.setFont(_make_px_font("Consolas", dual_px, QFont.Weight.Bold))
                    r0_lbl.setStyleSheet(f"color: {p_col}; background: transparent; border: none;")
                    rl.addWidget(r0_lbl)
                    rl.addWidget(make_currency_icon_label("platinum", dual_icon))

                    sep = QLabel("|")
                    sep.setFont(_make_px_font("Consolas", dual_px))
                    sep.setStyleSheet(f"color: {t['text_muted']}; background: transparent; border: none;")
                    rl.addWidget(sep)

                    rm_lbl = QLabel(f"{'满' if is_zh else 'Max'}{'' if multi else ' '}{int(round(wm_rmax))}")
                    rm_lbl.setObjectName("SnipMaxRankPlatLabel")
                    rm_lbl.setFont(_make_px_font("Consolas", dual_px, QFont.Weight.Bold))
                    rm_lbl.setStyleSheet(f"color: {t['warning_text']}; background: transparent; border: none;")
                    rl.addWidget(rm_lbl)
                    rl.addWidget(make_currency_icon_label("platinum", dual_icon))
                elif item_cat in ("mod", "arcane") and wm_live is None and wm_rmax is not None:
                    rm_lbl = QLabel(f"{'满' if is_zh else 'Max'} {int(round(wm_rmax))}")
                    rm_lbl.setObjectName("SnipPlatLabel")
                    rm_lbl.setFont(_make_px_font("Consolas", base_px, QFont.Weight.Bold))
                    rm_lbl.setStyleSheet(f"color: {t['warning_text']}; background: transparent; border: none;")
                    rl.addWidget(rm_lbl)
                    rl.addWidget(make_currency_icon_label("platinum", icon_sz))
                else:
                    eff_p = wm_live if wm_live is not None else plat
                    p_str = f"{int(round(eff_p))}" if eff_p is not None else "-"
                    p_lbl = QLabel(p_str)
                    p_lbl.setObjectName("SnipPlatLabel")
                    p_lbl.setFont(_make_px_font("Consolas", base_px, QFont.Weight.Bold))
                    p_lbl.setStyleSheet(
                        f"color: {p_col if eff_p is not None else t['text_muted']}; background: transparent; border: none;"
                    )
                    rl.addWidget(p_lbl)
                    rl.addWidget(make_currency_icon_label("platinum", icon_sz))

            badge.adjustSize()
            return badge

        eff_prime_plat = wm_live if (wm_status == "live" and wm_live is not None) else plat
        if not is_forma and eff_prime_plat is not None:
            p_str = f"{int(round(eff_prime_plat))}"
            p_col = t["warning_text"] if (multi and rank == 1) else t["info_text"]
        else:
            p_str = "-"
            p_col = t["text_muted"]
        p_lbl = QLabel(p_str)
        p_lbl.setObjectName("SnipPlatLabel")
        p_lbl.setFont(_make_px_font("Consolas", base_px, QFont.Weight.Bold))
        p_lbl.setStyleSheet(f"color: {p_col}; background: transparent; border: none;")
        rl.addWidget(p_lbl)
        rl.addWidget(make_currency_icon_label("platinum", icon_sz))

        sep = QLabel("|")
        sep.setFont(_make_px_font("Consolas", max(10, base_px - 1)))
        sep.setStyleSheet(f"color: {t['text_muted']}; background: transparent; border: none;")
        rl.addWidget(sep)

        if not is_forma and duc > 0:
            d_str = f"{duc}"
            d_col = t["warning_text"] if getattr(m, "is_best_ducats", False) else t["text"]
        else:
            d_str = "-"
            d_col = t["text_muted"]
        d_lbl = QLabel(d_str)
        d_lbl.setObjectName("SnipDucatLabel")
        d_lbl.setFont(_make_px_font("Consolas", max(10, base_px - 1), QFont.Weight.Bold))
        d_lbl.setStyleSheet(f"color: {d_col}; background: transparent; border: none;")
        rl.addWidget(d_lbl)
        rl.addWidget(make_currency_icon_label("ducats", icon_sz))

        if not is_forma and is_vaulted:
            rl.addWidget(make_vaulted_chest_label(max(14, base_px + 2)))

        from src.relic_prices import should_convert_to_ducats

        is_evergreen = bool(getattr(m, "is_evergreen_junk", False))
        is_high_dp = not is_forma and should_convert_to_ducats(
            duc,
            eff_prime_plat,
            is_vaulted=is_vaulted,
            is_evergreen=is_evergreen,
        )
        if not is_forma and is_high_dp:
            if is_evergreen:
                tag_txt = "垃圾" if is_zh else "Junk"
                tag_fg, tag_bg, tag_bd = t["text_muted"], hex_to_rgba(t["bg_elevated"], 235), t["border_card"]
            else:
                tag_txt = "换杜卡" if is_zh else "Ducats"
                tag_fg, tag_bg, tag_bd = (
                    t["warning_text"],
                    hex_to_rgba(t["warning_text"], 26 if is_light else 44),
                    t["warning_text"],
                )
            dp_lbl = QLabel(tag_txt)
            dp_lbl.setObjectName("SnipDucanatorPill")
            dp_lbl.setFont(_make_px_font(fam, max(8, base_px - 3), QFont.Weight.Bold))
            dp_lbl.setStyleSheet(
                f"color: {tag_fg}; background-color: {tag_bg};"
                f"border: 1px solid {tag_bd}; border-radius: {'2px' if is_brutal else '4px'}; padding: 0px 3px;"
            )
            rl.addWidget(dp_lbl)

        badge.adjustSize()
        return badge

    def _make_hint_pill(self, text_str: str, *, is_error: bool = False) -> QFrame:
        t = self._tokens
        is_brutal = bool(t["is_paper_brutal"])
        bg = hex_to_rgba(t["bg_card"], 244)
        fg = t["danger_text"] if is_error else t["accent_text"]
        bd = t["danger_text"] if is_error else t["border"]
        fam = _ui_font_family(self._lang)
        meta_px = max(10, self._font_size_px - 1)
        pill = QFrame(self)
        pill.setObjectName("SnipHintPill")
        pill.setStyleSheet(
            f"""
            QFrame#SnipHintPill {{
                background-color: {bg};
                border: {'2px' if is_brutal else '1.4px'} solid {bd};
                border-radius: {'2px' if is_brutal else '7px'};
            }}
            QLabel {{
                color: {fg};
                background: transparent;
                border: none;
            }}
            """
        )
        pl = QHBoxLayout(pill)
        pl.setContentsMargins(10, 4, 10, 4)
        pl.setSpacing(6)
        lbl = QLabel(text_str)
        lbl.setFont(_make_px_font(fam, meta_px, QFont.Weight.Bold))
        pl.addWidget(lbl)
        pill.adjustSize()
        return pill

    def _setup_canvas_for_anchor(self, anchor_rect: Optional[QRect]) -> Tuple[QRect, int, int]:
        screen = None
        if anchor_rect is not None and anchor_rect.isValid():
            screen = QApplication.screenAt(anchor_rect.center())
        if screen is None:
            screen = get_target_screen()
        geo = screen.availableGeometry() if screen is not None else QRect(0, 0, 1920, 1080)
        if anchor_rect is not None and anchor_rect.isValid():
            ar = QRect(anchor_rect)
        else:
            ar = QRect(geo.left() + 200, geo.top() + 140, 480, 260)

        pad_l, pad_r, pad_t, pad_b = 64, 64, 42, 96
        canvas = QRect(
            max(geo.left(), ar.left() - pad_l),
            max(geo.top(), ar.top() - pad_t),
            min(geo.right(), ar.right() + pad_r) - max(geo.left(), ar.left() - pad_l) + 1,
            min(geo.bottom(), ar.bottom() + pad_b) - max(geo.top(), ar.top() - pad_t) + 1,
        )
        canvas = canvas.intersected(geo)
        if not canvas.isValid():
            canvas = geo
        self.setGeometry(canvas)
        return ar, ar.left() - canvas.left(), ar.top() - canvas.top()

    @staticmethod
    def _format_hide_hotkey(hide_hotkey: Optional[str]) -> str:
        raw = str(hide_hotkey or "").strip()
        return raw.upper() if raw else "ESC"

    @property
    def hide_hotkey(self) -> str:
        return self._hide_hotkey

    def set_hide_hotkey(self, hide_hotkey: Optional[str]) -> None:
        formatted = self._format_hide_hotkey(hide_hotkey)
        if formatted == self._hide_hotkey:
            return
        self._hide_hotkey = formatted
        self._rerender_visible()

    def _rerender_visible(self) -> None:
        if not self.isVisible():
            return
        if self._is_loading:
            self.show_loading(self._last_anchor_rect)
        elif self._last_error is not None:
            self.show_error(self._last_error, anchor_rect=self._last_anchor_rect)
        else:
            self.show_results(self._last_matches, anchor_rect=self._last_anchor_rect, elapsed_ms=self._last_elapsed_ms)

    def set_theme_colors(self, colors: Dict[str, str]) -> None:
        self._theme_colors = resolve_theme_colors("custom", colors)
        self._tokens = resolve_safe_theme_tokens_from_colors(self._theme_colors)
        self._rerender_visible()

    def set_font_size(self, px: int) -> None:
        self._font_size_px = clamp_overlay_font_size(px)
        self._rerender_visible()

    def set_language(self, lang: str) -> None:
        if lang in SUPPORTED_LANGS:
            self._lang = lang
            self._rerender_visible()

    def show_loading(self, anchor_rect: Optional[QRect] = None) -> None:
        self._last_anchor_rect = QRect(anchor_rect) if isinstance(anchor_rect, QRect) else None
        self._last_matches = []
        self._last_error = None
        self._is_loading = True
        self._clear_children()
        is_zh = self._lang in ("zh_CN", "zh_TW")
        ar, ox, oy = self._setup_canvas_for_anchor(self._last_anchor_rect)

        t = self._tokens
        is_brutal = bool(t["is_paper_brutal"])
        bg = hex_to_rgba(t["bg_card"], 244)
        border = t["border"]
        fam = _ui_font_family(self._lang)
        pill = QFrame(self)
        pill.setObjectName("SnipLoadingPill")
        pill.setStyleSheet(
            f"QFrame#SnipLoadingPill {{ background-color: {bg}; "
            f"border: {'2px' if is_brutal else '1.5px'} solid {border}; "
            f"border-radius: {'2px' if is_brutal else '8px'}; }}"
        )
        rl = QHBoxLayout(pill)
        rl.setContentsMargins(10, 6, 10, 6)
        rl.setSpacing(8)
        spinner = WorkingSpinnerWidget(size_px=max(16, self._font_size_px + 5), color_hex=t["text"])
        self._loading_spinner = spinner
        rl.addWidget(spinner)
        lbl = QLabel(
            "正在识别物品并连接 WM 实时价格..." if is_zh else "Recognizing items & querying WM live prices..."
        )
        lbl.setFont(_make_px_font(fam, self._font_size_px, QFont.Weight.DemiBold))
        lbl.setStyleSheet(f"color: {t['text']}; background: transparent; border: none;")
        rl.addWidget(lbl)
        pill.adjustSize()
        px = max(4, min(self.width() - pill.width() - 4, ox + (ar.width() - pill.width()) // 2))
        py = max(4, min(self.height() - pill.height() - 4, oy + (ar.height() - pill.height()) // 2))
        pill.move(px, py)
        pill.show()
        self._badge_widgets.append(pill)
        spinner.start()
        self._present_topmost()

    def show_results(
        self,
        matches: Sequence[object],
        *,
        anchor_rect: Optional[QRect] = None,
        elapsed_ms: float = 0.0,
    ) -> None:
        self._is_loading = False
        self._last_error = None
        self._last_matches = list(matches)
        if isinstance(anchor_rect, QRect):
            self._last_anchor_rect = QRect(anchor_rect)
        self._last_elapsed_ms = float(elapsed_ms or 0.0)
        self._clear_children()

        is_zh = self._lang in ("zh_CN", "zh_TW")
        ar, ox, oy = self._setup_canvas_for_anchor(self._last_anchor_rect)

        total_plat = 0.0
        total_ducats = 0
        any_loading_wm = False
        any_live_wm = False
        for m in self._last_matches:
            st = str(getattr(m, "wm_price_status", "") or "").lower()
            if st == "loading":
                any_loading_wm = True
            elif st == "live":
                any_live_wm = True
            if not getattr(m, "is_forma", False):
                p = getattr(m, "wm_live_price", None)
                if p is None:
                    p = getattr(m, "plat_price", None)
                if p is not None and p > 0:
                    total_plat += float(p)
                d = int(getattr(m, "ducats", 0) or 0)
                if d > 0:
                    total_ducats += d

        if len(self._last_matches) >= 2 and (total_plat > 0 or total_ducats > 0):
            if total_ducats > 0:
                self._footer_lbl.setText(
                    f"合计：{int(round(total_plat))} 白金 · {total_ducats} 杜卡"
                    if is_zh
                    else f"Total: {int(round(total_plat))} Plat · {total_ducats} Ducats"
                )
            else:
                self._footer_lbl.setText(
                    f"合计：{int(round(total_plat))} 白金"
                    if is_zh
                    else f"Total: {int(round(total_plat))} Plat"
                )
        else:
            self._footer_lbl.setText("")

        hk = self._hide_hotkey
        if not self._last_matches:
            pill = self._make_hint_pill(
                f"🔍 未匹配到 Prime / 遗物 / MOD / 赋能 · 按 {hk} 关闭"
                if is_zh
                else f"🔍 No Prime / Relic / Mod / Arcane matched · Press {hk} to close",
                is_error=False,
            )
            px = max(4, min(self.width() - pill.width() - 4, ox + (ar.width() - pill.width()) // 2))
            py = max(4, min(self.height() - pill.height() - 4, oy + ar.height() + 4))
            pill.move(px, py)
            pill.show()
            self._badge_widgets.append(pill)
            self._present_topmost()
            return

        # Compact top hint pill reminding user the configured hide hotkey closes this persistent HUD
        sum_part = f" · {self._footer_lbl.text()}" if self._footer_lbl.text() else ""
        wm_part = (
            (" · WM实时查询中..." if is_zh else " · WM live...")
            if any_loading_wm
            else ((" · WM前5均价" if is_zh else " · WM Top5 Avg") if any_live_wm else "")
        )
        hdr_txt = (
            f"🔍 截图查价 ({len(self._last_matches)} 项{sum_part}{wm_part}) · 按 {hk} 关闭"
            if is_zh
            else f"🔍 Snip Prices ({len(self._last_matches)}{sum_part}{wm_part}) · Press {hk} to close"
        )
        hdr_pill = self._make_hint_pill(hdr_txt)
        hx = max(4, min(self.width() - hdr_pill.width() - 4, ox + (ar.width() - hdr_pill.width()) // 2))
        hy = max(2, oy - hdr_pill.height() - 6)
        hdr_pill.move(hx, hy)
        hdr_pill.show()
        self._badge_widgets.append(hdr_pill)

        multi = len(self._last_matches) >= 2
        placed_rects: List[QRect] = [hdr_pill.geometry()]
        fallback_items: List[object] = []

        for m in self._last_matches:
            bnr = getattr(m, "box_norm_rect", None)
            if isinstance(bnr, (tuple, list)) and len(bnr) == 4:
                rx0, ry0, rx1, ry1 = (float(v) for v in bnr)
                badge = self._make_price_badge(m, multi=multi, include_name=False)
                bw, bh = badge.width(), badge.height()
                cx = ox + int(round(((rx0 + rx1) * 0.5) * ar.width()))
                text_bottom = oy + int(round(ry1 * ar.height()))
                bx = max(4, min(self.width() - bw - 4, cx - bw // 2))
                by = max(4, min(self.height() - bh - 4, text_bottom + 3))
                # Nudge vertically if overlapping an already-placed badge
                cand = QRect(bx, by, bw, bh)
                for _ in range(4):
                    if not any(cand.intersects(pr) for pr in placed_rects):
                        break
                    by = min(self.height() - bh - 4, by + bh + 3)
                    cand = QRect(bx, by, bw, bh)
                badge.move(bx, by)
                badge.show()
                self._badge_widgets.append(badge)
                placed_rects.append(badge.geometry())
            else:
                fallback_items.append(m)

        # Fallback: items without OCR bboxes stack neatly right below the snipped rectangle
        cur_y = min(self.height() - 32, oy + ar.height() + 4)
        for m in fallback_items:
            badge = self._make_price_badge(m, multi=multi, include_name=True)
            bw, bh = badge.width(), badge.height()
            bx = max(4, min(self.width() - bw - 4, ox + (ar.width() - bw) // 2))
            if cur_y + bh > self.height() - 4:
                self.resize(self.width(), cur_y + bh + 8)
            badge.move(bx, cur_y)
            badge.show()
            self._badge_widgets.append(badge)
            cur_y += bh + 4

        self._present_topmost()

    def show_error(self, message: str, *, anchor_rect: Optional[QRect] = None) -> None:
        self._is_loading = False
        self._last_matches = []
        self._last_error = str(message)
        if isinstance(anchor_rect, QRect):
            self._last_anchor_rect = QRect(anchor_rect)
        self._clear_children()
        ar, ox, oy = self._setup_canvas_for_anchor(self._last_anchor_rect)
        pill = self._make_hint_pill(f"⚠ {message} · {self._hide_hotkey}", is_error=True)
        px = max(4, min(self.width() - pill.width() - 4, ox + (ar.width() - pill.width()) // 2))
        py = max(4, min(self.height() - pill.height() - 4, oy + ar.height() + 4))
        pill.move(px, py)
        pill.show()
        self._badge_widgets.append(pill)
        self._present_topmost()

    def _present_topmost(self) -> None:
        self.show()
        self.raise_()
        if sys.platform == "win32":
            try:
                user32 = ctypes.windll.user32
                hwnd = ctypes.c_void_p(int(self.winId()))
                GWL_EXSTYLE = -20
                WS_EX_LAYERED = 0x00080000
                WS_EX_TRANSPARENT = 0x00000020
                WS_EX_NOACTIVATE = 0x08000000
                cur = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
                user32.SetWindowLongW(
                    hwnd, GWL_EXSTYLE, cur | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_NOACTIVATE
                )
                user32.SetWindowPos(hwnd, ctypes.c_void_p(-1), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010 | 0x0040)
            except Exception:
                pass
        elif sys.platform == "darwin":
            try:
                from src.macos_support import apply_macos_overlay_window_style

                apply_macos_overlay_window_style(int(self.winId()), click_through=True)
            except Exception:
                pass

    def dismiss(self) -> None:
        self._is_loading = False
        self._clear_children()
        self.hide()
