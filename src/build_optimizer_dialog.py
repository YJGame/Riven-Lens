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

from typing import Dict, List, Optional, Sequence, Tuple

from PyQt6.QtCore import QEvent, QPoint, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QGuiApplication
from PyQt6.QtWidgets import (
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
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from src.build_optimizer import (
    ARCHETYPE_AUTO,
    ARCHETYPE_LABELS_EN,
    ARCHETYPE_LABELS_ZH,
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
    categorize_mods_for_menu,
    evaluate_custom_build_for_riven,
    format_mod_stats,
    get_arcane_pool,
    get_available_archetypes_for_weapon,
    get_default_progenitor_element,
    get_exilus_pool,
    get_mod_pool,
    get_weapon_variants,
    is_progenitor_weapon,
    match_mod_search,
    optimize_build_for_riven,
)
from src.build_sp_engine import optimize_sp_baseline_build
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
    clamp_overlay_font_size,
    resolve_theme_colors,
)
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
        self._mode = "mod"  # "mod" | "arcane"
        self._mods: List[ModDef] = []
        self._arcanes: List[ArcaneDef] = []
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
        colors = self._theme_colors
        bg = colors.get("bg", "#120C20")
        border = colors.get("border", "#A876FF")
        accent = colors.get("accent", "#FFD166")
        text = colors.get("text", "#EFE4FF")
        input_bg = _blend_hex(bg, "#000000", 0.28)
        border_soft = _blend_hex(bg, border, 0.50)
        btn_bg = _blend_hex(bg, border, 0.24)
        btn_hover = _blend_hex(bg, border, 0.45)
        sel_bg = _blend_hex(bg, border, 0.65)
        sel_fg = _contrast_text_hex(sel_bg)

        fpx = self._font_px
        self._btn_menu.setFixedWidth(max(24, int(round(fpx * 2.0))))
        self._edit.setStyleSheet(
            f"""
            QLineEdit {{
                background-color: {input_bg};
                color: {text};
                border: 1px solid {border_soft};
                border-radius: 5px;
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
                color: {accent};
                border: 1px solid {border_soft};
                border-radius: 5px;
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
                background-color: {bg};
                color: {text};
                border: 1.5px solid {accent};
                border-radius: 6px;
                padding: 3px;
                font-size: {fpx}px;
            }}
            QListWidget::item {{
                padding: 5px 8px;
                border-radius: 4px;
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
        self._empty_label = none_label
        self._edit.setPlaceholderText(placeholder)
        self._btn_menu.setToolTip(
            "展开全部赋能列表" if lang in ("zh_CN", "zh_TW") else "Browse all Arcanes"
        )
        self._set_selected_id(selected_id or "")

    def _label_for_id(self, target_id: str) -> str:
        is_zh = self._lang in ("zh_CN", "zh_TW")
        if not target_id:
            return self._empty_label
        if self._mode == "mod":
            for m in self._mods:
                if m.id == target_id:
                    return m.name_zh if is_zh else m.name_en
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
        pos = self._edit.mapToGlobal(QPoint(0, self._edit.height() + 2))
        menu.exec(pos)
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
        self._no_bane: bool = False
        self._base_eval: Optional[RivenEvaluation] = None
        self._current_eval: Optional[RivenEvaluation] = None
        self._current_riven: Optional[RivenData] = None
        self._variants: List[WeaponVariantInfo] = []
        self._selected_variant_slug: Optional[str] = None
        self._valence_element: Optional[str] = None
        self._valence_bonus: float = 0.60
        self._recommended_result: Optional[BuildOptimizationResult] = None
        self._last_result: Optional[BuildOptimizationResult] = None
        self._slot_mod_ids: List[Optional[str]] = [None] * 7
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
        self._cmb_practice_weapon = QComboBox()
        self._cmb_practice_weapon.setEditable(True)
        self._cmb_practice_weapon.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self._cmb_practice_weapon.setMinimumWidth(200)
        self._cmb_practice_weapon.currentIndexChanged.connect(self._on_practice_weapon_changed)
        self._lbl_practice_hint = QLabel("")
        self._lbl_practice_hint.setWordWrap(True)
        prac_lay.addWidget(self._lbl_practice_weapon)
        prac_lay.addWidget(self._cmb_practice_weapon)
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
            # Keep at most 2 core scenario chips visible (steel_path / general) to reduce top-bar clutter
            if skey not in (SCENARIO_STEEL_PATH, "general"):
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
        self._chk_no_bane.toggled.connect(self._on_no_bane_toggled)
        ctrl_row_2.addWidget(self._chk_no_bane)
        ctrl_row_2.addStretch(1)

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

        sum_grid.addWidget(self._lbl_arcane, 0, 0)
        sum_grid.addWidget(self._cmb_arcane, 0, 1)
        sum_grid.addWidget(self._lbl_arcane_none, 0, 1)
        sum_grid.addWidget(self._lbl_exilus, 0, 2)
        sum_grid.addWidget(self._cmb_exilus, 0, 3)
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

    def _apply_stylesheet(self) -> None:
        colors = self._theme_colors or resolve_theme_colors(DEFAULT_THEME_PRESET)
        bg = colors.get("bg", "#120C20")
        border = colors.get("border", "#A876FF")
        accent = colors.get("accent", "#FFD166")
        text = colors.get("text", "#EFE4FF")

        surface = _blend_hex(bg, "#FFFFFF", 0.06)
        surface_hdr = _blend_hex(bg, border, 0.14)
        input_bg = _blend_hex(bg, "#000000", 0.28)
        border_soft = _blend_hex(bg, border, 0.50)
        muted = _blend_hex(text, border, 0.35)
        btn_bg = _blend_hex(bg, border, 0.68)
        btn_hover = _blend_hex(bg, border, 0.85)
        btn_fg = _contrast_text_hex(btn_bg)
        sec_bg = _blend_hex(bg, border, 0.18)
        sec_hover = _blend_hex(bg, border, 0.30)
        pill_fg = _contrast_text_hex(accent)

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
                border: 1px solid {border};
                border-radius: 6px;
                padding: 6px 13px;
                font-size: {fpx}px;
                font-weight: bold;
            }}
            QPushButton:hover {{
                background-color: {btn_hover};
            }}
            QPushButton:disabled {{
                background-color: {_blend_hex(bg, "#FFFFFF", 0.10)};
                color: {_blend_hex(bg, text, 0.45)};
                border-color: {_blend_hex(bg, border, 0.28)};
            }}
            QPushButton#SecondaryBtn {{
                background-color: {sec_bg};
                color: {text};
                border: 1px solid {border_soft};
            }}
            QPushButton#SecondaryBtn:hover {{
                background-color: {sec_hover};
            }}
            QPushButton#ScenarioPillBtn {{
                background-color: {sec_bg};
                color: {text};
                border: 1px solid {border_soft};
                border-radius: 13px;
                padding: 5px 12px;
                font-size: {fpx}px;
                font-weight: 600;
            }}
            QPushButton#ScenarioPillBtn:hover {{
                background-color: {sec_hover};
            }}
            QPushButton#ScenarioPillBtn:checked {{
                background-color: {accent};
                color: {pill_fg};
                border-color: {accent};
            }}
            QCheckBox {{
                spacing: 7px;
                color: {text};
                font-size: {fpx}px;
                font-weight: 600;
            }}
            QCheckBox::indicator {{
                width: 16px;
                height: 16px;
                border-radius: 4px;
                border: 2px solid #94A3B8;
                background-color: {_blend_hex(bg, "#000000", 0.35)};
            }}
            QCheckBox::indicator:hover {{
                border-color: {accent};
            }}
            QCheckBox::indicator:checked {{
                background-color: {accent};
                border: 2px solid #FFFFFF;
            }}
            """
        )
        self._hdr_frame.setStyleSheet(
            f"QFrame#HdrFrame {{ background-color: {surface_hdr}; border: 1px solid {border}; border-radius: 10px; }}"
        )
        self._grid_container.setStyleSheet(
            f"QFrame#GridContainer {{ background-color: {surface}; border: 1px solid {border_soft}; border-radius: 10px; }}"
        )
        self._summary_frame.setStyleSheet(
            f"QFrame#SummaryFrame {{ background-color: {surface_hdr}; border: 1px solid {border_soft}; border-radius: 8px; }}"
        )
        self._rationale_frame.setStyleSheet(
            f"QFrame#RationaleFrame {{ background-color: {surface}; border: 1px solid {border_soft}; border-radius: 8px; }}"
        )
        self._lbl_title.setStyleSheet(f"color: {accent}; font-size: {title_px}px; font-weight: bold; background: transparent; border: none;")
        self._lbl_weapon_meta.setStyleSheet(f"color: {muted}; font-size: {fpx}px; background: transparent; border: none;")
        combo_css = (
            f"QComboBox {{ background-color: {input_bg}; color: {text}; border: 1px solid {border_soft}; border-radius: 5px; padding: 3px 8px; font-size: {fpx}px; font-weight: 600; }}"
            f"QComboBox:hover {{ border-color: {accent}; }}"
            f"QComboBox QAbstractItemView {{ background-color: {bg}; color: {text}; selection-background-color: {btn_bg}; selection-color: {btn_fg}; border: 1px solid {border}; font-size: {fpx}px; }}"
        )
        self._lbl_archetype.setStyleSheet(f"color: {muted}; font-size: {fpx}px; background: transparent; border: none;")
        self._cmb_archetype.setStyleSheet(combo_css)
        self._lbl_variant.setStyleSheet(f"color: {accent}; font-size: {fpx}px; font-weight: bold; background: transparent; border: none;")
        self._cmb_variant.setStyleSheet(combo_css)
        self._lbl_valence.setStyleSheet(f"color: {accent}; font-size: {fpx}px; font-weight: bold; background: transparent; border: none;")
        self._cmb_valence_elem.setStyleSheet(combo_css)
        self._spin_valence_pct.setStyleSheet(
            f"QSpinBox {{ background-color: {input_bg}; color: {accent}; border: 1px solid {border_soft}; border-radius: 5px; padding: 3px 6px; font-size: {fpx}px; font-weight: bold; }}"
            f"QSpinBox:hover {{ border-color: {accent}; }}"
        )
        self._spin_valence_pct.setFixedWidth(max(70, int(round(fpx * 5.8))))
        self._lbl_arcane.setStyleSheet(f"color: {accent}; font-size: {hdr_px}px; font-weight: bold; background: transparent; border: none;")
        self._lbl_arcane_none.setStyleSheet(f"color: {muted}; font-size: {fpx}px; background: transparent; border: none;")
        self._lbl_arcane_desc.setStyleSheet(f"color: {muted}; font-size: {small_px}px; background: transparent; border: none;")
        self._lbl_arcane_warn.setStyleSheet(
            f"QLabel {{ color: #FDE68A; background-color: #2E1D08; border: 1px solid #F59E0B; border-radius: 6px; padding: 4px 8px; font-size: {small_px}px; font-weight: bold; }}"
        )
        self._lbl_practice_weapon.setStyleSheet(f"color: {accent}; font-size: {fpx}px; font-weight: bold; background: transparent; border: none;")
        self._cmb_practice_weapon.setStyleSheet(combo_css)
        self._lbl_practice_hint.setStyleSheet(f"color: #FDE68A; font-size: {small_px}px; background: transparent; border: none;")
        self._lbl_exilus.setStyleSheet(f"color: {accent}; font-size: {hdr_px}px; font-weight: bold; background: transparent; border: none;")
        self._lbl_rationale_hdr.setStyleSheet(f"color: {accent}; font-size: {hdr_px}px; font-weight: bold; background: transparent; border: none;")
        self._lbl_rationale_body.setStyleSheet(f"color: {text}; font-size: {fpx}px; background: transparent; border: none;")
        self._lbl_disclaimer.setStyleSheet(f"color: {muted}; font-size: {tiny_px}px; border: none;")
        self._lbl_wfsim_feedback.setStyleSheet(f"color: #6EE7B7; font-size: {small_px}px; background: transparent; border: none;")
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
        col = "#FCD34D" if is_error else "#6EE7B7"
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
        self._btn_reset_rec.setText(I18N.t("panel.opt_reset_btn", self._lang))
        self._lbl_archetype.setText(I18N.t("panel.opt_archetype_label", self._lang))
        self._lbl_variant.setText(I18N.t("panel.opt_variant_label", self._lang))
        self._lbl_valence.setText(I18N.t("panel.opt_valence_label", self._lang))
        self._lbl_practice_weapon.setText(I18N.t("panel.opt_practice_weapon_label", self._lang))
        self._lbl_practice_hint.setText(I18N.t("panel.opt_practice_banner", self._lang))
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

    def show_practice_mode(self, default_slug: str = "torid") -> None:
        """Open Build Optimizer in Practice / Sandbox mode when no Riven card has been scanned yet."""
        from src.build_optimizer import _load_variant_families

        self._is_practice_mode = True
        by_fam, _ = _load_variant_families()
        if not self._practice_weapons:
            # Pick the preferred top variant of every weapon family, sorted with popular meta weapons first
            top_list = [vlist[0] for vlist in by_fam.values() if vlist]
            featured = (
                "torid", "kuva_bramma", "glaive_prime", "burston_prime", "laetum",
                "phenmor", "felarx", "tenet_arca_plasmor", "kuva_nukor", "coda_tysis",
                "dual_ichor", "strun_prime", "latron_prime", "soma_prime", "kuva_hek",
            )
            feat_rank = {s: i for i, s in enumerate(featured)}
            top_list.sort(key=lambda v: (feat_rank.get(v.slug, 999), v.name_zh))
            self._practice_weapons = top_list

        is_zh = self._lang in ("zh_CN", "zh_TW")
        self._updating_widgets = True
        try:
            self._cmb_practice_weapon.blockSignals(True)
            self._cmb_practice_weapon.clear()
            for v in self._practice_weapons:
                disp = f"{v.name_zh} ({v.name_en})" if is_zh else v.name_en
                self._cmb_practice_weapon.addItem(disp, v.slug)
            idx = self._cmb_practice_weapon.findData(default_slug)
            self._cmb_practice_weapon.setCurrentIndex(idx if idx >= 0 else 0)
            self._cmb_practice_weapon.blockSignals(False)
        finally:
            self._updating_widgets = False

        self._practice_bar.show()
        chosen_slug = self._cmb_practice_weapon.currentData() or default_slug
        self._load_practice_weapon(str(chosen_slug))
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _on_practice_weapon_changed(self, _index: int) -> None:
        if self._updating_widgets or not self._is_practice_mode:
            return
        slug = self._cmb_practice_weapon.currentData()
        if isinstance(slug, str) and slug:
            self._load_practice_weapon(slug)

    def _load_practice_weapon(self, slug: str) -> None:
        v = next((x for x in self._practice_weapons if x.slug == slug), None)
        if v is None:
            return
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
        dummy_riven = RivenData(weapon_name=v.name_zh, riven_name=f"{v.name_zh}（无紫卡演练）")
        self._base_eval = dummy_ev
        self._current_riven = dummy_riven
        self._variants = get_weapon_variants(
            weapon_slug=v.slug, weapon_name_en=v.name_en, weapon_class=v.weapon_class
        )
        self._selected_variant_slug = v.slug
        self._current_eval = apply_variant_to_evaluation(dummy_ev, v)
        self._init_valence_for_active_weapon()
        self._reset_archetype_for_active_weapon()
        self._recompute_recommended()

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
        """Replace Mod in `slot_idx` (0..6) and live-recalculate."""
        if not (0 <= slot_idx < 7) or self._current_eval is None:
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
                            self._conflict_notice = (
                                f"已自动卸下互斥 Mod【{other.name_zh}】（与【{new_mod.name_zh}】同系不可共存）",
                                f"Auto-removed conflicting [{other.name_en}] (mutually exclusive with [{new_mod.name_en}])",
                            )
        self._slot_mod_ids[slot_idx] = new_id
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
        self._recompute_recommended()

    def reset_to_recommended(self) -> None:
        if self._recommended_result is None:
            return
        rec = self._recommended_result
        self._slot_mod_ids = [s.mod.id for s in rec.mods[:7]]
        while len(self._slot_mod_ids) < 7:
            self._slot_mod_ids.append(None)
        self._selected_arcane_id = rec.arcane.id if rec.arcane is not None else None
        self._selected_exilus_id = None
        self._is_customized = False
        self._conflict_notice = None
        self._last_result = rec
        self._btn_reset_rec.setEnabled(False)
        self._render_result(rec)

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
        self._recompute_recommended()

    def _on_no_riven_toggled(self, checked: bool) -> None:
        self._no_riven_baseline = bool(checked)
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
            self._btn_update_builds.setText("⚠ 更新配装库" if is_zh else "⚠ Update Builds")
            self._btn_update_builds.setStyleSheet(
                f"QPushButton {{ background-color: #2E1D08; color: #FCD34D; border: 1px solid #F59E0B; border-radius: 6px; padding: 5px 10px; font-size: {self._font_px}px; font-weight: bold; }}"
                "QPushButton:hover { background-color: #422A0C; }"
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
        self._hot_mgr.start_hot_update(["builds"])

    def _on_builds_hot_state_changed(self, running: bool, modules: list) -> None:
        if not hasattr(self, "_btn_update_builds"):
            return
        if running and ("builds" in modules or not modules):
            is_zh = self._lang in ("zh_CN", "zh_TW")
            self._btn_update_builds.setEnabled(False)
            self._btn_update_builds.setText("⏳ 更新中..." if is_zh else "⏳ Updating...")
        else:
            self._btn_update_builds.setEnabled(True)
            self._refresh_build_catalog_btn()

    def _on_builds_hot_reloaded(self, modules: list) -> None:
        if "builds" in (modules or []):
            BuildCatalogRepository.instance().reload()
            self._refresh_build_catalog_btn()
            if self._current_eval is not None:
                self._recompute_recommended()

    def _recompute_recommended(self) -> None:
        if self._current_eval is None:
            self._btn_send_wfsim.setEnabled(False)
            self._btn_send_riven_only.setEnabled(False)
            self._btn_reset_rec.setEnabled(False)
            return
        if self._no_riven_baseline:
            rec = optimize_sp_baseline_build(
                self._current_eval,
                tier=self._build_tier,
                use_riven=False,
                allow_bane_mods=not self._no_bane,
                valence_element=self._valence_element,
                valence_bonus=self._valence_bonus if self._valence_element else None,
            )
        else:
            rec = optimize_build_for_riven(
                self._current_eval,
                scenario=self._scenario,
                allow_bane_mods=not self._no_bane,
                archetype=self._archetype,
                valence_element=self._valence_element,
                valence_bonus=self._valence_bonus if self._valence_element else None,
            )
        self._recommended_result = rec
        self._slot_mod_ids = [s.mod.id for s in rec.mods[:7]]
        while len(self._slot_mod_ids) < 7:
            self._slot_mod_ids.append(None)
        self._selected_arcane_id = rec.arcane.id if rec.arcane is not None else None
        self._selected_exilus_id = None
        self._is_customized = False
        self._conflict_notice = None
        self._last_result = rec
        self._lbl_wfsim_feedback.hide()
        self._btn_send_wfsim.setEnabled(True)
        # In Practice Mode (no scanned Riven stats), only full-build export applies (Riven-only has 0 stats)
        self._btn_send_riven_only.setEnabled(not self._is_practice_mode)
        self._btn_reset_rec.setEnabled(False)
        self._render_result(rec)

    def _evaluate_current_selection(self) -> None:
        if self._current_eval is None:
            return
        rec = self._recommended_result
        rec_mods = [s.mod.id for s in rec.mods[:7]] if rec is not None else []
        while len(rec_mods) < 7:
            rec_mods.append(None)
        rec_arc = rec.arcane.id if (rec is not None and rec.arcane is not None) else None

        self._is_customized = (
            (self._slot_mod_ids != rec_mods)
            or (self._selected_arcane_id != rec_arc)
            or (self._selected_exilus_id is not None)
        )
        self._btn_reset_rec.setEnabled(self._is_customized)

        if not self._is_customized and rec is not None:
            self._last_result = rec
            self._render_result(rec)
            return

        ref_score = rec.total_dps_index if rec is not None else None
        custom_res = evaluate_custom_build_for_riven(
            self._current_eval,
            self._slot_mod_ids,
            self._selected_arcane_id,
            scenario=self._scenario,
            reference_score=ref_score,
            exilus_mod_id=self._selected_exilus_id,
            archetype=self._archetype,
            valence_element=self._valence_element,
            valence_bonus=self._valence_bonus if self._valence_element else None,
        )
        self._last_result = custom_res
        self._render_result(custom_res)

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
        colors = self._theme_colors or resolve_theme_colors(DEFAULT_THEME_PRESET)
        bg = colors.get("bg", "#120C20")
        border = colors.get("border", "#A876FF")
        text = colors.get("text", "#EFE4FF")
        pill_bg = _blend_hex(bg, border, 0.16)
        pill_bd = _blend_hex(bg, border, 0.45)

        def _fmt_pct(v: float) -> str:
            return f"{v:+,.0f}%" if abs(v - round(v)) < 0.05 else f"{v:+,.1f}%"

        def _fmt_num(v: float) -> str:
            return f"{v:,.0f}" if v >= 100 else (f"{v:,.1f}" if v >= 10 else f"{v:.2f}")

        pills_data: List[Tuple[str, str, str]] = []
        pills_data.append(
            (
                "伤害" if is_zh else "Damage",
                f"{_fmt_num(summary.eff_damage)} ({_fmt_pct(summary.damage_bonus_pct)})",
                "#FDE68A",
            )
        )
        if not is_melee:
            pills_data.append(
                (
                    "多重" if is_zh else "Multishot",
                    f"{summary.eff_multishot:.2f} ({_fmt_pct(summary.multishot_pct)})",
                    "#93C5FD",
                )
            )
            pills_data.append(
                (
                    "射速" if is_zh else "Fire Rate",
                    f"{summary.eff_fire_rate:.2f}/s ({_fmt_pct(summary.fire_rate_pct)})",
                    "#A7F3D0",
                )
            )
        else:
            pills_data.append(
                (
                    "攻速" if is_zh else "Attack Speed",
                    f"{summary.eff_fire_rate:.2f} ({_fmt_pct(summary.fire_rate_pct)})",
                    "#A7F3D0",
                )
            )
            pills_data.append(
                (
                    "范围" if is_zh else "Range",
                    f"{summary.eff_range_m:.2f}m ({summary.range_m:+.1f}m)",
                    "#C4B5FD",
                )
            )

        pills_data.append(
            (
                "暴击" if is_zh else "Crit",
                f"{summary.eff_crit_chance_pct:.1f}% ({_fmt_pct(summary.crit_chance_bonus_pct)})",
                "#FCD34D",
            )
        )
        pills_data.append(
            (
                "爆伤" if is_zh else "Crit DMG",
                f"{summary.eff_crit_mult:.2f}x ({_fmt_pct(summary.crit_damage_bonus_pct)})",
                "#FDBA74",
            )
        )
        pills_data.append(
            (
                "触发" if is_zh else "Status",
                f"{summary.eff_status_chance_pct:.1f}% ({_fmt_pct(summary.status_chance_bonus_pct)})",
                "#67E8F9",
            )
        )
        # Per-element concrete value + percentage pills (e.g. "腐蚀: 198 (+180%)")
        if summary.element_breakdown:
            for e_zh, e_en, e_dmg, e_pct in summary.element_breakdown:
                e_lbl = e_zh if is_zh else e_en
                pills_data.append((e_lbl, f"{_fmt_num(e_dmg)} ({_fmt_pct(e_pct)})", "#86EFAC"))
        else:
            pills_data.append(("元素" if is_zh else "Elemental", _fmt_pct(summary.elemental_pct), "#86EFAC"))

        if abs(summary.status_damage_pct) >= 0.5:
            pills_data.append(("异伤" if is_zh else "Status DMG", _fmt_pct(summary.status_damage_pct), "#F9A8D4"))
        if abs(summary.faction_pct) >= 0.5:
            pills_data.append(("派系" if is_zh else "Faction", f"x{1.0 + summary.faction_pct / 100.0:.2f}", "#FCA5A5"))
        if not is_melee and abs(summary.punch_through_m) >= 0.05:
            pills_data.append(("穿透" if is_zh else "Punch", f"{summary.punch_through_m:+.1f}m", "#DDD6FE"))
        if not is_melee and abs(summary.reload_pct) >= 0.5:
            pills_data.append(("装填" if is_zh else "Reload", _fmt_pct(summary.reload_pct), "#CBD5E1"))

        pill_px = max(10, self._font_px - 1)
        cols = 2 if self._font_px >= 17 else (3 if self._font_px >= 14 else 4)
        for idx, (label, val_txt, val_color) in enumerate(pills_data):
            pill = QLabel(f"<span style='color:{text};'>{label}：</span><b style='color:{val_color};'>{val_txt}</b>")
            pill.setTextFormat(Qt.TextFormat.RichText)
            pill.setWordWrap(True)
            pill.setStyleSheet(
                f"QLabel {{ background-color: {pill_bg}; border: 1px solid {pill_bd}; border-radius: 6px; padding: 4px 8px; font-size: {pill_px}px; }}"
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

                # Declutter redundant archetype/practice hint when in no-Riven baseline mode
                self._lbl_practice_hint.setVisible(self._is_practice_mode and res.use_riven)
                self._lbl_archetype.setVisible(res.use_riven)
                self._cmb_archetype.setVisible(res.use_riven)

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
            bg = colors.get("bg", "#120C20")
            border = colors.get("border", "#A876FF")
            accent = colors.get("accent", "#FFD166")
            text = colors.get("text", "#EFE4FF")
            card_bg = _blend_hex(bg, "#000000", 0.20)
            edited_bg = _blend_hex(bg, accent, 0.09)
            muted = _blend_hex(text, border, 0.35)

            pool = get_mod_pool(
                res.weapon_class,
                allow_bane_mods=True,
                optimizer_only=False,
                weapon_slug=ev.weapon_slug if ev is not None else "",
                weapon_name_en=ev.weapon_name_en if ev is not None else "",
            )
            mod_by_id: Dict[str, ModDef] = {m.id: m for m in pool}
            gain_by_id: Dict[str, float] = {s.mod.id: s.marginal_gain_pct for s in res.mods}
            rec_ids: List[Optional[str]] = (
                [s.mod.id for s in self._recommended_result.mods[:7]]
                if self._recommended_result is not None
                else []
            )
            while len(rec_ids) < 7:
                rec_ids.append(None)

            self._clear_mod_grid()

            search_ph = I18N.t("panel.opt_search_mod_ph", lang)
            empty_lbl = I18N.t("panel.opt_empty_slot", lang)
            fpx = self._font_px
            sub_px = max(9, fpx - 2)
            stat_px = max(10, fpx - 1)
            for idx in range(7):
                cur_mid = self._slot_mod_ids[idx]
                cur_mod = mod_by_id.get(cur_mid) if cur_mid else None
                slot_edited = self._is_customized and (cur_mid != rec_ids[idx])

                card = QFrame()
                card.setObjectName(f"ModCard_{idx}")
                c_border = accent if slot_edited else _blend_hex(bg, border, 0.55)
                c_bg = edited_bg if slot_edited else card_bg
                card.setStyleSheet(
                    f"QFrame#ModCard_{idx} {{ background-color: {c_bg}; border: 1px solid {c_border}; border-radius: 8px; }}"
                )
                lay = QVBoxLayout(card)
                lay.setContentsMargins(9, 7, 9, 7)
                lay.setSpacing(3)

                top_row = QHBoxLayout()
                top_row.setContentsMargins(0, 0, 0, 0)
                idx_lbl = QLabel(f"#{idx + 1}")
                idx_lbl.setStyleSheet(f"color: {muted}; font-size: {sub_px}px; background: transparent; border: none;")
                top_row.addWidget(idx_lbl)
                top_row.addStretch(1)
                if cur_mod is not None and cur_mod.compat_weapon:
                    ex_lbl = QLabel("★专属" if is_zh else "★Excl")
                    ex_lbl.setStyleSheet(f"color: #C084FC; font-size: {sub_px}px; font-weight: bold; background: transparent; border: none;")
                    top_row.addWidget(ex_lbl)
                if slot_edited:
                    ed_lbl = QLabel(I18N.t("panel.opt_slot_modified_tag", lang))
                    ed_lbl.setStyleSheet(f"color: {accent}; font-size: {sub_px}px; font-weight: bold; background: transparent; border: none;")
                    top_row.addWidget(ed_lbl)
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

                if cur_mod is not None:
                    secondary = cur_mod.name_en if is_zh else cur_mod.name_zh
                    stat_txt = format_mod_stats(cur_mod, res.weapon_class, lang)
                    gain_val = gain_by_id.get(cur_mod.id, 0.0)
                    gain_color = "#6EE7B7" if gain_val >= 0 else "#FCA5A5"
                    gain_txt = I18N.t("panel.opt_mod_gain", lang, gain=gain_val)
                else:
                    secondary = ""
                    stat_txt = empty_lbl
                    gain_color = muted
                    gain_txt = ""

                stat_lbl = QLabel(stat_txt)
                stat_lbl.setStyleSheet(f"color: #BAE6FD; font-size: {stat_px}px; background: transparent; border: none;")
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

            # Slot 7 (8th card): Active Scanned Riven — Warframe Riven Purple!
            rcard = QFrame()
            rcard.setObjectName("RivenCard")
            rcard.setStyleSheet(
                "QFrame#RivenCard { background-color: #2A1246; border: 2px solid #C084FC; border-radius: 8px; }"
            )
            rlay = QVBoxLayout(rcard)
            rlay.setContentsMargins(9, 7, 9, 7)
            rlay.setSpacing(3)

            r_tag = QLabel(
                ("8号槽位 · 无紫卡基准" if is_zh else "Slot #8 · No-Riven Baseline")
                if not res.use_riven
                else I18N.t("panel.opt_riven_slot_tag", lang)
            )
            r_tag.setStyleSheet(f"color: #D8B4FE; font-size: {sub_px}px; font-weight: bold; background: transparent; border: none;")
            if not res.use_riven and len(res.mods) >= 8:
                slot8_mod = res.mods[7].mod
                r_title_txt = slot8_mod.name_zh if is_zh else slot8_mod.name_en
            else:
                r_title_txt = (
                    self._current_riven.riven_name
                    if self._current_riven and self._current_riven.riven_name
                    else res.weapon_name
                )
            r_title = QLabel(r_title_txt)
            r_title.setStyleSheet(f"color: #F5D0FE; font-size: {fpx + 1}px; font-weight: bold; background: transparent; border: none;")
            r_title.setWordWrap(True)

            rlay.addWidget(r_tag)
            rlay.addWidget(r_title)

            if not res.use_riven:
                if len(res.mods) >= 8:
                    s8_desc = QLabel(format_mod_stats(res.mods[7].mod, res.weapon_class, lang))
                    s8_desc.setStyleSheet(f"color: #E9D5FF; font-size: {stat_px}px; background: transparent; border: none;")
                    s8_desc.setWordWrap(True)
                    rlay.addWidget(s8_desc)
                if res.riven_replace_hint_zh or res.riven_replace_hint_en:
                    hint_lbl = QLabel(res.riven_replace_hint_zh if is_zh else res.riven_replace_hint_en)
                    hint_lbl.setStyleSheet(f"color: #FDE68A; font-size: {stat_px}px; background: transparent; border: none;")
                    hint_lbl.setWordWrap(True)
                    rlay.addWidget(hint_lbl)
            elif ev is not None:
                for se in ev.stat_evaluations[:4]:
                    line_txt = _format_riven_stat_line(se, lang)
                    s_col = "#FCA5A5" if se.is_negative else "#E9D5FF"
                    sl = QLabel(line_txt)
                    sl.setStyleSheet(f"color: {s_col}; font-size: {stat_px}px; background: transparent; border: none;")
                    sl.setWordWrap(True)
                    rlay.addWidget(sl)

            rlay.addStretch(1)
            r_gain = QLabel(
                (res.forma_range or "1-3 Forma")
                if not res.use_riven
                else I18N.t("panel.opt_mod_gain", lang, gain=res.riven_gain_pct)
            )
            r_gain.setStyleSheet(f"color: #86EFAC; font-size: {stat_px}px; font-weight: bold; background: transparent; border: none;")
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
            else:
                self._lbl_exilus.hide()
                self._cmb_exilus.hide()

            self._render_overall_stats(res.stat_summary, lang)

            reasons = list(res.rationale_zh if is_zh else res.rationale_en)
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
        for sig, slot in (
            (self._hot_mgr.hot_update_state_changed, self._on_builds_hot_state_changed),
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
        self._cmb_arcane._popup.hide()
        self._cmb_exilus._popup.hide()
        super().hideEvent(event)
