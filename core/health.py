"""On-demand health check diagnostics for ANKA subsystems."""
from __future__ import annotations

from dataclasses import dataclass

from ai.provider import GroqProvider, NvidiaProvider
from config.settings import ConfigManager
from integrations.gmail import has_oauth_client_file, is_gmail_configured
from security.credentials import CredentialStore


@dataclass(frozen=True)
class HealthItem:
    name: str
    ok: bool
    status: str
    detail: str


@dataclass(frozen=True)
class HealthReport:
    microphone: HealthItem
    ai_provider: HealthItem
    gmail: HealthItem
    phone_link: HealthItem


def check_microphone(config_manager: ConfigManager) -> HealthItem:
    """Check whether an audio input device is available without opening a stream."""
    cfg = config_manager.config.voice
    try:
        import sounddevice as sd

        devices = list(sd.query_devices())
    except Exception as exc:
        return HealthItem("Microphone", False, "Unavailable", f"Audio backend error: {exc}")

    input_indices = [idx for idx, d in enumerate(devices) if d.get("max_input_channels", 0) > 0]
    if not input_indices:
        return HealthItem("Microphone", False, "Not found", "No input microphone detected.")

    if cfg.mic_device_index is not None:
        if cfg.mic_device_index not in input_indices:
            return HealthItem(
                "Microphone",
                False,
                "Device missing",
                f"Configured device index {cfg.mic_device_index} is unavailable.",
            )
        name = str(devices[cfg.mic_device_index].get("name", f"Device {cfg.mic_device_index}"))
        return HealthItem("Microphone", True, "Ready", f"Selected: {name}")

    return HealthItem("Microphone", True, "Ready", f"{len(input_indices)} input device(s) available")


def check_ai_provider(config_manager: ConfigManager, probe_network: bool = False) -> HealthItem:
    """Check primary (and optional backup) AI provider configuration and optional connectivity."""
    cfg = config_manager.config.ai
    api_key = CredentialStore.get_nvidia_api_key()
    if not api_key:
        return HealthItem("AI Provider", False, "Key missing", "NVIDIA API key is not configured.")

    backup_note = ""
    if cfg.backup_enabled:
        has_backup = bool(CredentialStore.get_groq_api_key())
        backup_note = " | Backup: Groq ready" if has_backup else " | Backup: Groq key missing"

    if not probe_network:
        return HealthItem("AI Provider", True, "Configured", f"Model: {cfg.model}{backup_note}")

    ok, msg = NvidiaProvider(api_key, base_url=cfg.base_url, model=cfg.model, timeout=6.0).test_connection()
    if ok:
        return HealthItem("AI Provider", True, "Connected", f"{cfg.model}{backup_note}")

    if cfg.backup_enabled:
        bkey = CredentialStore.get_groq_api_key()
        if bkey:
            bok, bmsg = GroqProvider(bkey, base_url=cfg.backup_base_url, model=cfg.backup_model, timeout=6.0).test_connection()
            if bok:
                return HealthItem("AI Provider", True, "Backup connected", f"Primary failed; Groq ready ({cfg.backup_model})")
            return HealthItem("AI Provider", False, "Unreachable", f"Primary: {msg} | Backup: {bmsg}")

    return HealthItem("AI Provider", False, "Unreachable", msg)


def check_gmail() -> HealthItem:
    """Check Gmail OAuth credential and token readiness without exposing tokens."""
    if is_gmail_configured():
        return HealthItem("Gmail", True, "Connected", "Authorized token is present.")
    if has_oauth_client_file():
        return HealthItem("Gmail", False, "Not signed in", "OAuth client JSON found; sign in via Integrations.")
    return HealthItem("Gmail", False, "Not configured", "Missing data/gmail_credentials.json.")


def check_phone_link(config_manager: ConfigManager, probe_local: bool = False) -> HealthItem:
    """Check mobile companion server settings and optional local health endpoint."""
    m = config_manager.config.mobile
    if not m.enabled:
        return HealthItem("Phone Link", False, "Disabled", "Enable Mobile Companion in Integrations.")

    mode = "LAN" if m.bind_lan else "Localhost only"
    if not probe_local:
        return HealthItem("Phone Link", True, "Enabled", f"Port {m.port} ({mode})")

    try:
        import httpx

        resp = httpx.get(f"http://127.0.0.1:{m.port}/health", timeout=1.5)
        if resp.status_code == 200:
            return HealthItem("Phone Link", True, "Running", f"Listening on port {m.port} ({mode})")
        return HealthItem("Phone Link", False, f"HTTP {resp.status_code}", f"Port {m.port} returned unexpected status.")
    except Exception:
        return HealthItem("Phone Link", False, "Not listening", f"Enabled on port {m.port}, but server is not responding.")


def run_health_check(
    config_manager: ConfigManager,
    probe_network: bool = False,
    probe_local: bool = False,
) -> HealthReport:
    """Run all subsystem health checks on demand."""
    return HealthReport(
        microphone=check_microphone(config_manager),
        ai_provider=check_ai_provider(config_manager, probe_network=probe_network),
        gmail=check_gmail(),
        phone_link=check_phone_link(config_manager, probe_local=probe_local),
    )
