"""Application-specific context adapters (VS Code, Browser, Email, Terminal)."""
from __future__ import annotations

from dataclasses import dataclass

from context.active_window import ActiveWindowInfo


@dataclass(frozen=True)
class AppContext:
    category: str  # "ide" | "browser" | "email" | "terminal" | "general"
    app_name: str
    summary: str
    window_title: str


def adapt_window_context(info: ActiveWindowInfo) -> AppContext:
    """Interpret the active window into structured task context."""
    proc = info.process_name.lower()
    title = info.title

    # IDE / Programming
    if proc in ("code.exe", "cursor.exe", "pycharm64.exe", "devenv.exe"):
        parts = [p.strip() for p in title.split(" - ") if p.strip()]
        file_part = parts[0] if parts else title
        proj_part = parts[1] if len(parts) >= 2 else ""
        summary = f"User is coding in {info.process_name} (file: {file_part}"
        if proj_part:
            summary += f", project: {proj_part}"
        summary += ")."
        return AppContext(category="ide", app_name=info.process_name, summary=summary, window_title=title)

    # Email clients or webmail
    if proc in ("olk.exe", "outlook.exe", "thunderbird.exe") or any(
        kw in title.lower() for kw in ("gmail", "outlook", "inbox -", "mail -")
    ):
        return AppContext(
            category="email",
            app_name=info.process_name,
            summary=f"User is viewing email in {info.process_name}: '{title}'.",
            window_title=title,
        )

    # Browsers
    if proc in ("chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe"):
        return AppContext(
            category="browser",
            app_name=info.process_name,
            summary=f"User is browsing in {info.process_name}: '{title}'.",
            window_title=title,
        )

    # Terminals
    if proc in ("windowsterminal.exe", "powershell.exe", "cmd.exe", "pwsh.exe"):
        return AppContext(
            category="terminal",
            app_name=info.process_name,
            summary=f"User is working in terminal ({info.process_name}): '{title}'.",
            window_title=title,
        )

    return AppContext(
        category="general",
        app_name=info.process_name or "Unknown",
        summary=f"Active application: {info.process_name or 'Unknown'} — '{title}'.",
        window_title=title,
    )
