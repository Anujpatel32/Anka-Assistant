"""Compact floating chat and command popover for ANKA."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QProgressBar,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from core.events import OrbState


class ChatPanel(QWidget):
    """Lightweight dark-glass conversation drawer anchored near the Red Orb."""

    message_submitted = Signal(str)
    voice_requested = Signal()
    interrupt_requested = Signal()
    stop_task_requested = Signal()
    settings_requested = Signal()
    clear_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setFixedSize(390, 470)
        self._build_ui()
        self._streaming_active = False

    def _build_ui(self) -> None:
        self.setStyleSheet(
            """
            QWidget#ChatRoot {
                background-color: #141418;
                border: 1px solid #4a1c22;
                border-radius: 14px;
            }
            QLabel { color: #f2f2f5; font-family: 'Segoe UI'; }
            QTextEdit {
                background-color: #1b1b21;
                color: #ececf1;
                border: 1px solid #2b2b34;
                border-radius: 10px;
                padding: 8px;
                font-family: 'Segoe UI';
                font-size: 10pt;
            }
            QLineEdit {
                background-color: #1f1f26;
                color: #ffffff;
                border: 1px solid #3a2328;
                border-radius: 8px;
                padding: 8px 10px;
                font-family: 'Segoe UI';
                font-size: 10pt;
            }
            QLineEdit:focus { border-color: #d9303e; }
            QPushButton {
                background-color: #25252e;
                color: #f0f0f5;
                border: 1px solid #353542;
                border-radius: 8px;
                padding: 6px 11px;
                font-family: 'Segoe UI';
                font-size: 9pt;
            }
            QPushButton:hover { background-color: #32323e; }
            QPushButton#PrimaryBtn {
                background-color: #b8202c;
                border-color: #d9303e;
                font-weight: 600;
            }
            QPushButton#PrimaryBtn:hover { background-color: #d12836; }
            """
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)

        container = QWidget(self)
        container.setObjectName("ChatRoot")
        root.addWidget(container)

        layout = QVBoxLayout(container)
        layout.setContentsMargins(12, 10, 12, 12)
        layout.setSpacing(8)

        # Header
        header = QHBoxLayout()
        title = QLabel("ANKA")
        title.setStyleSheet("font-size: 12pt; font-weight: 700; color: #ff525e;")
        self._status_label = QLabel("Idle")
        self._status_label.setStyleSheet("font-size: 9pt; color: #9a9aa6;")

        btn_clear = QPushButton("Clear")
        btn_clear.setToolTip("Clear conversation history")
        btn_clear.clicked.connect(self._on_clear)

        btn_settings = QPushButton("Settings")
        btn_settings.clicked.connect(self.settings_requested.emit)

        btn_hide = QPushButton("×")
        btn_hide.setFixedWidth(28)
        btn_hide.clicked.connect(self.hide)

        header.addWidget(title)
        header.addWidget(self._status_label)
        header.addStretch()
        header.addWidget(btn_clear)
        header.addWidget(btn_settings)
        header.addWidget(btn_hide)
        layout.addLayout(header)

        # Transcript
        self._transcript = QTextEdit()
        self._transcript.setReadOnly(True)
        layout.addWidget(self._transcript, stretch=1)

        # Multi-step task progress panel (shown when a TaskPlan runs)
        self._task_box = QWidget()
        self._task_box.setStyleSheet(
            "background-color: #1b1b22; border: 1px solid #3a2328; border-radius: 8px; padding: 4px;"
        )
        task_layout = QVBoxLayout(self._task_box)
        task_layout.setContentsMargins(8, 6, 8, 6)
        task_layout.setSpacing(4)
        task_hdr = QHBoxLayout()
        self._task_goal_label = QLabel("Task")
        self._task_goal_label.setStyleSheet("font-weight: 600; color: #ff8a93; border: none;")
        self._btn_stop_task = QPushButton("Stop")
        self._btn_stop_task.setObjectName("PrimaryBtn")
        self._btn_stop_task.setFixedWidth(56)
        self._btn_stop_task.clicked.connect(self.stop_task_requested.emit)
        task_hdr.addWidget(self._task_goal_label, stretch=1)
        task_hdr.addWidget(self._btn_stop_task)
        self._task_progress = QProgressBar()
        self._task_progress.setTextVisible(True)
        self._task_progress.setFixedHeight(14)
        self._task_steps_list = QListWidget()
        self._task_steps_list.setMaximumHeight(95)
        self._task_steps_list.setStyleSheet("background: #141418; color: #e6e6ee; border: none; font-size: 9pt;")
        task_layout.addLayout(task_hdr)
        task_layout.addWidget(self._task_progress)
        task_layout.addWidget(self._task_steps_list)
        self._task_box.hide()
        layout.addWidget(self._task_box)

        # Input row
        input_row = QHBoxLayout()
        self._input = QLineEdit()
        self._input.setPlaceholderText("Ask ANKA anything (English / Hindi / Hinglish)...")
        self._input.returnPressed.connect(self._on_send)

        self._btn_voice = QPushButton("Speak")
        self._btn_voice.setToolTip("Push-to-talk or interrupt ANKA")
        self._btn_voice.clicked.connect(self._on_voice_clicked)

        btn_send = QPushButton("Send")
        btn_send.setObjectName("PrimaryBtn")
        btn_send.clicked.connect(self._on_send)

        input_row.addWidget(self._input, stretch=1)
        input_row.addWidget(self._btn_voice)
        input_row.addWidget(btn_send)
        layout.addLayout(input_row)

    def set_state(self, state: OrbState) -> None:
        labels = {
            OrbState.IDLE: "Idle",
            OrbState.LISTENING: "Listening...",
            OrbState.THINKING: "Thinking...",
            OrbState.SPEAKING: "Speaking...",
            OrbState.EXECUTING: "Executing...",
            OrbState.ERROR: "Error",
        }
        self._status_label.setText(labels.get(state, "Idle"))
        if state in (OrbState.SPEAKING, OrbState.THINKING):
            self._btn_voice.setText("Stop")
        elif state == OrbState.LISTENING:
            self._btn_voice.setText("Listening")
        else:
            self._btn_voice.setText("Speak")

    def append_user_message(self, text: str) -> None:
        self._streaming_active = False
        self._transcript.append(f'<p style="color:#ff8a93; margin:4px 0;"><b>You:</b> {self._esc(text)}</p>')
        self._scroll_bottom()

    def begin_assistant_message(self) -> None:
        self._streaming_active = True
        self._transcript.append('<p style="color:#e6e6ee; margin:4px 0;"><b>ANKA:</b> ')
        self._scroll_bottom()

    def append_assistant_chunk(self, chunk: str) -> None:
        if not self._streaming_active:
            self.begin_assistant_message()
        cursor = self._transcript.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        cursor.insertText(chunk)
        self._transcript.setTextCursor(cursor)
        self._scroll_bottom()

    def end_assistant_message(self) -> None:
        self._streaming_active = False
        self._scroll_bottom()

    def append_system_note(self, note: str) -> None:
        self._streaming_active = False
        self._transcript.append(f'<p style="color:#9a9aa8; font-style:italic; margin:4px 0;">{self._esc(note)}</p>')
        self._scroll_bottom()

    def _on_send(self) -> None:
        text = self._input.text().strip()
        if not text:
            return
        self._input.clear()
        self.message_submitted.emit(text)

    def _on_voice_clicked(self) -> None:
        if self._btn_voice.text() == "Stop":
            self.interrupt_requested.emit()
        else:
            self.voice_requested.emit()

    def show_task_plan(self, goal: str, step_descriptions: list[str]) -> None:
        self._task_goal_label.setText(f"Task: {goal}")
        self._task_steps_list.clear()
        for idx, desc in enumerate(step_descriptions, start=1):
            self._task_steps_list.addItem(f"[ ] {idx}. {desc}")
        self._task_progress.setRange(0, max(1, len(step_descriptions)))
        self._task_progress.setValue(0)
        self._btn_stop_task.setEnabled(True)
        self._task_box.show()

    def update_task_step(self, step_index: int, status_value: str) -> None:
        if 0 <= step_index < self._task_steps_list.count():
            item = self._task_steps_list.item(step_index)
            text = item.text()
            body = text[4:] if len(text) > 4 and text[0] == "[" else text
            badges = {
                "pending": "[ ]",
                "running": "[>]",
                "completed": "[x]",
                "failed": "[!]",
                "cancelled": "[-]",
            }
            item.setText(f"{badges.get(status_value, '[ ]')} {body}")
            if status_value == "completed":
                completed = sum(
                    1 for i in range(self._task_steps_list.count())
                    if self._task_steps_list.item(i).text().startswith("[x]")
                )
                self._task_progress.setValue(completed)

    def finish_task_plan(self, status_text: str) -> None:
        self._btn_stop_task.setEnabled(False)
        self._task_goal_label.setText(f"{self._task_goal_label.text()} ({status_text})")

    def _on_clear(self) -> None:
        self._transcript.clear()
        self._task_box.hide()
        self.clear_requested.emit()

    def _scroll_bottom(self) -> None:
        sb = self._transcript.verticalScrollBar()
        sb.setValue(sb.maximum())

    @staticmethod
    def _esc(text: str) -> str:
        return (
            text.replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
            .replace("\n", "<br>")
        )
