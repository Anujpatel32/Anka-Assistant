# ANKA — Personal AI Desktop Assistant

ANKA is a lightweight, modular personal AI desktop assistant for Windows, designed to run smoothly on basic laptops using cloud inference (NVIDIA NIM API) and a minimal floating Red Orb interface.

## Implemented Features (Phases 1–9)

- **Floating Red Orb UI & Settings (`interface/`)**: Transparent, always-on-top, draggable glowing red orb with 6 animated states (`idle`, `listening`, `thinking`, `speaking`, `executing`, `error`), adaptive 15/30 FPS timer, system tray integration, chat popover, and tabbed Settings with live CPU/RAM resource monitoring.
- **Provider-Independent AI Brain (`ai/`)**: NVIDIA NIM SSE streaming provider, adaptive prompt management (English/Hindi/Hinglish, short/medium/detailed length), conversation context, task planner, and signature-safe tool registry.
- **Advanced Interruptible Voice (`voice/`)**: Push-to-talk, `"Hey ANKA"` wake word, continuous listening, spectral noise reduction, personal voice enrollment & speaker verification, emoji/markdown-free Windows SAPI5 TTS, and adaptive barge-in interruption.
- **Windows PC & Browser Control (`automation/`)**: App launching (via `%PATH%` and Windows App Paths), Chrome profile selection, window & multi-tab control, mouse scroll/click, UIA element clicking (with fuzzy matching), file management, risk-gated PowerShell, and URL/file downloads.
- **Context Awareness (`context/`)**: Opt-in active window tracking, IDE/Browser/Email/Terminal adapters, and on-demand UIA + built-in Windows WinRT OCR.
- **SQLite Personal Memory (`memory/`)**: Local 9-category memory store (`data/anka_memory.db`) with search, export, clear, and Settings viewer.
- **Integrations (`integrations/`)**: Official Gmail OAuth 2.0 (morning/today search, urgency detection, MIME body reading, disconnect/revoke), WhatsApp prepare-then-confirm messaging, Facebook/Messenger, and live web research with source links.
- **Autonomous Tasks & Proactive Intelligence (`tasks/`, `agents/`)**: Multi-step `TaskEngine` with retries, cancellation, and SQLite history; to-dos, reminders, folder organizer, PDF/document reader; and quiet-hours-aware `ProactiveAgent`.
- **Phone-to-PC & Mobile Companion (`mobile/`)**: Authenticated FastAPI + WebSocket server with QR code pairing, dual **PC Control** / **Mobile Chat** modes, and optional Tunnel URL support.

## Quick Start

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python main.py
```

## Packaging as a Windows `.exe` (PyInstaller)

```powershell
.\build_exe.ps1
```

## Running Tests

```powershell
.\.venv\Scripts\pytest.exe -v
```

## License

This project is licensed under the [MIT License](LICENSE) — Copyright (c) 2026 Anuj Patel.
