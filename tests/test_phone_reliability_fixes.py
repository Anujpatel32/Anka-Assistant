"""Failing-first regression tests for phone Stop, busy/timeout, filename encoding, single TaskPlan, and Qt thread safety."""
from __future__ import annotations

import base64
import threading
import time
from pathlib import Path
from urllib.parse import quote

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient
from PySide6.QtWidgets import QApplication

from ai.planner import PlanStep, TaskPlan
from config.settings import ConfigManager
from core.controller import AnkaController
from mobile.file_transfer import FileTransferManager
from mobile.pairing import DevicePairingManager
from mobile.server import MobileBridge, create_mobile_app


def _make_controller(tmp_path: Path) -> AnkaController:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    cm = ConfigManager(config_path=tmp_path / "config.json")
    cm.config.mobile.enabled = False
    cm.config.voice.enabled = False
    cm.config.privacy.proactive_mode = False
    ctrl = AnkaController(cm, start_minimized=True)
    return ctrl


def test_stop_cancels_phone_ai_and_blocks_pending_tool_and_plan_step(tmp_path: Path) -> None:
    ctrl = _make_controller(tmp_path)
    try:
        started = threading.Event()
        proceed = threading.Event()
        cancel_called = threading.Event()
        tool_ran = threading.Event()

        ctrl._tools._tools["list_tasks"].handler = lambda **kw: (tool_ran.set(), "ok")[1]

        def fake_cancel() -> None:
            cancel_called.set()
            proceed.set()

        def fake_generate_stream(**kwargs) -> str:
            started.set()
            proceed.wait(timeout=2.0)
            return '[[TOOL_CALL]]{"tool": "list_tasks", "args": {}}[[/TOOL_CALL]]'

        ctrl._phone_control_generator.cancel_current = fake_cancel
        ctrl._phone_control_generator.generate_stream = fake_generate_stream

        result_holder: dict[str, str] = {}
        t = threading.Thread(
            target=lambda: result_holder.setdefault("res", ctrl.execute_mobile_command("check tasks", timeout_seconds=2.0)),
            daemon=True,
        )
        t.start()
        assert started.wait(timeout=2.0)

        ctrl._on_mobile_control("stop")
        t.join(timeout=3.0)

        assert cancel_called.is_set(), "Stop did not cancel phone AI generator"
        assert not tool_ran.is_set(), "Tool ran even though Stop was pressed"

        # Also verify a pending TaskPlan step is blocked if its cancel_event was set by Stop
        step_ran = threading.Event()
        ctrl._tools._tools["list_reminders"].handler = lambda **kw: (step_ran.set(), "ok")[1]
        plan = TaskPlan(goal="Blocked plan", steps=[PlanStep(id=1, description="Step 1", tool_name="list_reminders")])
        done = threading.Event()
        plan_res: dict[str, str] = {}
        plan_cancel = threading.Event()
        plan_cancel.set()
        ctrl.run_task_plan(
            plan,
            step_args=[{}],
            origin="approved_phone",
            on_complete=lambda m: (plan_res.setdefault("msg", m), done.set()),
            cancel_event=plan_cancel,
        )
        assert done.wait(timeout=2.0)
        assert not step_ran.is_set(), "Plan step ran despite prior Stop"
    finally:
        ctrl.shutdown()


def test_timeout_keeps_pc_busy_and_allows_fetching_final_result(tmp_path: Path) -> None:
    ctrl = _make_controller(tmp_path)
    try:
        release_worker = threading.Event()

        def slow_generate(**kwargs) -> str:
            release_worker.wait(timeout=2.0)
            return "Final slow answer"

        ctrl._phone_control_generator.generate_stream = slow_generate

        res1 = ctrl.execute_mobile_command("run slow query", timeout_seconds=0.05)
        assert "timed out" in res1.lower()

        # Worker is still running -> second phone command must be rejected as busy
        res2 = ctrl.execute_mobile_command("second command", timeout_seconds=0.2)
        assert "busy" in res2.lower(), f"Expected busy after timeout, got: {res2!r}"

        # Release worker and fetch final result via MobileBridge / controller
        release_worker.set()
        deadline = time.monotonic() + 2.0
        fetched = None
        while time.monotonic() < deadline:
            fetched = ctrl.get_phone_command_result()
            if fetched and fetched.get("status") == "done":
                break
            time.sleep(0.02)
        assert fetched is not None and fetched["status"] == "done"
        assert "Final slow answer" in fetched["result"]
    finally:
        ctrl.shutdown()


def test_download_hindi_and_quoted_filenames(tmp_path: Path) -> None:
    folder = tmp_path / "shared"
    folder.mkdir()
    pairing = DevicePairingManager(db_path=tmp_path / "pair.db")
    ft = FileTransferManager(lambda: str(folder))
    app = create_mobile_app(
        MobileBridge(on_command=lambda c: "ok", on_control=lambda a: None, get_status=lambda: {"state": "idle"}, file_transfer=ft),
        pairing_manager=pairing,
    )
    client = TestClient(app)

    priv = ec.generate_private_key(ec.SECP256R1())
    pub_b64 = base64.b64encode(
        priv.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    ).decode("ascii")
    code = pairing.create_pairing_code()
    dev_id = client.post("/pair/request", json={"code": code, "device_name": "Pixel", "public_key_b64": pub_b64}).json()["device_id"]
    pairing.approve_device(dev_id)
    nonce = client.post("/auth/challenge", json={"device_id": dev_id}).json()["nonce"]
    sig = base64.b64encode(priv.sign(f"{nonce}:{dev_id}".encode("utf-8"), ec.ECDSA(hashes.SHA256()))).decode("ascii")
    tok = client.post("/auth/session", json={"device_id": dev_id, "nonce": nonce, "signature_b64": sig}).json()["session_token"]
    headers = {"Authorization": f"Bearer {tok}", "X-Device-Id": dev_id}

    for fname, payload in [("रिपोर्ट.pdf", b"hindi-pdf"), ("my 'quoted' note.txt", b"quoted-txt")]:
        up = client.post(f"/files/upload?name={quote(fname)}", content=payload, headers=headers)
        assert up.status_code == 200
        dn = client.get(f"/files/download?name={quote(fname)}", headers=headers)
        assert dn.status_code == 200
        assert dn.content == payload
        cd = dn.headers.get("content-disposition", "")
        assert "filename*=UTF-8''" in cd
        assert quote(fname, safe="") in cd

    # Also verify double-quoted filename encoding in Content-Disposition (valid on POSIX, rejected by Windows NTFS)
    dq_name = 'my "quoted" note.txt'
    orig_read = ft.read_download_file
    ft.read_download_file = lambda _n: (dq_name, b"double-quoted")
    try:
        dn_dq = client.get(f"/files/download?name={quote(dq_name)}", headers=headers)
        assert dn_dq.status_code == 200
        assert dn_dq.content == b"double-quoted"
        cd_dq = dn_dq.headers.get("content-disposition", "")
        assert "filename*=UTF-8''" in cd_dq
        assert quote(dq_name, safe="") in cd_dq
        assert 'filename="my _quoted_ note.txt"' in cd_dq
    finally:
        ft.read_download_file = orig_read


def test_only_one_task_plan_at_a_time_and_stays_busy_until_finished(tmp_path: Path) -> None:
    ctrl = _make_controller(tmp_path)
    try:
        step_started = threading.Event()
        release_step = threading.Event()

        def blocking_step(**kwargs) -> str:
            step_started.set()
            release_step.wait(timeout=2.0)
            return "step done"

        ctrl._tools._tools["list_tasks"].handler = blocking_step

        # Trigger local TaskPlan through handle_user_message so _pc_busy is also verified
        ctrl._generator.generate_stream = lambda **kw: '[[TASK_PLAN]]{"goal": "PC Plan", "steps": [{"description": "Wait", "tool": "list_tasks", "args": {}}]}[[/TASK_PLAN]]'
        ctrl.handle_user_message("run plan", origin="local")
        assert step_started.wait(timeout=2.0)
        assert ctrl._pc_busy.is_set(), "_pc_busy cleared before TaskPlan finished"

        # Phone TaskPlan must be rejected while PC TaskPlan is still running
        phone_done = threading.Event()
        phone_msg: dict[str, str] = {}
        phone_plan = TaskPlan(goal="Phone Plan", steps=[PlanStep(id=1, description="Step", tool_name="list_reminders")])
        ctrl.run_task_plan(
            phone_plan,
            step_args=[{}],
            origin="approved_phone",
            on_complete=lambda m: (phone_msg.setdefault("text", m), phone_done.set()),
        )
        assert phone_done.wait(timeout=1.5)
        assert "already running" in phone_msg["text"].lower() or "busy" in phone_msg["text"].lower()

        release_step.set()
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline and ctrl._pc_busy.is_set():
            time.sleep(0.02)
        assert not ctrl._pc_busy.is_set()
    finally:
        ctrl.shutdown()


def test_mobile_pause_resume_stop_run_ui_updates_on_qt_main_thread(tmp_path: Path) -> None:
    ctrl = _make_controller(tmp_path)
    try:
        main_tid = QApplication.instance().thread()
        ui_threads: list[object] = []

        orig_orb_paused = ctrl.orb.set_paused
        orig_tray_paused = ctrl.tray.set_paused

        def track_orb_paused(p: bool) -> None:
            ui_threads.append(("orb.set_paused", threading.current_thread(), QApplication.instance().thread()))
            orig_orb_paused(p)

        def track_tray_paused(p: bool) -> None:
            ui_threads.append(("tray.set_paused", threading.current_thread(), QApplication.instance().thread()))
            orig_tray_paused(p)

        ctrl.orb.set_paused = track_orb_paused
        ctrl.tray.set_paused = track_tray_paused

        # Call pause, resume, stop from a background thread (like FastAPI/uvicorn)
        def bg() -> None:
            ctrl._on_mobile_control("pause")
            ctrl._on_mobile_control("resume")
            ctrl._on_mobile_control("stop")

        t = threading.Thread(target=bg, daemon=True)
        t.start()
        t.join(timeout=2.0)

        QApplication.processEvents()
        assert ui_threads, "Expected UI updates for pause/resume"
        # Every UI update must have been queued to Qt main thread (not executed on bg thread)
        for name, ran_py_thread, qt_main in ui_threads:
            assert ran_py_thread is threading.main_thread(), f"{name} ran on background thread {ran_py_thread}"
    finally:
        ctrl.shutdown()
