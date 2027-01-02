"""Shared base classes, icon/pixmap helpers, and geometry utilities for companion overlays.

Extracted from `src/companion_overlays.py` (L1–L998) for modular maintenance:
  - Font & icon/pixmap loaders (Platinum, Ducats, Relic rank stars, Vaulted chest)
  - Magnetic edge snapping (`snap_window_position`) and resize grip helpers
  - Rotating Warframe-styled `WorkingSpinnerWidget`
  - `DraggableOverlayBase` click-through translucent overlay window base
"""

from __future__ import annotations

import ctypes
import sys
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from PyQt6.QtCore import QEvent, QPoint, QRect, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QGuiApplication, QImage, QMouseEvent, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import (
    QFrame,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from src.focus_watcher import clamp_window_to_screen, get_target_screen
from src.i18n import I18N
from src.settings_manager import (
    DEFAULT_OVERLAY_FONT_PX,
    DEFAULT_THEME_PRESET,
    clamp_overlay_font_size,
    hex_to_rgba,
    resolve_safe_theme_tokens_from_colors,
    resolve_theme_colors,
)


def _resolve_target_screen(game_rect=None):
    compat = sys.modules.get("src.companion_overlays")
    fn = getattr(compat, "get_target_screen", None) if compat is not None else None
    if callable(fn) and fn is not get_target_screen:
        return fn(game_rect)
    return get_target_screen(game_rect)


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
    return Path(__file__).resolve().parent.parent.parent / "assets" / "icons" / fname


def get_relic_rank_icon_path(rank: int) -> Path:
    """Resolve `assets/icons/relic_rank1_gold.png` or `relic_rank2_silver.png` (supports PyInstaller `_MEIPASS`)."""
    fname = "relic_rank1_gold.png" if int(rank) == 1 else "relic_rank2_silver.png"
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        cand = Path(meipass) / "assets" / "icons" / fname
        if cand.is_file():
            return cand
    return Path(__file__).resolve().parent.parent.parent / "assets" / "icons" / fname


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
    return Path(__file__).resolve().parent.parent.parent / "assets" / "vaulted_chest.png"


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
    return Path(__file__).resolve().parent.parent.parent / "assets" / "icons" / "working_spinner.gif"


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
        screen = _resolve_target_screen() or self.screen()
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

        screen = _resolve_target_screen() or self.screen()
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
        target_sc = screen or _resolve_target_screen() or self.screen()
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
