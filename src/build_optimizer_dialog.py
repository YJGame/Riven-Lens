"""Themed Interactive Riven-Aware Local Build Optimizer dialog for 裂罅透镜 (Riven Lens).

Features:
  - Full WFCD + Warframe.market verified Mod & Weapon Arcane catalog per weapon class.
  - Weapon-exclusive Mods (e.g. `晴日伞 膛线`, `酸性弹药`, `散射正义`, `分裂飞行`, `易爆速返`)
    ONLY appear when the matching weapon is scanned, organized in a dedicated「★ 武器专属」category.
  - Cascading hover-category QMenu (`分类 ▾`): hovering over any category pops out its Mods
    immediately with stat previews.
  - Non-clobbering live search input: typing e.g. "腐蚀" keeps "腐蚀" clearly displayed in the
    input box while showing a non-focus-stealing popup of matching Toxin + Electricity Mods until
    the user picks one.
  - Signature Warframe Riven Purple card (#8) + per-card exact stat values + overall build stat bar.
"""

from __future__ import annotations

import re
from typing import Dict, List, Optional, Sequence, Tuple

from PyQt6.QtCore import QEvent, QMimeData, QPoint, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QDrag, QFont, QGuiApplication, QIcon, QPixmap
from PyQt6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from src.icon_manager import IconManager, normalize_polarity_key
from src.build_optimizer import (
    ARCHETYPE_AUTO,
    ARCHETYPE_INCARNON_META,
    ARCHETYPE_LABELS_EN,
    ARCHETYPE_LABELS_ZH,
    ARCHETYPE_NON_CRIT,
    ARCHETYPE_STANDARD,
    POLARITY_DISPLAY,
    PROGENITOR_ELEMENTS,
    PROGENITOR_LABELS_EN,
    PROGENITOR_LABELS_ZH,
    SCENARIO_KEYS,
    SCENARIO_STEEL_PATH,
    ArcaneDef,
    BuildOptimizationResult,
    BuildStatSummary,
    ModDef,
    WeaponVariantInfo,
    apply_variant_to_evaluation,
    calc_effective_drain,
    categorize_mods_for_menu,
    categorize_weapons_for_menu,
    evaluate_custom_build_for_riven,
    format_mod_stats,
    get_arcane_pool,
    get_available_archetypes_for_weapon,
    get_default_progenitor_element,
    get_exilus_pool,
    get_mod_pool,
    get_weapon_variants,
    is_progenitor_weapon,
    lookup_mod_polarity_and_drain,
    match_mod_search,
    optimize_build_for_riven,
)
from src.build_sp_engine import _apply_incarnon_override, optimize_around_pinned_mods, optimize_sp_baseline_build
from src.build_updater import (
    BUILD_TIER_SP_READY,
    BUILD_TIER_STARTER,
    BuildCatalogRepository,
)
from src.data_updater import HotDataManager, load_data_versions
from src.evaluator import RivenEvaluation, StatEvaluation
from src.i18n import I18N, SUPPORTED_LANGS
from src.riven_parser import RivenData
from src.settings_manager import (
    DEFAULT_OVERLAY_FONT_PX,
    DEFAULT_THEME_PRESET,
    UserSettings,
    build_themed_tooltip_qss,
    clamp_overlay_font_size,
    resolve_theme_colors,
)
from src.theme_tokens import resolve_safe_theme_tokens_from_colors
from src.tray_manager import load_app_icon

_ROLE_ITEM_ID = int(Qt.ItemDataRole.UserRole) + 1


def _blend_hex(c1_hex: str, c2_hex: str, ratio: float) -> str:
    a = QColor(c1_hex)
    b = QColor(c2_hex)
    r = max(0, min(255, int(round(a.red() * (1.0 - ratio) + b.red() * ratio))))
    g = max(0, min(255, int(round(a.green() * (1.0 - ratio) + b.green() * ratio))))
    bl = max(0, min(255, int(round(a.blue() * (1.0 - ratio) + b.blue() * ratio))))
    return f"#{r:02X}{g:02X}{bl:02X}"


def _contrast_text_hex(bg_hex: str) -> str:
    c = QColor(bg_hex)
    lum = 0.299 * c.red() + 0.587 * c.green() + 0.114 * c.blue()
    return "#0B0F19" if lum >= 150 else "#FFFFFF"


def _format_riven_stat_line(se: StatEvaluation, lang: str) -> str:
    name = I18N.stat_name(se.stat_name, lang)
    val = float(se.value)
    if se.sign == "x":
        return f"x{val:.2f} {name}"
    sign = "-" if se.is_negative else "+"
    unit = (se.unit or "").strip()
    if unit == "%":
        return f"{sign}{abs(val):.1f}% {name}"
    if unit:
        return f"{sign}{abs(val):.1f}{unit} {name}"
    return f"{sign}{abs(val):.1f} {name}"


class CategorySearchSelector(QWidget):
    """Combined non-clobbering live search QLineEdit + cascading hover-category QMenu button.

    - Typing (e.g. "腐蚀") keeps the typed query visibly shown in the QLineEdit without
      ever overwriting it, while displaying a non-activating floating result list below until
      the user chooses an item (or cancels with Esc / focus-out).
    - Clicking the `▾` button opens a cascading QMenu of top-level categories where hovering
      over any category automatically expands its submenu of Mods.
    """

    item_id_selected = pyqtSignal(str)  # emits "" for empty/none

    def __init__(
        self,
        *,
        weapon_class: str = "rifle",
        theme_colors: Optional[Dict[str, str]] = None,
        font_px: int = 12,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._weapon_class = weapon_class
        self._theme_colors = theme_colors or resolve_theme_colors(DEFAULT_THEME_PRESET)
        self._font_px = max(10, min(18, int(font_px)))
        self._lang = "zh_CN"
        self._mode = "mod"  # "mod" | "arcane" | "weapon"
        self._mods: List[ModDef] = []
        self._arcanes: List[ArcaneDef] = []
        self._weapons: List[WeaponVariantInfo] = []
        self._empty_label = ""
        self._current_id = ""
        self._current_label = ""
        self._is_searching = False
        self._syncing = False
        self._active_menu: Optional[QMenu] = None

        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(3)

        self._edit = QLineEdit(self)
        self._edit.setClearButtonEnabled(False)
        self._edit.textEdited.connect(self._on_text_edited)
        self._edit.returnPressed.connect(self._on_return_pressed)
        self._edit.installEventFilter(self)
        lay.addWidget(self._edit, stretch=1)

        self._btn_menu = QToolButton(self)
        self._btn_menu.setText("▾")
        self._btn_menu.setFixedWidth(max(24, int(round(self._font_px * 2.0))))
        self._btn_menu.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_menu.clicked.connect(self.open_category_menu)
        lay.addWidget(self._btn_menu)

        # Non-activating floating search results popup (parented to self so it never leaks)
        self._popup = QListWidget(self)
        self._popup.setWindowFlags(Qt.WindowType.ToolTip | Qt.WindowType.FramelessWindowHint)
        self._popup.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self._popup.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._popup.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._popup.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self._popup.itemClicked.connect(self._on_popup_item_clicked)
        self._focus_out_timer = QTimer(self)
        self._focus_out_timer.setSingleShot(True)
        self._focus_out_timer.setInterval(140)
        self._focus_out_timer.timeout.connect(self._handle_deferred_focus_out)
        self._apply_selector_style()

    def _apply_selector_style(self) -> None:
        tokens = resolve_safe_theme_tokens_from_colors(
            self._theme_colors or resolve_theme_colors(DEFAULT_THEME_PRESET)
        )
        bg = str(tokens["bg_canvas"])
        border = str(tokens["border"])
        accent = str(tokens["accent"])
        text = str(tokens["text"])
        is_light = bool(tokens["is_light"])
        is_brutal = bool(tokens["is_paper_brutal"])
        input_bg = "#FFFFFF" if is_light else _blend_hex(bg, "#000000", 0.28)
        border_soft = (
            "#181818"
            if is_brutal
            else (str(tokens["border_elevated"]) if is_light else _blend_hex(bg, border, 0.50))
        )
        btn_bg = "#FBF8F3" if is_brutal else (str(tokens["bg_elevated"]) if is_light else _blend_hex(bg, border, 0.24))
        btn_hover = "#EFE8DB" if is_brutal else _blend_hex(bg, border, 0.25 if is_light else 0.45)
        sel_bg = str(tokens["accent"]) if is_brutal else _blend_hex(bg, border, 0.65)
        sel_fg = str(tokens["accent_fg"]) if is_brutal else _contrast_text_hex(sel_bg)
        rad = "2px" if is_brutal else "5px"

        fpx = self._font_px
        self._btn_menu.setFixedWidth(max(24, int(round(fpx * 2.0))))
        self._edit.setStyleSheet(
            f"""
            QLineEdit {{
                background-color: {input_bg};
                color: {text};
                border: 1px solid {border_soft};
                border-radius: {rad};
                padding: 4px 7px;
                font-size: {fpx}px;
                font-weight: 600;
            }}
            QLineEdit:hover, QLineEdit:focus {{
                border-color: {accent};
            }}
            """
        )
        self._btn_menu.setStyleSheet(
            f"""
            QToolButton {{
                background-color: {btn_bg};
                color: {tokens['accent_text']};
                border: 1px solid {border_soft};
                border-radius: {rad};
                padding: 3px 2px;
                font-size: {fpx}px;
                font-weight: bold;
            }}
            QToolButton:hover {{
                background-color: {btn_hover};
                border-color: {accent};
            }}
            """
        )
        self._popup.setStyleSheet(
            f"""
            QListWidget {{
                background-color: {'#FFFFFF' if is_light else bg};
                color: {text};
                border: 1.5px solid {accent};
                border-radius: {'2px' if is_brutal else '6px'};
                padding: 3px;
                font-size: {fpx}px;
            }}
            QListWidget::item {{
                padding: 5px 8px;
                border-radius: {'2px' if is_brutal else '4px'};
            }}
            QListWidget::item:selected, QListWidget::item:hover {{
                background-color: {sel_bg};
                color: {sel_fg};
            }}
            """
        )

    def set_theme_colors(self, colors: Dict[str, str]) -> None:
        self._theme_colors = colors
        self._apply_selector_style()

    def set_font_px(self, px: int) -> None:
        self._font_px = max(10, min(18, int(px)))
        self._apply_selector_style()

    def populate_mods(
        self,
        mods: Sequence[ModDef],
        *,
        empty_label: str,
        placeholder: str,
        lang: str,
        selected_id: Optional[str],
    ) -> None:
        self._mode = "mod"
        self._lang = lang
        self._mods = list(mods)
        self._arcanes = []
        self._empty_label = empty_label
        self._edit.setPlaceholderText(placeholder)
        self._btn_menu.setToolTip(
            "按大分类选择 Mod（鼠标悬停自动展开）" if lang in ("zh_CN", "zh_TW") else "Browse Mods by category (hover to expand)"
        )
        self._set_selected_id(selected_id or "")

    def populate_arcanes(
        self,
        arcanes: Sequence[ArcaneDef],
        *,
        none_label: str,
        placeholder: str,
        lang: str,
        selected_id: Optional[str],
    ) -> None:
        self._mode = "arcane"
        self._lang = lang
        self._mods = []
        self._arcanes = list(arcanes)
        self._weapons = []
        self._empty_label = none_label
        self._edit.setPlaceholderText(placeholder)
        self._btn_menu.setToolTip(
            "展开全部赋能列表" if lang in ("zh_CN", "zh_TW") else "Browse all Arcanes"
        )
        self._set_selected_id(selected_id or "")

    def populate_weapons(
        self,
        weapons: Sequence[WeaponVariantInfo],
        *,
        placeholder: str,
        lang: str,
        selected_slug: Optional[str],
    ) -> None:
        self._mode = "weapon"
        self._lang = lang
        self._mods = []
        self._arcanes = []
        self._weapons = list(weapons)
        self._empty_label = ""
        self._edit.setPlaceholderText(placeholder)
        self._btn_menu.setToolTip(
            "按分类选择武器 / 战甲 / 同伴（鼠标悬停自动展开）"
            if lang in ("zh_CN", "zh_TW")
            else "Browse Weapons / Warframes / Companions by category (hover to expand)"
        )
        self._set_selected_id(selected_slug or "")

    def current_id(self) -> str:
        return self._current_id

    def _fmt_weapon_label(self, w: WeaponVariantInfo) -> str:
        is_zh = self._lang in ("zh_CN", "zh_TW")
        if not is_zh:
            return w.name_en
        if w.name_en and w.name_en.lower() in (w.name_zh or "").lower():
            return w.name_zh
        return f"{w.name_zh} ({w.name_en})" if w.name_en else w.name_zh

    def _label_for_id(self, target_id: str) -> str:
        is_zh = self._lang in ("zh_CN", "zh_TW")
        if not target_id:
            return self._empty_label
        if self._mode == "mod":
            for m in self._mods:
                if m.id == target_id:
                    return m.name_zh if is_zh else m.name_en
        elif self._mode == "weapon":
            for w in self._weapons:
                if w.slug == target_id:
                    return self._fmt_weapon_label(w)
            # Support variant slugs resolved from search (e.g. 'silva_and_aegis' when family top is 'silva_aegis_prime')
            from src.build_optimizer import _load_variant_families

            by_fam, slug_to_fam = _load_variant_families()
            fk = slug_to_fam.get(target_id)
            if fk and fk in by_fam:
                for v in by_fam[fk]:
                    if v.slug == target_id:
                        return self._fmt_weapon_label(v)
        else:
            for a in self._arcanes:
                if a.id == target_id:
                    return f"{a.name_zh} ({a.name_en})" if is_zh else a.name_en
        return self._empty_label

    def _set_selected_id(self, target_id: str) -> None:
        self._syncing = True
        try:
            self._current_id = target_id
            self._current_label = self._label_for_id(target_id)
            self._is_searching = False
            self._popup.hide()
            self._edit.setText(self._current_label)
            self._edit.setCursorPosition(0)
        finally:
            self._syncing = False

    def current_text(self) -> str:
        return self._edit.text()

    def search_matching_ids(self, query: str) -> List[str]:
        """Return all matching item IDs for `query` (also updates popup if called during typing)."""
        q = (query or "").strip()
        if self._mode == "mod":
            if not q:
                return [m.id for m in self._mods]
            return [m.id for m in self._mods if match_mod_search(m, q, self._weapon_class)]
        if self._mode == "weapon":
            if not q:
                return [w.slug for w in self._weapons]
            from src.build_optimizer import get_weapon_variants

            toks = q.lower().split()
            out_w: List[str] = []
            seen_w: Set[str] = set()
            for w in self._weapons:
                blob = f"{w.name_zh} {w.name_en} {w.slug} {w.weapon_class}".lower()
                if all(t in blob for t in toks):
                    if w.slug not in seen_w:
                        out_w.append(w.slug)
                        seen_w.add(w.slug)
                # Also match any variant inside this weapon's family so searching e.g. 'Braton Vandal' jumps straight to it
                if not w.slug.startswith(("warframe:", "companion:")):
                    for v in get_weapon_variants(w.slug, w.name_en, w.weapon_class):
                        if v.slug in seen_w:
                            continue
                        vblob = f"{v.name_zh} {v.name_en} {v.slug} {v.weapon_class}".lower()
                        if all(t in vblob for t in toks):
                            out_w.append(v.slug)
                            seen_w.add(v.slug)
            return out_w
        if not q:
            return [a.id for a in self._arcanes]
        toks = q.lower().split()
        out: List[str] = []
        for a in self._arcanes:
            blob = f"{a.name_zh} {a.name_en} {a.id} {a.desc_zh} {a.desc_en}".lower()
            if all(t in blob for t in toks):
                out.append(a.id)
        return out

    def build_category_menu(self) -> QMenu:
        """Build the cascading hover-category QMenu for Mods (or full list menu for Arcanes)."""
        colors = self._theme_colors
        bg = colors.get("bg", "#120C20")
        border = colors.get("border", "#A876FF")
        accent = colors.get("accent", "#FFD166")
        text = colors.get("text", "#EFE4FF")
        sel_bg = _blend_hex(bg, border, 0.65)
        sel_fg = _contrast_text_hex(sel_bg)
        sep_col = _blend_hex(bg, border, 0.35)

        menu_css = f"""
            QMenu {{
                background-color: {bg};
                color: {text};
                border: 1.5px solid {border};
                border-radius: 6px;
                padding: 4px;
                font-family: "Microsoft YaHei UI", "Segoe UI";
                font-size: {self._font_px}px;
            }}
            QMenu::item {{
                padding: 5px 22px 5px 10px;
                border-radius: 4px;
            }}
            QMenu::item:selected {{
                background-color: {sel_bg};
                color: {sel_fg};
            }}
            QMenu::separator {{
                height: 1px;
                background: {sep_col};
                margin: 4px 6px;
            }}
        """
        menu = QMenu(self)
        menu.setStyleSheet(menu_css)
        is_zh = self._lang in ("zh_CN", "zh_TW")

        if self._mode == "weapon":
            tree = categorize_weapons_for_menu(self._weapons, self._lang)
            coming_soon_txt = "（暂未开放）" if is_zh else "(Coming soon)"
            for top_label, sub_groups in tree:
                top_total = sum(len(ws) for _sl, ws in sub_groups)
                top_title = f"{top_label} ({top_total})" if top_total > 0 else top_label
                top_menu = QMenu(top_title, menu)
                top_menu.setStyleSheet(menu_css)
                for sub_label, sub_weapons in sub_groups:
                    sub_title = f"{sub_label} ({len(sub_weapons)})" if sub_weapons else sub_label
                    sub_menu = QMenu(sub_title, top_menu)
                    sub_menu.setStyleSheet(menu_css)
                    if not sub_weapons:
                        ph = sub_menu.addAction(coming_soon_txt)
                        ph.setEnabled(False)
                    else:
                        for w in sub_weapons:
                            disp = self._fmt_weapon_label(w)
                            prefix = "✓ " if w.slug == self._current_id else "   "
                            act = sub_menu.addAction(f"{prefix}{disp}")
                            act.setData(w.slug)
                            act.triggered.connect(lambda _chk=False, slug=w.slug: self._commit_id(slug))
                    top_menu.addMenu(sub_menu)
                menu.addMenu(top_menu)
            return menu

        # Empty / clear slot entry at top
        clear_act = menu.addAction(f"✖  {self._empty_label}")
        clear_act.triggered.connect(lambda _chk=False: self._commit_id(""))
        menu.addSeparator()

        if self._mode == "mod":
            categories = categorize_mods_for_menu(self._mods, self._weapon_class, self._lang)
            # If only 1 category (e.g. Slot #9 Exilus-only selector), list items directly without extra nesting!
            if len(categories) == 1 and "特殊功能" in categories[0][0] or (len(categories) == 1 and "Exilus" in categories[0][0]):
                for m in categories[0][1]:
                    disp = m.name_zh if is_zh else m.name_en
                    st_txt = format_mod_stats(m, self._weapon_class, self._lang)
                    prefix = "✓ " if m.id == self._current_id else "   "
                    label = f"{prefix}{disp}   [{st_txt}]" if st_txt and st_txt != "-" else f"{prefix}{disp}"
                    act = menu.addAction(label)
                    act.setData(m.id)
                    act.triggered.connect(lambda _chk=False, mid=m.id: self._commit_id(mid))
            else:
                for cat_title, cat_mods in categories:
                    sub = QMenu(f"{cat_title} ({len(cat_mods)})", menu)
                    sub.setStyleSheet(menu_css)
                    prev_elem: Optional[str] = None
                    is_elem_cat = ("元素" in cat_title) or ("Elemental" in cat_title)
                    for m in cat_mods:
                        if is_elem_cat and prev_elem is not None and m.element != prev_elem:
                            sub.addSeparator()
                        prev_elem = m.element
                        disp = m.name_zh if is_zh else m.name_en
                        st_txt = format_mod_stats(m, self._weapon_class, self._lang)
                        prefix = "✓ " if m.id == self._current_id else "   "
                        label = f"{prefix}{disp}   [{st_txt}]" if st_txt and st_txt != "-" else f"{prefix}{disp}"
                        act = sub.addAction(label)
                        act.setData(m.id)
                        act.triggered.connect(lambda _chk=False, mid=m.id: self._commit_id(mid))
                    menu.addMenu(sub)
        else:
            for a in self._arcanes:
                disp = f"{a.name_zh} ({a.name_en})" if is_zh else a.name_en
                desc = a.desc_zh if is_zh else a.desc_en
                prefix = "✓ " if a.id == self._current_id else "   "
                label = f"{prefix}{disp}" + (f"  —  {desc}" if desc else "")
                act = menu.addAction(label)
                act.setData(a.id)
                act.triggered.connect(lambda _chk=False, aid=a.id: self._commit_id(aid))

        return menu

    def open_category_menu(self) -> None:
        self._popup.hide()
        menu = self.build_category_menu()
        self._active_menu = menu
        btn_br = self._btn_menu.mapToGlobal(QPoint(self._btn_menu.width(), self._btn_menu.height() + 2))
        menu_sz = menu.sizeHint()
        x = btn_br.x() - menu_sz.width()
        y = btn_br.y()
        screen = QGuiApplication.screenAt(btn_br) or QGuiApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            x = max(avail.left() + 4, min(x, avail.right() - menu_sz.width() - 4))
            if y + menu_sz.height() > avail.bottom() - 4:
                btn_top = self._btn_menu.mapToGlobal(QPoint(0, 0))
                y = max(avail.top() + 4, btn_top.y() - menu_sz.height() - 2)
        menu.exec(QPoint(x, y))
        self._active_menu = None

    def _populate_and_show_search_popup(self, query: str) -> None:
        is_zh = self._lang in ("zh_CN", "zh_TW")
        self._popup.clear()
        matches = self.search_matching_ids(query)
        if not matches:
            # Show explicit muted no-match hint instead of silently vanishing!
            empty_item = QListWidgetItem(I18N.t("panel.opt_search_no_match", self._lang))
            empty_item.setFlags(Qt.ItemFlag.NoItemFlags)
            empty_item.setData(_ROLE_ITEM_ID, "__NO_MATCH__")
            self._popup.addItem(empty_item)
            popup_w = max(self.width() + 130, int(round(320 * (self._font_px / 12.0))))
            self._popup.resize(popup_w, 42)
            pos = self._edit.mapToGlobal(QPoint(0, self._edit.height() + 2))
            self._popup.move(pos)
            self._popup.show()
            return

        if self._mode == "mod":
            by_id = {m.id: m for m in self._mods}
            for mid in matches[:30]:
                m = by_id[mid]
                disp = m.name_zh if is_zh else m.name_en
                st_txt = format_mod_stats(m, self._weapon_class, self._lang)
                ex_tag = "★ " if m.compat_weapon else ""
                item = QListWidgetItem(f"{ex_tag}{disp}   [{st_txt}]" if st_txt and st_txt != "-" else f"{ex_tag}{disp}")
                item.setData(_ROLE_ITEM_ID, m.id)
                self._popup.addItem(item)
        elif self._mode == "weapon":
            by_slug = {w.slug: w for w in self._weapons}
            for slug in matches[:30]:
                w = by_slug[slug]
                disp = self._fmt_weapon_label(w)
                item = QListWidgetItem(disp)
                item.setData(_ROLE_ITEM_ID, w.slug)
                self._popup.addItem(item)
        else:
            by_id_a = {a.id: a for a in self._arcanes}
            for aid in matches[:30]:
                a = by_id_a[aid]
                disp = f"{a.name_zh} ({a.name_en})" if is_zh else a.name_en
                desc = a.desc_zh if is_zh else a.desc_en
                item = QListWidgetItem(f"{disp}  —  {desc}" if desc else disp)
                item.setData(_ROLE_ITEM_ID, a.id)
                self._popup.addItem(item)

        self._popup.setCurrentRow(0)
        popup_w = max(self.width() + 130, int(round(320 * (self._font_px / 12.0))))
        row_h = max(26, int(round(self._font_px * 2.3)))
        popup_h = min(360, max(44, self._popup.count() * row_h + 10))
        self._popup.resize(popup_w, popup_h)
        pos = self._edit.mapToGlobal(QPoint(0, self._edit.height() + 2))
        self._popup.move(pos)
        self._popup.show()

    def _on_text_edited(self, text: str) -> None:
        if self._syncing:
            return
        # IMPORTANT: Never overwrite `self._edit` while user is typing (e.g. "腐蚀" stays visible!)
        self._is_searching = True
        q = text.strip()
        if not q:
            self._popup.hide()
            return
        self._populate_and_show_search_popup(q)

    def _on_return_pressed(self) -> None:
        if self._syncing:
            return
        if self._popup.isVisible() and self._popup.count() > 0:
            cur = self._popup.currentItem() or self._popup.item(0)
            if cur is not None:
                data_id = str(cur.data(_ROLE_ITEM_ID) or "")
                if data_id == "__NO_MATCH__":
                    return
                self._commit_id(data_id)

    def _on_popup_item_clicked(self, item: QListWidgetItem) -> None:
        if item is not None:
            data_id = str(item.data(_ROLE_ITEM_ID) or "")
            if data_id == "__NO_MATCH__":
                return
            self._commit_id(data_id)

    def _commit_id(self, item_id: str) -> None:
        self._set_selected_id(item_id)
        self.item_id_selected.emit(item_id)

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if obj is self._edit:
            etype = event.type()
            if etype == QEvent.Type.FocusIn:
                # Select current Mod name so typing immediately starts a fresh search cleanly
                if not self._is_searching:
                    QTimer.singleShot(0, self._edit.selectAll)
            elif etype == QEvent.Type.KeyPress:
                key = event.key()
                if key == Qt.Key.Key_Escape:
                    self._popup.hide()
                    self._set_selected_id(self._current_id)
                    return True
                if key == Qt.Key.Key_Down and self._popup.isVisible() and self._popup.count() > 0:
                    nxt = min(self._popup.count() - 1, self._popup.currentRow() + 1)
                    self._popup.setCurrentRow(nxt)
                    return True
                if key == Qt.Key.Key_Up and self._popup.isVisible() and self._popup.count() > 0:
                    prv = max(0, self._popup.currentRow() - 1)
                    self._popup.setCurrentRow(prv)
                    return True
            elif etype == QEvent.Type.FocusOut:
                # Delay slightly so clicking a popup item commits BEFORE popup hides
                self._focus_out_timer.start()
        return super().eventFilter(obj, event)

    def _handle_deferred_focus_out(self) -> None:
        try:
            if self._edit.hasFocus():
                return
            if self._popup.underMouse():
                return
            self._popup.hide()
            if self._is_searching:
                self._set_selected_id(self._current_id)
        except RuntimeError:
            return

    def hideEvent(self, event) -> None:  # noqa: N802
        self._popup.hide()
        super().hideEvent(event)

    def closeEvent(self, event) -> None:  # noqa: N802
        self._popup.hide()
        super().closeEvent(event)


_SLOT_DRAG_MIME = "application/x-riven-lens-slot-idx"


class _DraggableModSlotCard(QFrame):
    """Mod slot card supporting drag-and-drop position swapping to adjust Warframe left-to-right elemental order."""

    slot_swap_requested = pyqtSignal(int, int)

    def __init__(
        self,
        slot_idx: int,
        *,
        accent_hex: str,
        normal_qss: str,
        bg_hex: str,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.slot_idx = int(slot_idx)
        self._accent_hex = accent_hex
        self._normal_qss = normal_qss
        self._bg_hex = bg_hex
        self._drag_start_pos: Optional[QPoint] = None
        self.setObjectName(f"ModCard_{self.slot_idx}")
        self.setStyleSheet(self._normal_qss)
        self.setAcceptDrops(True)

    def _set_drop_highlight(self, active: bool) -> None:
        if active:
            self.setStyleSheet(
                f"QFrame#ModCard_{self.slot_idx} {{ background-color: {self._bg_hex}; "
                f"border: 2px dashed {self._accent_hex}; border-radius: 8px; }}"
            )
        else:
            self.setStyleSheet(self._normal_qss)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_start_pos = event.position().toPoint()
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        self._drag_start_pos = None
        super().mouseReleaseEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if (
            self._drag_start_pos is not None
            and (event.buttons() & Qt.MouseButton.LeftButton)
            and (event.position().toPoint() - self._drag_start_pos).manhattanLength() >= QApplication.startDragDistance()
        ):
            self._drag_start_pos = None
            drag = QDrag(self)
            mime = QMimeData()
            mime.setData(_SLOT_DRAG_MIME, str(self.slot_idx).encode("utf-8"))
            drag.setMimeData(mime)
            try:
                pm: QPixmap = self.grab()
                if not pm.isNull():
                    drag.setPixmap(pm)
                    drag.setHotSpot(QPoint(min(24, pm.width() // 2), min(18, pm.height() // 2)))
            except Exception:
                pass
            drag.exec(Qt.DropAction.MoveAction)
            return
        super().mouseMoveEvent(event)

    def _extract_src_idx(self, event) -> Optional[int]:
        md = event.mimeData()
        if md is None or not md.hasFormat(_SLOT_DRAG_MIME):
            return None
        try:
            src_idx = int(bytes(md.data(_SLOT_DRAG_MIME)).decode("utf-8").strip())
        except Exception:
            return None
        if src_idx == self.slot_idx or src_idx < 0:
            return None
        return src_idx

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if self._extract_src_idx(event) is not None:
            self._set_drop_highlight(True)
            event.acceptProposedAction()
            return
        event.ignore()

    def dragMoveEvent(self, event) -> None:  # noqa: N802
        if self._extract_src_idx(event) is not None:
            event.acceptProposedAction()
            return
        event.ignore()

    def dragLeaveEvent(self, event) -> None:  # noqa: N802
        self._set_drop_highlight(False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event) -> None:  # noqa: N802
        self._set_drop_highlight(False)
        src_idx = self._extract_src_idx(event)
        if src_idx is not None:
            event.acceptProposedAction()
            self.slot_swap_requested.emit(src_idx, self.slot_idx)
            return
        event.ignore()


class BuildOptimizerDialog(QDialog):
    """Interactive local Riven-aware 7-Mod + Exilus (#9) + Arcane optimizer with built-in WFSim export."""

    send_optimized_to_wfsim = pyqtSignal(object, object, object)  # (RivenEvaluation, RivenData, BuildOptimizationResult)
    send_riven_only_to_wfsim = pyqtSignal(object, object)         # (RivenEvaluation, RivenData)

    def __init__(
        self,
        settings: UserSettings,
        lang: str = "zh_CN",
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._settings = settings
        self._lang = lang if lang in SUPPORTED_LANGS else "en_US"
        self._theme_colors = resolve_theme_colors(settings.theme_preset, settings.theme_colors)
        self._font_px: int = self._derive_dialog_font_px(getattr(settings, "overlay_font_size", DEFAULT_OVERLAY_FONT_PX))
        self._scenario: str = SCENARIO_STEEL_PATH
        self._build_tier: str = BUILD_TIER_SP_READY
        self._no_riven_baseline: bool = True
        self._archetype: str = ARCHETYPE_AUTO
        self._no_bane: bool = True
        self._base_eval: Optional[RivenEvaluation] = None
        self._current_eval: Optional[RivenEvaluation] = None
        self._current_riven: Optional[RivenData] = None
        self._variants: List[WeaponVariantInfo] = []
        self._selected_variant_slug: Optional[str] = None
        self._valence_element: Optional[str] = None
        self._valence_bonus: float = 0.60
        self._incarnon_evos: Dict[str, str] = {}
        self._incarnon_popup: Optional[QDialog] = None
        self._recommended_result: Optional[BuildOptimizationResult] = None
        self._last_result: Optional[BuildOptimizationResult] = None
        self._slot_mod_ids: List[Optional[str]] = [None] * 8
        self._slot_polarized: List[bool] = [False] * 8
        self._riven_polarized: bool = False
        self._exilus_polarized: bool = False
        self._locked_slots: set[int] = set()
        self._riven_polarized: bool = False
        self._selected_arcane_id: Optional[str] = None
        self._selected_exilus_id: Optional[str] = None
        self._is_customized: bool = False
        self._is_practice_mode: bool = False
        self._practice_weapons: List[WeaponVariantInfo] = []
        self._conflict_notice: Optional[Tuple[str, str]] = None
        self._updating_widgets: bool = False

        self._scenario_btns: Dict[str, QPushButton] = {}
        self._tier_btns: Dict[str, QPushButton] = {}
        self._hot_mgr = HotDataManager.instance()
        self._builds_update_reset_timer = QTimer(self)
        self._builds_update_reset_timer.setSingleShot(True)
        self._builds_update_reset_timer.timeout.connect(self._refresh_build_catalog_btn)
        self._slot_frames: List[QFrame] = []
        self._slot_combos: List[CategorySearchSelector] = []
        self._stat_pills: List[QLabel] = []

        self.setWindowIcon(load_app_icon())
        self._apply_responsive_window_bounds()
        self.setModal(False)

        self._build_ui()
        self._apply_stylesheet()
        self.retranslate_ui(self._lang)
        self._hot_mgr.hot_update_state_changed.connect(self._on_builds_hot_state_changed)
        self._hot_mgr.hot_update_finished.connect(self._on_builds_hot_finished)
        self._hot_mgr.data_hot_reloaded.connect(self._on_builds_hot_reloaded)

    @staticmethod
    def _derive_dialog_font_px(overlay_px: int) -> int:
        """Map overlay font size (10~24px) to a balanced dialog font size (10~18px) that never breaks layout."""
        clamped = clamp_overlay_font_size(overlay_px)
        # 10->10, 13->12, 16->14, 20->16, 24->18
        scaled = int(round(12 + (clamped - DEFAULT_OVERLAY_FONT_PX) * 0.55))
        return max(10, min(18, scaled))

    def _apply_responsive_window_bounds(self) -> None:
        screen = QGuiApplication.primaryScreen()
        avail = screen.availableGeometry() if screen is not None else None
        scale = self._font_px / 12.0
        target_w = int(round(920 * max(1.0, min(1.25, scale))))
        target_h = int(round(760 * max(1.0, min(1.22, scale))))
        if avail is not None:
            max_w = max(680, avail.width() - 48)
            max_h = max(540, avail.height() - 60)
            self.setMinimumSize(min(740, max_w), min(540, max_h))
            self.resize(min(target_w, max_w), min(target_h, max_h))
        else:
            self.setMinimumSize(740, 540)
            self.resize(target_w, target_h)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 16)
        root.setSpacing(10)

        # Header (pinned at top)
        self._hdr_frame = QFrame()
        self._hdr_frame.setObjectName("HdrFrame")
        hdr_lay = QVBoxLayout(self._hdr_frame)
        hdr_lay.setContentsMargins(14, 9, 14, 9)
        hdr_lay.setSpacing(3)
        hdr_top_row = QHBoxLayout()
        hdr_top_row.setContentsMargins(0, 0, 0, 0)
        hdr_top_row.setSpacing(8)
        self._lbl_title = QLabel("")
        self._lbl_title.setWordWrap(True)
        hdr_top_row.addWidget(self._lbl_title, stretch=1)

        self._btn_update_builds = QPushButton("")
        self._btn_update_builds.setObjectName("SecondaryBtn")
        self._btn_update_builds.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_update_builds.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_update_builds.clicked.connect(self._on_update_builds_clicked)
        hdr_top_row.addWidget(self._btn_update_builds, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        hdr_lay.addLayout(hdr_top_row)

        self._lbl_weapon_meta = QLabel("")
        self._lbl_weapon_meta.setWordWrap(True)
        hdr_lay.addWidget(self._lbl_weapon_meta)

        # Practice Mode bar (visible ONLY when opened before scanning any Riven card!)
        self._practice_bar = QWidget()
        self._practice_bar.setStyleSheet("background: transparent;")
        prac_lay = QHBoxLayout(self._practice_bar)
        prac_lay.setContentsMargins(0, 4, 0, 0)
        prac_lay.setSpacing(8)
        self._lbl_practice_weapon = QLabel("")
        self._cmb_practice_weapon = CategorySearchSelector(
            weapon_class="rifle",
            theme_colors=self._theme_colors,
            font_px=self._font_px,
            parent=self._practice_bar,
        )
        self._cmb_practice_weapon.setMinimumWidth(260)
        self._cmb_practice_weapon.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._cmb_practice_weapon.item_id_selected.connect(self._on_practice_weapon_selected)
        self._lbl_practice_hint = QLabel("")
        self._lbl_practice_hint.setWordWrap(True)
        prac_lay.addWidget(self._lbl_practice_weapon)
        prac_lay.addWidget(self._cmb_practice_weapon, stretch=1)
        prac_lay.addWidget(self._lbl_practice_hint, stretch=1)
        self._practice_bar.hide()
        hdr_lay.addWidget(self._practice_bar)

        root.addWidget(self._hdr_frame)

        # Scrollable middle body so large font sizes (10px~24px) or small screens NEVER clip content!
        self._scroll_area = QScrollArea()
        self._scroll_area.setObjectName("OptScrollArea")
        self._scroll_area.setWidgetResizable(True)
        self._scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll_area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)

        self._scroll_body = QWidget()
        self._scroll_body.setObjectName("OptScrollBody")
        body_lay = QVBoxLayout(self._scroll_body)
        body_lay.setContentsMargins(0, 0, 4, 4)
        body_lay.setSpacing(9)
        self._scroll_area.setWidget(self._scroll_body)
        root.addWidget(self._scroll_area, stretch=1)

        # Control Bar Row 1: Tier chips (开荒过渡 / 正常钢路) + No-Riven baseline checkbox + Scenario pills + Variant
        ctrl_row_1 = QHBoxLayout()
        ctrl_row_1.setSpacing(6)
        for tkey in (BUILD_TIER_STARTER, BUILD_TIER_SP_READY):
            tbtn = QPushButton("")
            tbtn.setObjectName("ScenarioPillBtn")
            tbtn.setCheckable(True)
            tbtn.setChecked(tkey == self._build_tier)
            tbtn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            tbtn.setCursor(Qt.CursorShape.PointingHandCursor)
            tbtn.clicked.connect(lambda _chk=False, k=tkey: self._set_build_tier(k))
            self._tier_btns[tkey] = tbtn
            ctrl_row_1.addWidget(tbtn)

        self._chk_no_riven = QCheckBox("")
        self._chk_no_riven.setChecked(self._no_riven_baseline)
        self._chk_no_riven.toggled.connect(self._on_no_riven_toggled)
        ctrl_row_1.addWidget(self._chk_no_riven)

        for skey in SCENARIO_KEYS:
            btn = QPushButton("")
            btn.setObjectName("ScenarioPillBtn")
            btn.setCheckable(True)
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _chk=False, k=skey: self._set_scenario(k))
            self._scenario_btns[skey] = btn
            ctrl_row_1.addWidget(btn)
            # All builds follow universal (enemy-agnostic) optimization; hide enemy-faction chips
            btn.hide()
        ctrl_row_1.addStretch(1)

        self._lbl_variant = QLabel("")
        self._cmb_variant = QComboBox()
        self._cmb_variant.setMinimumWidth(145)
        self._cmb_variant.currentIndexChanged.connect(self._on_variant_combo_changed)
        self._lbl_variant.hide()
        self._cmb_variant.hide()
        ctrl_row_1.addWidget(self._lbl_variant)
        ctrl_row_1.addWidget(self._cmb_variant)

        self._btn_incarnon_evos = QPushButton("")
        self._btn_incarnon_evos.setObjectName("ScenarioPillBtn")
        self._btn_incarnon_evos.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_incarnon_evos.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_incarnon_evos.clicked.connect(self._open_incarnon_evo_popup)
        self._btn_incarnon_evos.hide()
        ctrl_row_1.addWidget(self._btn_incarnon_evos)
        body_lay.addLayout(ctrl_row_1)

        # Control Bar Row 2: Applicable Archetype + Progenitor Valence (Kuva/Tenet/Coda only!) + No-Bane + Reset
        ctrl_row_2 = QHBoxLayout()
        ctrl_row_2.setSpacing(10)
        self._lbl_archetype = QLabel("")
        self._cmb_archetype = QComboBox()
        self._cmb_archetype.setMinimumWidth(145)
        self._cmb_archetype.currentIndexChanged.connect(self._on_archetype_combo_changed)
        ctrl_row_2.addWidget(self._lbl_archetype)
        ctrl_row_2.addWidget(self._cmb_archetype)

        self._lbl_valence = QLabel("")
        self._cmb_valence_elem = QComboBox()
        self._cmb_valence_elem.setMinimumWidth(86)
        self._cmb_valence_elem.currentIndexChanged.connect(self._on_valence_changed)
        self._spin_valence_pct = QSpinBox()
        self._spin_valence_pct.setRange(25, 60)
        self._spin_valence_pct.setValue(60)
        self._spin_valence_pct.setSuffix("%")
        self._spin_valence_pct.setFixedWidth(74)
        self._spin_valence_pct.valueChanged.connect(self._on_valence_changed)
        self._lbl_valence.hide()
        self._cmb_valence_elem.hide()
        self._spin_valence_pct.hide()
        ctrl_row_2.addWidget(self._lbl_valence)
        ctrl_row_2.addWidget(self._cmb_valence_elem)
        ctrl_row_2.addWidget(self._spin_valence_pct)

        self._chk_no_bane = QCheckBox("")
        self._chk_no_bane.setChecked(True)
        self._chk_no_bane.toggled.connect(self._on_no_bane_toggled)
        self._chk_no_bane.hide()
        ctrl_row_2.addWidget(self._chk_no_bane)
        ctrl_row_2.addStretch(1)

        self._btn_reopt_locked = QPushButton("")
        self._btn_reopt_locked.setObjectName("ReoptLockedBtn")
        self._btn_reopt_locked.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_reopt_locked.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_reopt_locked.setEnabled(False)
        self._btn_reopt_locked.clicked.connect(self._on_reoptimize_around_edits_clicked)
        ctrl_row_2.addWidget(self._btn_reopt_locked)

        self._btn_reset_rec = QPushButton("")
        self._btn_reset_rec.setObjectName("SecondaryBtn")
        self._btn_reset_rec.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_reset_rec.setEnabled(False)
        self._btn_reset_rec.clicked.connect(self._on_reset_recommended_clicked)
        ctrl_row_2.addWidget(self._btn_reset_rec)
        body_lay.addLayout(ctrl_row_2)

        # 2 x 4 Mod Grid (7 cascading-category searchable Mod cards + Slot 8 Purple Riven card)
        self._grid_container = QFrame()
        self._grid_container.setObjectName("GridContainer")
        self._mod_grid = QGridLayout(self._grid_container)
        self._mod_grid.setContentsMargins(10, 10, 10, 10)
        self._mod_grid.setHorizontalSpacing(10)
        self._mod_grid.setVerticalSpacing(10)
        for col_i in range(4):
            self._mod_grid.setColumnStretch(col_i, 1)
        body_lay.addWidget(self._grid_container)

        # Arcane & Slot #9 Exilus selector bar (responsive grid so large fonts never squeeze!)
        self._summary_frame = QFrame()
        self._summary_frame.setObjectName("SummaryFrame")
        sum_outer = QVBoxLayout(self._summary_frame)
        sum_outer.setContentsMargins(12, 8, 12, 8)
        sum_outer.setSpacing(5)

        sum_grid = QGridLayout()
        sum_grid.setHorizontalSpacing(10)
        sum_grid.setVerticalSpacing(6)
        self._lbl_arcane = QLabel("")
        self._cmb_arcane = CategorySearchSelector(
            weapon_class="rifle", theme_colors=self._theme_colors, font_px=self._font_px, parent=self
        )
        self._cmb_arcane.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._cmb_arcane.item_id_selected.connect(self._on_arcane_selected)
        self._lbl_arcane_none = QLabel("")
        self._lbl_arcane_none.hide()

        self._lbl_exilus = QLabel("")
        self._cmb_exilus = CategorySearchSelector(
            weapon_class="rifle", theme_colors=self._theme_colors, font_px=self._font_px, parent=self
        )
        self._cmb_exilus.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._cmb_exilus.item_id_selected.connect(self._on_exilus_selected)
        self._btn_exilus_pol = QPushButton("", self)
        self._btn_exilus_pol.setObjectName("ExilusPolarityPill")
        self._btn_exilus_pol.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_exilus_pol.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_exilus_pol.clicked.connect(self._toggle_exilus_polarized)
        self._btn_exilus_pol.hide()

        sum_grid.addWidget(self._lbl_arcane, 0, 0)
        sum_grid.addWidget(self._cmb_arcane, 0, 1)
        sum_grid.addWidget(self._lbl_arcane_none, 0, 1)
        sum_grid.addWidget(self._lbl_exilus, 0, 2)
        sum_grid.addWidget(self._cmb_exilus, 0, 3)
        sum_grid.addWidget(self._btn_exilus_pol, 0, 4)
        sum_grid.setColumnStretch(1, 1)
        sum_grid.setColumnStretch(3, 1)
        sum_outer.addLayout(sum_grid)

        self._lbl_arcane_desc = QLabel("")
        self._lbl_arcane_desc.setWordWrap(True)
        sum_outer.addWidget(self._lbl_arcane_desc)

        # Prominent inline warning bar for missing conditional Arcane trigger elements (impossible to miss!)
        self._lbl_arcane_warn = QLabel("")
        self._lbl_arcane_warn.setWordWrap(True)
        self._lbl_arcane_warn.hide()
        sum_outer.addWidget(self._lbl_arcane_warn)
        body_lay.addWidget(self._summary_frame)

        # Overall Build Stats + Smart Rationale Frame
        self._rationale_frame = QFrame()
        self._rationale_frame.setObjectName("RationaleFrame")
        rat_lay = QVBoxLayout(self._rationale_frame)
        rat_lay.setContentsMargins(12, 9, 12, 9)
        rat_lay.setSpacing(6)

        self._lbl_rationale_hdr = QLabel("")
        self._lbl_rationale_hdr.setWordWrap(True)
        rat_lay.addWidget(self._lbl_rationale_hdr)

        self._stats_grid_widget = QWidget()
        self._stats_grid_widget.setStyleSheet("background: transparent;")
        self._stats_grid = QGridLayout(self._stats_grid_widget)
        self._stats_grid.setContentsMargins(0, 0, 0, 0)
        self._stats_grid.setHorizontalSpacing(8)
        self._stats_grid.setVerticalSpacing(5)
        rat_lay.addWidget(self._stats_grid_widget)

        self._lbl_rationale_body = QLabel("")
        self._lbl_rationale_body.setWordWrap(True)
        rat_lay.addWidget(self._lbl_rationale_body)
        body_lay.addWidget(self._rationale_frame)
        body_lay.addStretch(1)

        # Inline WFSim feedback notice (pinned above footer buttons)
        self._lbl_wfsim_feedback = QLabel("")
        self._lbl_wfsim_feedback.setWordWrap(True)
        self._lbl_wfsim_feedback.hide()
        root.addWidget(self._lbl_wfsim_feedback)

        # Footer action row (pinned at bottom — unified WFSim build export + Riven-only export!)
        footer_outer = QVBoxLayout()
        footer_outer.setContentsMargins(0, 2, 0, 2)
        footer_outer.setSpacing(6)
        self._lbl_disclaimer = QLabel("")
        self._lbl_disclaimer.setWordWrap(True)
        self._lbl_disclaimer.setContentsMargins(0, 2, 0, 4)
        self._lbl_disclaimer.setMinimumHeight(max(24, int(self._font_px * 2.0)))
        footer_outer.addWidget(self._lbl_disclaimer)

        footer_btns = QHBoxLayout()
        footer_btns.setSpacing(8)
        footer_btns.addStretch(1)

        self._btn_send_riven_only = QPushButton("")
        self._btn_send_riven_only.setObjectName("SecondaryBtn")
        self._btn_send_riven_only.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_send_riven_only.setEnabled(False)
        self._btn_send_riven_only.clicked.connect(self._on_send_riven_only_clicked)
        footer_btns.addWidget(self._btn_send_riven_only)

        self._btn_send_wfsim = QPushButton("")
        self._btn_send_wfsim.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_send_wfsim.setEnabled(False)
        self._btn_send_wfsim.clicked.connect(self._on_send_wfsim_clicked)
        footer_btns.addWidget(self._btn_send_wfsim)

        self._btn_close = QPushButton("")
        self._btn_close.setObjectName("SecondaryBtn")
        self._btn_close.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_close.clicked.connect(self.hide)
        footer_btns.addWidget(self._btn_close)
        footer_outer.addLayout(footer_btns)
        root.addLayout(footer_outer)

    def _theme_tokens(self) -> Dict[str, Any]:
        return resolve_safe_theme_tokens_from_colors(
            self._theme_colors or resolve_theme_colors(DEFAULT_THEME_PRESET)
        )

    def _apply_stylesheet(self) -> None:
        colors = self._theme_colors or resolve_theme_colors(DEFAULT_THEME_PRESET)
        tokens = self._theme_tokens()
        bg = str(tokens["bg_canvas"])
        border = str(tokens["border"])
        accent = str(tokens["accent"])
        accent_text = str(tokens["accent_text"])
        accent_fg = str(tokens["accent_fg"])
        text = str(tokens["text"])
        muted = str(tokens["text_muted"])
        is_light = bool(tokens["is_light"])
        is_brutal = bool(tokens["is_paper_brutal"])
        warn_fg = str(tokens["warning_text"])
        ok_fg = str(tokens["success_text"])

        surface = str(tokens["bg_card"])
        surface_hdr = (
            "#FBF8F3"
            if is_brutal
            else (str(tokens["bg_card"]) if is_light else _blend_hex(bg, border, 0.14))
        )
        input_bg = "#FFFFFF" if is_light else _blend_hex(bg, "#000000", 0.28)
        border_soft = (
            "#181818"
            if is_brutal
            else (str(tokens["border_card"]) if is_light else _blend_hex(bg, border, 0.50))
        )
        btn_bg = accent if is_brutal else _blend_hex(bg, border, 0.68)
        btn_hover = _blend_hex(btn_bg, "#000000" if is_light else "#FFFFFF", 0.12) if is_brutal else _blend_hex(bg, border, 0.85)
        btn_fg = accent_fg if is_brutal else _contrast_text_hex(btn_bg)
        sec_bg = "#FFFFFF" if is_brutal else (str(tokens["bg_elevated"]) if is_light else _blend_hex(bg, border, 0.18))
        sec_hover = "#F2ECE1" if is_brutal else (_blend_hex(bg, "#000000", 0.08) if is_light else _blend_hex(bg, border, 0.30))
        disabled_bg = "#EAE4D8" if is_brutal else _blend_hex(bg, "#000000" if is_light else "#FFFFFF", 0.08 if is_light else 0.10)
        disabled_fg = _blend_hex(bg, text, 0.45)
        rad_card = "2px" if is_brutal else "10px"
        rad_box = "2px" if is_brutal else "8px"
        rad_btn = "2px" if is_brutal else "6px"
        rad_pill = "2px" if is_brutal else "13px"
        bd_card = (
            "border: 2px solid #181818; border-right: 4px solid #181818; border-bottom: 4px solid #181818;"
            if is_brutal
            else f"border: 1px solid {border_soft};"
        )
        bd_btn = "border: 2px solid #181818;" if is_brutal else f"border: 1px solid {border};"

        fpx = self._font_px
        small_px = max(9, fpx - 1)
        tiny_px = max(9, fpx - 2)
        title_px = fpx + 4
        hdr_px = fpx + 1

        self.setStyleSheet(
            f"""
            QDialog, QWidget {{
                background-color: {bg};
                color: {text};
                font-family: "Microsoft YaHei UI", "Segoe UI";
                font-size: {fpx}px;
            }}
            QScrollArea#OptScrollArea {{
                background: transparent;
                border: none;
            }}
            QWidget#OptScrollBody {{
                background-color: {bg};
            }}
            QScrollBar:vertical {{
                background: {bg};
                width: 8px;
                margin: 2px 0;
                border-radius: 4px;
            }}
            QScrollBar::handle:vertical {{
                background: {border_soft};
                min-height: 28px;
                border-radius: 4px;
            }}
            QScrollBar::handle:vertical:hover {{
                background: {border};
            }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
                height: 0px;
                background: none;
            }}
            QPushButton {{
                background-color: {btn_bg};
                color: {btn_fg};
                {bd_btn}
                border-radius: {rad_btn};
                padding: 6px 13px;
                font-size: {fpx}px;
                font-weight: bold;
            }}
            QPushButton:hover {{
                background-color: {btn_hover};
            }}
            QPushButton:disabled {{
                background-color: {disabled_bg};
                color: {disabled_fg};
                border-color: {_blend_hex(bg, border, 0.28)};
            }}
            QPushButton#SecondaryBtn {{
                background-color: {sec_bg};
                color: {text};
                border: {'2px solid #181818' if is_brutal else f'1px solid {border_soft}'};
            }}
            QPushButton#SecondaryBtn:hover {{
                background-color: {sec_hover};
            }}
            QPushButton#ReoptLockedBtn {{
                background-color: {_blend_hex('#FFFFFF' if is_light else bg, accent, 0.12 if is_light else 0.22)};
                color: {accent_text};
                border: 1.5px solid {accent};
                border-radius: {rad_btn};
                padding: 5px 12px;
                font-size: {fpx}px;
                font-weight: 700;
            }}
            QPushButton#ReoptLockedBtn:hover {{
                background-color: {_blend_hex('#FFFFFF' if is_light else bg, accent, 0.20 if is_light else 0.34)};
            }}
            QPushButton#ReoptLockedBtn:disabled {{
                background-color: {disabled_bg};
                color: {disabled_fg};
                border: 1px solid {_blend_hex(bg, border, 0.25)};
            }}
            QPushButton#ScenarioPillBtn {{
                background-color: {sec_bg};
                color: {text};
                border: {'1.5px solid #181818' if is_brutal else f'1px solid {border_soft}'};
                border-radius: {rad_pill};
                padding: 5px 12px;
                font-size: {fpx}px;
                font-weight: 600;
            }}
            QPushButton#ScenarioPillBtn:hover {{
                background-color: {sec_hover};
            }}
            QPushButton#ScenarioPillBtn:checked {{
                background-color: {accent if is_brutal else _blend_hex(bg, accent, 0.20)};
                color: {accent_fg if is_brutal else accent_text};
                border: 1.5px solid {'#181818' if is_brutal else accent};
                font-weight: 700;
            }}
            QPushButton#ScenarioPillBtn:checked:hover {{
                background-color: {_blend_hex(accent, '#000000', 0.10) if is_brutal else _blend_hex(bg, accent, 0.28)};
                color: {accent_fg if is_brutal else accent_text};
                border: 1.5px solid {'#181818' if is_brutal else accent};
            }}
            QCheckBox {{
                spacing: 7px;
                color: {text};
                font-size: {fpx}px;
                font-weight: 600;
                background: transparent;
            }}
            QCheckBox::indicator {{
                width: 16px;
                height: 16px;
                border-radius: {'2px' if is_brutal else '4px'};
                border: 2px solid {'#181818' if is_brutal else border_soft};
                background-color: {input_bg};
            }}
            QCheckBox::indicator:hover {{
                border-color: {accent};
            }}
            QCheckBox::indicator:checked {{
                background-color: {accent};
                border: 2px solid {'#181818' if is_brutal else '#FFFFFF'};
            }}
            {build_themed_tooltip_qss(colors, small_px)}
            """
        )
        self._hdr_frame.setStyleSheet(
            f"QFrame#HdrFrame {{ background-color: {surface_hdr}; {bd_card} border-radius: {rad_card}; }}"
        )
        self._grid_container.setStyleSheet(
            f"QFrame#GridContainer {{ background-color: {surface}; {bd_card} border-radius: {rad_card}; }}"
        )
        self._summary_frame.setStyleSheet(
            f"QFrame#SummaryFrame {{ background-color: {surface_hdr}; border: {'2px solid #181818' if is_brutal else f'1px solid {border_soft}'}; border-radius: {rad_box}; }}"
        )
        self._rationale_frame.setStyleSheet(
            f"QFrame#RationaleFrame {{ background-color: {surface}; border: {'2px solid #181818' if is_brutal else f'1px solid {border_soft}'}; border-radius: {rad_box}; }}"
        )
        self._lbl_title.setStyleSheet(f"color: {accent_text}; font-size: {title_px}px; font-weight: bold; background: transparent; border: none;")
        self._lbl_weapon_meta.setStyleSheet(f"color: {muted}; font-size: {fpx}px; background: transparent; border: none;")
        combo_css = (
            f"QComboBox {{ background-color: {input_bg}; color: {text}; border: 1px solid {border_soft}; border-radius: {'2px' if is_brutal else '5px'}; padding: 3px 8px; font-size: {fpx}px; font-weight: 600; }}"
            f"QComboBox:hover {{ border-color: {accent}; }}"
            f"QComboBox QAbstractItemView {{ background-color: {'#FFFFFF' if is_light else bg}; color: {text}; selection-background-color: {btn_bg}; selection-color: {btn_fg}; border: 1px solid {border}; font-size: {fpx}px; }}"
        )
        self._lbl_archetype.setStyleSheet(f"color: {muted}; font-size: {fpx}px; background: transparent; border: none;")
        self._cmb_archetype.setStyleSheet(combo_css)
        self._lbl_variant.setStyleSheet(f"color: {accent_text}; font-size: {fpx}px; font-weight: bold; background: transparent; border: none;")
        self._cmb_variant.setStyleSheet(combo_css)
        self._lbl_valence.setStyleSheet(f"color: {accent_text}; font-size: {fpx}px; font-weight: bold; background: transparent; border: none;")
        self._cmb_valence_elem.setStyleSheet(combo_css)
        self._spin_valence_pct.setStyleSheet(
            f"QSpinBox {{ background-color: {input_bg}; color: {accent_text}; border: 1px solid {border_soft}; border-radius: {'2px' if is_brutal else '5px'}; padding: 3px 6px; font-size: {fpx}px; font-weight: bold; }}"
            f"QSpinBox:hover {{ border-color: {accent}; }}"
        )
        self._spin_valence_pct.setFixedWidth(max(70, int(round(fpx * 5.8))))
        self._lbl_arcane.setStyleSheet(f"color: {accent_text}; font-size: {hdr_px}px; font-weight: bold; background: transparent; border: none;")
        self._lbl_arcane_none.setStyleSheet(f"color: {muted}; font-size: {fpx}px; background: transparent; border: none;")
        self._lbl_arcane_desc.setStyleSheet(f"color: {muted}; font-size: {small_px}px; background: transparent; border: none;")
        self._lbl_arcane_warn.setStyleSheet(
            f"QLabel {{ color: {warn_fg}; background-color: rgba(245, 158, 11, 0.14); border: 1px solid rgba(245, 158, 11, 0.55); border-radius: {rad_btn}; padding: 4px 8px; font-size: {small_px}px; font-weight: bold; }}"
        )
        self._lbl_practice_weapon.setStyleSheet(f"color: {accent_text}; font-size: {fpx}px; font-weight: bold; background: transparent; border: none;")
        self._cmb_practice_weapon.set_theme_colors(colors)
        self._cmb_practice_weapon.set_font_px(fpx)
        self._lbl_practice_hint.setStyleSheet(f"color: {warn_fg}; font-size: {small_px}px; background: transparent; border: none;")
        self._lbl_exilus.setStyleSheet(f"color: {accent_text}; font-size: {hdr_px}px; font-weight: bold; background: transparent; border: none;")
        self._lbl_rationale_hdr.setStyleSheet(f"color: {accent_text}; font-size: {hdr_px}px; font-weight: bold; background: transparent; border: none;")
        self._lbl_rationale_body.setStyleSheet(f"color: {text}; font-size: {fpx}px; background: transparent; border: none;")
        self._lbl_disclaimer.setStyleSheet(f"color: {muted}; font-size: {tiny_px}px; background: transparent; border: none;")
        self._lbl_wfsim_feedback.setStyleSheet(f"color: {ok_fg}; font-size: {small_px}px; background: transparent; border: none;")
        self._cmb_arcane.set_theme_colors(colors)
        self._cmb_arcane.set_font_px(fpx)
        self._cmb_exilus.set_theme_colors(colors)
        self._cmb_exilus.set_font_px(fpx)

        if self._last_result is not None:
            self._render_result(self._last_result)

    # ---- Public API ----

    def set_theme_colors(self, colors: Dict[str, str]) -> None:
        self._theme_colors = resolve_theme_colors("custom", colors)
        self._apply_stylesheet()

    def set_font_size(self, overlay_font_px: int) -> None:
        """Respond smoothly to global font-size slider changes (10px~24px) with zero clipping."""
        new_px = self._derive_dialog_font_px(overlay_font_px)
        if new_px == self._font_px:
            return
        self._font_px = new_px
        self._apply_responsive_window_bounds()
        self._apply_stylesheet()

    def set_wfsim_feedback(self, message: str, is_error: bool = False) -> None:
        txt = (message or "").strip()
        if not txt:
            self._lbl_wfsim_feedback.hide()
            return
        tokens = self._theme_tokens()
        col = str(tokens["warning_text"] if is_error else tokens["success_text"])
        small_px = max(9, self._font_px - 1)
        self._lbl_wfsim_feedback.setStyleSheet(f"color: {col}; font-size: {small_px}px; background: transparent; border: none;")
        self._lbl_wfsim_feedback.setText(txt)
        self._lbl_wfsim_feedback.show()

    def set_language(self, lang: str) -> None:
        self.retranslate_ui(lang)

    def retranslate_ui(self, lang: str) -> None:
        self._lang = lang if lang in SUPPORTED_LANGS else "en_US"
        self.setWindowTitle(I18N.t("panel.opt_dialog_title", self._lang))
        self._lbl_title.setText(I18N.t("panel.opt_dialog_title", self._lang))
        self._chk_no_bane.setText(I18N.t("panel.opt_no_bane_chk", self._lang))
        _is_zh_reopt = self._lang in ("zh_CN", "zh_TW")
        self._btn_reopt_locked.setText("✨ 围绕已改重配" if _is_zh_reopt else "✨ Re-optimize Around Edits")
        self._btn_reopt_locked.setToolTip(
            "保留你手动修改/锁定的 Mod 槽位，自动重新优化其余槽位与赋能"
            if _is_zh_reopt
            else "Keep your manually edited/locked Mod slots and re-optimize remaining slots & Arcane"
        )
        self._btn_reset_rec.setText(I18N.t("panel.opt_reset_btn", self._lang))
        self._lbl_archetype.setText(I18N.t("panel.opt_archetype_label", self._lang))
        self._lbl_variant.setText(I18N.t("panel.opt_variant_label", self._lang))
        self._lbl_valence.setText(I18N.t("panel.opt_valence_label", self._lang))
        self._lbl_practice_weapon.setText(I18N.t("panel.opt_practice_weapon_label", self._lang))
        self._lbl_practice_hint.setText(I18N.t("panel.opt_practice_banner", self._lang))
        if self._is_practice_mode and self._practice_weapons:
            self._rebuild_practice_weapon_combo(
                preserve_slug=self._cmb_practice_weapon.current_id(),
                trigger_load=False,
            )
        self._lbl_arcane.setText(I18N.t("panel.opt_arcane_label", self._lang))
        self._lbl_arcane_none.setText(I18N.t("panel.opt_no_arcane", self._lang))
        self._lbl_exilus.setText(I18N.t("panel.opt_exilus_label", self._lang))
        self._lbl_rationale_hdr.setText(I18N.t("panel.opt_rationale_hdr", self._lang))
        self._lbl_disclaimer.setText(I18N.t("panel.opt_disclaimer", self._lang))
        self._btn_send_wfsim.setText(I18N.t("panel.opt_send_wfsim_btn", self._lang))
        self._btn_send_riven_only.setText(I18N.t("panel.opt_send_riven_only_btn", self._lang))
        self._btn_send_riven_only.setToolTip(I18N.t("panel.wfsim_open_tooltip", self._lang))
        self._btn_close.setText(I18N.t("panel.fav_close_btn", self._lang))

        for skey, btn in self._scenario_btns.items():
            btn.blockSignals(True)
            btn.setChecked(skey == self._scenario)
            btn.blockSignals(False)
            btn.setText(I18N.t(f"panel.opt_scenario_{skey}", self._lang))

        is_zh = self._lang in ("zh_CN", "zh_TW")
        for tkey, tbtn in self._tier_btns.items():
            tbtn.blockSignals(True)
            tbtn.setChecked(tkey == self._build_tier)
            tbtn.blockSignals(False)
            if tkey == BUILD_TIER_STARTER:
                tbtn.setText("开荒过渡" if is_zh else "Starter (0-1F)")
            else:
                tbtn.setText("正常钢路" if is_zh else "Normal SP (1-3F)")
        self._chk_no_riven.setText("不含紫卡（新手基准）" if is_zh else "No Riven (Beginner Baseline)")
        self._refresh_build_catalog_btn()

        if self._current_eval is not None and self._last_result is not None:
            self._render_result(self._last_result)
        else:
            self._lbl_weapon_meta.setText(I18N.t("panel.opt_need_card", self._lang))

    def show_for_card(self, evaluation: RivenEvaluation, riven: RivenData) -> None:
        self._is_practice_mode = False
        self._no_riven_baseline = False
        self._chk_no_riven.blockSignals(True)
        self._chk_no_riven.setChecked(False)
        self._chk_no_riven.blockSignals(False)
        self._practice_bar.hide()
        self._base_eval = evaluation
        self._current_riven = riven
        # Auto-discover weapon variants and prefer the strongest variant (Prime / Coda / Tenet / Kuva > Wraith/Vandal > Base)
        self._variants = get_weapon_variants(
            weapon_slug=evaluation.weapon_slug,
            weapon_name_en=evaluation.weapon_name_en,
            weapon_class=evaluation.weapon_class,
        )
        if self._variants:
            preferred = self._variants[0]
            self._selected_variant_slug = preferred.slug
            self._current_eval = apply_variant_to_evaluation(evaluation, preferred)
        else:
            self._selected_variant_slug = evaluation.weapon_slug or None
            self._current_eval = evaluation

        self._init_valence_for_active_weapon()
        self._reset_archetype_for_active_weapon()
        self._recompute_recommended()
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def show_practice_mode_for_weapon(self, name_en: str, name_zh: str = "") -> None:
        """Open Practice Mode directly pre-selected to the matching Weapon, Warframe, or Companion from Codex."""
        from src.build_optimizer import _load_variant_families, list_warframe_and_companion_menu_entries

        by_fam, slug_to_fam = _load_variant_families()
        en_l = " ".join((name_en or "").strip().split()).lower()
        zh_l = "".join((name_zh or "").strip().split()).lower()
        en_base = " ".join(w for w in en_l.split() if w not in ("prime", "umbra")).strip()
        zh_base = zh_l.replace("prime", "").replace("umbra", "").strip()
        slug_guess = en_l.replace(" ", "_").replace("-", "_").replace("'", "")
        base_slug_guess = en_base.replace(" ", "_").replace("-", "_").replace("'", "")

        target_slug = ""
        # 1. Exact slug or variant-family match (weapons)
        if slug_guess in slug_to_fam:
            fam_list = by_fam.get(slug_to_fam[slug_guess]) or []
            if fam_list:
                target_slug = fam_list[0].slug
        # 2. Match Warframe / Companion entries (exact or Prime-stripped base name)
        if not target_slug:
            wf_comp_entries = list_warframe_and_companion_menu_entries()
            for entry in wf_comp_entries:
                e_raw_slug = entry.slug.split(":", 1)[-1].lower()
                e_en = " ".join((entry.name_en or "").strip().split()).lower()
                e_zh = "".join((entry.name_zh or "").strip().split()).lower()
                if (
                    (slug_guess and slug_guess == e_raw_slug)
                    or (base_slug_guess and base_slug_guess == e_raw_slug)
                    or (en_l and en_l == e_en)
                    or (en_base and en_base == e_en)
                    or (zh_l and (zh_l == e_zh or zh_l in e_zh))
                    or (zh_base and len(zh_base) >= 2 and zh_base in e_zh)
                ):
                    target_slug = entry.slug
                    break
        # 3. Match any weapon variant by English or Chinese name
        if not target_slug:
            for vlist in by_fam.values():
                for v in vlist:
                    v_en = " ".join((v.name_en or "").strip().split()).lower()
                    v_zh = "".join((v.name_zh or "").strip().split()).lower()
                    if (en_l and v_en == en_l) or (zh_l and v_zh == zh_l):
                        target_slug = vlist[0].slug
                        break
                if target_slug:
                    break
        # 4. Substring fallback (e.g. base weapon name -> Prime / Kuva / Tenet / Coda family)
        if not target_slug and (en_l or zh_l):
            for vlist in by_fam.values():
                for v in vlist:
                    v_en = " ".join((v.name_en or "").strip().split()).lower()
                    v_zh = "".join((v.name_zh or "").strip().split()).lower()
                    if (en_l and en_l in v_en) or (zh_l and zh_l in v_zh):
                        target_slug = vlist[0].slug
                        break
                if target_slug:
                    break

        self.show_practice_mode(default_slug=target_slug or "torid")

    def show_practice_mode(self, default_slug: str = "torid") -> None:
        """Open Build Optimizer in Practice / Sandbox mode when no Riven card has been scanned yet."""
        from src.build_optimizer import (
            _load_variant_families,
            is_companion_or_sentinel_weapon,
            list_warframe_and_companion_menu_entries,
            pick_family_menu_representative,
        )

        self._is_practice_mode = True
        by_fam, _ = _load_variant_families()
        if not self._practice_weapons:
            # Prefer base/normal weapon per family; fall back to variant only when no base exists (e.g. Kuva Bramma)
            top_list = []
            for vlist in by_fam.values():
                if not vlist:
                    continue
                rep = pick_family_menu_representative(vlist)
                if not is_companion_or_sentinel_weapon(rep.slug, rep.name_en, rep.weapon_class):
                    top_list.append(rep)
            featured = (
                "torid", "kuva_bramma", "glaive_prime", "burston_prime", "laetum",
                "phenmor", "felarx", "tenet_arca_plasmor", "kuva_nukor", "coda_tysis",
                "dual_ichor", "strun_prime", "latron_prime", "soma_prime", "kuva_hek",
            )
            feat_rank = {s: i for i, s in enumerate(featured)}
            top_list.sort(key=lambda v: (feat_rank.get(v.slug, 999), v.name_zh))
            self._practice_weapons = top_list

        is_codex_non_weapon = str(default_slug or "").startswith(("warframe:", "companion:"))
        self._rebuild_practice_weapon_combo(
            preserve_slug="" if is_codex_non_weapon else default_slug,
            trigger_load=False,
        )
        self._practice_bar.show()
        chosen_slug = str(default_slug) if is_codex_non_weapon else (self._cmb_practice_weapon.current_id() or default_slug)
        self._load_practice_weapon(str(chosen_slug))
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _rebuild_practice_weapon_combo(
        self,
        *,
        preserve_slug: str = "",
        trigger_load: bool = False,
    ) -> None:
        is_zh = self._lang in ("zh_CN", "zh_TW")
        target_slug = preserve_slug
        if target_slug and not any(v.slug == target_slug for v in self._practice_weapons):
            from src.build_optimizer import _load_variant_families

            by_fam, slug_to_fam = _load_variant_families()
            fk = slug_to_fam.get(target_slug)
            if not (fk and fk in by_fam):
                target_slug = self._practice_weapons[0].slug if self._practice_weapons else ""
        elif not target_slug:
            target_slug = self._practice_weapons[0].slug if self._practice_weapons else ""

        self._updating_widgets = True
        try:
            self._cmb_practice_weapon.populate_weapons(
                self._practice_weapons,
                placeholder=(
                    "搜索武器中英文名，或点 ▾ 按分类选择..."
                    if is_zh
                    else "Search weapon or click ▾ by category..."
                ),
                lang=self._lang,
                selected_slug=target_slug,
            )
        finally:
            self._updating_widgets = False

        if trigger_load and self._is_practice_mode and target_slug:
            self._load_practice_weapon(target_slug)

    def _on_practice_weapon_selected(self, slug: str) -> None:
        if self._updating_widgets or not self._is_practice_mode:
            return
        if isinstance(slug, str) and slug:
            self._load_practice_weapon(slug)

    def _load_practice_weapon(self, slug: str) -> None:
        v = next((x for x in self._practice_weapons if x.slug == slug), None)
        if v is None and str(slug or "").startswith(("warframe:", "companion:")):
            from src.build_optimizer import list_warframe_and_companion_menu_entries

            v = next((x for x in list_warframe_and_companion_menu_entries() if x.slug == slug), None)
        if v is None:
            # Allow direct loading of any specific variant selected via search (e.g. 'silva_aegis_prime')
            from src.build_optimizer import _load_variant_families

            by_fam, slug_to_fam = _load_variant_families()
            fk = slug_to_fam.get(slug)
            if fk and fk in by_fam:
                v = next((x for x in by_fam[fk] if x.slug == slug), None)
        if v is None:
            return
        if v.weapon_class in ("warframe", "companion"):
            self._render_placeholder_empty_build(v)
            return
        self._summary_frame.show()
        self._btn_send_wfsim.setEnabled(True)
        self._btn_send_riven_only.setEnabled(True)
        dummy_ev = RivenEvaluation(
            weapon_name=v.name_zh,
            weapon_name_en=v.name_en,
            weapon_slug=v.slug,
            weapon_class=v.weapon_class,
            disposition=1.20,
            disposition_source="database",
            combo_pattern="0+0-",
            overall_grade="?",
            overall_roll_pct=None,
            weapon_crit_chance=v.crit_chance,
            weapon_crit_mult=v.crit_mult,
            weapon_status_chance=v.status_chance,
        )
        is_zh = self._lang in ("zh_CN", "zh_TW")
        dummy_riven = RivenData(
            weapon_name=v.name_zh,
            riven_name=(
                f"{v.name_zh}（无紫卡演练）"
                if is_zh
                else f"{v.name_en} (No-Riven Baseline)"
            ),
        )
        self._base_eval = dummy_ev
        self._current_riven = dummy_riven
        self._variants = get_weapon_variants(
            weapon_slug=v.slug, weapon_name_en=v.name_en, weapon_class=v.weapon_class
        )
        self._selected_variant_slug = v.slug
        self._incarnon_evos.clear()
        self._current_eval = apply_variant_to_evaluation(dummy_ev, v)
        self._init_valence_for_active_weapon()
        self._reset_archetype_for_active_weapon()
        self._recompute_recommended()

    def _render_placeholder_empty_build(self, entry: WeaponVariantInfo) -> None:
        """Render an empty 8-slot placeholder view when a Warframe or Companion is selected."""
        lang = self._lang
        is_zh = lang in ("zh_CN", "zh_TW")
        self._current_eval = None
        self._current_riven = None
        self._last_result = None
        self._slot_mod_ids = [None] * 8
        self._slot_polarized = [False] * 8
        self._riven_polarized = False
        self._exilus_polarized = False
        self._locked_slots.clear()
        self._btn_reopt_locked.setEnabled(False)
        self._clear_mod_grid()

        colors = self._theme_colors or resolve_theme_colors(DEFAULT_THEME_PRESET)
        bg = colors.get("bg", "#120C20")
        border = colors.get("border", "#A876FF")
        text = colors.get("text", "#EFE4FF")
        card_bg = _blend_hex(bg, "#FFFFFF", 0.04)
        border_soft = _blend_hex(bg, border, 0.42)
        muted = _blend_hex(text, border, 0.35)
        fpx = self._font_px
        sub_px = max(9, fpx - 1)

        disp = entry.name_zh if is_zh else entry.name_en
        kind_lbl = (
            ("战甲" if is_zh else "Warframe")
            if entry.weapon_class == "warframe"
            else ("同伴" if is_zh else "Companion")
        )
        self._lbl_weapon_meta.setText(
            f"{disp} [{kind_lbl}]  ·  "
            + ("配卡功能暂未开放，槽位暂时留空" if is_zh else "Builds coming soon — slots reserved empty")
        )

        # Render 8 clean empty slot cards so layout stays balanced
        empty_slot_txt = "（槽位暂留空）" if is_zh else "(Empty — Coming soon)"
        for idx in range(8):
            card = QFrame()
            card.setObjectName("ModCard")
            card.setStyleSheet(
                f"QFrame#ModCard {{ background-color: {card_bg}; border: 1px dashed {border_soft}; border-radius: 8px; }}"
            )
            lay = QVBoxLayout(card)
            lay.setContentsMargins(9, 7, 9, 7)
            lay.setSpacing(4)
            idx_lbl = QLabel(f"#{idx + 1}")
            idx_lbl.setStyleSheet(f"color: {muted}; font-size: {sub_px}px; background: transparent; border: none;")
            lay.addWidget(idx_lbl)
            ph_lbl = QLabel(empty_slot_txt)
            ph_lbl.setStyleSheet(f"color: {muted}; font-size: {fpx}px; background: transparent; border: none;")
            ph_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lay.addWidget(ph_lbl, stretch=1)
            self._slot_frames.append(card)
            self._mod_grid.addWidget(card, idx // 4, idx % 4)

        self._summary_frame.hide()
        self._lbl_variant.hide()
        self._cmb_variant.hide()
        self._lbl_valence.hide()
        self._cmb_valence_elem.hide()
        self._spin_valence_pct.hide()
        self._lbl_archetype.hide()
        self._cmb_archetype.hide()
        self._btn_incarnon_evos.hide()
        self._btn_send_wfsim.setEnabled(False)
        self._btn_send_riven_only.setEnabled(False)
        self._lbl_rationale_body.setText(
            "• 战甲与同伴已完成角色/种类归类，自动配卡与槽位编辑功能将在后续版本开放，当前配卡槽位暂时留空。"
            if is_zh
            else "• Warframes and Companions are categorized in the selector; build optimization and slot editing will be added in a future update."
        )

    def _init_valence_for_active_weapon(self) -> None:
        ev = self._current_eval
        if ev is not None and is_progenitor_weapon(ev.weapon_slug, ev.weapon_name_en):
            self._valence_element = get_default_progenitor_element(
                ev.weapon_slug, ev.weapon_name_en, ev.weapon_class
            )
            self._valence_bonus = 0.60
        else:
            self._valence_element = None
            self._valence_bonus = 0.0

    def _reset_archetype_for_active_weapon(self) -> None:
        ev = self._current_eval
        if ev is None:
            self._archetype = ARCHETYPE_AUTO
            return
        avail = get_available_archetypes_for_weapon(
            ev.weapon_class,
            weapon_slug=ev.weapon_slug,
            weapon_name_en=ev.weapon_name_en,
            crit_chance=ev.weapon_crit_chance,
            status_chance=ev.weapon_status_chance,
        )
        self._archetype = avail[0] if avail else ARCHETYPE_AUTO

    def set_selected_variant(self, variant_slug: str) -> None:
        if self._base_eval is None or not variant_slug:
            return
        match = next((v for v in self._variants if v.slug == variant_slug), None)
        if match is None or match.slug == self._selected_variant_slug:
            return
        self._selected_variant_slug = match.slug
        self._current_eval = apply_variant_to_evaluation(self._base_eval, match)
        self._init_valence_for_active_weapon()
        self._reset_archetype_for_active_weapon()
        self._recompute_recommended()

    def set_valence(self, element: str, bonus_pct: int) -> None:
        if self._current_eval is None or not is_progenitor_weapon(
            self._current_eval.weapon_slug, self._current_eval.weapon_name_en
        ):
            return
        el = (element or "").strip().lower()
        if el not in PROGENITOR_ELEMENTS:
            return
        b = max(25, min(60, int(bonus_pct))) / 100.0
        if el == self._valence_element and abs(b - self._valence_bonus) < 1e-4:
            return
        self._valence_element = el
        self._valence_bonus = b
        if self._is_customized:
            self._evaluate_current_selection()
        else:
            self._recompute_recommended()

    def set_slot_mod(self, slot_idx: int, mod_id: Optional[str]) -> None:
        """Replace Mod in `slot_idx` (0..6 for Riven mode, 0..7 for No-Riven mode) and live-recalculate."""
        max_slots = 7 if (not self._no_riven_baseline) else 8
        if not (0 <= slot_idx < max_slots) or self._current_eval is None:
            return
        pool = get_mod_pool(
            self._current_eval.weapon_class,
            allow_bane_mods=True,
            optimizer_only=False,
            weapon_slug=self._current_eval.weapon_slug,
            weapon_name_en=self._current_eval.weapon_name_en,
        )
        mod_by_id: Dict[str, ModDef] = {m.id: m for m in pool}

        new_id = str(mod_id).strip() if mod_id else None
        if new_id and new_id not in mod_by_id:
            return
        prev_id = self._slot_mod_ids[slot_idx]
        if new_id == prev_id:
            return

        self._conflict_notice = None
        if new_id is not None:
            for j, existing_id in enumerate(self._slot_mod_ids):
                if j != slot_idx and existing_id == new_id:
                    self._slot_mod_ids[j] = prev_id
                    break
            new_mod = mod_by_id[new_id]
            if new_mod.exclusive_group:
                for j, existing_id in enumerate(self._slot_mod_ids):
                    if j != slot_idx and existing_id and existing_id in mod_by_id:
                        other = mod_by_id[existing_id]
                        if other.exclusive_group == new_mod.exclusive_group:
                            self._slot_mod_ids[j] = None
                            self._locked_slots.discard(j)
                            self._conflict_notice = (
                                f"已自动卸下互斥 Mod【{other.name_zh}】（与【{new_mod.name_zh}】同系不可共存）",
                                f"Auto-removed conflicting [{other.name_en}] (mutually exclusive with [{new_mod.name_en}])",
                            )
        self._slot_mod_ids[slot_idx] = new_id
        if new_id is not None:
            self._locked_slots.add(slot_idx)
        else:
            self._locked_slots.discard(slot_idx)
        self._evaluate_current_selection()

    def set_selected_arcane(self, arcane_id: Optional[str]) -> None:
        if self._current_eval is None:
            return
        norm = str(arcane_id).strip() if arcane_id else None
        if norm == self._selected_arcane_id:
            return
        self._conflict_notice = None
        self._selected_arcane_id = norm
        self._evaluate_current_selection()

    def set_selected_exilus(self, exilus_id: Optional[str]) -> None:
        """Equip or clear Slot #9 Exilus Mod and live-recalculate."""
        if self._current_eval is None:
            return
        norm = str(exilus_id).strip() if exilus_id else None
        if norm == self._selected_exilus_id:
            return
        self._conflict_notice = None
        self._selected_exilus_id = norm
        self._evaluate_current_selection()

    def set_archetype(self, archetype_key: str) -> None:
        if not archetype_key or archetype_key == self._archetype:
            return
        self._archetype = archetype_key
        # Sync Incarnon evolution preset with archetype choice for ALL `non_crit_2000` Incarnon weapons
        # (Laetum, Phenmor, Felarx, etc.): non_crit_devour <-> standard <-> auto.
        ev = self._current_eval
        if ev is not None and self._build_tier == BUILD_TIER_SP_READY:
            from src.build_rules import BuildRulesRepository

            derived = BuildRulesRepository.instance().resolve_incarnon_evos_for_archetype(
                ev.weapon_slug, ev.weapon_name_en, archetype_key
            )
            if derived is not None:
                self._incarnon_evos = derived
        self._recompute_recommended()

    def reset_to_recommended(self) -> None:
        if self._recommended_result is None:
            return
        rec = self._recommended_result
        slot_count = 7 if rec.use_riven else 8
        self._slot_mod_ids = [s.mod.id for s in rec.mods[:slot_count]]
        while len(self._slot_mod_ids) < 8:
            self._slot_mod_ids.append(None)
        self._selected_arcane_id = rec.arcane.id if rec.arcane is not None else None
        self._selected_exilus_id = None
        self._is_customized = False
        self._locked_slots.clear()
        self._conflict_notice = None
        self._auto_polarize_slots(rec)
        self._last_result = rec
        self._btn_reopt_locked.setEnabled(False)
        self._btn_reset_rec.setEnabled(False)
        self._render_result(rec)

    def _auto_polarize_slots(self, res: BuildOptimizationResult) -> None:
        """Auto-polarize highest-drain slots so total drain fits weapon capacity (60 gun / 70 melee)."""
        self._slot_polarized = [False] * 8
        self._riven_polarized = False
        self._exilus_polarized = False
        cap_max = 70 if (res.weapon_class or "").lower() == "melee" else 60
        slot_count = 7 if res.use_riven else 8

        drains: List[Tuple[int, int]] = []  # (drain, slot_idx; -1 = riven)
        total = 0
        for i in range(slot_count):
            if i < len(res.mods):
                m = res.mods[i].mod
                _pol, d = lookup_mod_polarity_and_drain(m.name_en, m.name_zh, m.id)
                total += d
                drains.append((d, i))
        if res.use_riven:
            total += 18
            drains.append((18, -1))

        # Polarize highest-drain slots first until total <= cap_max
        drains.sort(key=lambda x: x[0], reverse=True)
        for d, s_idx in drains:
            if total <= cap_max:
                break
            saved = d - calc_effective_drain(d, True)
            if saved <= 0:
                continue
            if s_idx == -1:
                self._riven_polarized = True
            else:
                self._slot_polarized[s_idx] = True
            total -= saved

    def _toggle_slot_polarized(self, slot_idx: int) -> None:
        if 0 <= slot_idx < 8:
            self._slot_polarized[slot_idx] = not self._slot_polarized[slot_idx]
            if self._last_result is not None:
                self._render_result(self._last_result)

    def _toggle_riven_polarized(self) -> None:
        self._riven_polarized = not self._riven_polarized
        if self._last_result is not None:
            self._render_result(self._last_result)

    def _toggle_exilus_polarized(self) -> None:
        self._exilus_polarized = not self._exilus_polarized
        if self._last_result is not None:
            self._render_result(self._last_result)

    def _compute_capacity_summary(
        self,
        res: BuildOptimizationResult,
        mod_by_id: Dict[str, ModDef],
    ) -> Tuple[int, int, int]:
        """Return `(used_capacity, max_capacity, polarized_slot_count)` for active build."""
        cap_max = 70 if (res.weapon_class or "").lower() == "melee" else 60
        slot_count = 7 if res.use_riven else 8
        used = 0
        pol_cnt = 0
        for i in range(slot_count):
            mid = self._slot_mod_ids[i] if i < len(self._slot_mod_ids) else None
            m = mod_by_id.get(mid) if mid else None
            if m is not None:
                _pol, d = lookup_mod_polarity_and_drain(m.name_en, m.name_zh, m.id)
                is_pol = bool(self._slot_polarized[i])
                used += calc_effective_drain(d, is_pol)
                if is_pol:
                    pol_cnt += 1
        if res.use_riven:
            used += calc_effective_drain(18, self._riven_polarized)
            if self._riven_polarized:
                pol_cnt += 1
        if res.exilus_mod is not None:
            _ep, ed = lookup_mod_polarity_and_drain(res.exilus_mod.name_en, res.exilus_mod.name_zh, res.exilus_mod.id)
            used += calc_effective_drain(ed, self._exilus_polarized)
            if self._exilus_polarized:
                pol_cnt += 1
        return used, cap_max, pol_cnt

    # ---- Internal logic ----

    def _set_scenario(self, scenario_key: str) -> None:
        if scenario_key not in SCENARIO_KEYS:
            return
        self._scenario = scenario_key
        for skey, btn in self._scenario_btns.items():
            btn.blockSignals(True)
            btn.setChecked(skey == self._scenario)
            btn.blockSignals(False)
        self._recompute_recommended()

    def _on_archetype_combo_changed(self, _index: int) -> None:
        if self._updating_widgets:
            return
        akey = self._cmb_archetype.currentData()
        if isinstance(akey, str) and akey:
            self.set_archetype(akey)

    def _on_variant_combo_changed(self, _index: int) -> None:
        if self._updating_widgets:
            return
        vslug = self._cmb_variant.currentData()
        if isinstance(vslug, str) and vslug:
            self.set_selected_variant(vslug)

    def _on_valence_changed(self, *_args) -> None:
        if self._updating_widgets:
            return
        el = self._cmb_valence_elem.currentData()
        pct = int(self._spin_valence_pct.value())
        if isinstance(el, str) and el:
            self.set_valence(el, pct)

    def _on_no_bane_toggled(self, checked: bool) -> None:
        self._no_bane = bool(checked)
        self._recompute_recommended()

    def get_active_incarnon_evo_ids(self) -> List[str]:
        """Return WFSim `payload[5]` evolution perk string IDs (`["", evo2, evo3, evo4, ...]`).

        WFSim's `importShare` maps index `i` -> tier `i + 1` and calls `id.startsWith(pre)`,
        so index 0 is `""` (keep default Evo I) and indices 1..4 carry snake_case perk IDs.
        """
        ev = self._current_eval
        if ev is None or self._build_tier != BUILD_TIER_SP_READY:
            return []
        from src.build_rules import BuildRulesRepository

        ov = BuildRulesRepository.instance().resolve_incarnon_effective_stats(
            ev.weapon_slug, ev.weapon_name_en, selected_evos=self._incarnon_evos
        )
        if not ov or not isinstance(ov.get("evolutions"), dict):
            return []
        evos_cfg = ov["evolutions"]
        sel_map = ov.get("selected_evos") or {}
        evo_ids: List[str] = [""]  # index 0 -> Tier 1 (Evo I default)
        for sk in ("evo_2", "evo_3", "evo_4", "evo_5"):
            opts = evos_cfg.get(sk)
            if not isinstance(opts, list) or not opts:
                continue
            chosen_id = str(sel_map.get(sk) or "")
            chosen_opt = next(
                (o for o in opts if isinstance(o, dict) and str(o.get("id") or "") == chosen_id),
                opts[0] if isinstance(opts[0], dict) else None,
            )
            slug = ""
            if isinstance(chosen_opt, dict):
                # Prefer official English name in parentheses (e.g. "死亡首级 (Deadhead)" -> "deadhead")
                name_str = str(chosen_opt.get("name") or "")
                m = re.search(r"\(([A-Za-z0-9'\-\s]+)\)", name_str)
                if m:
                    en_clean = m.group(1).strip().lower().replace("'", "")
                    slug = re.sub(r"[^a-z0-9]+", "_", en_clean).strip("_")
                if not slug:
                    slug = str(chosen_opt.get("id") or "").strip().lower()
            evo_ids.append(slug)
        return evo_ids if any(evo_ids) else []

    def set_incarnon_evolutions(self, evos: Optional[Dict[str, str]]) -> None:
        """Set custom Incarnon Evo II/III/IV/V perk IDs (or None/empty to restore Auto Meta) and recompute."""
        self._incarnon_evos = dict(evos) if isinstance(evos, dict) else {}
        if self._is_customized and self._locked_slots:
            self._on_reoptimize_around_edits_clicked()
        elif self._is_customized:
            self._evaluate_current_selection()
        else:
            self._recompute_recommended()

    def _sync_incarnon_evo_btn(self) -> None:
        if not hasattr(self, "_btn_incarnon_evos"):
            return
        ev = self._current_eval
        if (
            ev is None
            or self._build_tier != BUILD_TIER_SP_READY
            or self._archetype == "standard"
        ):
            self._btn_incarnon_evos.hide()
            return
        from src.build_rules import BuildRulesRepository

        ov = BuildRulesRepository.instance().resolve_incarnon_effective_stats(
            ev.weapon_slug, ev.weapon_name_en, selected_evos=self._incarnon_evos
        )
        if not ov or not ov.get("evolutions"):
            self._btn_incarnon_evos.hide()
            return
        is_zh = self._lang in ("zh_CN", "zh_TW")
        is_custom = bool(ov.get("is_custom"))
        if is_zh:
            self._btn_incarnon_evos.setText(
                "灵化进化：已自定义 ▾" if is_custom else "灵化进化：自动推荐（热门） ▾"
            )
            tip_lines = [
                f"当前灵化基础面板：暴率 {float(ov['base_cc'])*100:.1f}% · 爆伤 {float(ov['base_cd']):.2f}x · 触发 {float(ov['base_sc'])*100:.1f}%"
            ]
        else:
            self._btn_incarnon_evos.setText(
                "Incarnon Evos: Custom ▾" if is_custom else "Incarnon Evos: Auto (Meta) ▾"
            )
            tip_lines = [
                f"Effective Incarnon Base: {float(ov['base_cc'])*100:.1f}% CC · {float(ov['base_cd']):.2f}x CD · {float(ov['base_sc'])*100:.1f}% SC"
            ]
        for p in ov.get("active_perks") or []:
            tip_lines.append(f"• {p['stage_label']}: {p['name']} ({p['desc']})")
        self._btn_incarnon_evos.setToolTip("\n".join(tip_lines))
        self._btn_incarnon_evos.setCheckable(True)
        self._btn_incarnon_evos.setChecked(is_custom)
        self._btn_incarnon_evos.show()

    def _open_incarnon_evo_popup(self) -> None:
        ev = self._current_eval
        if ev is None:
            return
        from src.build_rules import BuildRulesRepository

        repo = BuildRulesRepository.instance()
        ov = repo.resolve_incarnon_effective_stats(
            ev.weapon_slug, ev.weapon_name_en, selected_evos=self._incarnon_evos
        )
        if not ov or not ov.get("evolutions"):
            return

        if self._incarnon_popup is not None:
            try:
                self._incarnon_popup.hide()
                self._incarnon_popup.deleteLater()
            except Exception:
                pass
            self._incarnon_popup = None

        is_zh = self._lang in ("zh_CN", "zh_TW")
        colors = self._theme_colors
        bg = colors.get("bg", "#120C20")
        border = colors.get("border", "#A876FF")
        accent = colors.get("accent", "#FFD166")
        text = colors.get("text", "#EFE4FF")
        muted = colors.get("muted", "#B0A6C8")

        pop = QDialog(self, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        pop.setStyleSheet(
            f"QDialog {{ background-color: {bg}; border: 1.5px solid {accent}; border-radius: 8px; }}"
            f"QLabel {{ color: {text}; background: transparent; border: none; }}"
            f"QRadioButton {{ color: {text}; background: transparent; spacing: 6px; padding: 2px 4px; }}"
            f"QRadioButton::indicator {{ width: 13px; height: 13px; border-radius: 7px; border: 1.5px solid {border}; background: {bg}; }}"
            f"QRadioButton::indicator:checked {{ border: 1.5px solid {accent}; background: {accent}; }}"
            f"QPushButton {{ background-color: {_blend_hex(bg, border, 0.25)}; color: {accent}; border: 1px solid {accent}; border-radius: 5px; padding: 4px 10px; font-weight: bold; }}"
            f"QPushButton:hover {{ background-color: {_blend_hex(bg, accent, 0.22)}; }}"
        )
        lay = QVBoxLayout(pop)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)

        lbl_hdr = QLabel(
            f"{ev.weapon_name or ev.weapon_name_en} · 灵化进化词条" if is_zh else f"{ev.weapon_name_en} · Incarnon Evolutions"
        )
        lbl_hdr.setStyleSheet(f"color: {accent}; font-weight: bold; font-size: {self._font_px + 1}px;")
        lay.addWidget(lbl_hdr)

        lbl_preview = QLabel("")
        lbl_preview.setStyleSheet(
            f"color: {text}; background-color: {_blend_hex(bg, border, 0.16)}; "
            f"border: 1px solid {_blend_hex(bg, border, 0.45)}; border-radius: 5px; padding: 5px 8px; font-size: {self._font_px - 1}px;"
        )
        lay.addWidget(lbl_preview)

        def _update_preview() -> None:
            cur = repo.resolve_incarnon_effective_stats(
                ev.weapon_slug, ev.weapon_name_en, selected_evos=self._incarnon_evos
            )
            if not cur:
                return
            if is_zh:
                lbl_preview.setText(
                    f"有效基础面板：暴率 {float(cur['base_cc'])*100:.1f}%  ·  爆伤 {float(cur['base_cd']):.2f}x  ·  触发 {float(cur['base_sc'])*100:.1f}%"
                )
            else:
                lbl_preview.setText(
                    f"Effective Base: {float(cur['base_cc'])*100:.1f}% CC  ·  {float(cur['base_cd']):.2f}x CD  ·  {float(cur['base_sc'])*100:.1f}% SC"
                )

        evos_cfg = ov["evolutions"]
        selected_map = dict(ov.get("selected_evos") or {})
        btn_groups: List[QButtonGroup] = []
        for stage_key, stage_lbl in (("evo_2", "Evo II"), ("evo_3", "Evo III"), ("evo_4", "Evo IV"), ("evo_5", "Evo V")):
            opts = evos_cfg.get(stage_key)
            if not isinstance(opts, list) or not opts:
                continue
            lbl_s = QLabel(stage_lbl)
            lbl_s.setStyleSheet(f"color: {accent}; font-weight: bold; font-size: {self._font_px}px; margin-top: 2px;")
            lay.addWidget(lbl_s)
            grp = QButtonGroup(pop)
            btn_groups.append(grp)
            for opt in opts:
                if not isinstance(opt, dict):
                    continue
                oid = str(opt.get("id") or "")
                oname = str(opt.get("name") or oid)
                odesc = str(opt.get("desc") or "")
                tag = (" [推荐]" if is_zh else " [Meta]") if opt.get("default") else ""
                rb = QRadioButton(f"{oname}{tag}  —  {odesc}" if odesc else f"{oname}{tag}")
                rb.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                rb.setChecked(selected_map.get(stage_key) == oid)
                grp.addButton(rb)
                lay.addWidget(rb)

                def _on_pick(checked: bool, sk: str = stage_key, pid: str = oid) -> None:
                    if not checked:
                        return
                    nxt = dict(self._incarnon_evos)
                    nxt[sk] = pid
                    self._incarnon_evos = nxt
                    _update_preview()
                    self.set_incarnon_evolutions(self._incarnon_evos)

                rb.toggled.connect(_on_pick)

        _update_preview()
        foot = QHBoxLayout()
        foot.addStretch(1)
        btn_reset = QPushButton("恢复自动推荐" if is_zh else "Reset to Auto (Meta)")
        btn_reset.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        btn_reset.setCursor(Qt.CursorShape.PointingHandCursor)

        def _on_reset() -> None:
            self.set_incarnon_evolutions({})
            pop.close()

        btn_reset.clicked.connect(_on_reset)
        foot.addWidget(btn_reset)
        lay.addLayout(foot)

        pop.adjustSize()
        pos = self._btn_incarnon_evos.mapToGlobal(QPoint(0, self._btn_incarnon_evos.height() + 4))
        screen = QGuiApplication.screenAt(pos) or QGuiApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            px = min(max(avail.left() + 8, pos.x()), max(avail.left() + 8, avail.right() - pop.width() - 8))
            py = min(max(avail.top() + 8, pos.y()), max(avail.top() + 8, avail.bottom() - pop.height() - 8))
            pos = QPoint(px, py)
        pop.move(pos)
        self._incarnon_popup = pop
        pop.show()

    def _on_reset_recommended_clicked(self) -> None:
        self.reset_to_recommended()

    def _set_build_tier(self, tier_key: str) -> None:
        if tier_key not in (BUILD_TIER_STARTER, BUILD_TIER_SP_READY):
            return
        self._build_tier = tier_key
        for tkey, btn in self._tier_btns.items():
            btn.blockSignals(True)
            btn.setChecked(tkey == self._build_tier)
            btn.blockSignals(False)
        if not self._no_riven_baseline and self._is_practice_mode:
            self._no_riven_baseline = True
            self._chk_no_riven.blockSignals(True)
            self._chk_no_riven.setChecked(True)
            self._chk_no_riven.blockSignals(False)
        if self._build_tier == BUILD_TIER_STARTER:
            self._archetype = ARCHETYPE_AUTO
            self._lbl_archetype.hide()
            self._cmb_archetype.hide()
        self._recompute_recommended()

    def _on_no_riven_toggled(self, checked: bool) -> None:
        self._no_riven_baseline = bool(checked)
        if self._no_riven_baseline and self._build_tier == BUILD_TIER_STARTER:
            self._archetype = ARCHETYPE_AUTO
        self._recompute_recommended()

    def _refresh_build_catalog_btn(self) -> None:
        if not hasattr(self, "_btn_update_builds"):
            return
        is_zh = self._lang in ("zh_CN", "zh_TW")
        info = BuildCatalogRepository.instance().get_status_info()
        outdated = bool(info.get("patch_outdated", False))
        v_mods = load_data_versions().get("modules") or {}
        b_rec = v_mods.get("builds") if isinstance(v_mods, dict) else None
        ts = float(b_rec.get("timestamp", 0.0)) if isinstance(b_rec, dict) else 0.0
        updated_str = info.get("updated_at") or ""
        if ts > 0:
            from datetime import datetime
            updated_str = datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")
        elif updated_str:
            updated_str = updated_str[:16].replace("T", " ")
        else:
            updated_str = "内置兜底" if is_zh else "Built-in"

        patch = info.get("game_patch") or "-"
        if outdated:
            _bg_cur = (self._theme_colors or resolve_theme_colors(DEFAULT_THEME_PRESET)).get("bg", "#120C20")
            _q_bg = QColor(_bg_cur)
            _light = (0.299 * _q_bg.red() + 0.587 * _q_bg.green() + 0.114 * _q_bg.blue()) / 255.0 >= 0.55
            _warn_fg = "#92400E" if _light else "#FCD34D"
            self._btn_update_builds.setText("⚠ 更新配装库" if is_zh else "⚠ Update Builds")
            self._btn_update_builds.setStyleSheet(
                f"QPushButton {{ background-color: rgba(245, 158, 11, 0.14); color: {_warn_fg}; border: 1px solid rgba(245, 158, 11, 0.60); border-radius: 6px; padding: 5px 10px; font-size: {self._font_px}px; font-weight: bold; }}"
                "QPushButton:hover { background-color: rgba(245, 158, 11, 0.24); border-color: #F59E0B; }"
            )
            tip = (
                f"配装库版本 ({patch}) 落后于当前游戏版本，建议点击更新\n上次更新：{updated_str}"
                if is_zh
                else f"Build catalog patch ({patch}) is outdated; click to update\nLast updated: {updated_str}"
            )
        else:
            self._btn_update_builds.setText("🔄 更新配装库" if is_zh else "🔄 Update Builds")
            self._btn_update_builds.setStyleSheet("")
            tip = (
                f"联网更新正常钢铁之路配装库（当前适配版本：{patch}）\n上次更新：{updated_str}"
                if is_zh
                else f"Hot-update Normal SP build catalog (patch: {patch})\nLast updated: {updated_str}"
            )
        self._btn_update_builds.setToolTip(tip)
        if hasattr(self, "_lbl_disclaimer"):
            base_disc = I18N.t("panel.opt_disclaimer", self._lang)
            ver_tag = (
                f"配装库 v{patch}（更新：{updated_str}）"
                if is_zh
                else f"Builds v{patch} (Updated: {updated_str})"
            )
            self._lbl_disclaimer.setText(f"{base_disc}  ·  {ver_tag}")

    def _on_update_builds_clicked(self) -> None:
        is_zh = self._lang in ("zh_CN", "zh_TW")
        tokens = self._theme_tokens()
        _warn_fg = str(tokens["warning_text"])
        _ok_fg = str(tokens["success_text"])
        _err_fg = str(tokens["danger_text"])
        _is_light = bool(tokens["is_light"])
        _warn_bg = "#FEF3C7" if _is_light else "#1E293B"
        _ok_bg = "#DCFCE7" if _is_light else "#112A1D"
        _err_bg = "#FEE2E2" if _is_light else "#2E1316"
        if self._hot_mgr.is_updating():
            self._builds_update_reset_timer.stop()
            self._btn_update_builds.setEnabled(False)
            self._btn_update_builds.setText("⏳ 更新中..." if is_zh else "⏳ Updating...")
            self._btn_update_builds.setStyleSheet(
                f"QPushButton {{ background-color: {_warn_bg}; color: {_warn_fg}; border: 1px solid #F59E0B; border-radius: 6px; padding: 5px 10px; font-size: {self._font_px}px; font-weight: bold; }}"
            )
            self._builds_update_reset_timer.start(2200)
            return
        self._builds_update_reset_timer.stop()
        self._btn_update_builds.setEnabled(False)
        self._btn_update_builds.setText("⏳ 更新中..." if is_zh else "⏳ Updating...")
        self._btn_update_builds.setStyleSheet(
            f"QPushButton {{ background-color: {_warn_bg}; color: {_warn_fg}; border: 1px solid #F59E0B; border-radius: 6px; padding: 5px 10px; font-size: {self._font_px}px; font-weight: bold; }}"
        )
        started = self._hot_mgr.start_hot_update(["builds"])
        if not started:
            self._builds_update_reset_timer.start(1800)

    def _on_builds_hot_state_changed(self, running: bool, modules: list) -> None:
        if not hasattr(self, "_btn_update_builds"):
            return
        is_zh = self._lang in ("zh_CN", "zh_TW")
        tokens = self._theme_tokens()
        _warn_bg = "#FEF3C7" if bool(tokens["is_light"]) else "#1E293B"
        _warn_fg = str(tokens["warning_text"])
        if running and ("builds" in modules or not modules):
            self._builds_update_reset_timer.stop()
            self._btn_update_builds.setEnabled(False)
            self._btn_update_builds.setText("⏳ 更新中..." if is_zh else "⏳ Updating...")
            self._btn_update_builds.setStyleSheet(
                f"QPushButton {{ background-color: {_warn_bg}; color: {_warn_fg}; border: 1px solid #F59E0B; border-radius: 6px; padding: 5px 10px; font-size: {self._font_px}px; font-weight: bold; }}"
            )
        else:
            self._btn_update_builds.setEnabled(True)
            if not self._builds_update_reset_timer.isActive():
                self._refresh_build_catalog_btn()

    def _on_builds_hot_finished(self, res: dict) -> None:
        if not hasattr(self, "_btn_update_builds"):
            return
        mods_req = [str(m).lower() for m in (res.get("modules") or [])]
        if mods_req and "builds" not in mods_req:
            return
        is_zh = self._lang in ("zh_CN", "zh_TW")
        status = str(res.get("status") or "").lower()
        tokens = self._theme_tokens()
        _is_light = bool(tokens["is_light"])
        self._btn_update_builds.setEnabled(True)
        if status in ("ok", "partial"):
            self._btn_update_builds.setText("✓ 配装库已更新" if is_zh else "✓ Builds Updated")
            self._btn_update_builds.setStyleSheet(
                f"QPushButton {{ background-color: {'#DCFCE7' if _is_light else '#112A1D'}; color: {tokens['success_text']}; border: 1px solid {'#16A34A' if _is_light else '#22C55E'}; border-radius: 6px; padding: 5px 10px; font-size: {self._font_px}px; font-weight: bold; }}"
            )
            self._builds_update_reset_timer.start(2600)
        elif status == "failed":
            self._btn_update_builds.setText("⚠ 更新失败" if is_zh else "⚠ Update Failed")
            self._btn_update_builds.setStyleSheet(
                f"QPushButton {{ background-color: {'#FEE2E2' if _is_light else '#2E1316'}; color: {tokens['danger_text']}; border: 1px solid {'#DC2626' if _is_light else '#EF4444'}; border-radius: 6px; padding: 5px 10px; font-size: {self._font_px}px; font-weight: bold; }}"
            )
            self._builds_update_reset_timer.start(3000)
        else:
            self._refresh_build_catalog_btn()

    def _on_builds_hot_reloaded(self, modules: list) -> None:
        mods_set = set(modules or [])
        if mods_set & {"builds", "mods", "weapons"}:
            from src.build_optimizer import reload_optimizer_catalog

            reload_optimizer_catalog()
            if "builds" in mods_set:
                BuildCatalogRepository.instance().reload()
                self._refresh_build_catalog_btn()
            if self._current_eval is not None:
                if self._is_customized and self._locked_slots:
                    self._on_reoptimize_around_edits_clicked()
                else:
                    self._recompute_recommended()

    def _recompute_recommended(self) -> None:
        if self._current_eval is None:
            self._btn_send_wfsim.setEnabled(False)
            self._btn_send_riven_only.setEnabled(False)
            self._btn_reset_rec.setEnabled(False)
            return
        if self._no_riven_baseline:
            eff_arch = ARCHETYPE_AUTO if self._build_tier == BUILD_TIER_STARTER else self._archetype
            rec = optimize_sp_baseline_build(
                self._current_eval,
                tier=self._build_tier,
                use_riven=False,
                allow_bane_mods=not self._no_bane,
                archetype=eff_arch,
                valence_element=self._valence_element,
                valence_bonus=self._valence_bonus if self._valence_element else None,
                incarnon_evos=self._incarnon_evos or None,
            )
        else:
            eval_riven = self._current_eval
            inc_deltas_r: Optional[Dict[str, float]] = None
            if self._build_tier == BUILD_TIER_SP_READY:
                eval_riven, inc_ov_r = _apply_incarnon_override(
                    self._current_eval,
                    tier=self._build_tier,
                    archetype_id=self._archetype,
                    incarnon_evos=self._incarnon_evos or None,
                )
                if isinstance(inc_ov_r, dict):
                    inc_deltas_r = inc_ov_r.get("extra_deltas")
            rec = optimize_build_for_riven(
                eval_riven,
                scenario=self._scenario,
                allow_bane_mods=not self._no_bane,
                archetype=self._archetype,
                valence_element=self._valence_element,
                valence_bonus=self._valence_bonus if self._valence_element else None,
                incarnon_deltas=inc_deltas_r,
            )
        self._recommended_result = rec
        slot_count = 7 if rec.use_riven else 8
        self._slot_mod_ids = [s.mod.id for s in rec.mods[:slot_count]]
        while len(self._slot_mod_ids) < 8:
            self._slot_mod_ids.append(None)
        self._selected_arcane_id = rec.arcane.id if rec.arcane is not None else None
        self._selected_exilus_id = None
        self._is_customized = False
        self._locked_slots.clear()
        self._conflict_notice = None
        self._auto_polarize_slots(rec)
        self._last_result = rec
        self._lbl_wfsim_feedback.hide()
        self._btn_send_wfsim.setEnabled(True)
        # In Practice Mode (no scanned Riven stats), only full-build export applies (Riven-only has 0 stats)
        self._btn_send_riven_only.setEnabled(not self._is_practice_mode)
        self._btn_reopt_locked.setEnabled(False)
        self._btn_reset_rec.setEnabled(False)
        self._render_result(rec)

    def _on_reoptimize_around_edits_clicked(self) -> None:
        """Re-optimize all unlocked Mod slots & Arcane while preserving every user-edited slot in place."""
        if self._current_eval is None or not self._locked_slots:
            return
        use_riven = not self._no_riven_baseline
        slot_count = 7 if use_riven else 8
        pinned_by_slot: Dict[int, str] = {
            idx: str(self._slot_mod_ids[idx])
            for idx in sorted(self._locked_slots)
            if 0 <= idx < slot_count and self._slot_mod_ids[idx]
        }
        if not pinned_by_slot:
            self._btn_reopt_locked.setEnabled(False)
            return

        eff_arch = ARCHETYPE_AUTO if (not use_riven and self._build_tier == BUILD_TIER_STARTER) else self._archetype
        reopt = optimize_around_pinned_mods(
            self._current_eval,
            list(pinned_by_slot.values()),
            tier=self._build_tier,
            use_riven=use_riven,
            allow_bane_mods=not self._no_bane,
            scenario=self._scenario,
            archetype=eff_arch,
            valence_element=self._valence_element,
            valence_bonus=self._valence_bonus if self._valence_element else None,
            exilus_mod_id=self._selected_exilus_id,
            incarnon_evos=self._incarnon_evos or None,
        )

        # Keep every user-locked Mod in its exact slot index; fill remaining slots with newly optimized Mods
        pinned_id_set = set(pinned_by_slot.values())
        fill_ids = [s.mod.id for s in reopt.mods if s.mod.id not in pinned_id_set]
        new_slots: List[Optional[str]] = [None] * 8
        fill_iter = iter(fill_ids)
        for idx in range(slot_count):
            if idx in pinned_by_slot:
                new_slots[idx] = pinned_by_slot[idx]
            else:
                new_slots[idx] = next(fill_iter, None)
        self._slot_mod_ids = new_slots
        self._selected_arcane_id = reopt.arcane.id if reopt.arcane is not None else None
        self._is_customized = True
        self._conflict_notice = None
        self._auto_polarize_slots(reopt)
        self._last_result = reopt
        self._btn_reopt_locked.setEnabled(bool(self._locked_slots))
        self._btn_reset_rec.setEnabled(True)
        self._render_result(reopt)

    def _evaluate_current_selection(self) -> None:
        if self._current_eval is None:
            return
        rec = self._recommended_result
        use_riven = not self._no_riven_baseline
        slot_count = 7 if use_riven else 8
        rec_mods = [s.mod.id for s in rec.mods[:slot_count]] if rec is not None else []
        while len(rec_mods) < 8:
            rec_mods.append(None)
        rec_arc = rec.arcane.id if (rec is not None and rec.arcane is not None) else None

        self._is_customized = (
            (self._slot_mod_ids[:slot_count] != rec_mods[:slot_count])
            or (self._selected_arcane_id != rec_arc)
            or (self._selected_exilus_id is not None)
        )
        self._btn_reopt_locked.setEnabled(bool(self._locked_slots))
        self._btn_reset_rec.setEnabled(self._is_customized)

        if not self._is_customized and rec is not None:
            self._last_result = rec
            self._render_result(rec)
            return

        ref_score = rec.total_dps_index if rec is not None else None
        eval_for_custom = self._current_eval
        inc_deltas_c: Optional[Dict[str, float]] = None
        if self._build_tier == BUILD_TIER_SP_READY:
            eff_arch_c = ARCHETYPE_AUTO if self._build_tier == BUILD_TIER_STARTER else self._archetype
            eval_for_custom, inc_ov_c = _apply_incarnon_override(
                self._current_eval,
                tier=self._build_tier,
                archetype_id=eff_arch_c,
                incarnon_evos=self._incarnon_evos or None,
            )
            if isinstance(inc_ov_c, dict):
                inc_deltas_c = inc_ov_c.get("extra_deltas")
        custom_res = evaluate_custom_build_for_riven(
            eval_for_custom,
            self._slot_mod_ids[:slot_count],
            self._selected_arcane_id,
            scenario=self._scenario,
            reference_score=ref_score,
            exilus_mod_id=self._selected_exilus_id,
            archetype=self._archetype,
            valence_element=self._valence_element,
            valence_bonus=self._valence_bonus if self._valence_element else None,
            use_riven=use_riven,
            incarnon_deltas=inc_deltas_c,
        )
        self._last_result = custom_res
        self._render_result(custom_res)

    def swap_mod_slots(self, src_idx: int, dst_idx: int) -> None:
        """Swap two Mod slots (including polarization & user-lock states) and re-evaluate left-to-right elemental order."""
        if self._current_eval is None:
            return
        use_riven = not self._no_riven_baseline
        slot_count = 7 if use_riven else 8
        if not (0 <= src_idx < slot_count and 0 <= dst_idx < slot_count) or src_idx == dst_idx:
            return
        self._slot_mod_ids[src_idx], self._slot_mod_ids[dst_idx] = (
            self._slot_mod_ids[dst_idx],
            self._slot_mod_ids[src_idx],
        )
        self._slot_polarized[src_idx], self._slot_polarized[dst_idx] = (
            self._slot_polarized[dst_idx],
            self._slot_polarized[src_idx],
        )
        src_locked = src_idx in self._locked_slots
        dst_locked = dst_idx in self._locked_slots
        self._locked_slots.discard(src_idx)
        self._locked_slots.discard(dst_idx)
        if src_locked:
            self._locked_slots.add(dst_idx)
        if dst_locked:
            self._locked_slots.add(src_idx)
        self._conflict_notice = None
        self._evaluate_current_selection()

    def _on_slot_mod_selected(self, slot_idx: int, mod_id: str) -> None:
        if self._updating_widgets:
            return
        self.set_slot_mod(slot_idx, mod_id or None)

    def _on_arcane_selected(self, arcane_id: str) -> None:
        if self._updating_widgets:
            return
        self.set_selected_arcane(arcane_id or None)

    def _on_exilus_selected(self, exilus_id: str) -> None:
        if self._updating_widgets:
            return
        self.set_selected_exilus(exilus_id or None)

    def _clear_mod_grid(self) -> None:
        for sel in self._slot_combos:
            sel._popup.hide()
        while self._mod_grid.count():
            item = self._mod_grid.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.deleteLater()
        self._slot_frames.clear()
        self._slot_combos.clear()

    def _render_overall_stats(self, summary: Optional[BuildStatSummary], lang: str) -> None:
        while self._stats_grid.count():
            item = self._stats_grid.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.deleteLater()
        self._stat_pills.clear()

        if summary is None:
            return

        is_zh = lang in ("zh_CN", "zh_TW")
        is_melee = summary.weapon_class == "melee"
        tokens = self._theme_tokens()
        bg = str(tokens["bg_canvas"])
        border = str(tokens["border"])
        text = str(tokens["text"])
        is_light = bool(tokens["is_light"])
        is_brutal = bool(tokens["is_paper_brutal"])
        pill_bg = "#FFFFFF" if is_brutal else (_blend_hex(bg, "#FFFFFF", 0.55) if is_light else _blend_hex(bg, border, 0.16))
        pill_bd = "#181818" if is_brutal else (str(tokens["border_card"]) if is_light else _blend_hex(bg, border, 0.45))
        pill_rad = "2px" if is_brutal else "6px"

        c_dmg = "#92400E" if is_light else "#FDE68A"
        c_ms = str(tokens["info_text"]) if is_light else "#93C5FD"
        c_fr = str(tokens["success_text"]) if is_light else "#A7F3D0"
        c_range = "#6D28D9" if is_light else "#C4B5FD"
        c_crit = "#B45309" if is_light else "#FCD34D"
        c_cd = "#C2410C" if is_light else "#FDBA74"
        c_status = "#0E7490" if is_light else "#67E8F9"
        c_elem = "#15803D" if is_light else "#86EFAC"
        c_tau = "#7E22CE" if is_light else "#C084FC"
        c_sdmg = "#BE185D" if is_light else "#F9A8D4"
        c_fac = str(tokens["danger_text"]) if is_light else "#FCA5A5"
        c_punch = "#5B21B6" if is_light else "#DDD6FE"
        c_reload = "#334155" if is_light else "#CBD5E1"

        def _fmt_pct(v: float) -> str:
            return f"{v:+,.0f}%" if abs(v - round(v)) < 0.05 else f"{v:+,.1f}%"

        def _fmt_num(v: float) -> str:
            return f"{v:,.0f}" if v >= 100 else (f"{v:,.1f}" if v >= 10 else f"{v:.2f}")

        pills_data: List[Tuple[str, str, str]] = []
        pills_data.append(
            (
                "伤害" if is_zh else "Damage",
                f"{_fmt_num(summary.eff_damage)} ({_fmt_pct(summary.damage_bonus_pct)})",
                c_dmg,
            )
        )
        if not is_melee:
            pills_data.append(
                (
                    "多重" if is_zh else "Multishot",
                    f"{summary.eff_multishot:.2f} ({_fmt_pct(summary.multishot_pct)})",
                    c_ms,
                )
            )
            pills_data.append(
                (
                    "射速" if is_zh else "Fire Rate",
                    f"{summary.eff_fire_rate:.2f}/s ({_fmt_pct(summary.fire_rate_pct)})",
                    c_fr,
                )
            )
        else:
            pills_data.append(
                (
                    "攻速" if is_zh else "Attack Speed",
                    f"{summary.eff_fire_rate:.2f} ({_fmt_pct(summary.fire_rate_pct)})",
                    c_fr,
                )
            )
            pills_data.append(
                (
                    "范围" if is_zh else "Range",
                    f"{summary.eff_range_m:.2f}m ({summary.range_m:+.1f}m)",
                    c_range,
                )
            )

        pills_data.append(
            (
                "暴击" if is_zh else "Crit",
                f"{summary.eff_crit_chance_pct:.1f}% ({_fmt_pct(summary.crit_chance_bonus_pct)})",
                c_crit,
            )
        )
        pills_data.append(
            (
                "爆伤" if is_zh else "Crit DMG",
                f"{summary.eff_crit_mult:.2f}x ({_fmt_pct(summary.crit_damage_bonus_pct)})",
                c_cd,
            )
        )
        pills_data.append(
            (
                "触发" if is_zh else "Status",
                f"{summary.eff_status_chance_pct:.1f}% ({_fmt_pct(summary.status_chance_bonus_pct)})",
                c_status,
            )
        )
        # Per-element concrete value + percentage pills (e.g. "腐蚀: 198 (+180%)" or "束缚: 1,234 (+120%)")
        if summary.element_breakdown:
            _tau_func_names = {"束缚", "穿骨", "撕裂", "Bind", "Marrow", "Rend"}
            for e_zh, e_en, e_dmg, e_pct in summary.element_breakdown:
                e_lbl = e_zh if is_zh else e_en
                e_col = c_tau if (e_zh in _tau_func_names or e_en in _tau_func_names) else c_elem
                pills_data.append((e_lbl, f"{_fmt_num(e_dmg)} ({_fmt_pct(e_pct)})", e_col))
        else:
            pills_data.append(("元素" if is_zh else "Elemental", _fmt_pct(summary.elemental_pct), c_elem))

        if abs(summary.status_damage_pct) >= 0.5:
            pills_data.append(("异伤" if is_zh else "Status DMG", _fmt_pct(summary.status_damage_pct), c_sdmg))
        if abs(summary.faction_pct) >= 0.5:
            pills_data.append(("派系" if is_zh else "Faction", f"x{1.0 + summary.faction_pct / 100.0:.2f}", c_fac))
        if not is_melee and abs(summary.punch_through_m) >= 0.05:
            pills_data.append(("穿透" if is_zh else "Punch", f"{summary.punch_through_m:+.1f}m", c_punch))
        if not is_melee and abs(summary.reload_pct) >= 0.5:
            pills_data.append(("装填" if is_zh else "Reload", _fmt_pct(summary.reload_pct), c_reload))

        pill_px = max(10, self._font_px - 1)
        cols = 2 if self._font_px >= 17 else (3 if self._font_px >= 14 else 4)
        for idx, (label, val_txt, val_color) in enumerate(pills_data):
            pill = QLabel(f"<span style='color:{text};'>{label}：</span><b style='color:{val_color};'>{val_txt}</b>")
            pill.setTextFormat(Qt.TextFormat.RichText)
            pill.setWordWrap(True)
            pill.setStyleSheet(
                f"QLabel {{ background-color: {pill_bg}; border: 1px solid {pill_bd}; border-radius: {pill_rad}; padding: 4px 8px; font-size: {pill_px}px; }}"
            )
            self._stat_pills.append(pill)
            self._stats_grid.addWidget(pill, idx // cols, idx % cols)

    def _render_result(self, res: BuildOptimizationResult) -> None:
        ev = self._current_eval
        lang = self._lang
        is_zh = lang in ("zh_CN", "zh_TW")

        self._updating_widgets = True
        try:
            if ev is not None:
                w_name = ev.weapon_name if is_zh else (ev.weapon_name_en or ev.weapon_name or "")
                cls_txt = I18N.weapon_class(ev.weapon_class, lang)
                arch_txt = (res.active_archetype_zh if is_zh else res.active_archetype_en) or (
                    (ev.matched_archetype_name if is_zh else ev.matched_archetype_name_en) or ""
                )
                meta_parts = [f"{w_name} [{cls_txt}]"]
                if arch_txt:
                    meta_parts.append(arch_txt)
                if res.use_riven:
                    meta_parts.append(I18N.t("panel.opt_riven_gain_badge", lang, gain=res.riven_gain_pct))
                else:
                    tier_lbl = (
                        ("开荒过渡" if res.build_tier == BUILD_TIER_STARTER else "正常钢路")
                        if is_zh
                        else ("Starter" if res.build_tier == BUILD_TIER_STARTER else "Normal SP")
                    )
                    meta_parts.append(
                        f"无紫卡基准 · {tier_lbl} ({res.forma_range or '1-3 Forma'})"
                        if is_zh
                        else f"No-Riven Baseline · {tier_lbl} ({res.forma_range or '1-3 Forma'})"
                    )
                if self._is_customized and res.delta_vs_recommended_pct is not None:
                    meta_parts.append(I18N.t("panel.opt_modified_badge", lang, delta=res.delta_vs_recommended_pct))
                self._lbl_weapon_meta.setText("  ·  ".join(meta_parts))

                # Keep archetype selector visible in both Riven and No-Riven modes whenever >1 archetype applies
                self._lbl_practice_hint.setVisible(self._is_practice_mode and res.use_riven)

                # Sync Variant dropdown (visible ONLY when this weapon family has multiple variants)
                if len(self._variants) > 1:
                    self._lbl_variant.show()
                    self._cmb_variant.show()
                    self._cmb_variant.blockSignals(True)
                    self._cmb_variant.clear()
                    for v in self._variants:
                        self._cmb_variant.addItem(v.name_zh if is_zh else v.name_en, v.slug)
                    v_idx = self._cmb_variant.findData(self._selected_variant_slug)
                    self._cmb_variant.setCurrentIndex(v_idx if v_idx >= 0 else 0)
                    self._cmb_variant.blockSignals(False)
                else:
                    self._lbl_variant.hide()
                    self._cmb_variant.hide()

                # Sync strictly weapon-applicable Archetypes (never shows Incarnon on non-Incarnon weapons!)
                avail_archs = get_available_archetypes_for_weapon(
                    res.weapon_class,
                    weapon_slug=ev.weapon_slug,
                    weapon_name_en=ev.weapon_name_en,
                    crit_chance=ev.weapon_crit_chance,
                    status_chance=ev.weapon_status_chance,
                )
                self._cmb_archetype.blockSignals(True)
                self._cmb_archetype.clear()
                arch_labels = ARCHETYPE_LABELS_ZH if is_zh else ARCHETYPE_LABELS_EN
                for ak in avail_archs:
                    self._cmb_archetype.addItem(arch_labels.get(ak, ak), ak)
                a_idx = self._cmb_archetype.findData(self._archetype)
                self._cmb_archetype.setCurrentIndex(a_idx if a_idx >= 0 else 0)
                self._cmb_archetype.blockSignals(False)
                is_starter_mode = self._no_riven_baseline and (self._build_tier == BUILD_TIER_STARTER)
                show_arch = (len(avail_archs) > 1) and (not is_starter_mode)
                self._lbl_archetype.setVisible(show_arch)
                self._cmb_archetype.setVisible(show_arch)
                self._sync_incarnon_evo_btn()

                # Sync Progenitor Valence controls (visible ONLY for Kuva / Tenet / Coda weapons!)
                if is_progenitor_weapon(ev.weapon_slug, ev.weapon_name_en) and self._valence_element:
                    self._lbl_valence.show()
                    self._cmb_valence_elem.show()
                    self._spin_valence_pct.show()
                    val_labels = PROGENITOR_LABELS_ZH if is_zh else PROGENITOR_LABELS_EN
                    self._cmb_valence_elem.blockSignals(True)
                    self._cmb_valence_elem.clear()
                    for ek in PROGENITOR_ELEMENTS:
                        self._cmb_valence_elem.addItem(val_labels.get(ek, ek), ek)
                    ve_idx = self._cmb_valence_elem.findData(self._valence_element)
                    self._cmb_valence_elem.setCurrentIndex(ve_idx if ve_idx >= 0 else 0)
                    self._cmb_valence_elem.blockSignals(False)
                    self._spin_valence_pct.blockSignals(True)
                    self._spin_valence_pct.setValue(int(round(self._valence_bonus * 100)))
                    self._spin_valence_pct.blockSignals(False)
                else:
                    self._lbl_valence.hide()
                    self._cmb_valence_elem.hide()
                    self._spin_valence_pct.hide()

            colors = self._theme_colors or resolve_theme_colors(DEFAULT_THEME_PRESET)
            tokens = self._theme_tokens()
            bg = str(tokens["bg_canvas"])
            border = str(tokens["border"])
            accent = str(tokens["accent"])
            accent_text = str(tokens["accent_text"])
            text = str(tokens["text"])
            muted = str(tokens["text_muted"])
            is_light = bool(tokens["is_light"])
            is_brutal = bool(tokens["is_paper_brutal"])
            card_bg = "#FFFFFF" if is_brutal else (str(tokens["bg_card"]) if is_light else _blend_hex(bg, "#000000", 0.20))
            edited_bg = _blend_hex("#FFFFFF" if is_light else bg, accent, 0.08 if is_light else 0.15)
            card_rad = "2px" if is_brutal else "8px"
            card_bd_w = "2px" if is_brutal else "1px"
            stat_fg = str(tokens["info_text"]) if is_light else "#BAE6FD"
            gain_pos_fg = str(tokens["success_text"]) if is_light else "#6EE7B7"
            gain_neg_fg = str(tokens["danger_text"]) if is_light else "#FCA5A5"
            excl_fg = "#7E22CE" if is_light else "#C084FC"
            pol_on_fg = str(tokens["success_text"]) if is_light else "#4ADE80"
            pol_on_bg = "#DCFCE7" if is_light else "rgba(34, 197, 94, 34)"
            pol_on_bd = "#16A34A" if is_light else "rgba(74, 222, 128, 130)"
            pol_off_bg = "#F1F5F9" if is_light else "rgba(148, 163, 184, 22)"
            pol_off_bd = "#94A3B8" if is_light else "rgba(148, 163, 184, 70)"
            pol_off_fg_default = "#334155" if is_light else ""
            rep_badge_css = (
                f"color: #6B21A8; background-color: #F3E8FF; border: 1px solid #A855F7; border-radius: {'2px' if is_brutal else '4px'}; padding: 1px 5px;"
                if is_light
                else "color: #D8B4FE; background: transparent; border: none;"
            )

            pool = get_mod_pool(
                res.weapon_class,
                allow_bane_mods=True,
                optimizer_only=False,
                weapon_slug=ev.weapon_slug if ev is not None else "",
                weapon_name_en=ev.weapon_name_en if ev is not None else "",
            )
            slot_count = 7 if res.use_riven else 8
            mod_by_id: Dict[str, ModDef] = {m.id: m for m in pool}
            gain_by_id: Dict[str, float] = {s.mod.id: s.marginal_gain_pct for s in res.mods}
            rec_ids: List[Optional[str]] = (
                [s.mod.id for s in self._recommended_result.mods[:slot_count]]
                if self._recommended_result is not None
                else []
            )
            while len(rec_ids) < 8:
                rec_ids.append(None)

            # Append live Capacity & Polarized slot count to header meta
            used_cap, max_cap, pol_cnt = self._compute_capacity_summary(res, mod_by_id)
            over_cap = used_cap > max_cap
            cap_prefix = "⚠ " if over_cap else ""
            cap_txt = (
                f"{cap_prefix}容量 {used_cap}/{max_cap} · 已极化 {pol_cnt} 槽"
                if is_zh
                else f"{cap_prefix}Capacity {used_cap}/{max_cap} · {pol_cnt} Polarized"
            )
            cur_meta = self._lbl_weapon_meta.text()
            if cur_meta:
                self._lbl_weapon_meta.setText(f"{cur_meta}  ·  {cap_txt}")

            self._clear_mod_grid()

            search_ph = I18N.t("panel.opt_search_mod_ph", lang)
            empty_lbl = I18N.t("panel.opt_empty_slot", lang)
            fpx = self._font_px
            sub_px = max(9, fpx - 2)
            stat_px = max(10, fpx - 1)
            for idx in range(slot_count):
                cur_mid = self._slot_mod_ids[idx]
                cur_mod = mod_by_id.get(cur_mid) if cur_mid else None
                slot_locked = (idx in self._locked_slots) and (cur_mid is not None)
                slot_edited = slot_locked or (self._is_customized and (cur_mid != rec_ids[idx]))
                is_pol = bool(self._slot_polarized[idx])

                c_border = accent if slot_edited else ("#181818" if is_brutal else (str(tokens["border_card"]) if is_light else _blend_hex(bg, border, 0.55)))
                c_bg = edited_bg if slot_edited else card_bg
                card_qss = f"QFrame#ModCard_{idx} {{ background-color: {c_bg}; border: {card_bd_w} solid {c_border}; border-radius: {card_rad}; }}"
                card = _DraggableModSlotCard(
                    idx,
                    accent_hex=accent,
                    normal_qss=card_qss,
                    bg_hex=c_bg,
                )
                card.slot_swap_requested.connect(self.swap_mod_slots)
                card.setToolTip(
                    "按住卡片空白处可拖动与其他槽位对换位置（实时改变元素合成顺序）"
                    if is_zh
                    else "Drag card to swap slot position (updates left-to-right elemental order)"
                )
                lay = QVBoxLayout(card)
                lay.setContentsMargins(9, 7, 9, 7)
                lay.setSpacing(3)

                top_row = QHBoxLayout()
                top_row.setContentsMargins(0, 0, 0, 0)
                top_row.setSpacing(4)
                idx_lbl = QLabel(f"⋮⋮ #{idx + 1}")
                idx_lbl.setCursor(Qt.CursorShape.OpenHandCursor)
                idx_lbl.setStyleSheet(f"color: {muted}; font-size: {sub_px}px; background: transparent; border: none;")
                top_row.addWidget(idx_lbl)
                if cur_mod is not None and cur_mod.compat_weapon:
                    ex_lbl = QLabel("★专属" if is_zh else "★Excl")
                    ex_lbl.setStyleSheet(f"color: {excl_fg}; font-size: {sub_px}px; font-weight: bold; background: transparent; border: none;")
                    top_row.addWidget(ex_lbl)
                if (not res.use_riven) and res.riven_replace_mod_id and cur_mid == res.riven_replace_mod_id:
                    rep_lbl = QLabel("可换紫卡" if is_zh else "Riven Slot")
                    rep_lbl.setStyleSheet(f"QLabel {{ {rep_badge_css} font-size: {sub_px}px; font-weight: bold; }}")
                    top_row.addWidget(rep_lbl)
                if slot_edited:
                    ed_lbl = QLabel(
                        ("🔒 已改" if is_zh else "🔒 Edited")
                        if slot_locked
                        else I18N.t("panel.opt_slot_modified_tag", lang)
                    )
                    ed_lbl.setStyleSheet(f"color: {accent_text}; font-size: {sub_px}px; font-weight: bold; background: transparent; border: none;")
                    top_row.addWidget(ed_lbl)
                top_row.addStretch(1)

                # Polarity + Drain + Slot Polarization toggle pill
                if cur_mod is not None:
                    pol_key, base_drain = lookup_mod_polarity_and_drain(cur_mod.name_en, cur_mod.name_zh, cur_mod.id)
                    eff_drain = calc_effective_drain(base_drain, is_pol)
                    pol_sym, pol_hex = POLARITY_DISPLAY.get(pol_key, ("·", muted))
                    pol_state_txt = (
                        ("已极化" if is_pol else "未极化")
                        if is_zh
                        else ("Pol" if is_pol else "Unpol")
                    )
                    canon_pol = normalize_polarity_key(pol_key)
                    icon_tint = pol_on_fg if is_pol else (("#334155" if is_light else "#F0D58C") if canon_pol == "umbra" else (pol_off_fg_default or pol_hex))
                    pol_qicon = (
                        IconManager.instance().get_polarity_qicon(canon_pol, size=14, color_hex=icon_tint)
                        if canon_pol
                        else QIcon()
                    )
                    if not pol_qicon.isNull():
                        pol_btn = QPushButton(f"{eff_drain} · {pol_state_txt}", card)
                        pol_btn.setIcon(pol_qicon)
                        pol_btn.setIconSize(QSize(14, 14))
                    else:
                        pol_btn = QPushButton(f"{pol_sym} {eff_drain} · {pol_state_txt}", card)
                    pol_btn.setObjectName("SlotPolarityBtn")
                    pol_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                    pol_btn.setCursor(Qt.CursorShape.PointingHandCursor)
                    pol_btn.setToolTip(
                        f"点击切换槽位极化状态（原消耗 {base_drain} → 极化后 {calc_effective_drain(base_drain, True)}）"
                        if is_zh
                        else f"Click to toggle slot polarization (base {base_drain} → polarized {calc_effective_drain(base_drain, True)})"
                    )
                    if is_pol:
                        pol_btn.setStyleSheet(
                            f"QPushButton {{ color: {pol_on_fg}; background-color: {pol_on_bg}; "
                            f"border: 1px solid {pol_on_bd}; border-radius: {'2px' if is_brutal else '4px'}; "
                            f"padding: 1px 6px; font-size: {sub_px}px; font-weight: 700; }}"
                        )
                    else:
                        pol_btn.setStyleSheet(
                            f"QPushButton {{ color: {pol_off_fg_default or pol_hex}; background-color: {pol_off_bg}; "
                            f"border: 1px solid {pol_off_bd}; border-radius: {'2px' if is_brutal else '4px'}; "
                            f"padding: 1px 6px; font-size: {sub_px}px; font-weight: 600; }}"
                        )
                    pol_btn.clicked.connect(lambda _c=False, s_i=idx: self._toggle_slot_polarized(s_i))
                    top_row.addWidget(pol_btn)
                lay.addLayout(top_row)

                sel = CategorySearchSelector(weapon_class=res.weapon_class, theme_colors=colors, font_px=fpx, parent=card)
                sel.populate_mods(
                    pool,
                    empty_label=empty_lbl,
                    placeholder=search_ph,
                    lang=lang,
                    selected_id=cur_mid,
                )
                sel.item_id_selected.connect(lambda mid, s_idx=idx: self._on_slot_mod_selected(s_idx, mid))
                lay.addWidget(sel)

                from src.build_rules import BuildRulesRepository

                set_eval_ui = BuildRulesRepository.instance().evaluate_active_mod_sets(s.mod.id for s in res.mods)
                active_set_members = set_eval_ui.get("active_member_ids") or set()
                if cur_mod is not None:
                    secondary = cur_mod.name_en if is_zh else cur_mod.name_zh
                    stat_txt = format_mod_stats(cur_mod, res.weapon_class, lang)
                    if cur_mod.id in active_set_members:
                        stat_txt = f"{stat_txt} · {'套装激活' if is_zh else 'Set Active'}" if stat_txt else ("套装激活" if is_zh else "Set Active")
                    gain_val = gain_by_id.get(cur_mod.id, 0.0)
                    gain_color = gain_pos_fg if gain_val >= 0 else gain_neg_fg
                    gain_txt = I18N.t("panel.opt_mod_gain", lang, gain=gain_val)
                else:
                    secondary = ""
                    stat_txt = empty_lbl
                    gain_color = muted
                    gain_txt = ""

                stat_lbl = QLabel(stat_txt)
                stat_lbl.setStyleSheet(f"color: {stat_fg}; font-size: {stat_px}px; background: transparent; border: none;")
                stat_lbl.setWordWrap(True)
                lay.addWidget(stat_lbl)

                lay.addStretch(1)
                if gain_txt:
                    gain_lbl = QLabel(gain_txt)
                    gain_lbl.setStyleSheet(f"color: {gain_color}; font-size: {stat_px}px; font-weight: bold; background: transparent; border: none;")
                    lay.addWidget(gain_lbl)

                self._slot_frames.append(card)
                self._slot_combos.append(sel)
                self._mod_grid.addWidget(card, idx // 4, idx % 4)

            # Slot 7 (8th card): Active Scanned Riven — rendered ONLY when use_riven=True!
            if res.use_riven:
                rcard = QFrame()
                rcard.setObjectName("RivenCard")
                rcard.setStyleSheet(
                    f"QFrame#RivenCard {{ background-color: {'#FAF5FF' if is_light else '#2A1246'}; "
                    f"border: 2px solid {'#7E22CE' if is_light else '#C084FC'}; border-radius: {card_rad}; }}"
                )
                rlay = QVBoxLayout(rcard)
                rlay.setContentsMargins(9, 7, 9, 7)
                rlay.setSpacing(3)

                r_top = QHBoxLayout()
                r_top.setContentsMargins(0, 0, 0, 0)
                r_tag = QLabel(I18N.t("panel.opt_riven_slot_tag", lang))
                r_tag.setStyleSheet(f"color: {'#6B21A8' if is_light else '#D8B4FE'}; font-size: {sub_px}px; font-weight: bold; background: transparent; border: none;")
                r_top.addWidget(r_tag)
                r_top.addStretch(1)
                r_eff_d = calc_effective_drain(18, self._riven_polarized)
                r_pol_txt = (
                    ("已极化" if self._riven_polarized else "未极化")
                    if is_zh
                    else ("Pol" if self._riven_polarized else "Unpol")
                )
                r_pol_btn = QPushButton(f"★ {r_eff_d} · {r_pol_txt}", rcard)
                r_pol_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                r_pol_btn.setCursor(Qt.CursorShape.PointingHandCursor)
                r_pol_btn.setStyleSheet(
                    f"QPushButton {{ color: {pol_on_fg if self._riven_polarized else ('#6B21A8' if is_light else '#E9D5FF')}; "
                    f"background-color: {pol_on_bg if self._riven_polarized else ('#F3E8FF' if is_light else 'rgba(192, 132, 252, 34)')}; "
                    f"border: 1px solid {pol_on_bd if self._riven_polarized else ('#A855F7' if is_light else 'rgba(192, 132, 252, 120)')}; "
                    f"border-radius: {'2px' if is_brutal else '4px'}; padding: 1px 5px; font-size: {sub_px}px; font-weight: 700; }}"
                )
                r_pol_btn.clicked.connect(self._toggle_riven_polarized)
                r_top.addWidget(r_pol_btn)
                rlay.addLayout(r_top)

                r_title_txt = (
                    self._current_riven.riven_name
                    if self._current_riven and self._current_riven.riven_name
                    else res.weapon_name
                )
                r_title = QLabel(r_title_txt)
                r_title.setStyleSheet(f"color: {'#581C87' if is_light else '#F5D0FE'}; font-size: {fpx + 1}px; font-weight: bold; background: transparent; border: none;")
                r_title.setWordWrap(True)
                rlay.addWidget(r_title)

                if ev is not None:
                    for se in ev.stat_evaluations[:4]:
                        line_txt = _format_riven_stat_line(se, lang)
                        s_col = gain_neg_fg if se.is_negative else ("#6B21A8" if is_light else "#E9D5FF")
                        sl = QLabel(line_txt)
                        sl.setStyleSheet(f"color: {s_col}; font-size: {stat_px}px; background: transparent; border: none;")
                        sl.setWordWrap(True)
                        rlay.addWidget(sl)

                rlay.addStretch(1)
                r_gain = QLabel(I18N.t("panel.opt_mod_gain", lang, gain=res.riven_gain_pct))
                r_gain.setStyleSheet(f"color: {gain_pos_fg}; font-size: {stat_px}px; font-weight: bold; background: transparent; border: none;")
                rlay.addWidget(r_gain)
                self._slot_frames.append(rcard)
                self._mod_grid.addWidget(rcard, 1, 3)

            # Searchable Arcane & Slot #9 Exilus bar
            arcanes = get_arcane_pool(res.weapon_class, optimizer_only=False)
            if arcanes:
                self._cmb_arcane.show()
                self._lbl_arcane_none.hide()
                self._cmb_arcane.populate_arcanes(
                    arcanes,
                    none_label=I18N.t("panel.opt_arcane_none_opt", lang),
                    placeholder=I18N.t("panel.opt_search_arcane_ph", lang),
                    lang=lang,
                    selected_id=self._selected_arcane_id,
                )
                arc_desc = ""
                if res.arcane is not None:
                    arc_desc = res.arcane.desc_zh if is_zh else res.arcane.desc_en
                self._lbl_arcane_desc.setText(arc_desc)
                self._lbl_arcane_desc.setVisible(bool(arc_desc))
            else:
                self._cmb_arcane.hide()
                self._lbl_arcane_none.show()
                self._lbl_arcane_desc.hide()

            exilus_mods = get_exilus_pool(
                res.weapon_class,
                weapon_slug=ev.weapon_slug if ev is not None else "",
                weapon_name_en=ev.weapon_name_en if ev is not None else "",
            )
            if exilus_mods:
                self._lbl_exilus.show()
                self._cmb_exilus.show()
                self._cmb_exilus._weapon_class = res.weapon_class
                self._cmb_exilus.populate_mods(
                    exilus_mods,
                    empty_label=I18N.t("panel.opt_exilus_none_opt", lang),
                    placeholder=I18N.t("panel.opt_search_exilus_ph", lang),
                    lang=lang,
                    selected_id=self._selected_exilus_id,
                )
                if res.exilus_mod is not None:
                    ex_pol, ex_drain = lookup_mod_polarity_and_drain(
                        res.exilus_mod.name_en, res.exilus_mod.name_zh, res.exilus_mod.id
                    )
                    ex_is_pol = bool(self._exilus_polarized)
                    ex_eff_drain = calc_effective_drain(ex_drain, ex_is_pol)
                    ex_sym, ex_hex = POLARITY_DISPLAY.get(ex_pol, ("·", muted))
                    ex_canon = normalize_polarity_key(ex_pol)
                    ex_state_txt = (
                        ("已极化" if ex_is_pol else "未极化")
                        if is_zh
                        else ("Pol" if ex_is_pol else "Unpol")
                    )
                    ex_tint = pol_on_fg if ex_is_pol else (("#334155" if is_light else "#F0D58C") if ex_canon == "umbra" else (pol_off_fg_default or ex_hex))
                    ex_qicon = (
                        IconManager.instance().get_polarity_qicon(ex_canon, size=14, color_hex=ex_tint)
                        if ex_canon
                        else QIcon()
                    )
                    if not ex_qicon.isNull():
                        self._btn_exilus_pol.setIcon(ex_qicon)
                        self._btn_exilus_pol.setIconSize(QSize(14, 14))
                        self._btn_exilus_pol.setText(f"{ex_eff_drain} · {ex_state_txt}")
                    else:
                        self._btn_exilus_pol.setIcon(QIcon())
                        self._btn_exilus_pol.setText(f"{ex_sym} {ex_eff_drain} · {ex_state_txt}")
                    if ex_is_pol:
                        self._btn_exilus_pol.setStyleSheet(
                            f"QPushButton {{ color: {pol_on_fg}; background-color: {pol_on_bg}; "
                            f"border: 1px solid {pol_on_bd}; border-radius: {'2px' if is_brutal else '4px'}; "
                            f"padding: 2px 7px; font-size: {sub_px}px; font-weight: 700; }}"
                        )
                    else:
                        self._btn_exilus_pol.setStyleSheet(
                            f"QPushButton {{ color: {pol_off_fg_default or ex_hex}; background-color: {pol_off_bg}; "
                            f"border: 1px solid {pol_off_bd}; border-radius: {'2px' if is_brutal else '4px'}; "
                            f"padding: 2px 7px; font-size: {sub_px}px; font-weight: 600; }}"
                        )
                    pol_disp = ex_canon.capitalize() if ex_canon else ex_sym
                    self._btn_exilus_pol.setToolTip(
                        f"点击切换 #9 特殊功能槽极化状态（{pol_disp} · 原消耗 {ex_drain} → 极化后 {calc_effective_drain(ex_drain, True)}）"
                        if is_zh
                        else f"Click to toggle Slot #9 Exilus polarization ({pol_disp} · base {ex_drain} → polarized {calc_effective_drain(ex_drain, True)})"
                    )
                    self._btn_exilus_pol.show()
                else:
                    self._btn_exilus_pol.hide()
            else:
                self._lbl_exilus.hide()
                self._cmb_exilus.hide()
                self._btn_exilus_pol.hide()

            self._render_overall_stats(res.stat_summary, lang)

            reasons = list(res.rationale_zh if is_zh else res.rationale_en)
            from src.build_optimizer import TAU_COMPOUND_EFFECT_EN, TAU_COMPOUND_EFFECT_ZH

            _tau_lbl_to_key = {"束缚": "bind", "穿骨": "marrow", "撕裂": "rend", "Bind": "bind", "Marrow": "marrow", "Rend": "rend"}
            for el_lbl in (res.active_elements_zh if is_zh else res.active_elements_en):
                tk = _tau_lbl_to_key.get(el_lbl)
                if tk:
                    if is_zh:
                        reasons.append(f"已触发物理+Tau 组合状态：{TAU_COMPOUND_EFFECT_ZH[tk]}")
                    else:
                        reasons.append(f"Physical + Tau Status Active: {TAU_COMPOUND_EFFECT_EN[tk]}")
            from src.build_rules import BuildRulesRepository

            set_eval_rat = BuildRulesRepository.instance().evaluate_active_mod_sets(s.mod.id for s in res.mods)
            for aset in set_eval_rat.get("active_sets") or []:
                if is_zh:
                    reasons.append(f"已激活套装效果：[{aset['name_zh']} {aset['count']}/{aset['total']}] — {aset['desc_zh']}")
                else:
                    reasons.append(f"Set Bonus Active: [{aset['name_en']} {aset['count']}/{aset['total']}] — {aset['desc_en']}")
            if self._conflict_notice is not None:
                reasons.insert(0, self._conflict_notice[0] if is_zh else self._conflict_notice[1])
            self._lbl_rationale_body.setText("\n".join(f"• {r}" for r in reasons))

            # Surface conditional Arcane trigger warnings prominently right beneath the Arcane bar!
            arc_warns = [r for r in reasons if r.startswith("⚠")]
            if arc_warns:
                self._lbl_arcane_warn.setText("  |  ".join(arc_warns))
                self._lbl_arcane_warn.show()
            else:
                self._lbl_arcane_warn.hide()
        finally:
            self._updating_widgets = False

    def _on_send_wfsim_clicked(self) -> None:
        if self._current_eval is not None and self._last_result is not None:
            self.send_optimized_to_wfsim.emit(self._current_eval, self._current_riven, self._last_result)

    def _on_send_riven_only_clicked(self) -> None:
        if self._current_eval is not None and self._current_riven is not None:
            self.send_riven_only_to_wfsim.emit(self._current_eval, self._current_riven)

    def closeEvent(self, event) -> None:  # noqa: N802
        if hasattr(self, "_builds_update_reset_timer") and self._builds_update_reset_timer.isActive():
            self._builds_update_reset_timer.stop()
        for sig, slot in (
            (self._hot_mgr.hot_update_state_changed, self._on_builds_hot_state_changed),
            (self._hot_mgr.hot_update_finished, self._on_builds_hot_finished),
            (self._hot_mgr.data_hot_reloaded, self._on_builds_hot_reloaded),
        ):
            try:
                sig.disconnect(slot)
            except (TypeError, RuntimeError):
                pass
        super().closeEvent(event)

    def hideEvent(self, event) -> None:  # noqa: N802
        for sel in self._slot_combos:
            sel._popup.hide()
        self._cmb_practice_weapon._popup.hide()
        self._cmb_arcane._popup.hide()
        self._cmb_exilus._popup.hide()
        super().hideEvent(event)
