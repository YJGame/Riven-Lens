"""Void Fissures sub-view & filter preferences Mixin for WorldstateTabWidget."""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Set, Tuple

from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from src.icon_manager import IconManager
from src.settings_manager import is_paper_brutal_theme
from src.worldstate.helpers import FactionIconWidget, _t
from src.worldstate_client import (
    FissureInfo,
    WorldstateSnapshot,
    format_mission_node_title,
    is_expired,
    localize_faction,
    localize_mission_type,
    localize_planet_node,
    localize_tier,
)


class WorldstateFissuresMixin:
    """Void Fissures filter state, node preferences, and rendering methods."""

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
