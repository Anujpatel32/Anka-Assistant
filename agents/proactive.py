"""Proactive intelligence monitor respecting user settings and quiet hours."""
from __future__ import annotations

import logging
import threading
import time
from datetime import datetime
from typing import Callable

from config.settings import ConfigManager
from core.alerts import PhoneAlertMonitor
from tasks.productivity import ProductivityStore

logger = logging.getLogger("anka.agents.proactive")


def is_within_quiet_hours(now_hhmm: str, start_hhmm: str, end_hhmm: str) -> bool:
    """Check if now_hhmm (HH:MM) falls inside [start_hhmm, end_hhmm], handling midnight wrap."""
    if start_hhmm <= end_hhmm:
        return start_hhmm <= now_hhmm < end_hhmm
    return now_hhmm >= start_hhmm or now_hhmm < end_hhmm


class ProactiveAgent:
    """Periodically checks due reminders and unfinished tasks when proactive_mode is enabled."""

    def __init__(
        self,
        config_manager: ConfigManager,
        productivity_store: ProductivityStore,
        on_notify: Callable[[str], None],
        interval_seconds: float = 30.0,
        alert_monitor: PhoneAlertMonitor | None = None,
    ) -> None:
        self._cm = config_manager
        self._store = productivity_store
        self._on_notify = on_notify
        self._interval = interval_seconds
        self._alerts = alert_monitor or PhoneAlertMonitor()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self.stop()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="ANKA-Proactive", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def check_once(self) -> list[str]:
        priv = self._cm.config.privacy
        if not priv.proactive_mode:
            return []
        if priv.quiet_hours_enabled:
            now_hhmm = datetime.now().strftime("%H:%M")
            if is_within_quiet_hours(now_hhmm, priv.quiet_hours_start, priv.quiet_hours_end):
                return []

        notifications: list[str] = []
        for rem in self._store.pop_due_reminders():
            msg = f"Reminder: {rem['message']}"
            notifications.append(msg)
            self._on_notify(msg)

        if self._cm.config.mobile.enabled:
            for alert in self._alerts.check_once():
                notifications.append(alert)
                self._on_notify(alert)
        return notifications

    def _run(self) -> None:
        while not self._stop.wait(self._interval):
            try:
                self.check_once()
            except Exception as exc:
                logger.debug("Proactive check error: %s", exc)
