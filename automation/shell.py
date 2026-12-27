"""PowerShell execution with risk classification for ANKA."""
from __future__ import annotations

import re
import subprocess

from security.permissions import RiskLevel

_HIGH_RISK_PATTERNS = re.compile(
    r"\b(remove-item|rm|del|erase|rmdir|format-|clear-disk|stop-computer|restart-computer|"
    r"reg\s+delete|net\s+user|runas|invoke-expression|iex)\b",
    re.IGNORECASE,
)


def classify_powershell_risk(command: str) -> RiskLevel:
    if _HIGH_RISK_PATTERNS.search(command):
        return RiskLevel.HIGH
    return RiskLevel.MEDIUM


def run_powershell(command: str, timeout: int = 20) -> str:
    """Execute a PowerShell command and return stdout/stderr."""
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", command],
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    out = (proc.stdout or "").strip()
    err = (proc.stderr or "").strip()
    if proc.returncode != 0:
        return f"Exit {proc.returncode}: {err or out}"
    return out or "Command completed with no output."
