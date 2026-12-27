"""Logging setup with secret redaction for ANKA."""
from __future__ import annotations

import logging
import re
from logging.handlers import RotatingFileHandler

from config.settings import LOGS_DIR

_SECRET_PATTERN = re.compile(
    r"(nvapi-[A-Za-z0-9_-]{8,}|gsk_[A-Za-z0-9_-]{8,}|Bearer\s+[A-Za-z0-9._-]+|ya29\.[A-Za-z0-9._-]+|1//[A-Za-z0-9._-]+|"
    r'"(?:access_token|refresh_token|client_secret)"\s*:\s*"[^"]+")'
)


class SecretRedactingFilter(logging.Filter):
    """Redacts API keys and bearer tokens from log records."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = _SECRET_PATTERN.sub("[REDACTED]", record.msg)
        if record.args:
            redacted = []
            for arg in record.args:
                if isinstance(arg, str):
                    redacted.append(_SECRET_PATTERN.sub("[REDACTED]", arg))
                else:
                    redacted.append(arg)
            record.args = tuple(redacted)
        return True


def setup_logging(level: str = "INFO") -> logging.Logger:
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger("anka")
    if root.handlers:
        return root

    log_level = getattr(logging, level.upper(), logging.INFO)
    root.setLevel(log_level)

    fmt = logging.Formatter(
        "%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    redactor = SecretRedactingFilter()

    file_handler = RotatingFileHandler(
        LOGS_DIR / "anka.log",
        maxBytes=2 * 1024 * 1024,
        backupCount=3,
        encoding="utf-8",
    )
    file_handler.setFormatter(fmt)
    file_handler.addFilter(redactor)

    console_handler = logging.StreamHandler()
    console_handler.setFormatter(fmt)
    console_handler.addFilter(redactor)

    root.addHandler(file_handler)
    root.addHandler(console_handler)
    return root
