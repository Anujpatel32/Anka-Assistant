"""Configuration management for ANKA."""
from __future__ import annotations

import json
import os
import threading
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
LOGS_DIR = BASE_DIR / "logs"
CONFIG_FILE = DATA_DIR / "config.json"


@dataclass      
class AIConfig:
    provider: str = "nvidia"
    base_url: str = "https://integrate.api.nvidia.com/v1"
    model: str = "nvidia/nemotron-3.5-lightning-30b-a3b"
    temperature: float = 0.6
    max_tokens: int = 4096
    stream: bool = True
    response_length: str = "medium"  # short | medium | detailed
    backup_enabled: bool = False
    backup_provider: str = "groq"
    backup_base_url: str = "https://api.groq.com/openai/v1"
    backup_model: str = "openai/gpt-oss-120b"


@dataclass
class VoiceConfig:
    enabled: bool = True
    listening_mode: str = "push_to_talk"  # push_to_talk | continuous | wake_word
    wake_word: str = "hey anka"
    mic_device_index: int | None = None
    speech_rate: int = 180  # words per minute
    speech_volume: float = 0.9
    barge_in_enabled: bool = True
    barge_in_threshold: float = 0.028
    vad_silence_seconds: float = 1.1
    language: str = "auto"  # auto | en | hi
    speaker_verification_enabled: bool = False


@dataclass
class UIConfig:
    orb_size: int = 84
    orb_x: int | None = None
    orb_y: int | None = None
    always_on_top: bool = True
    start_minimized: bool = False
    start_with_windows: bool = False


@dataclass
class PrivacyConfig:
    context_awareness_enabled: bool = False
    proactive_mode: bool = False
    memory_learning_enabled: bool = True
    quiet_hours_enabled: bool = False
    quiet_hours_start: str = "22:00"
    quiet_hours_end: str = "08:00"
    document_folders: list[str] = field(default_factory=list)


@dataclass
class MobileConfig:
    enabled: bool = False
    bind_lan: bool = False
    port: int = 8765
    remote_url: str = ""  # Optional Tailscale / Cloudflare Tunnel URL for off-Wi-Fi access
    file_transfer_folder: str = ""  # Chosen folder for phone<->PC file transfers; empty disables transfers


@dataclass
class AppConfig:
    user_name: str = "User"
    ai: AIConfig = field(default_factory=AIConfig)
    voice: VoiceConfig = field(default_factory=VoiceConfig)
    ui: UIConfig = field(default_factory=UIConfig)
    privacy: PrivacyConfig = field(default_factory=PrivacyConfig)
    mobile: MobileConfig = field(default_factory=MobileConfig)


class ConfigManager:
    """Thread-safe configuration loader and persister."""

    def __init__(self, config_path: Path = CONFIG_FILE) -> None:
        self._path = config_path
        self._lock = threading.RLock()
        load_dotenv(BASE_DIR / ".env")
        self.config = self._load()

    def _load(self) -> AppConfig:
        cfg = AppConfig()
        if self._path.exists():
            try:
                raw = json.loads(self._path.read_text(encoding="utf-8"))
                cfg.user_name = raw.get("user_name", cfg.user_name)
                if "ai" in raw and isinstance(raw["ai"], dict):
                    cfg.ai = AIConfig(**{k: v for k, v in raw["ai"].items() if hasattr(cfg.ai, k)})
                if "voice" in raw and isinstance(raw["voice"], dict):
                    cfg.voice = VoiceConfig(**{k: v for k, v in raw["voice"].items() if hasattr(cfg.voice, k)})
                if "ui" in raw and isinstance(raw["ui"], dict):
                    cfg.ui = UIConfig(**{k: v for k, v in raw["ui"].items() if hasattr(cfg.ui, k)})
                if "privacy" in raw and isinstance(raw["privacy"], dict):
                    cfg.privacy = PrivacyConfig(**{k: v for k, v in raw["privacy"].items() if hasattr(cfg.privacy, k)})
                if "mobile" in raw and isinstance(raw["mobile"], dict):
                    cfg.mobile = MobileConfig(**{k: v for k, v in raw["mobile"].items() if hasattr(cfg.mobile, k)})
            except Exception:
                pass

        # Environment overrides (non-secret)
        if env_name := os.getenv("ANKA_USER_NAME"):
            cfg.user_name = env_name
        if env_url := os.getenv("NVIDIA_BASE_URL"):
            cfg.ai.base_url = env_url
        if env_model := os.getenv("NVIDIA_MODEL"):
            cfg.ai.model = env_model
        if env_len := os.getenv("ANKA_RESPONSE_LENGTH"):
            cfg.ai.response_length = env_len
        if env_lang := os.getenv("ANKA_LANGUAGE"):
            cfg.voice.language = env_lang

        return cfg

    def save(self) -> None:
        with self._lock:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            data = asdict(self.config)
            self._path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def update(self, section: str, **kwargs: Any) -> None:
        with self._lock:
            if section == "root":
                for k, v in kwargs.items():
                    if hasattr(self.config, k):
                        setattr(self.config, k, v)
            elif hasattr(self.config, section):
                sub = getattr(self.config, section)
                for k, v in kwargs.items():
                    if hasattr(sub, k):
                        setattr(sub, k, v)
            self.save()
