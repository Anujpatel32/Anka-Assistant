"""System tray integration for ANKA."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPixmap, QRadialGradient
from PySide6.QtWidgets import QMenu, QSystemTrayIcon, QWidget


def create_orb_icon(size: int = 64) -> QIcon:
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    r = size * 0.42
    cx = size / 2.0
    cy = size / 2.0
    grad = QRadialGradient(cx - r * 0.25, cy - r * 0.25, r * 1.2)
    grad.setColorAt(0.0, QColor(255, 165, 165))
    grad.setColorAt(0.4, QColor(235, 35, 45))
    grad.setColorAt(1.0, QColor(95, 10, 18))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(grad)
    painter.drawEllipse(int(cx - r), int(cy - r), int(r * 2), int(r * 2))
    painter.end()
    return QIcon(pixmap)


class AnkaSystemTray(QSystemTrayIcon):
    """System tray icon and menu for controlling ANKA."""

    toggle_orb_requested = Signal()
    open_chat_requested = Signal()
    listen_requested = Signal()
    pause_toggled = Signal()
    settings_requested = Signal()
    exit_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(create_orb_icon(), parent)
        self.setToolTip("ANKA Personal AI Assistant")

        self._menu = QMenu()
        self._act_show = QAction("Show / Hide Orb", self._menu)
        self._act_chat = QAction("Open Chat", self._menu)
        self._act_listen = QAction("Voice Listen", self._menu)
        self._act_pause = QAction("Pause Listening", self._menu)
        self._act_settings = QAction("Settings", self._menu)
        self._act_exit = QAction("Exit ANKA", self._menu)

        self._act_show.triggered.connect(self.toggle_orb_requested.emit)
        self._act_chat.triggered.connect(self.open_chat_requested.emit)
        self._act_listen.triggered.connect(self.listen_requested.emit)
        self._act_pause.triggered.connect(self.pause_toggled.emit)
        self._act_settings.triggered.connect(self.settings_requested.emit)
        self._act_exit.triggered.connect(self.exit_requested.emit)

        self._menu.addAction(self._act_chat)
        self._menu.addAction(self._act_show)
        self._menu.addSeparator()
        self._menu.addAction(self._act_listen)
        self._menu.addAction(self._act_pause)
        self._menu.addSeparator()
        self._menu.addAction(self._act_settings)
        self._menu.addSeparator()
        self._menu.addAction(self._act_exit)

        self.setContextMenu(self._menu)
        self.activated.connect(self._on_activated)

    def set_paused(self, paused: bool) -> None:
        self._act_pause.setText("Resume Listening" if paused else "Pause Listening")

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.open_chat_requested.emit()
