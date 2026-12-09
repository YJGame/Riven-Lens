"""Manual Warframe.market Riven Listing Copy Assistant (`📤 上架复制`).

Pure local clipboard helper (zero authentication, zero browser automation, zero JWT):
  - Formats the most recently recognized Riven card in Warframe.market's Create Auction
    form order (Weapon -> Riven Suffix -> Polarity / MR / Rerolls / Rank -> Attributes).
  - Provides per-field Copy buttons, a one-click Copy All Text button, and an Open WM
    Create Auction Page button (`https://warframe.market/auctions/create`).
  - Stays on top (`WindowStaysOnTopHint`) for easy side-by-side manual entry and
    destroys itself cleanly on close (`WA_DeleteOnClose`).
"""

from __future__ import annotations

import webbrowser
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QGuiApplication
from PyQt6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from src.i18n import I18N
from src.overlay_ui import EvaluatedRivenCard
from src.settings_manager import (
    DEFAULT_OVERLAY_FONT_PX,
    DEFAULT_THEME_PRESET,
    clamp_overlay_font_size,
    resolve_theme_colors,
    scale_ui_font_px,
)
from src.trade_helper import (
    WM_AUCTION_CREATE_WEB_URL,
    resolve_polarity_display,
    resolve_riven_attr_display,
)
from src.wm_client import CANONICAL_ZH_TO_WM_SLUG


def _is_zh(lang: str) -> bool:
    return lang in ("zh_CN", "zh_TW")


def _t(lang: str, zh: str, en: str) -> str:
    return zh if _is_zh(lang) else en


def _blend_hex(c1_hex: str, c2_hex: str, ratio: float) -> str:
    a = QColor(c1_hex)
    b = QColor(c2_hex)
    r = max(0, min(255, int(round(a.red() * (1.0 - ratio) + b.red() * ratio))))
    g = max(0, min(255, int(round(a.green() * (1.0 - ratio) + b.green() * ratio))))
    bl = max(0, min(255, int(round(a.blue() * (1.0 - ratio) + b.blue() * ratio))))
    return f"#{r:02X}{g:02X}{bl:02X}"


def _rgba_str(c_hex: str, alpha: float) -> str:
    c = QColor(c_hex)
    a = max(0, min(255, int(round(alpha * 255))))
    return f"rgba({c.red()}, {c.green()}, {c.blue()}, {a})"


def _contrast_text_hex(bg_hex: str) -> str:
    c = QColor(bg_hex)
    lum = 0.299 * c.red() + 0.587 * c.green() + 0.114 * c.blue()
    return "#0B0F19" if lum >= 150 else "#FFFFFF"


def _format_clean_number(value: float) -> str:
    """Format a stat number cleanly without redundant trailing `.0`."""
    if abs(value - round(value)) < 0.05:
        return str(int(round(value)))
    return f"{value:.1f}"


@dataclass(frozen=True)
class RivenListingCopyStat:
    """One formatted positive/negative Riven stat row for WM manual listing entry."""

    en_name: str
    zh_name: str
    wm_slug: str
    copy_value: str       # Numeric text ready to paste into WM input (e.g. "196.4" or "-58.6")
    display_value: str    # Formatted display with sign & unit (e.g. "+196.4%" or "-58.6%")
    is_negative: bool


@dataclass
class RivenListingCopyPayload:
    """Structured WM manual-listing copy payload derived from an `EvaluatedRivenCard`."""

    weapon_en: str
    weapon_zh: str
    weapon_slug: str
    riven_suffix: str
    polarity_zh: str
    polarity_en: str
    mastery_rank: Optional[int]
    reroll_count: Optional[int]
    mod_rank: Optional[int]
    stats: List[RivenListingCopyStat] = field(default_factory=list)
    full_text: str = ""


def build_riven_listing_copy_payload(
    card: EvaluatedRivenCard,
    *,
    lang: str = "zh_CN",
) -> RivenListingCopyPayload:
    """Convert an `EvaluatedRivenCard` into WM-ordered copyable fields & full trade text."""
    riven = card.riven
    ev = card.evaluation

    weapon_zh = (ev.weapon_name or riven.weapon_name or "").strip()
    weapon_slug = (ev.weapon_slug or "").strip().lower()
    weapon_en = (
        ev.weapon_name_en
        or (weapon_slug.replace("_", " ").title() if weapon_slug else "")
        or weapon_zh
    ).strip()

    suffix = (riven.riven_suffix or "").strip()
    if not suffix and riven.riven_name:
        rn = riven.riven_name.strip()
        for prefix in (weapon_zh, weapon_en):
            if prefix and rn.lower().startswith(prefix.lower()):
                cand = rn[len(prefix) :].strip()
                if cand:
                    suffix = cand
                    break

    raw_pol = str(getattr(riven, "polarity", "") or "").strip().lower()
    if raw_pol:
        pol_zh, pol_en = resolve_polarity_display(raw_pol)
    else:
        pol_zh = "未识别（请在游戏内对照点选）"
        pol_en = "Not detected (select in-game)"

    mr = riven.mastery_rank
    rerolls = riven.reroll_count
    rank = riven.mod_rank if riven.mod_rank is not None else getattr(ev, "mod_rank", None)

    stats_out: List[RivenListingCopyStat] = []
    for st in riven.stats:
        zh_name = (st.stat_name or st.raw_name or "").strip()
        wm_slug = CANONICAL_ZH_TO_WM_SLUG.get(zh_name, "")
        if wm_slug:
            _attr_zh, en_name, _unit = resolve_riven_attr_display(wm_slug)
        else:
            en_name = I18N.stat_name(zh_name, "en_US") or zh_name

        # Numeric value formatted for WM's numeric input field
        abs_num = _format_clean_number(abs(st.value))
        if st.sign == "x":
            # Faction damage multiplier (e.g. x1.45 -> +45% or x0.78 -> -22%)
            pct_val = (st.value - 1.0) * 100.0
            copy_val = _format_clean_number(pct_val)
            disp_val = f"x{st.value:.2f}"
        else:
            signed_sign = "-" if st.sign == "-" else ""
            copy_val = f"{signed_sign}{abs_num}"
            disp_sign = "-" if st.sign == "-" else "+"
            unit_str = st.unit or ""
            disp_val = f"{disp_sign}{abs_num}{unit_str}"

        stats_out.append(
            RivenListingCopyStat(
                en_name=en_name,
                zh_name=zh_name,
                wm_slug=wm_slug,
                copy_value=copy_val,
                display_value=disp_val,
                is_negative=bool(st.is_negative),
            )
        )

    use_zh = _is_zh(lang)
    w_title = weapon_zh if (use_zh and weapon_zh) else weapon_en
    card_title = f"[{w_title} {suffix}]" if suffix else f"[{w_title}]"
    stat_parts = [
        f"{s.display_value} {s.zh_name if use_zh else s.en_name}"
        for s in stats_out
    ]
    meta_parts: List[str] = []
    if rerolls is not None:
        meta_parts.append(f"{rerolls}洗" if use_zh else f"{rerolls}r")
    if mr is not None:
        meta_parts.append(f"MR{mr}")
    if rank is not None:
        meta_parts.append(f"R{rank}")
    full_chunks = ["出紫卡" if use_zh else "WTS", card_title]
    if stat_parts:
        full_chunks.append(" | ".join(stat_parts))
    if meta_parts:
        full_chunks.append("(" + " ".join(meta_parts) + ")")
    full_text = " ".join(full_chunks)

    return RivenListingCopyPayload(
        weapon_en=weapon_en,
        weapon_zh=weapon_zh,
        weapon_slug=weapon_slug,
        riven_suffix=suffix,
        polarity_zh=pol_zh,
        polarity_en=pol_en,
        mastery_rank=mr,
        reroll_count=rerolls,
        mod_rank=rank,
        stats=stats_out,
        full_text=full_text,
    )


class RivenListingCopyDialog(QDialog):
    """Lightweight always-on-top assistant dialog for manually posting a Riven on WM."""

    open_url_requested = pyqtSignal(str)

    def __init__(
        self,
        card: EvaluatedRivenCard,
        *,
        lang: str = "zh_CN",
        theme_colors: Optional[Dict[str, str]] = None,
        font_px: int = DEFAULT_OVERLAY_FONT_PX,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._lang = lang
        self._theme_colors = dict(theme_colors or resolve_theme_colors(DEFAULT_THEME_PRESET))
        self._font_px = clamp_overlay_font_size(font_px)
        self._payload = build_riven_listing_copy_payload(card, lang=lang)

        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setWindowFlags(
            self.windowFlags()
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowCloseButtonHint
        )
        self.setWindowTitle(_t(lang, "📤 手动上架复制助手 — warframe.market", "📤 Manual Listing Copy Assistant — WM"))
        self.setMinimumWidth(460)
        self.resize(520, 520)

        self._toast_timer = QTimer(self)
        self._toast_timer.setSingleShot(True)
        self._toast_timer.setInterval(2000)
        self._toast_timer.timeout.connect(self._clear_toast)

        self._build_ui()
        self._apply_theme()

    @property
    def payload(self) -> RivenListingCopyPayload:
        return self._payload

    def _fpx(self, base_px: int) -> int:
        return scale_ui_font_px(base_px, self._font_px)

    def _build_ui(self) -> None:
        lang = self._lang
        p = self._payload

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(10)

        lbl_hint = QLabel(
            _t(
                lang,
                "按 warframe.market 发布页顺序整理，点击右侧按钮逐项复制粘贴（纯本地辅助，不保存任何账号信息）：",
                "Ordered to match warframe.market's Create Auction form (pure local clipboard helper):",
            )
        )
        lbl_hint.setObjectName("ListingHint")
        lbl_hint.setWordWrap(True)
        root.addWidget(lbl_hint)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        container = QWidget()
        body = QVBoxLayout(container)
        body.setContentsMargins(0, 0, 4, 0)
        body.setSpacing(8)
        scroll.setWidget(container)
        root.addWidget(scroll, stretch=1)

        # 1. Weapon Name
        weapon_sub = p.weapon_zh if (p.weapon_zh and p.weapon_zh.lower() != p.weapon_en.lower()) else ""
        body.addWidget(
            self._make_copy_card(
                title=_t(lang, "1. 武器名 (Weapon)", "1. Weapon"),
                main_text=p.weapon_en or "-",
                sub_text=weapon_sub,
                copy_value=p.weapon_en,
                copy_label=_t(lang, "复制", "Copy"),
            )
        )

        # 2. Riven Suffix
        body.addWidget(
            self._make_copy_card(
                title=_t(lang, "2. 紫卡后缀名 (Riven Name)", "2. Riven Name"),
                main_text=p.riven_suffix or _t(lang, "（未识别后缀）", "(Not detected)"),
                sub_text="",
                copy_value=p.riven_suffix,
                copy_label=_t(lang, "复制", "Copy"),
            )
        )

        # 3. Base Info: Polarity / MR / Rerolls / Rank
        base_card = QFrame()
        base_card.setObjectName("ListingFieldCard")
        base_lay = QVBoxLayout(base_card)
        base_lay.setContentsMargins(10, 8, 10, 8)
        base_lay.setSpacing(4)

        lbl_base_hdr = QLabel(_t(lang, "3. 基础属性（对照网页点选）", "3. Base Properties"))
        lbl_base_hdr.setObjectName("ListingFieldTitle")
        base_lay.addWidget(lbl_base_hdr)

        pol_txt = p.polarity_zh if _is_zh(lang) else p.polarity_en
        mr_txt = str(p.mastery_rank) if p.mastery_rank is not None else "-"
        reroll_txt = str(p.reroll_count) if p.reroll_count is not None else "-"
        rank_txt = f"{p.mod_rank}/8" if p.mod_rank is not None else "-"

        info_row = QHBoxLayout()
        info_row.setSpacing(12)
        for k_lbl, v_lbl in (
            (_t(lang, "极性", "Polarity"), pol_txt),
            (_t(lang, "段位 (MR)", "MR"), mr_txt),
            (_t(lang, "洗次", "Rerolls"), reroll_txt),
            (_t(lang, "等级", "Rank"), rank_txt),
        ):
            lbl_kv = QLabel(f"<b>{k_lbl}:</b> {v_lbl}")
            lbl_kv.setObjectName("ListingMetaVal")
            lbl_kv.setTextFormat(Qt.TextFormat.RichText)
            info_row.addWidget(lbl_kv)
        info_row.addStretch(1)
        base_lay.addLayout(info_row)
        body.addWidget(base_card)

        # 4. Attributes list
        stats_card = QFrame()
        stats_card.setObjectName("ListingFieldCard")
        stats_lay = QVBoxLayout(stats_card)
        stats_lay.setContentsMargins(10, 8, 10, 8)
        stats_lay.setSpacing(6)

        lbl_stats_hdr = QLabel(_t(lang, "4. 词条列表 (Attributes)", "4. Attributes"))
        lbl_stats_hdr.setObjectName("ListingFieldTitle")
        stats_lay.addWidget(lbl_stats_hdr)

        if p.stats:
            for st in p.stats:
                row_w = QFrame()
                row_w.setObjectName("ListingStatRow")
                rl = QHBoxLayout(row_w)
                rl.setContentsMargins(8, 5, 8, 5)
                rl.setSpacing(8)

                val_color = "#FDA4AF" if st.is_negative else "#86EFAC"
                sign_tag = _t(lang, "负", "NEG") if st.is_negative else _t(lang, "正", "POS")
                lbl_tag = QLabel(sign_tag)
                lbl_tag.setStyleSheet(
                    f"color: {val_color}; font-weight: bold; background: transparent; border: none;"
                )
                rl.addWidget(lbl_tag)

                text_col = QVBoxLayout()
                text_col.setSpacing(1)
                lbl_en = QLabel(f"{st.en_name}  ({st.display_value})")
                lbl_en.setObjectName("ListingMainVal")
                lbl_en.setStyleSheet(f"color: {val_color}; font-weight: 600; background: transparent;")
                text_col.addWidget(lbl_en)
                if st.zh_name and st.zh_name.lower() != st.en_name.lower():
                    lbl_zh = QLabel(st.zh_name)
                    lbl_zh.setObjectName("ListingSubVal")
                    text_col.addWidget(lbl_zh)
                rl.addLayout(text_col, stretch=1)

                btn_copy_val = QPushButton(_t(lang, "复制数值", "Copy Val"))
                btn_copy_val.setObjectName("ListingCopyBtn")
                btn_copy_val.setCursor(Qt.CursorShape.PointingHandCursor)
                btn_copy_val.setToolTip(_t(lang, f"复制数值：{st.copy_value}", f"Copy value: {st.copy_value}"))
                btn_copy_val.clicked.connect(lambda _=False, v=st.copy_value: self._copy_text(v))
                rl.addWidget(btn_copy_val)

                btn_copy_name = QPushButton(_t(lang, "复制词条", "Copy Stat"))
                btn_copy_name.setObjectName("ListingCopyBtn")
                btn_copy_name.setCursor(Qt.CursorShape.PointingHandCursor)
                btn_copy_name.setToolTip(_t(lang, f"复制英文词条名：{st.en_name}", f"Copy stat: {st.en_name}"))
                btn_copy_name.clicked.connect(lambda _=False, n=st.en_name: self._copy_text(n))
                rl.addWidget(btn_copy_name)

                stats_lay.addWidget(row_w)
        else:
            lbl_no_stats = QLabel(_t(lang, "未识别到词条", "No attributes detected"))
            lbl_no_stats.setObjectName("ListingSubVal")
            stats_lay.addWidget(lbl_no_stats)

        body.addWidget(stats_card)
        body.addStretch(1)

        # Toast feedback line
        self._lbl_toast = QLabel("")
        self._lbl_toast.setObjectName("ListingToast")
        self._lbl_toast.hide()
        root.addWidget(self._lbl_toast)

        # Bottom quick actions
        bot = QHBoxLayout()
        bot.setSpacing(8)

        self._btn_copy_all = QPushButton(_t(lang, "📋 复制全部文本", "📋 Copy All Text"))
        self._btn_copy_all.setObjectName("ListingAccentBtn")
        self._btn_copy_all.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_copy_all.clicked.connect(lambda: self._copy_text(self._payload.full_text))
        bot.addWidget(self._btn_copy_all, stretch=1)

        self._btn_open_create = QPushButton(_t(lang, "🌐 打开 WM 发布页", "🌐 Open WM Create Page"))
        self._btn_open_create.setObjectName("ListingAccentBtn")
        self._btn_open_create.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_open_create.clicked.connect(self._on_open_create_page)
        bot.addWidget(self._btn_open_create, stretch=1)

        btn_close = QPushButton(_t(lang, "关闭", "Close"))
        btn_close.setObjectName("ListingCopyBtn")
        btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_close.clicked.connect(self.close)
        bot.addWidget(btn_close)

        root.addLayout(bot)

    def _make_copy_card(
        self,
        *,
        title: str,
        main_text: str,
        sub_text: str,
        copy_value: str,
        copy_label: str,
    ) -> QFrame:
        card = QFrame()
        card.setObjectName("ListingFieldCard")
        lay = QHBoxLayout(card)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(8)

        col = QVBoxLayout()
        col.setSpacing(2)
        lbl_t = QLabel(title)
        lbl_t.setObjectName("ListingFieldTitle")
        col.addWidget(lbl_t)

        lbl_m = QLabel(main_text)
        lbl_m.setObjectName("ListingMainVal")
        lbl_m.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        col.addWidget(lbl_m)

        if sub_text:
            lbl_s = QLabel(sub_text)
            lbl_s.setObjectName("ListingSubVal")
            col.addWidget(lbl_s)
        lay.addLayout(col, stretch=1)

        btn = QPushButton(copy_label)
        btn.setObjectName("ListingCopyBtn")
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setEnabled(bool(copy_value))
        btn.clicked.connect(lambda _=False, v=copy_value: self._copy_text(v))
        lay.addWidget(btn)
        return card

    def _apply_theme(self) -> None:
        colors = self._theme_colors or resolve_theme_colors(DEFAULT_THEME_PRESET)
        bg = colors.get("bg", "#120C20")
        border = colors.get("border", "#A876FF")
        accent = colors.get("accent", "#FFD166")
        text = colors.get("text", "#F3ECFF")

        surface = _blend_hex(bg, "#FFFFFF", 0.06)
        surface_row = _blend_hex(bg, "#FFFFFF", 0.03)
        border_soft = _blend_hex(bg, border, 0.45)
        border_dim = _blend_hex(bg, border, 0.28)
        muted = _rgba_str(text, 0.62)
        accent_bg = _blend_hex(bg, accent, 0.24)
        hover_bg = _blend_hex(bg, border, 0.22)
        accent_fg = _contrast_text_hex(accent)

        f13 = self._fpx(13)
        f12 = self._fpx(12)
        f11 = self._fpx(11)

        self.setStyleSheet(
            f"""
            QDialog {{
                background-color: {bg};
                color: {text};
                font-family: "Microsoft YaHei UI", "Segoe UI";
                font-size: {f12}px;
            }}
            QScrollArea {{
                background: transparent;
                border: none;
            }}
            QLabel#ListingHint {{
                color: {muted};
                font-size: {f11}px;
                background: transparent;
            }}
            QFrame#ListingFieldCard {{
                background-color: {surface};
                border: 1px solid {border_dim};
                border-radius: 8px;
            }}
            QFrame#ListingStatRow {{
                background-color: {surface_row};
                border: 1px solid {border_dim};
                border-radius: 6px;
            }}
            QLabel#ListingFieldTitle {{
                color: {accent};
                font-size: {f11}px;
                font-weight: bold;
                background: transparent;
            }}
            QLabel#ListingMainVal {{
                color: {text};
                font-size: {f13}px;
                font-weight: 600;
                background: transparent;
            }}
            QLabel#ListingMetaVal {{
                color: {text};
                font-size: {f12}px;
                background: transparent;
            }}
            QLabel#ListingSubVal {{
                color: {muted};
                font-size: {f11}px;
                background: transparent;
            }}
            QLabel#ListingToast {{
                color: #6EE7B7;
                font-size: {f11}px;
                font-weight: bold;
                background: transparent;
            }}
            QPushButton#ListingCopyBtn {{
                background-color: {accent_bg};
                color: {text};
                border: 1px solid {border_soft};
                border-radius: 6px;
                padding: 4px 10px;
                font-size: {f11}px;
                font-weight: 600;
                outline: none;
            }}
            QPushButton#ListingCopyBtn:hover {{
                background-color: {hover_bg};
                border-color: {accent};
                color: {accent};
            }}
            QPushButton#ListingCopyBtn:disabled {{
                color: {muted};
                border-color: {border_dim};
            }}
            QPushButton#ListingAccentBtn {{
                background-color: {accent};
                color: {accent_fg};
                border: 1px solid {accent};
                border-radius: 6px;
                padding: 6px 12px;
                font-size: {f12}px;
                font-weight: bold;
                outline: none;
            }}
            QPushButton#ListingAccentBtn:hover {{
                background-color: {hover_bg};
                color: {text};
                border-color: {accent};
            }}
            """
        )

    def _copy_text(self, value: str) -> None:
        txt = str(value or "").strip()
        if not txt:
            return
        cb = QGuiApplication.clipboard()
        if cb is not None:
            cb.setText(txt)
        preview = txt if len(txt) <= 42 else (txt[:39] + "...")
        self._lbl_toast.setText(_t(self._lang, f"✓ 已复制：{preview}", f"✓ Copied: {preview}"))
        self._lbl_toast.show()
        self._toast_timer.start()

    def _clear_toast(self) -> None:
        self._lbl_toast.clear()
        self._lbl_toast.hide()

    def _on_open_create_page(self) -> None:
        if self.receivers(self.open_url_requested) > 0:
            self.open_url_requested.emit(WM_AUCTION_CREATE_WEB_URL)
        else:
            try:
                webbrowser.open(WM_AUCTION_CREATE_WEB_URL)
            except Exception:
                pass
