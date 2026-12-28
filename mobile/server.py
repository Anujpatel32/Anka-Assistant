"""Secure FastAPI + WebSocket companion server with approved-device Keystore pairing."""
from __future__ import annotations

import asyncio
from collections import deque
from datetime import datetime
import logging
import threading
from dataclasses import dataclass
from typing import Any, Callable
from urllib.parse import quote

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response, WebSocket, WebSocketDisconnect
from pydantic import BaseModel

from core.resources import get_pc_status_details
from mobile.file_transfer import MAX_FILE_BYTES, FileTransferManager
from mobile.pairing import DevicePairingManager

logger = logging.getLogger("anka.mobile.server")

ALLOWLISTED_CONTROLS = ("pause", "resume", "stop")


@dataclass
class MobileBridge:
    on_command: Callable[[str], str | None]
    on_control: Callable[[str], Any]
    get_status: Callable[[], dict[str, Any]]
    on_mobile_chat: Callable[[str], str] | None = None
    on_list_tasks: Callable[[], str] | None = None
    on_list_reminders: Callable[[], str] | None = None
    on_add_task: Callable[[str, str], str] | None = None
    on_complete_task: Callable[[int], str] | None = None
    on_add_reminder: Callable[[str, str], str] | None = None
    on_action_history: Callable[[int], list[dict[str, Any]]] | None = None
    on_command_result: Callable[[str | None], dict[str, Any] | None] | None = None
    file_transfer: FileTransferManager | None = None


class CommandPayload(BaseModel):
    command: str


class TaskAddPayload(BaseModel):
    title: str
    priority: str = "normal"


class TaskCompletePayload(BaseModel):
    todo_id: int


class ReminderAddPayload(BaseModel):
    message: str
    due_at: str


class ControlPayload(BaseModel):
    action: str  # pause | resume | stop


class PairRequestPayload(BaseModel):
    code: str
    device_name: str
    public_key_b64: str


class ChallengeRequestPayload(BaseModel):
    device_id: str


class SessionExchangePayload(BaseModel):
    device_id: str
    nonce: str
    signature_b64: str


def create_mobile_app(
    bridge: MobileBridge,
    pairing_manager: DevicePairingManager | None = None,
) -> FastAPI:
    pairing = pairing_manager or DevicePairingManager()
    app = FastAPI(title="ANKA Approved-Device Mobile Server", docs_url=None, redoc_url=None)
    clients: set[WebSocket] = set()
    alert_backlog: deque[dict[str, Any]] = deque(maxlen=50)
    alert_seq = {"n": 0}
    app.state.ws_clients = clients
    app.state.alert_backlog = alert_backlog
    app.state.pairing = pairing
    app.state.loop = None

    def _record_alert(text: str) -> dict[str, Any]:
        alert_seq["n"] += 1
        entry = {
            "id": alert_seq["n"],
            "timestamp": datetime.now().isoformat(timespec="seconds"),
            "message": text,
        }
        alert_backlog.append(entry)
        return entry

    app.state.record_alert = _record_alert

    def _verify_session(
        authorization: str | None = Header(default=None),
        x_device_id: str | None = Header(default=None),
    ) -> str:
        if not authorization or not authorization.startswith("Bearer "):
            raise HTTPException(status_code=401, detail="Missing bearer session token")
        if not x_device_id or not x_device_id.strip():
            raise HTTPException(status_code=401, detail="Missing X-Device-Id header")
        tok = authorization[7:].strip()
        dev = pairing.verify_session(tok, claimed_device_id=x_device_id)
        if dev is None:
            raise HTTPException(status_code=403, detail="Invalid, expired, or removed device session")
        return dev.device_id

    @app.post("/pair/request")
    def pair_request(payload: PairRequestPayload) -> dict[str, Any]:
        try:
            dev = pairing.submit_pair_request(
                code=payload.code,
                device_name=payload.device_name,
                public_key_b64=payload.public_key_b64,
            )
            return {
                "device_id": dev.device_id,
                "device_name": dev.device_name,
                "verification_code": dev.verification_code,
                "approved": dev.approved,
            }
        except PermissionError as exc:
            msg = str(exc)
            status = 409 if "already paired" in msg.lower() else 403
            raise HTTPException(status_code=status, detail=msg)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @app.get("/pair/status")
    def pair_status(device_id: str = Query(...)) -> dict[str, Any]:
        dev = pairing.get_device()
        if dev is None or dev.device_id != device_id.strip():
            raise HTTPException(status_code=404, detail="Device not found or removed")
        return {
            "device_id": dev.device_id,
            "approved": dev.approved,
            "verification_code": dev.verification_code,
        }

    @app.post("/auth/challenge")
    def auth_challenge(payload: ChallengeRequestPayload) -> dict[str, str]:
        try:
            nonce = pairing.issue_challenge(payload.device_id)
            return {"nonce": nonce}
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc))

    @app.post("/auth/session")
    def auth_session(payload: SessionExchangePayload) -> dict[str, Any]:
        try:
            token, expires_in = pairing.exchange_challenge_for_session(
                device_id=payload.device_id,
                nonce=payload.nonce,
                signature_b64=payload.signature_b64,
            )
            return {"session_token": token, "expires_in": expires_in}
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc))

    @app.post("/pair/unpair", dependencies=[Depends(_verify_session)])
    async def pair_unpair() -> dict[str, str]:
        pairing.remove_device()
        await _disconnect_all()
        return {"status": "removed"}

    @app.get("/system_status", dependencies=[Depends(_verify_session)])
    def system_status() -> dict[str, Any]:
        st = bridge.get_status()
        dev = pairing.get_device()
        details = get_pc_status_details()
        return {
            "status": "running",
            "app": "ANKA",
            "state": st.get("state", "idle"),
            "task_running": bool(st.get("task_running", False)),
            "active_task_goal": str(st.get("active_task_goal", "")),
            "device_name": dev.device_name if dev else "",
            "allowlisted_controls": list(ALLOWLISTED_CONTROLS),
            **details,
        }

    @app.get("/alerts", dependencies=[Depends(_verify_session)])
    def get_missed_alerts(since_id: int = Query(default=0, ge=0)) -> dict[str, Any]:
        missed = [a for a in list(alert_backlog) if int(a["id"]) > since_id]
        return {"alerts": missed, "latest_id": alert_seq["n"]}

    @app.get("/action_history", dependencies=[Depends(_verify_session)])
    def get_action_history(limit: int = Query(default=30, ge=1, le=100)) -> dict[str, Any]:
        entries = bridge.on_action_history(limit) if bridge.on_action_history else []
        return {"entries": entries}

    @app.get("/files/list", dependencies=[Depends(_verify_session)])
    def get_files_list() -> dict[str, Any]:
        if bridge.file_transfer is None or not bridge.file_transfer.is_enabled():
            return {
                "enabled": False,
                "files": [],
                "max_bytes": MAX_FILE_BYTES,
                "message": "File transfer is disabled until you choose a folder on the PC.",
            }
        return {
            "enabled": True,
            "files": bridge.file_transfer.list_files(),
            "max_bytes": MAX_FILE_BYTES,
        }

    @app.post("/files/upload", dependencies=[Depends(_verify_session)])
    async def post_files_upload(request: Request, name: str = Query(..., min_length=1)) -> dict[str, Any]:
        if bridge.file_transfer is None or not bridge.file_transfer.is_enabled():
            raise HTTPException(
                status_code=403,
                detail="File transfer is disabled until you choose a folder on the PC.",
            )
        cl = request.headers.get("content-length")
        if cl and cl.isdigit() and int(cl) > MAX_FILE_BYTES:
            raise HTTPException(status_code=413, detail="File exceeds the 100 MB limit.")
        data = await request.body()
        if len(data) > MAX_FILE_BYTES:
            raise HTTPException(status_code=413, detail="File exceeds the 100 MB limit.")
        try:
            saved = bridge.file_transfer.save_uploaded_file(name, data)
            return {"status": "ok", "file": saved}
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc))
        except FileExistsError as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @app.get("/files/download", dependencies=[Depends(_verify_session)])
    def get_files_download(name: str = Query(..., min_length=1)) -> Response:
        if bridge.file_transfer is None or not bridge.file_transfer.is_enabled():
            raise HTTPException(
                status_code=403,
                detail="File transfer is disabled until you choose a folder on the PC.",
            )
        try:
            safe_name, data = bridge.file_transfer.read_download_file(name)
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc))
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc))
        except ValueError as exc:
            msg = str(exc)
            code = 413 if "exceeds the" in msg else 400
            raise HTTPException(status_code=code, detail=msg)
        ascii_fallback = (
            safe_name.encode("ascii", "ignore")
            .decode("ascii")
            .replace("\\", "_")
            .replace('"', "_")
            .replace("\r", "")
            .replace("\n", "")
            .strip()
            or "download"
        )
        encoded_utf8 = quote(safe_name, safe="")
        return Response(
            content=data,
            media_type="application/octet-stream",
            headers={
                "Content-Disposition": f'attachment; filename="{ascii_fallback}"; filename*=UTF-8\'\'{encoded_utf8}'
            },
        )

    @app.get("/tasks", dependencies=[Depends(_verify_session)])
    def get_tasks() -> dict[str, str]:
        out = bridge.on_list_tasks() if bridge.on_list_tasks else "Tasks unavailable."
        return {"tasks": out}

    @app.get("/reminders", dependencies=[Depends(_verify_session)])
    def get_reminders() -> dict[str, str]:
        out = bridge.on_list_reminders() if bridge.on_list_reminders else "Reminders unavailable."
        return {"reminders": out}

    @app.post("/tasks/add", dependencies=[Depends(_verify_session)])
    def post_add_task(payload: TaskAddPayload) -> dict[str, str]:
        if bridge.on_add_task is None:
            raise HTTPException(status_code=501, detail="Task tool unavailable")
        try:
            out = bridge.on_add_task(payload.title, payload.priority)
            return {"result": out}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @app.post("/tasks/complete", dependencies=[Depends(_verify_session)])
    def post_complete_task(payload: TaskCompletePayload) -> dict[str, str]:
        if bridge.on_complete_task is None:
            raise HTTPException(status_code=501, detail="Task tool unavailable")
        try:
            out = bridge.on_complete_task(payload.todo_id)
            return {"result": out}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @app.post("/reminders/add", dependencies=[Depends(_verify_session)])
    def post_add_reminder(payload: ReminderAddPayload) -> dict[str, str]:
        if bridge.on_add_reminder is None:
            raise HTTPException(status_code=501, detail="Reminder tool unavailable")
        try:
            out = bridge.on_add_reminder(payload.message, payload.due_at)
            return {"result": out}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @app.post("/command", dependencies=[Depends(_verify_session)])
    def post_command(payload: CommandPayload) -> dict[str, str]:
        cmd = payload.command.strip()
        if not cmd:
            raise HTTPException(status_code=400, detail="Command cannot be empty")
        result = bridge.on_command(cmd)
        text = str(result or "").strip() or "Command completed."
        return {"status": "ok", "command": cmd, "result": text}

    @app.get("/command/result", dependencies=[Depends(_verify_session)])
    def get_command_result(command_id: str | None = Query(default=None)) -> dict[str, Any]:
        if bridge.on_command_result is None:
            raise HTTPException(status_code=501, detail="Command result lookup unavailable")
        item = bridge.on_command_result(command_id)
        if item is None:
            raise HTTPException(status_code=404, detail="Command not found")
        return item

    @app.post("/chat", dependencies=[Depends(_verify_session)])
    def post_mobile_chat(payload: CommandPayload) -> dict[str, str]:
        cmd = payload.command.strip()
        if not cmd:
            raise HTTPException(status_code=400, detail="Message cannot be empty")
        reply = bridge.on_mobile_chat(cmd) if bridge.on_mobile_chat else "Mobile chat unavailable."
        return {"reply": reply}

    @app.post("/control", dependencies=[Depends(_verify_session)])
    def post_control(payload: ControlPayload) -> dict[str, Any]:
        act = payload.action.strip().lower()
        if act not in ALLOWLISTED_CONTROLS:
            raise HTTPException(status_code=400, detail="Control action not in server allowlist")
        res = bridge.on_control(act)
        if isinstance(res, dict):
            return {
                "status": "ok",
                "action": act,
                "message": str(res.get("message", f"Control '{act}' sent.")),
                "completed_steps": list(res.get("completed_steps") or []),
            }
        return {"status": "ok", "action": act, "message": str(res or f"Control '{act}' sent."), "completed_steps": []}

    @app.websocket("/ws")
    async def websocket_endpoint(
        ws: WebSocket,
        token: str = Query(default=""),
        device_id: str = Query(default=""),
        since_id: int | None = Query(default=None),
    ) -> None:
        app.state.loop = asyncio.get_running_loop()
        if pairing.verify_session(token, claimed_device_id=device_id) is None:
            await ws.close(code=1008)
            return
        await ws.accept()
        clients.add(ws)
        if since_id is not None:
            for item in list(alert_backlog):
                if int(item["id"]) > since_id:
                    await ws.send_json({"type": "alert", **item})
        try:
            while True:
                if pairing.verify_session(token, claimed_device_id=device_id) is None:
                    await ws.close(code=1008)
                    break
                data = await ws.receive_json()
                mtype = data.get("type")
                if mtype == "command" and data.get("command"):
                    bridge.on_command(str(data["command"]))
                elif mtype == "mobile_chat" and data.get("command"):
                    if bridge.on_mobile_chat:
                        reply = await asyncio.to_thread(bridge.on_mobile_chat, str(data["command"]))
                        await ws.send_text(f"ANKA: {reply}")
                elif mtype == "control" and data.get("action"):
                    act = str(data["action"]).strip().lower()
                    if act in ALLOWLISTED_CONTROLS:
                        bridge.on_control(act)
                    else:
                        await ws.send_text("ANKA: Control action not in server allowlist.")
        except WebSocketDisconnect:
            clients.discard(ws)
        except Exception:
            clients.discard(ws)

    async def _disconnect_all() -> None:
        for ws in list(clients):
            try:
                await ws.close(code=1008)
            except Exception:
                pass
            clients.discard(ws)

    async def _broadcast(text: str) -> None:
        dead = []
        for ws in list(clients):
            try:
                await ws.send_text(text)
            except Exception:
                dead.append(ws)
        for ws in dead:
            clients.discard(ws)

    app.state.broadcast = _broadcast
    app.state.disconnect_all = _disconnect_all
    return app


class MobileServerManager:
    """Runs the FastAPI companion server in a background thread."""

    def __init__(
        self,
        bridge: MobileBridge,
        pairing_manager: DevicePairingManager | None = None,
    ) -> None:
        self._bridge = bridge
        self._pairing = pairing_manager or DevicePairingManager()
        self._app = create_mobile_app(bridge, pairing_manager=self._pairing)
        self._server = None
        self._thread: threading.Thread | None = None

    @property
    def pairing(self) -> DevicePairingManager:
        return self._pairing

    def start(self, host: str = "127.0.0.1", port: int = 8765) -> None:
        if self._thread and self._thread.is_alive():
            return
        import uvicorn

        config = uvicorn.Config(self._app, host=host, port=port, log_level="warning")
        self._server = uvicorn.Server(config)
        self._thread = threading.Thread(target=self._server.run, name="ANKA-Mobile", daemon=True)
        self._thread.start()
        logger.info("Mobile companion server started on http://%s:%d", host, port)

    def stop(self) -> None:
        if self._server is not None:
            self._server.should_exit = True
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=3.0)
        self._server = None
        self._thread = None

    def broadcast_message(self, text: str) -> None:
        self._app.state.record_alert(text)
        loop = getattr(self._app.state, "loop", None)
        if loop is not None and not loop.is_closed():
            asyncio.run_coroutine_threadsafe(self._app.state.broadcast(text), loop)

    def remove_device(self) -> bool:
        ok = self._pairing.remove_device()
        loop = getattr(self._app.state, "loop", None)
        if loop is not None and not loop.is_closed():
            asyncio.run_coroutine_threadsafe(self._app.state.disconnect_all(), loop)
        return ok
