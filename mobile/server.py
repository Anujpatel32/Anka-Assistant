"""Secure local/tunnel FastAPI + WebSocket companion server for Phone-to-PC and Mobile AI."""
from __future__ import annotations

import asyncio
import hmac
import logging
import socket
import threading
from dataclasses import dataclass
from typing import Any, Callable

from fastapi import Depends, FastAPI, Header, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

logger = logging.getLogger("anka.mobile.server")


def get_local_lan_ip() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"


def build_pairing_url(port: int, token: str, host: str | None = None, remote_url: str = "") -> str:
    base = remote_url.strip().rstrip("/")
    if base:
        if not base.startswith(("http://", "https://")):
            base = f"https://{base}"
        return f"{base}/?token={token}"
    ip = host or get_local_lan_ip()
    return f"http://{ip}:{port}/?token={token}"


@dataclass
class MobileBridge:
    on_command: Callable[[str], None]
    on_control: Callable[[str], None]
    get_status: Callable[[], dict[str, Any]]
    on_mobile_chat: Callable[[str], str] | None = None


class CommandPayload(BaseModel):
    command: str


class ControlPayload(BaseModel):
    action: str  # pause | resume | stop


_COMPANION_HTML = """<!doctype html>
<html>
<head>
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>ANKA Mobile Companion</title>
<style>
  body { font-family: system-ui, sans-serif; background: #121216; color: #f2f2f6; margin: 0; padding: 14px; }
  .card { max-width: 500px; margin: auto; background: #1b1b22; border: 1px solid #4a1c22; border-radius: 14px; padding: 16px; }
  h2 { color: #ff525e; margin: 0 0 10px 0; }
  input, select, button { width: 100%; box-sizing: border-box; padding: 10px; margin: 6px 0; border-radius: 8px; border: 1px solid #353542; background: #24242d; color: #fff; font-size: 15px; }
  button.primary { background: #b8202c; border-color: #d9303e; font-weight: 600; }
  .row { display: flex; gap: 8px; }
  #log { background: #141418; border-radius: 8px; padding: 10px; min-height: 160px; max-height: 280px; overflow-y: auto; font-size: 14px; white-space: pre-wrap; margin: 6px 0; }
  label.chk { display: flex; align-items: center; gap: 8px; font-size: 13px; color: #c8c8d4; margin: 4px 0; }
  label.chk input { width: auto; }
</style>
</head>
<body>
<div class="card">
  <h2>ANKA Mobile</h2>
  <input id="tok" type="password" placeholder="Pairing Token" />
  <button class="primary" onclick="connectWs()">Connect</button>
  <div id="status" style="font-size:13px;color:#aaa;">Status: Disconnected</div>
  <select id="mode">
    <option value="pc">PC Control (Control Windows PC)</option>
    <option value="mobile">Mobile Chat (Talk to ANKA on Phone)</option>
  </select>
  <label class="chk"><input id="tts" type="checkbox" checked /> Speak replies on phone</label>
  <div id="log"></div>
  <input id="cmd" placeholder="Ask ANKA or command your PC..." onkeydown="if(event.key==='Enter')sendCmd()" />
  <div class="row">
    <button class="primary" onclick="sendCmd()">Send</button>
    <button onclick="startVoice()">Mic</button>
    <button onclick="sendCtrl('pause')">Pause</button>
    <button onclick="sendCtrl('stop')">Stop</button>
  </div>
</div>
<script>
let ws = null;
const params = new URLSearchParams(window.location.search);
const urlTok = params.get('token');
if (urlTok) {
  localStorage.setItem('anka_tok', urlTok);
  history.replaceState(null, '', '/');
}
const saved = localStorage.getItem('anka_tok');
if (saved) document.getElementById('tok').value = saved;
function log(m){ const el=document.getElementById('log'); el.textContent += m + '\\n'; el.scrollTop=el.scrollHeight; }
function speakPhone(text){
  if (!document.getElementById('tts').checked || !('speechSynthesis' in window)) return;
  window.speechSynthesis.cancel();
  const u = new SpeechSynthesisUtterance(text.replace(/^ANKA:\\s*/i, ''));
  window.speechSynthesis.speak(u);
}
function connectWs(){
  const t = document.getElementById('tok').value.trim();
  if (!t) return;
  localStorage.setItem('anka_tok', t);
  const proto = location.protocol === 'https:' ? 'wss' : 'ws';
  ws = new WebSocket(`${proto}://${location.host}/ws?token=${encodeURIComponent(t)}`);
  ws.onopen = () => { document.getElementById('status').textContent = 'Status: Connected'; log('[Connected]'); };
  ws.onmessage = (e) => { log(e.data); speakPhone(e.data); };
  ws.onclose = () => { document.getElementById('status').textContent = 'Status: Disconnected'; };
}
function sendCmd(){
  const c = document.getElementById('cmd').value.trim();
  if(!c || !ws) return;
  const m = document.getElementById('mode').value;
  ws.send(JSON.stringify({type: m === 'mobile' ? 'mobile_chat' : 'command', command: c}));
  log('You: ' + c);
  document.getElementById('cmd').value = '';
}
function sendCtrl(act){ if(ws) ws.send(JSON.stringify({type:'control', action:act})); }
function startVoice(){
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SR) { log('[Voice input not supported in this browser]'); return; }
  const r = new SR();
  r.lang = 'en-IN';
  r.onresult = (ev) => { document.getElementById('cmd').value = ev.results[0][0].transcript; sendCmd(); };
  r.start();
}
if (urlTok || saved) connectWs();
</script>
</body>
</html>
"""


def create_mobile_app(bridge: MobileBridge, token_provider: Callable[[], str]) -> FastAPI:
    app = FastAPI(title="ANKA Local Mobile Companion", docs_url=None, redoc_url=None)
    clients: set[WebSocket] = set()
    app.state.ws_clients = clients
    app.state.loop = None

    def _verify_token(authorization: str | None = Header(default=None)) -> None:
        expected = token_provider()
        if not authorization or not authorization.startswith("Bearer "):
            raise HTTPException(status_code=401, detail="Missing bearer token")
        provided = authorization[7:].strip()
        if not hmac.compare_digest(provided, expected):
            raise HTTPException(status_code=403, detail="Invalid pairing token")

    @app.get("/", response_class=HTMLResponse)
    def index() -> str:
        return _COMPANION_HTML

    @app.get("/health")
    def health() -> dict[str, Any]:
        st = bridge.get_status()
        return {"status": "running", "app": "ANKA", "state": st.get("state", "idle")}

    @app.post("/command", dependencies=[Depends(_verify_token)])
    def post_command(payload: CommandPayload) -> dict[str, str]:
        cmd = payload.command.strip()
        if not cmd:
            raise HTTPException(status_code=400, detail="Command cannot be empty")
        bridge.on_command(cmd)
        return {"status": "accepted", "command": cmd}

    @app.post("/chat", dependencies=[Depends(_verify_token)])
    def post_mobile_chat(payload: CommandPayload) -> dict[str, str]:
        cmd = payload.command.strip()
        if not cmd:
            raise HTTPException(status_code=400, detail="Message cannot be empty")
        reply = bridge.on_mobile_chat(cmd) if bridge.on_mobile_chat else "Mobile chat unavailable."
        return {"reply": reply}

    @app.post("/control", dependencies=[Depends(_verify_token)])
    def post_control(payload: ControlPayload) -> dict[str, str]:
        act = payload.action.strip().lower()
        if act not in ("pause", "resume", "stop"):
            raise HTTPException(status_code=400, detail="Invalid control action")
        bridge.on_control(act)
        return {"status": "ok", "action": act}

    @app.websocket("/ws")
    async def websocket_endpoint(ws: WebSocket, token: str = Query(default="")) -> None:
        app.state.loop = asyncio.get_running_loop()
        if not token or not hmac.compare_digest(token, token_provider()):
            await ws.close(code=1008)
            return
        await ws.accept()
        clients.add(ws)
        try:
            while True:
                data = await ws.receive_json()
                mtype = data.get("type")
                if mtype == "command" and data.get("command"):
                    bridge.on_command(str(data["command"]))
                elif mtype == "mobile_chat" and data.get("command"):
                    if bridge.on_mobile_chat:
                        reply = await asyncio.to_thread(bridge.on_mobile_chat, str(data["command"]))
                        await ws.send_text(f"ANKA: {reply}")
                elif mtype == "control" and data.get("action"):
                    bridge.on_control(str(data["action"]))
        except WebSocketDisconnect:
            clients.discard(ws)
        except Exception:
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
    return app


class MobileServerManager:
    """Runs the FastAPI companion server in a background thread."""

    def __init__(self, bridge: MobileBridge, token_provider: Callable[[], str]) -> None:
        self._bridge = bridge
        self._token_provider = token_provider
        self._app = create_mobile_app(bridge, token_provider)
        self._server = None
        self._thread: threading.Thread | None = None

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
        self._server = None

    def broadcast_message(self, text: str) -> None:
        loop = getattr(self._app.state, "loop", None)
        if loop is not None and not loop.is_closed():
            asyncio.run_coroutine_threadsafe(self._app.state.broadcast(text), loop)
