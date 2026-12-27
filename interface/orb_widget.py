"""Floating, transparent, always-on-top glowing Red Orb widget."""
from __future__ import annotations

import math
from PySide6.QtCore import QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QMouseEvent, QPainter, QPen, QRadialGradient
from PySide6.QtWidgets import QMenu, QWidget

from core.events import OrbState


class RedOrbWidget(QWidget):
    """Minimal, futuristic, draggable glowing red orb with 6 animated states."""

    clicked = Signal()
    settings_requested = Signal()
    listen_requested = Signal()
    pause_toggled = Signal()
    exit_requested = Signal()
    position_changed = Signal(int, int)

    def __init__(self, size: int = 84, always_on_top: bool = True, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._orb_size = max(56, min(160, size))
        self._padding = 22
        total = self._orb_size + self._padding * 2
        self.setFixedSize(total, total)

        flags = Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool
        if always_on_top:
            flags |= Qt.WindowType.WindowStaysOnTopHint
        self.setWindowFlags(flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("ANKA — Click to open assistant, Right-click for menu")

        self._state = OrbState.IDLE
        self._paused = False
        self._phase = 0.0
        self._drag_offset: QPoint | None = None
        self._press_pos: QPoint | None = None
        self._dragged = False

        # Lightweight adaptive animation timer (15 FPS idle, 30 FPS active)
        self._timer = QTimer(self)
        self._timer.setInterval(66)
        self._timer.timeout.connect(self._tick)
        self._timer.start()

    def hideEvent(self, event) -> None:  # noqa: N802
        self._timer.stop()
        super().hideEvent(event)

    def showEvent(self, event) -> None:  # noqa: N802
        if not self._timer.isActive():
            self._timer.start()
        super().showEvent(event)

    @property
    def state(self) -> OrbState:
        return self._state

    def set_state(self, state: OrbState) -> None:
        if self._state != state:
            self._state = state
            self._timer.setInterval(66 if state == OrbState.IDLE else 33)
            self.update()

    def set_paused(self, paused: bool) -> None:
        self._paused = paused
        self.update()

    def set_always_on_top(self, enabled: bool) -> None:
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, enabled)
        self.show()

    def _tick(self) -> None:
        speed = {
            OrbState.IDLE: 0.04,
            OrbState.LISTENING: 0.12,
            OrbState.THINKING: 0.15,
            OrbState.SPEAKING: 0.18,
            OrbState.EXECUTING: 0.14,
            OrbState.ERROR: 0.22,
        }.get(self._state, 0.05)
        self._phase = (self._phase + speed) % (math.tau * 10)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        cx = self.width() / 2.0
        cy = self.height() / 2.0
        base_r = self._orb_size / 2.0
        pulse = math.sin(self._phase)

        # State-dependent colors and dynamics
        if self._paused and self._state == OrbState.IDLE:
            core_color = QColor(150, 45, 45, 210)
            glow_color = QColor(130, 30, 30, 70)
            r = base_r * (0.94 + 0.02 * pulse)
        elif self._state == OrbState.IDLE:
            core_color = QColor(235, 38, 48, 240)
            glow_color = QColor(255, 30, 45, 110)
            r = base_r * (0.95 + 0.04 * pulse)
        elif self._state == OrbState.LISTENING:
            core_color = QColor(255, 65, 50, 250)
            glow_color = QColor(255, 80, 40, 160)
            r = base_r * (0.98 + 0.07 * pulse)
        elif self._state == OrbState.THINKING:
            core_color = QColor(255, 90, 35, 245)
            glow_color = QColor(255, 120, 40, 145)
            r = base_r * (0.94 + 0.05 * math.sin(self._phase * 1.5))
        elif self._state == OrbState.SPEAKING:
            core_color = QColor(255, 48, 68, 255)
            glow_color = QColor(255, 55, 80, 175)
            r = base_r * (0.97 + 0.09 * abs(pulse))
        elif self._state == OrbState.EXECUTING:
            core_color = QColor(255, 55, 30, 245)
            glow_color = QColor(255, 140, 40, 150)
            r = base_r * 0.96
        else:  # ERROR
            flash = 0.5 + 0.5 * math.sin(self._phase * 2.0)
            core_color = QColor(255, int(40 + 90 * flash), 30, 250)
            glow_color = QColor(255, 60, 20, int(90 + 100 * flash))
            r = base_r * (0.95 + 0.05 * flash)

        # Outer soft glow
        outer_r = r + 18
        glow = QRadialGradient(cx, cy, outer_r)
        glow.setColorAt(0.25, glow_color)
        glow.setColorAt(0.65, QColor(glow_color.red(), glow_color.green(), glow_color.blue(), 45))
        glow.setColorAt(1.0, QColor(0, 0, 0, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(glow)
        painter.drawEllipse(int(cx - outer_r), int(cy - outer_r), int(outer_r * 2), int(outer_r * 2))

        # Listening / Speaking expanding ring
        if self._state in (OrbState.LISTENING, OrbState.SPEAKING):
            ring_progress = (self._phase % math.tau) / math.tau
            ring_r = r + 4 + ring_progress * 14
            alpha = int(170 * (1.0 - ring_progress))
            pen = QPen(QColor(255, 95, 85, alpha), 2.0)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(int(cx - ring_r), int(cy - ring_r), int(ring_r * 2), int(ring_r * 2))

        # Thinking / Executing rotating arc
        if self._state in (OrbState.THINKING, OrbState.EXECUTING):
            arc_r = r + 6
            pen = QPen(QColor(255, 190, 120, 210), 2.5)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            start_angle = int((self._phase * 90) % 360) * 16
            painter.drawArc(
                int(cx - arc_r),
                int(cy - arc_r),
                int(arc_r * 2),
                int(arc_r * 2),
                start_angle,
                110 * 16,
            )

        # Main 3D-like red orb sphere
        sphere = QRadialGradient(cx - r * 0.28, cy - r * 0.28, r * 1.25)
        sphere.setColorAt(0.0, QColor(255, 175, 175, 255))
        sphere.setColorAt(0.32, core_color)
        sphere.setColorAt(0.85, QColor(135, 10, 22, 248))
        sphere.setColorAt(1.0, QColor(70, 5, 12, 245))
        painter.setPen(QPen(QColor(255, 110, 110, 120), 1.2))
        painter.setBrush(sphere)
        painter.drawEllipse(int(cx - r), int(cy - r), int(r * 2), int(r * 2))

        # Subtle specular highlight
        hl_r = r * 0.26
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(255, 235, 235, 95))
        painter.drawEllipse(
            int(cx - r * 0.42 - hl_r / 2),
            int(cy - r * 0.42 - hl_r / 2),
            int(hl_r * 1.3),
            int(hl_r * 0.85),
        )

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = event.globalPosition().toPoint() - self.pos()
            self._press_pos = event.globalPosition().toPoint()
            self._dragged = False
            self.grabMouse()
            event.accept()
        elif event.button() == Qt.MouseButton.RightButton:
            self._show_context_menu(event.globalPosition().toPoint())
            event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._drag_offset is not None and (event.buttons() & Qt.MouseButton.LeftButton):
            current = event.globalPosition().toPoint()
            if self._press_pos is not None and (current - self._press_pos).manhattanLength() > 4:
                self._dragged = True
            if self._dragged:
                self.move(current - self._drag_offset)
            event.accept()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            if self.mouseGrabber() is self:
                self.releaseMouse()
            if self._dragged:
                pos = self.pos()
                self.position_changed.emit(pos.x(), pos.y())
            else:
                self.clicked.emit()
            self._drag_offset = None
            self._press_pos = None
            self._dragged = False
            event.accept()

    def _show_context_menu(self, global_pos: QPoint) -> None:
        menu = QMenu(self)
        menu.setStyleSheet(
            "QMenu { background-color: #18181c; color: #f2f2f5; border: 1px solid #3a2226; padding: 4px; }"
            "QMenu::item:selected { background-color: #9e1b24; }"
        )
        act_chat = menu.addAction("Open Assistant")
        act_listen = menu.addAction("Listen Now (Voice)")
        act_pause = menu.addAction("Resume Listening" if self._paused else "Pause Listening")
        menu.addSeparator()
        act_settings = menu.addAction("Settings")
        menu.addSeparator()
        act_exit = menu.addAction("Exit ANKA")

        chosen = menu.exec(global_pos)
        if chosen == act_chat:
            self.clicked.emit()
        elif chosen == act_listen:
            self.listen_requested.emit()
        elif chosen == act_pause:
            self.pause_toggled.emit()
        elif chosen == act_settings:
            self.settings_requested.emit()
        elif chosen == act_exit:
            self.exit_requested.emit()
