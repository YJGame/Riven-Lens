"""Lightweight native PyQt6 reveal & collapsible animations (zero third-party deps, zero asset overhead).

All animations immediately uninstall `QGraphicsOpacityEffect` on completion or interruption
so long scrollable lists never suffer from offscreen-render text blur.

Crucially, we NEVER animate `pos` on layout-managed widgets (which pins a widget to a stale
coordinate and causes visual overlap with siblings below). Instead, collapsible panels
animate `maximumHeight` while synchronously refreshing ancestor layouts and `QScrollArea`
content geometry on every frame so sibling widgets below are pushed down in real time.
"""

from __future__ import annotations

from typing import Optional

from PyQt6.QtCore import (
    QEasingCurve,
    QParallelAnimationGroup,
    QPropertyAnimation,
)
from PyQt6.QtWidgets import QGraphicsOpacityEffect, QScrollArea, QWidget

QWIDGETSIZE_MAX = 16777215


def _sync_ancestor_layouts(widget: Optional[QWidget]) -> None:
    """Synchronously refresh `widget` and its ancestor container / QScrollArea layouts.

    Prevents sibling widgets below a growing/shrinking collapsible panel from overlapping
    while Qt's asynchronous `LayoutRequest` events are pending.
    """
    if widget is None:
        return
    try:
        widget.updateGeometry()
    except RuntimeError:
        return

    cur = widget.parentWidget()
    depth = 0
    while cur is not None and depth < 8:
        depth += 1
        try:
            cur.updateGeometry()
            lay = cur.layout()
            if lay is not None:
                lay.activate()
            parent = cur.parentWidget()
            if isinstance(cur, QScrollArea):
                break
            # When `cur` is the content widget inside a QScrollArea viewport,
            # ensure its height matches the updated layout hint immediately.
            if parent is not None and isinstance(parent.parentWidget(), QScrollArea):
                cur.adjustSize()
                break
            cur = parent
        except RuntimeError:
            break


def stop_widget_reveal(target: Optional[QWidget]) -> None:
    """Safely stop any in-flight reveal or collapsible animation on `target` and strip its opacity effect."""
    if target is None:
        return
    state = getattr(target, "_ui_reveal_state", None)
    if state is not None:
        target._ui_reveal_state = None  # type: ignore[attr-defined]
        group = state[0] if isinstance(state, tuple) else state
        try:
            group.stop()
        except RuntimeError:
            pass
        try:
            group.deleteLater()
        except RuntimeError:
            pass
    try:
        if target.graphicsEffect() is not None:
            target.setGraphicsEffect(None)
    except RuntimeError:
        pass


def stop_collapsible_animation(
    target: Optional[QWidget],
    *,
    restore_max_height: bool = False,
) -> None:
    """Stop any in-flight collapsible height/opacity animation on `target` cleanly."""
    if target is None:
        return
    stop_widget_reveal(target)
    if restore_max_height:
        try:
            if target.isVisible():
                target.setMaximumHeight(QWIDGETSIZE_MAX)
            else:
                target.setMaximumHeight(0)
        except RuntimeError:
            pass
        _sync_ancestor_layouts(target)


def animate_collapsible(
    target: Optional[QWidget],
    expanded: bool,
    *,
    duration_ms: int = 190,
    start_opacity: float = 0.15,
) -> Optional[QParallelAnimationGroup]:
    """Smoothly expand or collapse a layout-managed widget via `maximumHeight` + opacity.

    Guarantees:
      - Synchronously updates ancestor / `QScrollArea` layouts on every frame (`valueChanged`)
        so siblings below are pushed down in real time with zero visual overlap.
      - On expand finish: restores `maximumHeight` to `16777215` (`QWIDGETSIZE_MAX`) and
        immediately uninstalls `QGraphicsOpacityEffect`.
      - On collapse finish: hides the widget (`setVisible(False)`), zeroes `maximumHeight`,
        uninstalls `QGraphicsOpacityEffect`, and refreshes parent layouts.
      - Rapid re-toggle safely stops any in-flight animation and smoothly reverses from the
        widget's actual current height.
    """
    if target is None:
        return None

    # Capture current visual height before stopping the previous animation
    try:
        was_visible = target.isVisible()
        cur_h = target.height() if was_visible else 0
    except RuntimeError:
        return None

    stop_widget_reveal(target)

    if expanded:
        try:
            target.setMaximumHeight(QWIDGETSIZE_MAX)
            target.setVisible(True)
            lay = target.layout()
            if lay is not None:
                lay.activate()
            parent = target.parentWidget()
            avail_w = parent.width() - 24 if (parent is not None and parent.width() > 40) else target.width()
            if target.hasHeightForWidth() and avail_w > 40:
                target_h = target.heightForWidth(avail_w)
            else:
                target_h = target.sizeHint().height()
            min_h = target.minimumSizeHint().height()
            target_h = max(target_h, min_h)
        except RuntimeError:
            return None

        if target_h <= 0:
            _sync_ancestor_layouts(target)
            return None

        start_h = max(0, min(cur_h, target_h)) if was_visible else 0
        if start_h >= target_h:
            try:
                target.setMaximumHeight(QWIDGETSIZE_MAX)
            except RuntimeError:
                pass
            _sync_ancestor_layouts(target)
            return None

        try:
            target.setMaximumHeight(start_h)
            effect = QGraphicsOpacityEffect(target)
            effect.setOpacity(float(start_opacity))
            target.setGraphicsEffect(effect)
        except RuntimeError:
            return None

        _sync_ancestor_layouts(target)

        group = QParallelAnimationGroup(target)

        anim_op = QPropertyAnimation(effect, b"opacity", group)
        anim_op.setDuration(int(duration_ms))
        anim_op.setStartValue(float(start_opacity))
        anim_op.setEndValue(1.0)
        anim_op.setEasingCurve(QEasingCurve.Type.OutCubic)

        anim_h = QPropertyAnimation(target, b"maximumHeight", group)
        anim_h.setDuration(int(duration_ms))
        anim_h.setStartValue(int(start_h))
        anim_h.setEndValue(int(target_h))
        anim_h.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim_h.valueChanged.connect(lambda _v, t=target: _sync_ancestor_layouts(t))

        group.addAnimation(anim_op)
        group.addAnimation(anim_h)

        target._ui_reveal_state = (group, "expand")  # type: ignore[attr-defined]

        def _on_expand_finished() -> None:
            cur = getattr(target, "_ui_reveal_state", None)
            if cur is not None and (cur[0] if isinstance(cur, tuple) else cur) is group:
                target._ui_reveal_state = None  # type: ignore[attr-defined]
            try:
                target.setMaximumHeight(QWIDGETSIZE_MAX)
            except RuntimeError:
                pass
            try:
                if target.graphicsEffect() is effect:
                    target.setGraphicsEffect(None)
            except RuntimeError:
                pass
            _sync_ancestor_layouts(target)
            try:
                group.deleteLater()
            except RuntimeError:
                pass

        group.finished.connect(_on_expand_finished)
        group.start()
        return group

    # Collapse branch (`expanded=False`)
    if not was_visible or cur_h <= 0:
        try:
            target.setVisible(False)
            target.setMaximumHeight(0)
        except RuntimeError:
            pass
        _sync_ancestor_layouts(target)
        return None

    try:
        target.setMaximumHeight(cur_h)
    except RuntimeError:
        return None

    group = QParallelAnimationGroup(target)

    anim_h = QPropertyAnimation(target, b"maximumHeight", group)
    anim_h.setDuration(int(duration_ms))
    anim_h.setStartValue(int(cur_h))
    anim_h.setEndValue(0)
    anim_h.setEasingCurve(QEasingCurve.Type.OutCubic)
    anim_h.valueChanged.connect(lambda _v, t=target: _sync_ancestor_layouts(t))

    group.addAnimation(anim_h)
    target._ui_reveal_state = (group, "collapse")  # type: ignore[attr-defined]

    def _on_collapse_finished() -> None:
        cur = getattr(target, "_ui_reveal_state", None)
        if cur is not None and (cur[0] if isinstance(cur, tuple) else cur) is group:
            target._ui_reveal_state = None  # type: ignore[attr-defined]
        try:
            target.setVisible(False)
            target.setMaximumHeight(0)
        except RuntimeError:
            pass
        try:
            if target.graphicsEffect() is not None:
                target.setGraphicsEffect(None)
        except RuntimeError:
            pass
        _sync_ancestor_layouts(target)
        try:
            group.deleteLater()
        except RuntimeError:
            pass

    group.finished.connect(_on_collapse_finished)
    group.start()
    return group


def animate_widget_reveal(
    target: Optional[QWidget],
    *,
    duration_ms: int = 190,
    start_opacity: float = 0.15,
    slide_px: int = 10,  # kept for call-site signature compatibility
) -> Optional[QParallelAnimationGroup]:
    """Play a 190ms OutCubic smooth opacity fade-in (0.15->1.0) with ancestor layout sync."""
    _ = slide_px
    if target is None:
        return None
    stop_widget_reveal(target)
    _sync_ancestor_layouts(target)

    try:
        effect = QGraphicsOpacityEffect(target)
        effect.setOpacity(float(start_opacity))
        target.setGraphicsEffect(effect)
    except RuntimeError:
        return None

    group = QParallelAnimationGroup(target)

    anim_op = QPropertyAnimation(effect, b"opacity", group)
    anim_op.setDuration(int(duration_ms))
    anim_op.setStartValue(float(start_opacity))
    anim_op.setEndValue(1.0)
    anim_op.setEasingCurve(QEasingCurve.Type.OutCubic)

    group.addAnimation(anim_op)

    target._ui_reveal_state = (group, None)  # type: ignore[attr-defined]

    def _on_finished() -> None:
        cur = getattr(target, "_ui_reveal_state", None)
        if cur is not None and (cur[0] if isinstance(cur, tuple) else cur) is group:
            target._ui_reveal_state = None  # type: ignore[attr-defined]
        try:
            if target.graphicsEffect() is effect:
                target.setGraphicsEffect(None)
        except RuntimeError:
            pass
        _sync_ancestor_layouts(target)
        try:
            group.deleteLater()
        except RuntimeError:
            pass

    group.finished.connect(_on_finished)
    group.start()
    return group
