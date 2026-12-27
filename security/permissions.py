"""Permission classification and audit logging for ANKA actions."""
from __future__ import annotations

import logging
from dataclasses import dataclass
from enum import Enum
from typing import Callable

logger = logging.getLogger("anka.security")


class RiskLevel(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


@dataclass(frozen=True)
class ActionRequest:
    action_name: str
    description: str
    risk: RiskLevel
    target: str = ""
    origin: str = "remote"


class PermissionManager:
    """Evaluates action risk and enforces confirmation for sensitive operations."""

    def __init__(self, confirm_callback: Callable[[ActionRequest], bool] | None = None) -> None:
        self._confirm_callback = confirm_callback
        self._trusted_medium_actions: set[str] = set()

    def set_confirm_callback(self, callback: Callable[[ActionRequest], bool]) -> None:
        self._confirm_callback = callback

    def trust_medium_action(self, action_name: str) -> None:
        self._trusted_medium_actions.add(action_name)

    def authorize(self, request: ActionRequest) -> bool:
        origin = request.origin if request.origin == "local" else "remote"
        logger.info(
            "Permission check: action=%s risk=%s origin=%s target=%s",
            request.action_name,
            request.risk.value,
            origin,
            request.target,
        )
        if request.risk == RiskLevel.LOW:
            return True
        if origin != "local":
            logger.warning(
                "Denied remote %s action (origin=%s): %s",
                request.risk.value,
                request.origin,
                request.action_name,
            )
            return False
        if request.risk == RiskLevel.MEDIUM and request.action_name in self._trusted_medium_actions:
            return True
        if self._confirm_callback is None:
            logger.warning("Denied %s action (no confirmation handler): %s", request.risk.value, request.action_name)
            return False
        approved = bool(self._confirm_callback(request))
        logger.info("Permission result: action=%s approved=%s", request.action_name, approved)
        return approved
