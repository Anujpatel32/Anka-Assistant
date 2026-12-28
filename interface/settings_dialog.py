"""Comprehensive Settings dialog for ANKA."""
from __future__ import annotations

import sys
import threading
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSlider,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ai.provider import AIProviderError, GroqProvider, NvidiaProvider
from config.settings import ConfigManager
from core.health import HealthReport, run_health_check
from core.resources import get_resource_snapshot
from core.startup import set_windows_startup as _set_windows_startup
from integrations.gmail import (
    GMAIL_CREDENTIALS_FILE,
    authenticate_gmail,
    disconnect_gmail,
    has_oauth_client_file,
    is_gmail_configured,
)
from memory.learner import MemoryManager
from mobile.pairing import DevicePairingManager, build_qr_pairing_url
from mobile.server import MobileServerManager
from security.audit import ActionHistoryStore
from security.credentials import CredentialStore
from voice.pipeline import VoicePipeline


# Windows startup registration handled by core.startup.set_windows_startup


def _list_microphones() -> list[tuple[int | None, str]]:
    devices: list[tuple[int | None, str]] = [(None, "System Default")]
    try:
        import sounddevice as sd

        for idx, dev in enumerate(sd.query_devices()):
            if dev.get("max_input_channels", 0) > 0:
                devices.append((idx, f"{idx}: {dev['name']}"))
    except Exception:
        pass
    return devices


class SettingsDialog(QDialog):
    """Tabbed settings interface for AI, Voice, Startup, Memory, Integrations, and Resources."""

    settings_saved = Signal()
    clear_history_requested = Signal()
    _test_finished = Signal(bool, str)
    _models_loaded = Signal(list, str)
    _groq_models_loaded = Signal(list, str)
    _enroll_status = Signal(str, bool)
    _gmail_auth_finished = Signal(bool, str)
    _health_finished = Signal(object)

    def __init__(
        self,
        config_manager: ConfigManager,
        voice_pipeline: VoicePipeline | None = None,
        memory_manager: MemoryManager | None = None,
        audit_store: ActionHistoryStore | None = None,
        pairing_manager: DevicePairingManager | None = None,
        mobile_server: MobileServerManager | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._cm = config_manager
        self._voice_pipeline = voice_pipeline
        self._memory_mgr = memory_manager
        self._audit_store = audit_store
        self._pairing_mgr = pairing_manager
        self._mobile_server = mobile_server
        self.setWindowTitle("ANKA Settings")
        self.setMinimumSize(540, 480)
        self._build_ui()
        self._load_values()
        self._test_finished.connect(self._on_test_finished)
        self._models_loaded.connect(self._on_models_loaded)
        self._groq_models_loaded.connect(self._on_groq_models_loaded)
        self._enroll_status.connect(self._on_enroll_status)
        self._gmail_auth_finished.connect(self._on_gmail_auth_finished)
        self._health_finished.connect(self._on_health_finished)

        self._res_timer = QTimer(self)
        self._res_timer.setInterval(2000)
        self._res_timer.timeout.connect(self._refresh_resources)
        self._res_timer.start()
        self._refresh_resources()

    def closeEvent(self, event) -> None:  # noqa: N802
        self._res_timer.stop()
        super().closeEvent(event)

    def _build_ui(self) -> None:
        self.setStyleSheet(
            """
            QDialog { background-color: #16161b; color: #f0f0f4; font-family: 'Segoe UI'; }
            QTabWidget::pane { border: 1px solid #2e2e38; background: #1a1a20; border-radius: 6px; }
            QTabBar::tab { background: #22222a; color: #c0c0cc; padding: 7px 12px; border-top-left-radius: 6px; border-top-right-radius: 6px; }
            QTabBar::tab:selected { background: #9e1b24; color: #ffffff; }
            QLabel { color: #e4e4ec; }
            QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {
                background: #23232c; color: #ffffff; border: 1px solid #383846; border-radius: 5px; padding: 5px 8px;
            }
            QPushButton {
                background: #282833; color: #f0f0f5; border: 1px solid #3d3d4d; border-radius: 6px; padding: 6px 14px;
            }
            QPushButton:hover { background: #343442; }
            QPushButton#SaveBtn { background: #b8202c; border-color: #d9303e; font-weight: 600; }
            QCheckBox { color: #e4e4ec; spacing: 8px; }
            """
        )

        root = QVBoxLayout(self)
        self._tabs = QTabWidget()
        root.addWidget(self._tabs)

        self._tabs.addTab(self._build_ai_tab(), "AI")
        self._tabs.addTab(self._build_voice_tab(), "Voice")
        self._tabs.addTab(self._build_startup_tab(), "Startup & UI")
        self._tabs.addTab(self._build_memory_tab(), "Memory & Privacy")
        self._tabs.addTab(self._build_integrations_tab(), "Integrations")
        self._tabs.addTab(self._build_phone_connection_tab(), "Phone connection")
        self._tabs.addTab(self._build_health_tab(), "Health")
        self._tabs.addTab(self._build_history_tab(), "History")
        self._tabs.addTab(self._build_resources_tab(), "Resources")

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        btn_cancel = QPushButton("Cancel")
        btn_cancel.clicked.connect(self.reject)
        btn_save = QPushButton("Save Settings")
        btn_save.setObjectName("SaveBtn")
        btn_save.clicked.connect(self._save)
        btn_row.addWidget(btn_cancel)
        btn_row.addWidget(btn_save)
        root.addLayout(btn_row)

    def _build_ai_tab(self) -> QWidget:
        w = QWidget()
        form = QFormLayout(w)
        form.setSpacing(10)

        self._ai_base_url = QLineEdit()
        self._ai_model = QComboBox()
        self._ai_model.setEditable(True)
        self._ai_model.addItems(
            [
                "nvidia/nemotron-3.5-lightning-30b-a3b",
                "nvidia/nemotron-3-ultra-550b-a55b",
                "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning",
                "qwen/qwen4-35b-a3b",
            ]
        )
        model_row = QHBoxLayout()
        model_row.addWidget(self._ai_model, stretch=1)
        self._btn_refresh_models = QPushButton("Refresh")
        self._btn_refresh_models.setToolTip("Fetch live available models from NVIDIA API")
        self._btn_refresh_models.clicked.connect(self._refresh_models)
        model_row.addWidget(self._btn_refresh_models)
        self._ai_key = QLineEdit()
        self._ai_key.setEchoMode(QLineEdit.EchoMode.Password)
        self._ai_key.setPlaceholderText("Stored securely in Windows Credential Manager")

        key_row = QHBoxLayout()
        key_row.addWidget(self._ai_key, stretch=1)
        self._btn_test = QPushButton("Test Connection")
        self._btn_test.clicked.connect(self._test_ai_connection)
        key_row.addWidget(self._btn_test)

        self._ai_length = QComboBox()
        self._ai_length.addItems(["short", "medium", "detailed"])

        self._ai_temp = QDoubleSpinBox()
        self._ai_temp.setRange(0.0, 1.5)
        self._ai_temp.setSingleStep(0.1)

        self._backup_enabled = QCheckBox("Enable Groq backup provider when NVIDIA fails or rate-limits")
        self._backup_model = QComboBox()
        self._backup_model.setEditable(True)
        self._backup_model.addItems(["openai/gpt-oss-120b", "openai/gpt-oss-20b", "qwen/qwen3.8-27b"])
        backup_model_row = QHBoxLayout()
        backup_model_row.addWidget(self._backup_model, stretch=1)
        self._btn_refresh_groq_models = QPushButton("Refresh")
        self._btn_refresh_groq_models.setToolTip("Fetch live available models from Groq API")
        self._btn_refresh_groq_models.clicked.connect(self._refresh_groq_models)
        backup_model_row.addWidget(self._btn_refresh_groq_models)
        self._backup_key = QLineEdit()
        self._backup_key.setEchoMode(QLineEdit.EchoMode.Password)
        self._backup_key.setPlaceholderText("Groq API Key (stored in Windows Credential Manager)")
        backup_key_row = QHBoxLayout()
        backup_key_row.addWidget(self._backup_key, stretch=1)
        self._btn_test_groq = QPushButton("Test Groq")
        self._btn_test_groq.clicked.connect(self._test_groq_connection)
        backup_key_row.addWidget(self._btn_test_groq)

        form.addRow("NVIDIA Base URL:", self._ai_base_url)
        form.addRow("Model:", model_row)
        form.addRow("NVIDIA API Key:", key_row)
        form.addRow("Default Response Length:", self._ai_length)
        form.addRow("Temperature:", self._ai_temp)
        form.addRow("", self._backup_enabled)
        form.addRow("Backup Model (Groq):", backup_model_row)
        form.addRow("Groq API Key:", backup_key_row)
        return w

    def _build_voice_tab(self) -> QWidget:
        w = QWidget()
        form = QFormLayout(w)
        form.setSpacing(10)

        self._voice_enabled = QCheckBox("Enable voice input & output")
        self._voice_mode = QComboBox()
        self._voice_mode.addItems(["push_to_talk", "continuous", "wake_word"])

        self._wake_word = QLineEdit()
        self._mic_combo = QComboBox()
        for dev_idx, dev_name in _list_microphones():
            self._mic_combo.addItem(dev_name, dev_idx)

        self._speech_rate = QSlider(Qt.Orientation.Horizontal)
        self._speech_rate.setRange(110, 260)
        self._speech_vol = QSlider(Qt.Orientation.Horizontal)
        self._speech_vol.setRange(10, 100)

        self._voice_lang = QComboBox()
        self._voice_lang.addItems(["auto", "en", "hi"])

        self._barge_in = QCheckBox("Allow interrupting ANKA while speaking (Barge-in)")
        self._speaker_verify = QCheckBox("Speaker verification (respond only to enrolled voice)")

        enroll_row = QHBoxLayout()
        self._btn_enroll = QPushButton("Enroll Voice (3 samples)")
        self._btn_enroll.clicked.connect(self._start_voice_enrollment)
        self._btn_clear_voice = QPushButton("Clear Voiceprint")
        self._btn_clear_voice.clicked.connect(self._clear_voiceprint)
        self._lbl_voiceprint = QLabel("Not enrolled")
        enroll_row.addWidget(self._btn_enroll)
        enroll_row.addWidget(self._btn_clear_voice)
        enroll_row.addWidget(self._lbl_voiceprint, stretch=1)

        form.addRow("", self._voice_enabled)
        form.addRow("Listening Mode:", self._voice_mode)
        form.addRow("Wake Word:", self._wake_word)
        form.addRow("Microphone:", self._mic_combo)
        form.addRow("Speech Speed:", self._speech_rate)
        form.addRow("Speech Volume:", self._speech_vol)
        form.addRow("Language:", self._voice_lang)
        form.addRow("", self._barge_in)
        form.addRow("", self._speaker_verify)
        form.addRow("Voice Enrollment:", enroll_row)
        return w

    def _build_startup_tab(self) -> QWidget:
        w = QWidget()
        form = QFormLayout(w)
        form.setSpacing(10)

        self._user_name = QLineEdit()
        self._always_on_top = QCheckBox("Keep Red Orb always on top")
        self._start_minimized = QCheckBox("Start minimized to system tray")
        self._start_windows = QCheckBox("Start ANKA automatically with Windows")
        self._orb_size = QSpinBox()
        self._orb_size.setRange(56, 160)

        form.addRow("Your Name:", self._user_name)
        form.addRow("Orb Size (px):", self._orb_size)
        form.addRow("", self._always_on_top)
        form.addRow("", self._start_minimized)
        form.addRow("", self._start_windows)
        return w

    def _build_memory_tab(self) -> QWidget:
        w = QWidget()
        form = QFormLayout(w)
        form.setSpacing(10)

        self._ctx_aware = QCheckBox("Enable context awareness (active window / authorized screen)")
        self._proactive = QCheckBox("Enable proactive suggestions & reminders")
        self._mem_learning = QCheckBox("Allow ANKA to learn preferences locally (SQLite)")
        self._quiet_hours = QCheckBox("Enable quiet hours for proactive notifications")

        btn_clear = QPushButton("Clear Conversation History")
        btn_clear.clicked.connect(self._on_clear_history)

        self._mem_search = QLineEdit()
        self._mem_search.setPlaceholderText("Search stored memories...")
        self._mem_search.textChanged.connect(self._refresh_memory_list)
        self._mem_list = QListWidget()
        self._mem_list.setMaximumHeight(130)
        self._mem_list.itemDoubleClicked.connect(lambda _item: self._edit_selected_memory())

        mem_btns = QHBoxLayout()
        btn_edit_mem = QPushButton("Edit Selected")
        btn_edit_mem.clicked.connect(lambda: self._edit_selected_memory())
        btn_del_mem = QPushButton("Delete Selected")
        btn_del_mem.clicked.connect(self._delete_selected_memory)
        btn_export_mem = QPushButton("Export JSON")
        btn_export_mem.clicked.connect(self._export_memories)
        btn_clear_mem = QPushButton("Clear All Memories")
        btn_clear_mem.clicked.connect(self._clear_all_memories)
        mem_btns.addWidget(btn_edit_mem)
        mem_btns.addWidget(btn_del_mem)
        mem_btns.addWidget(btn_export_mem)
        mem_btns.addWidget(btn_clear_mem)

        form.addRow("", self._ctx_aware)
        form.addRow("", self._proactive)
        form.addRow("", self._mem_learning)
        form.addRow("", self._quiet_hours)
        form.addRow("History:", btn_clear)
        form.addRow("Search Memory:", self._mem_search)
        form.addRow("Stored Facts:", self._mem_list)
        form.addRow("", mem_btns)

        self._doc_folders_list = QListWidget()
        self._doc_folders_list.setMaximumHeight(80)
        doc_btns = QHBoxLayout()
        btn_add_doc_folder = QPushButton("Add Folder")
        btn_add_doc_folder.clicked.connect(self._add_document_folder)
        btn_rem_doc_folder = QPushButton("Remove Folder")
        btn_rem_doc_folder.clicked.connect(self._remove_document_folder)
        doc_btns.addWidget(btn_add_doc_folder)
        doc_btns.addWidget(btn_rem_doc_folder)
        form.addRow("Document Folders:", self._doc_folders_list)
        form.addRow("", doc_btns)
        return w

    def _add_document_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Choose Document Folder")
        if not folder:
            return
        existing = [self._doc_folders_list.item(i).text() for i in range(self._doc_folders_list.count())]
        if folder not in existing:
            self._doc_folders_list.addItem(folder)

    def _remove_document_folder(self) -> None:
        row = self._doc_folders_list.currentRow()
        if row >= 0:
            self._doc_folders_list.takeItem(row)

    def _build_integrations_tab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)
        self._lbl_gmail_status = QLabel()
        self._refresh_gmail_status_label()

        gmail_btns = QHBoxLayout()
        self._btn_connect_gmail = QPushButton("Connect Gmail")
        self._btn_connect_gmail.clicked.connect(self._connect_gmail)
        self._btn_disconnect_gmail = QPushButton("Disconnect Gmail")
        self._btn_disconnect_gmail.clicked.connect(self._disconnect_gmail)
        gmail_btns.addWidget(self._btn_connect_gmail)
        gmail_btns.addWidget(self._btn_disconnect_gmail)
        gmail_btns.addStretch()

        # Mobile server settings (Tailscale HTTPS only; pairing is on Phone connection tab)
        self._mobile_enabled = QCheckBox("Enable Phone Companion Server")
        self._mobile_lan = QCheckBox("Bind to 0.0.0.0 (for Tailscale Serve)")
        self._mobile_port = QSpinBox()
        self._mobile_port.setRange(1024, 65535)
        self._mobile_remote_url = QLineEdit()
        self._mobile_remote_url.setPlaceholderText("Tailscale HTTPS URL (e.g. https://pc.tailnet.ts.net)")

        layout.addWidget(self._lbl_gmail_status)
        layout.addLayout(gmail_btns)
        layout.addWidget(self._mobile_enabled)
        layout.addWidget(self._mobile_lan)
        port_row = QHBoxLayout()
        port_row.addWidget(QLabel("Port:"))
        port_row.addWidget(self._mobile_port)
        port_row.addWidget(self._mobile_remote_url, stretch=1)
        layout.addLayout(port_row)
        layout.addStretch()
        return w

    def _build_phone_connection_tab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)

        self._btn_pair_phone = QPushButton("Pair phone")
        self._btn_pair_phone.clicked.connect(self._start_phone_pairing)
        self._lbl_pair_code = QLabel("Click 'Pair phone' to generate a 2-minute one-time code.")
        self._lbl_pair_code.setWordWrap(True)

        self._lbl_qr = QLabel()
        self._lbl_qr.setFixedSize(160, 160)
        self._lbl_qr.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._lbl_qr.setStyleSheet("background: #ffffff; border-radius: 8px;")

        qr_row = QHBoxLayout()
        qr_row.addWidget(self._lbl_qr)
        qr_row.addWidget(self._lbl_pair_code, stretch=1)

        self._lbl_phone_status = QLabel("No phone paired.")
        self._lbl_phone_status.setWordWrap(True)

        action_row = QHBoxLayout()
        self._btn_approve_phone = QPushButton("Approve")
        self._btn_approve_phone.clicked.connect(self._approve_pending_phone)
        self._btn_remove_phone = QPushButton("Remove")
        self._btn_remove_phone.clicked.connect(self._remove_paired_phone)
        btn_refresh_phone = QPushButton("Refresh")
        btn_refresh_phone.clicked.connect(self._refresh_phone_connection)
        action_row.addWidget(self._btn_approve_phone)
        action_row.addWidget(self._btn_remove_phone)
        action_row.addWidget(btn_refresh_phone)

        layout.addWidget(self._btn_pair_phone)
        layout.addLayout(qr_row)
        layout.addWidget(self._lbl_phone_status)
        layout.addLayout(action_row)

        transfer_row = QHBoxLayout()
        transfer_row.addWidget(QLabel("File Transfer Folder:"))
        self._file_transfer_folder = QLineEdit()
        self._file_transfer_folder.setReadOnly(True)
        self._file_transfer_folder.setPlaceholderText("Disabled until a folder is chosen")
        btn_choose_transfer = QPushButton("Choose...")
        btn_choose_transfer.clicked.connect(self._choose_transfer_folder)
        btn_clear_transfer = QPushButton("Clear")
        btn_clear_transfer.clicked.connect(lambda: self._file_transfer_folder.setText(""))
        transfer_row.addWidget(self._file_transfer_folder, stretch=1)
        transfer_row.addWidget(btn_choose_transfer)
        transfer_row.addWidget(btn_clear_transfer)
        layout.addLayout(transfer_row)

        layout.addStretch()
        self._refresh_phone_connection()
        return w

    def _choose_transfer_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Select Phone File Transfer Folder")
        if folder:
            self._file_transfer_folder.setText(folder)

    def _refresh_gmail_status_label(self) -> None:
        if is_gmail_configured():
            status = "Connected (local OAuth token present)"
        elif has_oauth_client_file():
            status = "OAuth client ready — click Connect Gmail to authorize"
        else:
            status = f"Not connected (missing {GMAIL_CREDENTIALS_FILE.name})"
        self._lbl_gmail_status.setText(f"<b>Gmail (OAuth 2.0):</b> {status}")

    def _connect_gmail(self) -> None:
        self._btn_connect_gmail.setEnabled(False)
        self._btn_connect_gmail.setText("Authorizing...")

        def _worker() -> None:
            ok, msg = authenticate_gmail(open_console_if_missing=True)
            self._gmail_auth_finished.emit(ok, msg)

        threading.Thread(target=_worker, name="ANKA-GmailAuth", daemon=True).start()

    def _on_gmail_auth_finished(self, ok: bool, msg: str) -> None:
        self._btn_connect_gmail.setEnabled(True)
        self._btn_connect_gmail.setText("Connect Gmail")
        self._refresh_gmail_status_label()
        if ok:
            QMessageBox.information(self, "Gmail OAuth", msg)
        else:
            QMessageBox.warning(self, "Gmail OAuth", msg)

    def _disconnect_gmail(self) -> None:
        ok, msg = disconnect_gmail()
        self._refresh_gmail_status_label()
        QMessageBox.information(self, "Gmail", msg)

    def _start_phone_pairing(self) -> None:
        if self._pairing_mgr is None:
            return
        ts_url = self._mobile_remote_url.text().strip()
        try:
            code = self._pairing_mgr.create_pairing_code()
            qr_url = build_qr_pairing_url(ts_url, code)
        except Exception as exc:
            QMessageBox.warning(self, "Phone connection", str(exc))
            return

        self._lbl_pair_code.setText(
            f"One-time code (expires in 2 min): {code}\nAddress: {ts_url}\nScan QR with the ANKA Android app."
        )
        try:
            import qrcode

            qr = qrcode.QRCode(border=4, box_size=1)
            qr.add_data(qr_url)
            qr.make(fit=True)
            matrix = qr.get_matrix()
            n = len(matrix)
            cell = max(2, 152 // n)
            img_size = cell * n
            img = QImage(img_size, img_size, QImage.Format.Format_RGB32)
            img.fill(QColor(255, 255, 255))
            p = QPainter(img)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(0, 0, 0))
            for r in range(n):
                for c in range(n):
                    if matrix[r][c]:
                        p.drawRect(c * cell, r * cell, cell, cell)
            p.end()
            self._lbl_qr.setPixmap(QPixmap.fromImage(img))
        except Exception:
            self._lbl_qr.setText("QR unavailable")
        self._refresh_phone_connection()

    def _approve_pending_phone(self) -> None:
        if self._pairing_mgr is None:
            return
        try:
            self._pairing_mgr.approve_device()
            self._lbl_qr.clear()
            self._lbl_pair_code.setText("Phone approved.")
        except Exception as exc:
            QMessageBox.warning(self, "Phone connection", str(exc))
        self._refresh_phone_connection()

    def _remove_paired_phone(self) -> None:
        if self._mobile_server is not None:
            self._mobile_server.remove_device()
        elif self._pairing_mgr is not None:
            self._pairing_mgr.remove_device()
        self._lbl_qr.clear()
        self._lbl_pair_code.setText("Click 'Pair phone' to generate a 2-minute one-time code.")
        self._refresh_phone_connection()

    def _refresh_phone_connection(self) -> None:
        if not hasattr(self, "_lbl_phone_status"):
            return
        dev = self._pairing_mgr.get_device() if self._pairing_mgr is not None else None
        if dev is None:
            self._lbl_phone_status.setText("Paired device: None")
            self._btn_approve_phone.setEnabled(False)
            self._btn_remove_phone.setEnabled(False)
            self._btn_pair_phone.setEnabled(self._pairing_mgr is not None)
            return
        if not dev.approved:
            self._lbl_phone_status.setText(
                f"Pending approval:\nDevice: {dev.device_name}\n6-digit key code: {dev.verification_code}\n"
                "Verify the 6-digit number matches your phone before clicking Approve."
            )
            self._btn_approve_phone.setEnabled(True)
            self._btn_remove_phone.setEnabled(True)
            self._btn_pair_phone.setEnabled(True)
            return
        last_seen = dev.last_seen_at or "Never"
        self._lbl_phone_status.setText(
            f"Paired device: {dev.device_name}\n6-digit key code: {dev.verification_code}\nLast seen: {last_seen}"
        )
        self._btn_approve_phone.setEnabled(False)
        self._btn_remove_phone.setEnabled(True)
        self._btn_pair_phone.setEnabled(False)

    def _build_health_tab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)
        form = QFormLayout()
        self._lbl_health_mic = QLabel("-")
        self._lbl_health_ai = QLabel("-")
        self._lbl_health_gmail = QLabel("-")
        self._lbl_health_phone = QLabel("-")
        for lbl in (self._lbl_health_mic, self._lbl_health_ai, self._lbl_health_gmail, self._lbl_health_phone):
            lbl.setWordWrap(True)

        form.addRow("Microphone:", self._lbl_health_mic)
        form.addRow("AI Provider:", self._lbl_health_ai)
        form.addRow("Gmail:", self._lbl_health_gmail)
        form.addRow("Phone Link:", self._lbl_health_phone)
        layout.addLayout(form)

        self._btn_health_check = QPushButton("Run Health Check")
        self._btn_health_check.clicked.connect(self._run_health_check_async)
        layout.addWidget(self._btn_health_check)
        layout.addStretch()

        self._on_health_finished(run_health_check(self._cm, probe_network=False, probe_local=False))
        return w

    def _run_health_check_async(self) -> None:
        self._btn_health_check.setEnabled(False)
        self._btn_health_check.setText("Checking...")

        def _worker() -> None:
            report = run_health_check(self._cm, probe_network=True, probe_local=True)
            self._health_finished.emit(report)

        threading.Thread(target=_worker, name="ANKA-HealthCheck", daemon=True).start()

    def _on_health_finished(self, report: HealthReport) -> None:
        self._btn_health_check.setEnabled(True)
        self._btn_health_check.setText("Run Health Check")

        def _fmt(item) -> tuple[str, str]:
            color = "#34d058" if item.ok else "#f85149"
            return f"{item.status} — {item.detail}", f"color: {color};"

        for lbl, item in (
            (self._lbl_health_mic, report.microphone),
            (self._lbl_health_ai, report.ai_provider),
            (self._lbl_health_gmail, report.gmail),
            (self._lbl_health_phone, report.phone_link),
        ):
            text, style = _fmt(item)
            lbl.setText(text)
            lbl.setStyleSheet(style)

    def _build_history_tab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)
        self._history_list = QListWidget()
        layout.addWidget(self._history_list)

        row = QHBoxLayout()
        btn_refresh = QPushButton("Refresh")
        btn_refresh.clicked.connect(self._refresh_action_history)
        btn_clear = QPushButton("Clear History")
        btn_clear.clicked.connect(self._clear_action_history)
        row.addWidget(btn_refresh)
        row.addWidget(btn_clear)
        layout.addLayout(row)

        self._refresh_action_history()
        return w

    def _refresh_action_history(self) -> None:
        self._history_list.clear()
        if self._audit_store is None:
            self._history_list.addItem("Action history unavailable.")
            return
        entries = self._audit_store.list_recent(limit=50)
        if not entries:
            self._history_list.addItem("No actions recorded yet.")
            return
        for e in entries:
            verdict = "Approved" if e.approved else "Denied"
            line = f"[{e.timestamp}] [{e.origin}] {e.action_name} ({e.risk}) -> {verdict}"
            if e.summary:
                line += f" | {e.summary}"
            self._history_list.addItem(QListWidgetItem(line))

    def _clear_action_history(self) -> None:
        if self._audit_store is not None:
            self._audit_store.clear()
        self._refresh_action_history()

    def _build_resources_tab(self) -> QWidget:
        w = QWidget()
        form = QFormLayout(w)
        self._lbl_proc_ram = QLabel("-")
        self._lbl_proc_cpu = QLabel("-")
        self._lbl_sys_ram = QLabel("-")
        self._lbl_sys_cpu = QLabel("-")

        form.addRow("ANKA RAM Usage:", self._lbl_proc_ram)
        form.addRow("ANKA CPU Usage:", self._lbl_proc_cpu)
        form.addRow("System RAM Usage:", self._lbl_sys_ram)
        form.addRow("System CPU Usage:", self._lbl_sys_cpu)
        return w

    def _refresh_resources(self) -> None:
        snap = get_resource_snapshot()
        self._lbl_proc_ram.setText(f"{snap.process_ram_mb} MB")
        self._lbl_proc_cpu.setText(f"{snap.process_cpu_percent}%")
        self._lbl_sys_ram.setText(f"{snap.system_ram_percent}%")
        self._lbl_sys_cpu.setText(f"{snap.system_cpu_percent}%")

    def _load_values(self) -> None:
        cfg = self._cm.config
        self._ai_base_url.setText(cfg.ai.base_url)
        self._ai_model.setCurrentText(cfg.ai.model)
        existing_key = CredentialStore.get_nvidia_api_key() or ""
        self._ai_key.setText(existing_key)
        self._ai_length.setCurrentText(cfg.ai.response_length)
        self._ai_temp.setValue(cfg.ai.temperature)
        self._backup_enabled.setChecked(cfg.ai.backup_enabled)
        self._backup_model.setCurrentText(cfg.ai.backup_model)
        self._backup_key.setText(CredentialStore.get_groq_api_key() or "")

        self._voice_enabled.setChecked(cfg.voice.enabled)
        self._voice_mode.setCurrentText(cfg.voice.listening_mode)
        self._wake_word.setText(cfg.voice.wake_word)
        idx = self._mic_combo.findData(cfg.voice.mic_device_index)
        if idx >= 0:
            self._mic_combo.setCurrentIndex(idx)
        self._speech_rate.setValue(cfg.voice.speech_rate)
        self._speech_vol.setValue(int(cfg.voice.speech_volume * 100))
        self._voice_lang.setCurrentText(cfg.voice.language)
        self._barge_in.setChecked(cfg.voice.barge_in_enabled)
        self._speaker_verify.setChecked(cfg.voice.speaker_verification_enabled)
        if self._voice_pipeline is not None and self._voice_pipeline.speaker.is_enrolled():
            self._lbl_voiceprint.setText("Enrolled")
        else:
            self._lbl_voiceprint.setText("Not enrolled")

        self._user_name.setText(cfg.user_name)
        self._orb_size.setValue(cfg.ui.orb_size)
        self._always_on_top.setChecked(cfg.ui.always_on_top)
        self._start_minimized.setChecked(cfg.ui.start_minimized)
        self._start_windows.setChecked(cfg.ui.start_with_windows)

        self._ctx_aware.setChecked(cfg.privacy.context_awareness_enabled)
        self._proactive.setChecked(cfg.privacy.proactive_mode)
        self._mem_learning.setChecked(cfg.privacy.memory_learning_enabled)
        self._quiet_hours.setChecked(cfg.privacy.quiet_hours_enabled)
        self._doc_folders_list.clear()
        for folder in cfg.privacy.document_folders:
            self._doc_folders_list.addItem(folder)
        self._refresh_memory_list()
        self._mobile_enabled.setChecked(cfg.mobile.enabled)
        self._mobile_lan.setChecked(cfg.mobile.bind_lan)
        self._mobile_port.setValue(cfg.mobile.port)
        self._mobile_remote_url.setText(cfg.mobile.remote_url)
        self._file_transfer_folder.setText(cfg.mobile.file_transfer_folder)
        self._refresh_phone_connection()

    def _test_ai_connection(self) -> None:
        key = self._ai_key.text().strip()
        base_url = self._ai_base_url.text().strip()
        model = self._ai_model.currentText().strip()
        self._btn_test.setEnabled(False)
        self._btn_test.setText("Testing...")

        def _worker() -> None:
            provider = NvidiaProvider(api_key=key, base_url=base_url, model=model, timeout=35.0)
            ok, msg = provider.test_connection()
            self._test_finished.emit(ok, msg)

        threading.Thread(target=_worker, name="ANKA-TestConn", daemon=True).start()

    def _test_groq_connection(self) -> None:
        key = self._backup_key.text().strip()
        model = self._backup_model.currentText().strip()
        self._btn_test_groq.setEnabled(False)
        self._btn_test_groq.setText("Testing...")

        def _worker() -> None:
            provider = GroqProvider(api_key=key, model=model, timeout=20.0)
            ok, msg = provider.test_connection()
            self._test_finished.emit(ok, msg)

        threading.Thread(target=_worker, name="ANKA-TestGroq", daemon=True).start()

    def _on_test_finished(self, ok: bool, msg: str) -> None:
        self._btn_test.setEnabled(True)
        self._btn_test.setText("Test Connection")
        self._btn_test_groq.setEnabled(True)
        self._btn_test_groq.setText("Test Groq")
        if ok:
            QMessageBox.information(self, "NVIDIA API", msg)
        else:
            QMessageBox.warning(self, "NVIDIA API", msg)

    def _refresh_models(self) -> None:
        key = self._ai_key.text().strip()
        base_url = self._ai_base_url.text().strip()
        self._btn_refresh_models.setEnabled(False)
        self._btn_refresh_models.setText("Loading...")

        def _worker() -> None:
            provider = NvidiaProvider(api_key=key, base_url=base_url, timeout=15.0)
            try:
                models = provider.list_models()
                self._models_loaded.emit(models, "")
            except AIProviderError as exc:
                self._models_loaded.emit([], str(exc))

        threading.Thread(target=_worker, name="ANKA-ListModels", daemon=True).start()

    def _on_models_loaded(self, models: list, error: str) -> None:
        self._btn_refresh_models.setEnabled(True)
        self._btn_refresh_models.setText("Refresh")
        if error:
            QMessageBox.warning(self, "Refresh Models", error)
            return
        if not models:
            QMessageBox.information(self, "Refresh Models", "No models returned by NVIDIA API.")
            return
        current = self._ai_model.currentText().strip()
        self._ai_model.clear()
        self._ai_model.addItems(models)
        if current:
            self._ai_model.setCurrentText(current)
        QMessageBox.information(self, "Refresh Models", f"Loaded {len(models)} live models from NVIDIA.")

    def _refresh_groq_models(self) -> None:
        key = self._backup_key.text().strip()
        self._btn_refresh_groq_models.setEnabled(False)
        self._btn_refresh_groq_models.setText("Loading...")

        def _worker() -> None:
            provider = GroqProvider(api_key=key, timeout=15.0)
            try:
                models = provider.list_models()
                self._groq_models_loaded.emit(models, "")
            except AIProviderError as exc:
                self._groq_models_loaded.emit([], str(exc))

        threading.Thread(target=_worker, name="ANKA-ListGroqModels", daemon=True).start()

    def _on_groq_models_loaded(self, models: list, error: str) -> None:
        self._btn_refresh_groq_models.setEnabled(True)
        self._btn_refresh_groq_models.setText("Refresh")
        if error:
            QMessageBox.warning(self, "Refresh Groq Models", error)
            return
        if not models:
            QMessageBox.information(self, "Refresh Groq Models", "No models returned by Groq API.")
            return
        current = self._backup_model.currentText().strip()
        self._backup_model.clear()
        self._backup_model.addItems(models)
        if current:
            self._backup_model.setCurrentText(current)
        QMessageBox.information(self, "Refresh Groq Models", f"Loaded {len(models)} live models from Groq.")

    def _start_voice_enrollment(self) -> None:
        if self._voice_pipeline is None:
            QMessageBox.warning(self, "Voice Enrollment", "Voice pipeline is unavailable.")
            return
        self._btn_enroll.setEnabled(False)
        self._lbl_voiceprint.setText("Speak 3 short phrases...")

        def _worker() -> None:
            samples = []
            for idx in range(1, 4):
                self._enroll_status.emit(f"Recording sample {idx}/3...", False)
                res = self._voice_pipeline.enroll_voice_sample(duration_seconds=2.5)
                if res is not None:
                    samples.append(res)
            ok = self._voice_pipeline.speaker.enroll_samples(samples)
            self._enroll_status.emit("Enrolled" if ok else "Enrollment failed (try again)", True)

        threading.Thread(target=_worker, name="ANKA-Enroll", daemon=True).start()

    def _on_enroll_status(self, status_text: str, finished: bool) -> None:
        self._lbl_voiceprint.setText(status_text)
        if finished:
            self._btn_enroll.setEnabled(True)

    def _clear_voiceprint(self) -> None:
        if self._voice_pipeline is not None:
            self._voice_pipeline.speaker.clear()
        self._lbl_voiceprint.setText("Not enrolled")

    def _on_clear_history(self) -> None:
        self.clear_history_requested.emit()
        QMessageBox.information(self, "ANKA", "Conversation history cleared.")

    def _refresh_memory_list(self) -> None:
        if not hasattr(self, "_mem_list"):
            return
        self._mem_list.clear()
        if self._memory_mgr is None:
            return
        q = self._mem_search.text().strip()
        items = self._memory_mgr.search(q, limit=50) if q else self._memory_mgr.store.list_memories(limit=50)
        for m in items:
            item = QListWidgetItem(f"[{m.category}] {m.key}: {m.content}")
            item.setData(Qt.ItemDataRole.UserRole, m.id)
            self._mem_list.addItem(item)

    def _edit_selected_memory(self, new_content: str | None = None) -> bool:
        if self._memory_mgr is None:
            return False
        cur = self._mem_list.currentItem()
        if cur is None:
            return False
        mem_id = cur.data(Qt.ItemDataRole.UserRole)
        if mem_id is None:
            return False
        existing = self._memory_mgr.store.get_memory(int(mem_id))
        if existing is None:
            return False
        if new_content is None:
            text, ok = QInputDialog.getText(
                self,
                "Edit Memory",
                f"Correct stored memory ({existing.key}):",
                text=existing.content,
            )
            if not ok:
                return False
            new_content = text
        cleaned = new_content.strip()
        if not cleaned:
            return False
        updated = self._memory_mgr.store.update_memory(int(mem_id), cleaned)
        if updated:
            self._refresh_memory_list()
        return updated

    def _delete_selected_memory(self) -> None:
        if self._memory_mgr is None:
            return
        cur = self._mem_list.currentItem()
        if cur is None:
            return
        mem_id = cur.data(Qt.ItemDataRole.UserRole)
        if mem_id is not None:
            self._memory_mgr.store.delete_memory(int(mem_id))
            self._refresh_memory_list()

    def _export_memories(self) -> None:
        if self._memory_mgr is None:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export ANKA Memories", "anka_memories.json", "JSON Files (*.json)")
        if path:
            self._memory_mgr.store.export_memory(Path(path))
            QMessageBox.information(self, "Export Memory", f"Exported memories to {path}")

    def _clear_all_memories(self) -> None:
        if self._memory_mgr is None:
            return
        ans = QMessageBox.question(self, "Clear Memories", "Permanently delete all stored memories?")
        if ans == QMessageBox.StandardButton.Yes:
            self._memory_mgr.store.clear_memories()
            self._refresh_memory_list()

    def _save(self) -> None:
        CredentialStore.set_nvidia_api_key(self._ai_key.text())
        CredentialStore.set_groq_api_key(self._backup_key.text())
        self._cm.update("root", user_name=self._user_name.text().strip() or "User")
        self._cm.update(
            "ai",
            base_url=self._ai_base_url.text().strip(),
            model=self._ai_model.currentText().strip(),
            response_length=self._ai_length.currentText(),
            temperature=self._ai_temp.value(),
            backup_enabled=self._backup_enabled.isChecked(),
            backup_model=self._backup_model.currentText().strip(),
        )
        self._cm.update(
            "voice",
            enabled=self._voice_enabled.isChecked(),
            listening_mode=self._voice_mode.currentText(),
            wake_word=self._wake_word.text().strip().lower() or "hey anka",
            mic_device_index=self._mic_combo.currentData(),
            speech_rate=self._speech_rate.value(),
            speech_volume=round(self._speech_vol.value() / 100.0, 2),
            language=self._voice_lang.currentText(),
            barge_in_enabled=self._barge_in.isChecked(),
            speaker_verification_enabled=self._speaker_verify.isChecked(),
        )
        self._cm.update(
            "ui",
            orb_size=self._orb_size.value(),
            always_on_top=self._always_on_top.isChecked(),
            start_minimized=self._start_minimized.isChecked(),
            start_with_windows=self._start_windows.isChecked(),
        )
        doc_folders = [self._doc_folders_list.item(i).text() for i in range(self._doc_folders_list.count())]
        self._cm.update(
            "privacy",
            context_awareness_enabled=self._ctx_aware.isChecked(),
            proactive_mode=self._proactive.isChecked(),
            memory_learning_enabled=self._mem_learning.isChecked(),
            quiet_hours_enabled=self._quiet_hours.isChecked(),
            document_folders=doc_folders,
        )
        self._cm.update(
            "mobile",
            enabled=self._mobile_enabled.isChecked(),
            bind_lan=self._mobile_lan.isChecked(),
            port=self._mobile_port.value(),
            remote_url=self._mobile_remote_url.text().strip(),
            file_transfer_folder=self._file_transfer_folder.text().strip(),
        )
        _set_windows_startup(self._start_windows.isChecked())
        self.settings_saved.emit()
        self.accept()
