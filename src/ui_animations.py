"""Lightweight native PyQt6 reveal animations (zero third-party deps, zero asset overhead).

All animations immediately uninstall `QGraphicsOpacityEffect` and snap `pos` back to
the resting layout coordinates on completion or interruption so long scrollable lists
never suffer from offscreen-render text blur or layout drift.
"""

from __future__ import annotations

from typing import Optional

from PyQt6.QtCore import (
    QEasingCurve,
    QParallelAnimationGroup,
    QPoint,
    QPropertyAnimation,
)
from PyQt6.QtWidgets import QGraphicsOpacityEffect, QWidget


def stop_widget_reveal(target: Optional[QWidget]) -> None:
    """Safely stop any in-flight reveal animation on `target`, restore pos, and strip effect."""
    if target is None:
        return
    state = getattr(target, "_ui_reveal_state", None)
    if state is not None:
        target._ui_reveal_state = None  # type: ignore[attr-defined]
        group, end_pos = state
        try:
            group.stop()
        except RuntimeError:
            pass
        try:
            group.deleteLater()
        except RuntimeError:
            pass
        try:
            if isinstance(end_pos, QPoint):
                target.move(end_pos)
        except RuntimeError:
            pass
    try:
        if target.graphicsEffect() is not None:
            target.setGraphicsEffect(None)
    except RuntimeError:
        pass


def animate_widget_reveal(
    target: Optional[QWidget],
    *,
    duration_ms: int = 190,
    start_opacity: float = 0.15,
    slide_px: int = 10,
) -> Optional[QParallelAnimationGroup]:
    """Play a 190ms OutCubic parallel fade (0.15->1.0) + vertical drop-in (-10px->0) on `target`."""
    if target is None:
        return None
    stop_widget_reveal(target)

    try:
        parent = target.parentWidget()
        if parent is not None and parent.layout() is not None:
            parent.layout().activate()
        end_pos = QPoint(target.pos())
        start_pos = QPoint(end_pos.x(), end_pos.y() - int(slide_px))

        effect = QGraphicsOpacityEffect(target)
        effect.setOpacity(float(start_opacity))
        target.setGraphicsEffect(effect)
        target.move(start_pos)
    except RuntimeError:
        return None

    group = QParallelAnimationGroup(target)

    anim_op = QPropertyAnimation(effect, b"opacity", group)
    anim_op.setDuration(int(duration_ms))
    anim_op.setStartValue(float(start_opacity))
    anim_op.setEndValue(1.0)
    anim_op.setEasingCurve(QEasingCurve.Type.OutCubic)

    anim_pos = QPropertyAnimation(target, b"pos", group)
    anim_pos.setDuration(int(duration_ms))
    anim_pos.setStartValue(start_pos)
    anim_pos.setEndValue(end_pos)
    anim_pos.setEasingCurve(QEasingCurve.Type.OutCubic)

    group.addAnimation(anim_op)
    group.addAnimation(anim_pos)

    target._ui_reveal_state = (group, end_pos)  # type: ignore[attr-defined]

    def _on_finished() -> None:
        cur = getattr(target, "_ui_reveal_state", None)
        if cur is not None and cur[0] is group:
            target._ui_reveal_state = None  # type: ignore[attr-defined]
        try:
            target.move(end_pos)
        except RuntimeError:
            pass
        try:
            if target.graphicsEffect() is effect:
                target.setGraphicsEffect(None)
        except RuntimeError:
            pass
        try:
            group.deleteLater()
        except RuntimeError:
            pass

    group.finished.connect(_on_finished)
    group.start()
    return group
