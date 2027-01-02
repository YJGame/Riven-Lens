"""Independent draggable Warframe.market price & Reroll Synergy companion overlay windows."""

from __future__ import annotations

import html
from typing import Dict, List, Optional

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout

from src.evaluator import RerollSynergyAlert
from src.i18n import I18N, SUPPORTED_LANGS
from src.overlays.base import (
    DraggableOverlayBase,
    WorkingSpinnerWidget,
    _make_px_font,
    _resolve_target_screen,
    _ui_font_family,
    get_currency_icon_path,
)
from src.settings_manager import (
    DEFAULT_OVERLAY_FONT_PX,
    clamp_overlay_font_size,
    hex_to_rgba,
)
from src.wm_client import WMMarketReport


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
        screen = _resolve_target_screen() or self.screen()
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
        screen = _resolve_target_screen() or self.screen()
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
        is_zh = self._lang in ("zh_CN", "zh_TW")
        sample = RerollSynergyAlert(
            source_side_label="[新循环]" if is_zh else "[New Roll]",
            weapon_name="托里德" if is_zh else "Torid",
            combo_label_zh="三正一负",
            combo_label_en="3 Pos + 1 Neg",
            s_grade_stats=(
                ["+196.4% 暴击几率 (96%)", "+156.8% 暴击伤害 (95%)"]
                if is_zh
                else ["+196.4% Crit Chance (96%)", "+156.8% Crit Damage (95%)"]
            ),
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
