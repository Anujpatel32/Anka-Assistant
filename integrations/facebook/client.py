"""Facebook and Messenger integration (supported browser/official routes)."""
from __future__ import annotations

import webbrowser


def open_facebook() -> str:
    webbrowser.open("https://www.facebook.com")
    return "Opening Facebook."


def open_messenger(conversation_id: str = "") -> str:
    cid = conversation_id.strip()
    url = f"https://www.messenger.com/t/{cid}" if cid else "https://www.messenger.com"
    webbrowser.open(url)
    return "Opening Messenger."


def draft_messenger_reply(recipient: str, message: str) -> str:
    """Prepare a Messenger reply draft for user review."""
    return f"Messenger Draft\nTo: {recipient}\nMessage: {message}"


def send_messenger_message(recipient: str, message: str) -> str:
    """Open Messenger for an approved reply (respects platform auth restrictions)."""
    webbrowser.open("https://www.messenger.com")
    return (
        f"Opened Messenger for approved reply to {recipient}. "
        "Note: Meta restricts automated message sending on personal accounts; confirm and send in the open thread."
    )
