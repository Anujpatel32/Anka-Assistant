"""Application controller wiring UI, AI brain, and interruptible voice."""
from __future__ import annotations

import json
import logging
import re
import threading
import time
import uuid
import webbrowser

from typing import Callable

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QMessageBox

from ai.context import ConversationContext
from ai.generator import ResponseGenerator
from ai.provider import AIProvider, AIProviderError, FallbackProvider, GroqProvider, NvidiaProvider
from ai.tools import ToolDefinition, ToolRegistry
from agents.proactive import ProactiveAgent
from automation.intent_router import route_direct_command
from automation.registry import register_phase3_tools
from config.settings import ConfigManager
from context.manager import ContextManager
from integrations.gmail import (
    GOOGLE_CLOUD_OAUTH_CLIENTS_URL,
    GmailCredentialsMissingError,
    GmailNotConnectedError,
    authenticate_gmail,
)
from integrations.registry import register_phase6_tools
from integrations.whatsapp import cancel_whatsapp_draft, confirm_send_whatsapp, prepare_whatsapp_message
from memory.learner import MemoryManager
from memory.tools import register_memory_tools
from mobile.file_transfer import FileTransferManager
from mobile.pairing import DevicePairingManager
from mobile.server import MobileBridge, MobileServerManager
from core.events import OrbState
from interface.chat_panel import ChatPanel
from interface.orb_widget import RedOrbWidget
from interface.settings_dialog import SettingsDialog
from interface.tray import AnkaSystemTray
from security.audit import ActionHistoryStore
from security.credentials import CredentialStore
from security.permissions import ActionRequest, PermissionManager, RiskLevel
from security.voice_permission import VoicePermissionVerifier
from tasks.engine import PlanStep, StepStatus, TaskEngine, TaskPlan
from tasks.productivity import ProductivityStore
from tasks.registry import register_phase7_tools
from voice.pipeline import VoicePipeline

logger = logging.getLogger("anka.controller")

_TOOL_CALL_RE = re.compile(
    r"\[?\[TOOL_CALL\]\]?\s*(\{.*\})\s*\]?\s*(?:\[?\[/TOOL_CALL\]?\]?|$)",
    re.DOTALL,
)
_TASK_PLAN_RE = re.compile(
    r"\[?\[TASK_PLAN\]\]?\s*(\{.*\})\s*\]?\s*(?:\[?\[/TASK_PLAN\]?\]?|$)",
    re.DOTALL,
)


def _parse_tool_json(raw: str) -> dict:
    """Parse tool JSON and repair common missing-brace LLM typos."""
    cleaned = raw.strip().rstrip("]")
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        if cleaned.count("{") > cleaned.count("}"):
            cleaned += "}" * (cleaned.count("{") - cleaned.count("}"))
        return json.loads(cleaned)


class AnkaController(QObject):
    """Coordinates UI, AI streaming, and interruptible voice across threads."""

    _state_changed = Signal(object)
    _stream_started = Signal()
    _stream_chunk = Signal(str)
    _stream_finished = Signal(str)
    _stream_error = Signal(str)
    _voice_transcribed = Signal(str)
    _system_note = Signal(str)
    _barge_in_triggered = Signal()
    _confirm_requested = Signal(object, object, object)
    _proactive_alert = Signal(str)
    _mobile_command = Signal(str)
    _mobile_control = Signal(str)
    _pause_ui_requested = Signal(bool)
    _task_plan_started = Signal(str, list)
    _task_step_updated = Signal(int, str)
    _task_plan_finished = Signal(str)

    def __init__(self, config_manager: ConfigManager, start_minimized: bool = False) -> None:
        super().__init__()
        self._cm = config_manager
        cfg = self._cm.config

        self._voice = VoicePipeline(config_manager=self._cm)
        self._voice_perm = VoicePermissionVerifier(
            config_manager=self._cm,
            voice_pipeline=self._voice,
            on_status=self._system_note.emit,
        )
        self._audit = ActionHistoryStore()
        self._permissions = PermissionManager(
            confirm_callback=self._confirm_by_voice,
            audit_store=self._audit,
        )
        self._tools = ToolRegistry(self._permissions)
        register_phase3_tools(self._tools)
        register_phase6_tools(self._tools)
        self._memory_mgr = MemoryManager(self._cm)
        register_memory_tools(self._tools, self._memory_mgr)
        self._productivity = ProductivityStore()
        self._task_engine = TaskEngine(self._tools)
        register_phase7_tools(self._tools, self._productivity, self._task_engine, config_manager=self._cm)

        def _view_action_history(limit: int = 20) -> str:
            entries = self._audit.list_recent(limit=int(limit))
            if not entries:
                return "No action history recorded yet."
            return "\n".join(
                f"[{e.timestamp}] [{e.origin}] {e.action_name} ({e.risk}) -> "
                f"{'Approved' if e.approved else 'Denied'}"
                + (f" | {e.summary}" if e.summary else "")
                for e in entries
            )

        self._tools.register(
            ToolDefinition(
                "view_action_history",
                "View recent actions, timestamps, device origin, and approval status",
                RiskLevel.LOW,
                _view_action_history,
                allow_remote=False,
            )
        )
        self._proactive = ProactiveAgent(
            self._cm,
            self._productivity,
            on_notify=self._proactive_alert.emit,
        )
        self._context_mgr = ContextManager(self._cm)
        self._pairing_mgr = DevicePairingManager()
        self._active_task_plan: TaskPlan | None = None
        self._mobile_server = MobileServerManager(
            bridge=MobileBridge(
                on_command=self.execute_mobile_command,
                on_control=self._on_mobile_control,
                get_status=self._get_mobile_status,
                on_mobile_chat=self.handle_phone_chat,
                on_list_tasks=lambda: self._tools.execute("list_tasks", origin="approved_phone"),
                on_list_reminders=lambda: self._tools.execute("list_reminders", origin="approved_phone"),
                on_add_task=lambda title, prio: self._tools.execute("add_task", origin="approved_phone", title=title, priority=prio),
                on_complete_task=lambda tid: self._tools.execute("complete_task", origin="approved_phone", todo_id=tid),
                on_add_reminder=lambda msg, due: self._tools.execute("add_reminder", origin="approved_phone", message=msg, due_at=due),
                on_action_history=self._get_action_history_for_phone,
                on_command_result=self.get_phone_command_result,
                file_transfer=FileTransferManager(lambda: self._cm.config.mobile.file_transfer_folder),
            ),
            pairing_manager=self._pairing_mgr,
        )
        if cfg.mobile.enabled:
            host = "0.0.0.0" if cfg.mobile.bind_lan else "127.0.0.1"
            self._mobile_server.start(host=host, port=cfg.mobile.port)
        self._last_external_hwnd: int = 0
        self._request_lock = threading.Lock()
        self._pc_busy = threading.Event()
        self._phone_busy = threading.Event()
        self._phone_cmd_lock = threading.Lock()
        self._phone_cmd_state_lock = threading.Lock()
        self._phone_commands: dict[str, dict] = {}
        self._last_phone_command_id: str = ""
        self._task_plan_lock = threading.Lock()
        self._active_local_cancel: threading.Event | None = None
        self._active_phone_cancel: threading.Event | None = None
        self._last_request_text: str = ""
        self._last_request_ts: float = 0.0
        self._pending_confirmation: dict | None = None
        self._tool_docs = "\n".join(
            f"- {t.name} ({t.risk.value}): {t.description}" for t in self._tools.list_tools()
        )

        api_key = CredentialStore.get_nvidia_api_key() or ""
        provider = self._build_ai_provider()
        self._generator = ResponseGenerator(config_manager=self._cm, provider=provider)
        self._phone_generator = ResponseGenerator(
            config_manager=self._cm,
            provider=provider,
            context=ConversationContext(max_turns=10),
        )
        self._phone_control_generator = ResponseGenerator(
            config_manager=self._cm,
            provider=provider,
            context=ConversationContext(max_turns=10),
        )
        self._voice.set_barge_in_callback(self._barge_in_triggered.emit)
        self._voice.tts.set_callbacks(
            on_start=lambda: self._state_changed.emit(OrbState.SPEAKING),
            on_done=self._on_tts_done,
        )

        # UI components
        self.orb = RedOrbWidget(size=cfg.ui.orb_size, always_on_top=cfg.ui.always_on_top)
        self.chat = ChatPanel()
        self.tray = AnkaSystemTray()

        self._position_orb()
        self._connect_signals()

        if not (cfg.ui.start_minimized or start_minimized):
            self.orb.show()
        self.tray.show()

        if not api_key:
            self.chat.append_system_note(
                "Welcome! Please add your NVIDIA API key in Settings -> AI to start chatting."
            )

        self._proactive.start()
        self._voice.start_background_listener(
            on_command=self._voice_transcribed.emit,
            on_wake_detected=lambda: self._state_changed.emit(OrbState.LISTENING),
            is_busy=lambda: self.orb.state in (OrbState.THINKING, OrbState.SPEAKING, OrbState.EXECUTING),
        )

    def _position_orb(self) -> None:
        cfg = self._cm.config.ui
        if cfg.orb_x is not None and cfg.orb_y is not None:
            self.orb.move(cfg.orb_x, cfg.orb_y)
            return
        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            geom = screen.availableGeometry()
            x = geom.right() - self.orb.width() - 32
            y = geom.bottom() - self.orb.height() - 32
            self.orb.move(x, y)

    def _connect_signals(self) -> None:
        # Internal thread-safe UI signals
        self._state_changed.connect(self._apply_state)
        self._stream_started.connect(self.chat.begin_assistant_message)
        self._stream_chunk.connect(self.chat.append_assistant_chunk)
        self._stream_finished.connect(self._on_ai_finished)
        self._stream_error.connect(self._on_ai_error)
        self._voice_transcribed.connect(self.handle_user_message)
        self._system_note.connect(self.chat.append_system_note)
        self._barge_in_triggered.connect(self._on_barge_in)
        self._proactive_alert.connect(self._on_proactive_alert)
        self._mobile_command.connect(self.handle_mobile_command)
        self._mobile_control.connect(self._on_mobile_control)
        self._pause_ui_requested.connect(self._apply_pause_ui)
        self._task_plan_started.connect(self.chat.show_task_plan)
        self._task_step_updated.connect(self.chat.update_task_step)
        self._task_plan_finished.connect(self.chat.finish_task_plan)

        # Orb signals
        self.orb.clicked.connect(self.toggle_chat)
        self.orb.settings_requested.connect(self.open_settings)
        self.orb.listen_requested.connect(self.start_listening)
        self.orb.pause_toggled.connect(self.toggle_pause)
        self.orb.exit_requested.connect(self.shutdown)
        self.orb.position_changed.connect(self._on_orb_moved)

        # Chat signals
        self.chat.message_submitted.connect(self.handle_user_message)
        self.chat.voice_requested.connect(self.start_listening)
        self.chat.interrupt_requested.connect(self.interrupt_all)
        self.chat.stop_task_requested.connect(self.stop_active_task)
        self.chat.settings_requested.connect(self.open_settings)
        self.chat.clear_requested.connect(self._generator.context.clear)

        # Tray signals
        self.tray.toggle_orb_requested.connect(self.toggle_orb)
        self.tray.open_chat_requested.connect(self.show_chat)
        self.tray.listen_requested.connect(self.start_listening)
        self.tray.pause_toggled.connect(self.toggle_pause)
        self.tray.settings_requested.connect(self.open_settings)
        self.tray.exit_requested.connect(self.shutdown)

    def _apply_state(self, state: OrbState) -> None:
        self.orb.set_state(state)
        self.chat.set_state(state)

    def _on_orb_moved(self, x: int, y: int) -> None:
        self._cm.update("ui", orb_x=x, orb_y=y)
        if self.chat.isVisible():
            self._anchor_chat_near_orb()

    def _anchor_chat_near_orb(self) -> None:
        orb_pos = self.orb.pos()
        cx = max(12, orb_pos.x() - self.chat.width() + self.orb.width())
        cy = max(12, orb_pos.y() - self.chat.height() - 8)
        self.chat.move(cx, cy)

    def toggle_orb(self) -> None:
        if self.orb.isVisible():
            self.orb.hide()
        else:
            self.orb.show()

    def show_chat(self) -> None:
        self._capture_last_external_hwnd()
        self._context_mgr.snapshot_foreground()
        self._anchor_chat_near_orb()
        self.chat.show()
        self.chat.raise_()
        self.chat.activateWindow()

    def toggle_chat(self) -> None:
        if self.chat.isVisible():
            self.chat.hide()
        else:
            self.show_chat()

    def open_settings(self) -> None:
        dlg = SettingsDialog(
            self._cm,
            voice_pipeline=self._voice,
            memory_manager=self._memory_mgr,
            audit_store=self._audit,
            pairing_manager=self._pairing_mgr,
            mobile_server=self._mobile_server,
            parent=self.chat if self.chat.isVisible() else None,
        )
        dlg.settings_saved.connect(self._reload_after_settings)
        dlg.clear_history_requested.connect(self._generator.context.clear)
        dlg.exec()

    def _build_ai_provider(self) -> AIProvider:
        cfg = self._cm.config.ai
        nvidia_key = CredentialStore.get_nvidia_api_key() or ""
        primary = NvidiaProvider(api_key=nvidia_key, base_url=cfg.base_url, model=cfg.model)
        groq_key = CredentialStore.get_groq_api_key() or ""
        backup = (
            GroqProvider(api_key=groq_key, base_url=cfg.backup_base_url, model=cfg.backup_model)
            if (cfg.backup_enabled and groq_key)
            else None
        )
        return FallbackProvider(primary=primary, backup=backup)

    def _reload_after_settings(self) -> None:
        cfg = self._cm.config
        provider = self._build_ai_provider()
        self._generator.set_provider(provider)
        self._phone_generator.set_provider(provider)
        if hasattr(self, "_phone_control_generator"):
            self._phone_control_generator.set_provider(provider)
        self._voice.apply_config()
        self.orb.set_always_on_top(cfg.ui.always_on_top)
        self._mobile_server.stop()
        if cfg.mobile.enabled:
            host = "0.0.0.0" if cfg.mobile.bind_lan else "127.0.0.1"
            self._mobile_server.start(host=host, port=cfg.mobile.port)

    def _apply_pause_ui(self, paused: bool) -> None:
        self.orb.set_paused(paused)
        self.tray.set_paused(paused)
        self.chat.append_system_note("Listening paused." if paused else "Listening resumed.")

    def toggle_pause(self) -> None:
        paused = not self._voice.is_paused
        self._voice.set_paused(paused)
        self._pause_ui_requested.emit(paused)

    def _ensure_sync_state(self) -> None:
        if "_phone_busy" not in self.__dict__:
            self._phone_busy = threading.Event()
        if "_phone_cmd_state_lock" not in self.__dict__:
            self._phone_cmd_state_lock = threading.Lock()
        if "_phone_commands" not in self.__dict__:
            self._phone_commands = {}
        if "_last_phone_command_id" not in self.__dict__:
            self._last_phone_command_id = ""
        if "_task_plan_lock" not in self.__dict__:
            self._task_plan_lock = threading.Lock()
        if "_active_local_cancel" not in self.__dict__:
            self._active_local_cancel = None
        if "_active_phone_cancel" not in self.__dict__:
            self._active_phone_cancel = None

    def interrupt_all(self, cancel_phone: bool = True) -> None:
        self._ensure_sync_state()
        self._generator.cancel_current()
        if self._active_local_cancel is not None:
            self._active_local_cancel.set()
        if cancel_phone:
            if getattr(self, "_phone_control_generator", None) is not None:
                self._phone_control_generator.cancel_current()
            if self._active_phone_cancel is not None:
                self._active_phone_cancel.set()
        self._voice.interrupt()
        self._state_changed.emit(OrbState.IDLE)

    def _on_barge_in(self) -> None:
        self._generator.cancel_current()
        self._system_note.emit("Interrupted — listening...")
        self.start_listening()

    def _on_tts_done(self) -> None:
        self._voice._barge_stop.set()
        if self.orb.state == OrbState.SPEAKING:
            self._state_changed.emit(OrbState.IDLE)

    def start_listening(self) -> None:
        if self._voice.is_paused:
            self._system_note.emit("Listening is currently paused.")
            return
        self._capture_last_external_hwnd()
        self._context_mgr.snapshot_foreground()
        self.interrupt_all()

    def _capture_last_external_hwnd(self) -> None:
        import os
        from context.active_window import get_active_window

        win = get_active_window()
        if win is not None and win.pid != os.getpid():
            self._last_external_hwnd = win.hwnd
        self._state_changed.emit(OrbState.LISTENING)

        def _worker() -> None:
            text = self._voice.listen_once()
            if text:
                self._voice_transcribed.emit(text)
            else:
                self._state_changed.emit(OrbState.IDLE)

        threading.Thread(target=_worker, name="ANKA-Listen", daemon=True).start()

    def _confirm_by_voice(self, request: ActionRequest) -> bool:
        self._state_changed.emit(OrbState.LISTENING)
        approved, reason = self._voice_perm.request_approval(request)
        if not approved:
            self._system_note.emit(reason)
        return approved

    def handle_phone_chat(self, message: str) -> str:
        """Isolated phone chat using its own context (no PC memory, screen, email, or docs)."""
        cleaned = (message or "").strip()
        if not cleaned:
            return ""
        return self._phone_generator.generate_stream(
            user_text=cleaned,
            extra_context=(
                "Phone chat mode: respond concisely using only this phone conversation. "
                "You have no access to PC memory, screen, emails, or documents."
            ),
        )

    def get_phone_command_result(self, command_id: str | None = None) -> dict | None:
        self._ensure_sync_state()
        with self._phone_cmd_state_lock:
            cid = (command_id or "").strip() or self._last_phone_command_id
            if not cid or cid not in self._phone_commands:
                return None
            return dict(self._phone_commands[cid])

    def execute_mobile_command(self, text: str, timeout_seconds: float = 25.0) -> str:
        """Run a PC Control command from the paired phone in its own context and return the real result."""
        self._ensure_sync_state()
        cleaned = (text or "").strip()
        if not cleaned:
            return "Command cannot be empty."
        if self._pc_busy.is_set() or self._phone_busy.is_set() or getattr(self, "_active_task_plan", None) is not None:
            return "ANKA is currently busy with another command. Please try again shortly."
        if not self._phone_cmd_lock.acquire(blocking=False):
            return "ANKA is currently busy with another command. Please try again shortly."

        self._phone_busy.set()
        cmd_id = uuid.uuid4().hex[:10]
        with self._phone_cmd_state_lock:
            self._phone_commands[cmd_id] = {
                "command_id": cmd_id,
                "command": cleaned,
                "status": "running",
                "result": "",
            }
            self._last_phone_command_id = cmd_id

        done = threading.Event()
        result_box: dict[str, str] = {}

        def _on_done(msg: str) -> None:
            with self._phone_cmd_state_lock:
                if cmd_id in self._phone_commands:
                    self._phone_commands[cmd_id]["status"] = "done"
                    self._phone_commands[cmd_id]["result"] = msg
            result_box["text"] = msg
            self._phone_busy.clear()
            done.set()

        try:
            self.handle_user_message(cleaned, origin="approved_phone", on_complete=_on_done)
            if not done.wait(timeout=timeout_seconds):
                return f"Timed out waiting for response (command_id={cmd_id}; still running or unknown status)."
            return result_box.get("text", "Command completed.")
        except Exception:
            self._phone_busy.clear()
            raise
        finally:
            self._phone_cmd_lock.release()

    def handle_mobile_command(self, text: str) -> None:
        """Handle a command originating from the Keystore-approved mobile companion."""
        self.handle_user_message(text, origin="approved_phone")

    def handle_user_message(
        self,
        text: str,
        origin: str = "local",
        on_complete: Callable[[str], None] | None = None,
    ) -> None:
        resolved_origin = origin if origin in ("local", "approved_phone") else "remote"
        cleaned = text.strip()
        if not cleaned:
            if on_complete is not None:
                on_complete("Command cannot be empty.")
            return
        with self._request_lock:
            now = time.monotonic()
            if resolved_origin == "local" and cleaned == self._last_request_text and (now - self._last_request_ts) < 1.5:
                logger.info("Ignored duplicate rapid user request: %s", cleaned)
                return
            if resolved_origin == "local":
                self._last_request_text = cleaned
                self._last_request_ts = now

        if resolved_origin == "local":
            self.interrupt_all(cancel_phone=False)
            self.chat.append_user_message(cleaned)

        # Handle conversational yes/no confirmation for pending sensitive actions (local PC only)
        if resolved_origin == "local" and self._pending_confirmation is not None:
            low_ans = cleaned.lower().rstrip(".!?")
            yes_words = {"yes", "yeah", "yep", "sure", "ok", "okay", "send", "send it", "confirm", "do it", "haan", "ha", "bhej do", "kar do"}
            no_words = {"no", "nope", "cancel", "stop", "don't", "dont", "abort", "nahi", "mat bhejo", "rehne do"}
            if low_ans in yes_words or low_ans.startswith("yes "):
                pending = self._pending_confirmation
                self._pending_confirmation = None
                threading.Thread(
                    target=lambda: self._execute_confirmed_pending(pending),
                    name="ANKA-Confirm",
                    daemon=True,
                ).start()
                return
            if low_ans in no_words or low_ans.startswith("no ") or "cancel" in low_ans:
                pending = self._pending_confirmation
                self._pending_confirmation = None
                if pending.get("type") == "whatsapp_send":
                    cancel_whatsapp_draft()
                self._stream_finished.emit("Cancelled.")
                return
            self._pending_confirmation = None

        if resolved_origin == "local":
            self._state_changed.emit(OrbState.THINKING)
            self._pc_busy.set()

        self._ensure_sync_state()
        cancel_event = threading.Event()
        if resolved_origin == "local":
            self._active_local_cancel = cancel_event
        else:
            self._active_phone_cancel = cancel_event

        request_id = uuid.uuid4().hex[:8]
        executed_calls: set[tuple[str, str]] = set()
        handed_off_to_plan = {"active": False}

        def _finish(msg: str) -> None:
            if on_complete is not None:
                on_complete(msg)
            else:
                self._stream_finished.emit(msg)

        def _fail(msg: str) -> None:
            if on_complete is not None:
                on_complete(f"Error: {msg}")
            else:
                self._stream_error.emit(msg)

        def _worker() -> None:
            try:
                if cancel_event.is_set():
                    _finish("Cancelled by Stop.")
                    return
                routed = route_direct_command(cleaned)
                if routed is not None:
                    args = dict(routed.args)
                    if routed.tool_name in ("manage_window", "click_ui_element", "browser_tab_action", "mouse_scroll"):
                        args.setdefault("fallback_hwnd", self._last_external_hwnd)
                    self._execute_tool_dict(
                        routed.tool_name,
                        args,
                        request_id=request_id,
                        executed_calls=executed_calls,
                        origin=resolved_origin,
                        on_complete=on_complete,
                        cancel_event=cancel_event,
                    )
                    return

                if resolved_origin == "local":
                    app_ctx = self._context_mgr.build_context_for_query(cleaned)
                    mem_ctx = self._memory_mgr.build_memory_context(cleaned)
                    gen = self._generator
                else:
                    app_ctx = ""
                    mem_ctx = ""
                    gen = self._phone_control_generator
                tool_docs = self._tool_docs
                extra_parts = [
                    f"Available PC tools:\n{tool_docs}\n"
                    'To run a single tool, reply ONLY with [[TOOL_CALL]]{"tool": "<name>", "args": {...}}[[/TOOL_CALL]].\n'
                    'For multi-step tasks, reply ONLY with [[TASK_PLAN]]{"goal": "<goal>", "steps": [{"description": "<step>", "tool": "<name>", "args": {...}}]}[[/TASK_PLAN]].'
                ]
                if mem_ctx:
                    extra_parts.append(mem_ctx)
                if app_ctx:
                    extra_parts.append(app_ctx)

                buffered: list[str] = []
                streaming_to_ui = {"active": False}

                def _on_chunk(chunk: str) -> None:
                    if on_complete is not None:
                        return
                    if streaming_to_ui["active"]:
                        self._stream_chunk.emit(chunk)
                        return
                    buffered.append(chunk)
                    joined = "".join(buffered).lstrip()
                    # Wait until we know this isn't a [[TOOL_CALL]] before streaming to UI
                    if len(joined) >= 16 and not joined.startswith("["):
                        streaming_to_ui["active"] = True
                        self._stream_started.emit()
                        self._stream_chunk.emit("".join(buffered))
                        buffered.clear()

                reply = gen.generate_stream(
                    user_text=cleaned,
                    on_chunk=_on_chunk,
                    extra_context="\n\n".join(extra_parts),
                )
                if cancel_event.is_set():
                    _finish("Cancelled by Stop.")
                    return
                plan_match = _TASK_PLAN_RE.search(reply)
                if plan_match:
                    handed_off_to_plan["active"] = True
                    self._dispatch_task_plan_json(
                        plan_match.group(1).strip(),
                        origin=resolved_origin,
                        on_complete=on_complete,
                        cancel_event=cancel_event,
                    )
                    return
                all_calls = re.findall(r"\[?\[TOOL_CALL\]\]?\s*(\{.*?\})\s*(?:\[?\[/TOOL_CALL\]?\]?|$)", reply, re.DOTALL)
                if len(all_calls) > 1:
                    handed_off_to_plan["active"] = True
                    self._dispatch_multi_tool_calls(
                        cleaned,
                        all_calls,
                        origin=resolved_origin,
                        on_complete=on_complete,
                        cancel_event=cancel_event,
                    )
                    return
                match = _TOOL_CALL_RE.search(reply)
                if match:
                    self._execute_tool_call(
                        match.group(1).strip(),
                        request_id=request_id,
                        executed_calls=executed_calls,
                        origin=resolved_origin,
                        on_complete=on_complete,
                        cancel_event=cancel_event,
                    )
                    return
                if on_complete is None and buffered and not streaming_to_ui["active"]:
                    self._stream_started.emit()
                    self._stream_chunk.emit("".join(buffered))
                if not reply.strip():
                    _fail("AI returned an empty response. Please try again.")
                    return
                _finish(reply)
            except AIProviderError as exc:
                _fail(str(exc))
            except Exception as exc:
                logger.exception("Unexpected AI error")
                _fail(f"Unexpected error: {exc}")
            finally:
                if resolved_origin == "local" and not handed_off_to_plan["active"]:
                    self._pc_busy.clear()

        threading.Thread(target=_worker, name=f"ANKA-AI-{request_id}", daemon=True).start()

    def _execute_tool_dict(
        self,
        tool_name: str,
        args: dict,
        depth: int = 0,
        request_id: str = "",
        executed_calls: set[tuple[str, str]] | None = None,
        origin: str = "remote",
        on_complete: Callable[[str], None] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> None:
        resolved_origin = origin if origin in ("local", "approved_phone") else "remote"

        def _finish(msg: str) -> None:
            if on_complete is not None:
                on_complete(msg)
            else:
                self._stream_finished.emit(msg)

        def _fail(msg: str) -> None:
            if on_complete is not None:
                on_complete(f"Error: {msg}")
            else:
                self._stream_error.emit(msg)

        if cancel_event is not None and cancel_event.is_set():
            _finish("Cancelled by Stop.")
            return

        if executed_calls is None:
            executed_calls = set()
        sig_key = (tool_name, json.dumps(args, sort_keys=True, default=str))
        if sig_key in executed_calls:
            logger.info("[%s] Skipped duplicate tool call: %s", request_id, tool_name)
            return
        executed_calls.add(sig_key)

        if on_complete is None:
            self._state_changed.emit(OrbState.EXECUTING)
        try:
            if tool_name == "send_whatsapp":
                recipient = str(args.get("recipient", "")).strip()
                message = str(args.get("message", "")).strip()
                ok, prep_msg = prepare_whatsapp_message(recipient, message)
                if not ok:
                    _finish(prep_msg)
                    return
                req = ActionRequest(
                    action_name="send_whatsapp",
                    description=f"Send WhatsApp message '{message}' to {recipient}",
                    risk=RiskLevel.HIGH,
                    target=f"To: {recipient} | Message: {message}",
                    origin=resolved_origin,
                )
                if not self._permissions.authorize(req):
                    cancel_whatsapp_draft()
                    if resolved_origin != "local":
                        _finish(
                            f"Action '{tool_name}' requires local confirmation at the PC and cannot be approved from the phone."
                        )
                    else:
                        _finish("WhatsApp message cancelled.")
                    return
                res = confirm_send_whatsapp()
                gen = self._phone_control_generator if on_complete is not None else self._generator
                gen.context.add_assistant_message(res)
                _finish(res)
                return

            if tool_name in ("manage_window", "click_ui_element", "browser_tab_action", "mouse_scroll"):
                args.setdefault("fallback_hwnd", self._last_external_hwnd)
            if tool_name in ("send_email", "draft_email"):
                target = f"To: {args.get('to', '')} | Subject: {args.get('subject', '')}\n{args.get('body', '')[:300]}"
            elif tool_name in ("send_whatsapp", "send_messenger"):
                target = f"To: {args.get('recipient', '')}\nMessage: {args.get('message', '')[:300]}"
            else:
                target = str(next(iter(args.values()), ""))
            res = self._tools.execute(tool_name, target=target, origin=resolved_origin, **args)
            if isinstance(res, list):
                res_text = "\n".join(
                    json.dumps(item, ensure_ascii=False) if isinstance(item, (dict, list)) else str(item)
                    for item in res
                )
            else:
                res_text = str(res)
            gen = self._phone_control_generator if on_complete is not None else self._generator
            gen.context.add_assistant_message(f"[Executed {tool_name}]: {res_text[:500]}")
            if on_complete is None:
                self._system_note.emit(f"[{request_id}:{tool_name}] {res_text}")

            if depth < 2 and tool_name in (
                "list_windows",
                "list_chrome_profiles",
                "list_directory",
                "search_files",
                "read_webpage",
                "search_web",
                "read_article",
                "search_emails",
                "read_email",
                "search_memory",
                "read_document",
                "list_tasks",
                "list_reminders",
                "task_history",
            ):
                if on_complete is None:
                    self._state_changed.emit(OrbState.THINKING)
                if cancel_event is not None and cancel_event.is_set():
                    _finish("Cancelled by Stop.")
                    return
                follow_up = gen.generate_stream(
                    user_text=(
                        f"Tool '{tool_name}' returned:\n{res_text[:2500]}\n"
                        f"Summarize the actual result concisely for the user. Do not call '{tool_name}' again."
                    ),
                    on_chunk=(lambda _c: None) if on_complete is not None else (lambda c: self._stream_chunk.emit(c)),
                    extra_context=f"Available PC tools:\n{self._tool_docs}\nOnly emit [[TOOL_CALL]] if a different follow-up action is strictly needed.",
                )
                if cancel_event is not None and cancel_event.is_set():
                    _finish("Cancelled by Stop.")
                    return
                m2 = _TOOL_CALL_RE.search(follow_up)
                if m2:
                    self._execute_tool_call(
                        m2.group(1).strip(),
                        depth=depth + 1,
                        request_id=request_id,
                        executed_calls=executed_calls,
                        origin=resolved_origin,
                        on_complete=on_complete,
                        cancel_event=cancel_event,
                    )
                    return
                _finish(follow_up)
                return

            _finish(res_text if len(res_text) < 220 else f"Done running {tool_name}.")
        except GmailCredentialsMissingError:
            if on_complete is None:
                webbrowser.open(GOOGLE_CLOUD_OAUTH_CLIENTS_URL)
            msg = (
                "Your Gmail account is not connected yet. Please complete Google authorization to continue. "
                "Download your Desktop App OAuth client JSON from Google Cloud Console and save it as data/gmail_credentials.json."
            )
            if on_complete is None:
                self._system_note.emit(msg)
            _finish(msg)
        except GmailNotConnectedError:
            if on_complete is not None:
                _finish("Your Gmail account is not connected yet. Please complete Google authorization on the PC.")
                return
            ok, auth_msg = authenticate_gmail(open_console_if_missing=False)
            if ok:
                # Retry once after successful OAuth
                executed_calls.discard(sig_key)
                self._execute_tool_dict(
                    tool_name,
                    args,
                    depth=depth,
                    request_id=request_id,
                    executed_calls=executed_calls,
                    origin=resolved_origin,
                    on_complete=on_complete,
                )
                return
            msg = f"Your Gmail account is not connected yet. Please complete Google authorization to continue. ({auth_msg})"
            self._system_note.emit(msg)
            _finish(msg)
        except PermissionError as exc:
            gen = self._phone_control_generator if on_complete is not None else self._generator
            gen.context.add_assistant_message(f"[Tool {tool_name} cancelled]: {exc}")
            if resolved_origin != "local":
                msg = f"Action '{tool_name}' requires local confirmation at the PC and cannot be approved from the phone."
                if on_complete is None:
                    self._system_note.emit(msg)
                _finish(msg)
            else:
                self._system_note.emit(f"Action cancelled: {exc}")
                _finish("Action cancelled because permission was not granted.")
        except Exception as exc:
            gen = self._phone_control_generator if on_complete is not None else self._generator
            gen.context.add_assistant_message(f"[Tool {tool_name} failed]: {exc}")
            _fail(f"Tool execution failed: {exc}")

    def _execute_confirmed_pending(self, pending: dict) -> None:
        self._state_changed.emit(OrbState.EXECUTING)
        try:
            if pending.get("type") == "whatsapp_send":
                res = confirm_send_whatsapp()
                self._generator.context.add_assistant_message(res)
                self._stream_finished.emit(res)
                return
            tname = str(pending["tool_name"])
            targs = dict(pending.get("args") or {})
            tool = self._tools.get(tname)
            if tool is None:
                self._stream_error.emit(f"Unknown tool: {tname}")
                return
            res = tool.handler(**targs)
            res_text = str(res)
            self._generator.context.add_assistant_message(f"[Executed {tname}]: {res_text[:500]}")
            self._stream_finished.emit(res_text)
        except Exception as exc:
            self._stream_error.emit(f"Failed to send: {exc}")

    def _execute_tool_call(
        self,
        raw_json: str,
        depth: int = 0,
        request_id: str = "",
        executed_calls: set[tuple[str, str]] | None = None,
        origin: str = "remote",
        on_complete: Callable[[str], None] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> None:
        try:
            payload = _parse_tool_json(raw_json)
            tool_name = str(payload["tool"])
            args = payload.get("args") or {}
            if not isinstance(args, dict):
                args = {}
            self._execute_tool_dict(
                tool_name,
                args,
                depth=depth,
                request_id=request_id,
                executed_calls=executed_calls,
                origin=origin,
                on_complete=on_complete,
                cancel_event=cancel_event,
            )
        except Exception as exc:
            if on_complete is not None:
                on_complete(f"Error: Tool execution failed: {exc}")
            else:
                self._stream_error.emit(f"Tool execution failed: {exc}")

    def _on_ai_finished(self, reply: str) -> None:
        self.chat.end_assistant_message()
        if reply and self._cm.config.voice.enabled and not self._voice.is_paused:
            self._voice.speak(reply)
        else:
            self._state_changed.emit(OrbState.IDLE)

    def _on_ai_error(self, error_msg: str) -> None:
        self.chat.end_assistant_message()
        self._state_changed.emit(OrbState.ERROR)
        self.chat.append_system_note(f"Error: {error_msg}")

    def _on_proactive_alert(self, msg: str) -> None:
        self.chat.append_system_note(msg)
        self.tray.showMessage("ANKA", msg)
        self._mobile_server.broadcast_message(msg)

    def stop_active_task(self) -> None:
        self._task_engine.cancel()
        self.interrupt_all()
        self._system_note.emit("Task stopped by user.")

    def _dispatch_task_plan_json(
        self,
        raw_json: str,
        origin: str = "remote",
        on_complete: Callable[[str], None] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> None:
        try:
            payload = _parse_tool_json(raw_json)
            goal = str(payload.get("goal") or "Multi-step task")
            raw_steps = payload.get("steps") or []
            steps: list[PlanStep] = []
            step_args: list[dict] = []
            for idx, item in enumerate(raw_steps, start=1):
                if not isinstance(item, dict):
                    continue
                tname = str(item.get("tool") or "").strip() or None
                desc = str(item.get("description") or tname or f"Step {idx}")
                args = item.get("args") if isinstance(item.get("args"), dict) else {}
                steps.append(PlanStep(id=idx, description=desc, tool_name=tname))
                step_args.append(dict(args))
            if not steps:
                msg = "Task plan had no executable steps."
                if origin == "local":
                    self._pc_busy.clear()
                if on_complete is not None:
                    on_complete(f"Error: {msg}")
                else:
                    self._stream_error.emit(msg)
                return
            self.run_task_plan(
                TaskPlan(goal=goal, steps=steps),
                step_args=step_args,
                origin=origin,
                on_complete=on_complete,
                cancel_event=cancel_event,
            )
        except Exception as exc:
            msg = f"Failed to parse task plan: {exc}"
            if origin == "local":
                self._pc_busy.clear()
            if on_complete is not None:
                on_complete(f"Error: {msg}")
            else:
                self._stream_error.emit(msg)

    def _dispatch_multi_tool_calls(
        self,
        goal: str,
        raw_calls: list[str],
        origin: str = "remote",
        on_complete: Callable[[str], None] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> None:
        try:
            steps: list[PlanStep] = []
            step_args: list[dict] = []
            for idx, raw in enumerate(raw_calls, start=1):
                payload = _parse_tool_json(raw)
                tname = str(payload["tool"])
                args = payload.get("args") if isinstance(payload.get("args"), dict) else {}
                steps.append(PlanStep(id=idx, description=f"Run {tname}", tool_name=tname))
                step_args.append(dict(args))
            self.run_task_plan(
                TaskPlan(goal=goal[:60], steps=steps),
                step_args=step_args,
                origin=origin,
                on_complete=on_complete,
                cancel_event=cancel_event,
            )
        except Exception as exc:
            msg = f"Failed to parse multi-step tools: {exc}"
            if origin == "local":
                self._pc_busy.clear()
            if on_complete is not None:
                on_complete(f"Error: {msg}")
            else:
                self._stream_error.emit(msg)

    def run_task_plan(
        self,
        plan: TaskPlan,
        step_args: list[dict] | None = None,
        origin: str = "local",
        on_complete: Callable[[str], None] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> None:
        """Display all planned steps before execution, track progress, and allow Stop."""
        self._ensure_sync_state()
        resolved_origin = origin if origin in ("local", "approved_phone") else "remote"
        task_engine = getattr(self, "_task_engine", None)
        if (cancel_event is not None and cancel_event.is_set()) or (
            task_engine is not None and task_engine._cancel_event.is_set()
        ):
            if task_engine is not None:
                task_engine._cancel_event.clear()
            if resolved_origin == "local":
                self._pc_busy.clear()
            msg = f"Task '{plan.goal}' cancelled (0/{len(plan.steps)} steps)."
            if on_complete is not None:
                on_complete(msg)
            else:
                self._stream_finished.emit(msg)
            return

        if not self._task_plan_lock.acquire(blocking=False):
            if resolved_origin == "local":
                self._pc_busy.clear()
            busy_msg = "Another multi-step task is already running. Please wait for it to finish or stop it first."
            if on_complete is not None:
                on_complete(busy_msg)
            else:
                self._stream_error.emit(busy_msg)
            return

        plan_cancel_event = cancel_event if cancel_event is not None else threading.Event()
        self._active_plan_cancel_event = plan_cancel_event
        if resolved_origin == "local":
            self._pc_busy.set()
        if on_complete is None:
            self._task_plan_started.emit(plan.goal, [s.description for s in plan.steps])
            self._state_changed.emit(OrbState.EXECUTING)

        def _worker() -> None:
            self._active_task_plan = plan
            try:
                def _on_prog(step: PlanStep) -> None:
                    if on_complete is None:
                        self._task_step_updated.emit(step.id - 1, step.status.value)

                report = self._task_engine.execute_plan(
                    plan,
                    step_args=step_args,
                    on_progress=_on_prog,
                    origin=resolved_origin,
                    cancel_event=plan_cancel_event,
                )
                if on_complete is None:
                    self._task_plan_finished.emit(report.status)
                summary = f"Task '{report.goal}' {report.status} ({report.completed_steps}/{report.total_steps} steps)."
                if report.step_results:
                    summary += "\n" + "\n".join(report.step_results)
                if on_complete is not None:
                    on_complete(summary)
                elif report.status == "cancelled" and resolved_origin != "local":
                    self._stream_finished.emit(
                        f"Task '{report.goal}' was cancelled: remote phone commands cannot run actions that require local PC confirmation."
                    )
                else:
                    self._stream_finished.emit(f"Task '{report.goal}' {report.status} ({report.completed_steps}/{report.total_steps} steps).")
            finally:
                self._active_task_plan = None
                self._active_plan_cancel_event = None
                if resolved_origin == "local":
                    self._pc_busy.clear()
                self._task_plan_lock.release()

        try:
            threading.Thread(target=_worker, name="ANKA-TaskPlan", daemon=True).start()
        except Exception:
            if resolved_origin == "local":
                self._pc_busy.clear()
            self._task_plan_lock.release()
            raise

    def _get_action_history_for_phone(self, limit: int = 30) -> list[dict]:
        return [
            {
                "id": e.id,
                "timestamp": e.timestamp,
                "action_name": e.action_name,
                "risk": e.risk,
                "origin": e.origin,
                "approved": e.approved,
                "summary": e.summary,
            }
            for e in self._audit.list_recent(limit=limit)
        ]

    def _get_mobile_status(self) -> dict:
        active = getattr(self, "_active_task_plan", None)
        return {
            "state": self.orb.state.value,
            "task_running": active is not None,
            "active_task_goal": active.goal if active is not None else "",
        }

    def _on_mobile_control(self, action: str) -> dict:
        if action == "pause" and not self._voice.is_paused:
            self.toggle_pause()
            return {"message": "Listening paused.", "completed_steps": []}
        if action == "resume" and self._voice.is_paused:
            self.toggle_pause()
            return {"message": "Listening resumed.", "completed_steps": []}
        if action == "stop":
            self._task_engine.cancel()
            self.interrupt_all()
            active = getattr(self, "_active_task_plan", None)
            if active is None:
                return {"message": "Stopped. No multi-step task was running.", "completed_steps": []}
            done = [f"Step {s.id}: {s.description}" for s in active.steps if s.status == StepStatus.COMPLETED]
            if done:
                msg = f"Stopped task '{active.goal}'. Already completed: " + "; ".join(done)
            else:
                msg = f"Stopped task '{active.goal}'. No steps had completed yet."
            return {"message": msg, "completed_steps": done}
        return {"message": f"Control '{action}' applied.", "completed_steps": []}

    def shutdown(self) -> None:
        self._mobile_server.stop()
        self._proactive.stop()
        self._task_engine.cancel()
        self.interrupt_all()
        self._voice.shutdown()
        self.tray.hide()
        self.chat.close()
        self.orb.close()
        QGuiApplication.quit()
