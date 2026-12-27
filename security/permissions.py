"""Permission classification and audit logging for ANKA actions."""
from __future__ import annotations

import logging
from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING, Callable

if TYPE_CHECKING:
    from security.audit import ActionHistoryStore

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
    allow_remote: bool = True


class PermissionManager:
    """Evaluates action risk and enforces confirmation for sensitive operations."""

    def __init__(
        self,
        confirm_callback: Callable[[ActionRequest], bool] | None = None,
        audit_store: ActionHistoryStore | None = None,
    ) -> None:
        self._confirm_callback = confirm_callback
        self._audit_store = audit_store
        self._trusted_medium_actions: set[str] = set()

    def set_confirm_callback(self, callback: Callable[[ActionRequest], bool]) -> None:
        self._confirm_callback = callback

    def set_audit_store(self, audit_store: ActionHistoryStore | None) -> None:
        self._audit_store = audit_store

    def trust_medium_action(self, action_name: str) -> None:
        self._trusted_medium_actions.add(action_name)

    def _record_audit(self, request: ActionRequest, origin: str, approved: bool) -> None:
        if self._audit_store is not None:
            try:
                self._audit_store.record(
                    action_name=request.action_name,
                    risk=request.risk.value,
                    origin=origin,
                    approved=approved,
                    target=request.target,
                )
            except Exception as exc:
                logger.warning("Failed to record action history: %s", exc)

    def authorize(self, request: ActionRequest) -> bool:
        origin = request.origin if request.origin in ("local", "approved_phone") else "remote"
        logger.info(
            "Permission check: action=%s risk=%s origin=%s target=%s",
            request.action_name,
            request.risk.value,
            origin,
            request.target,
        )
        if origin == "remote" and not request.allow_remote:
            logger.warning("Denied remote tool not allowlisted (origin=%s): %s", request.origin, request.action_name)
            self._record_audit(request, origin, False)
            return False
        if request.risk == RiskLevel.LOW:
            self._record_audit(request, origin, True)
            return True
        if origin == "approved_phone":
            # Approved Keystore-paired phone has full access authorized by the user.
            self._record_audit(request, origin, True)
            return True
        if origin != "local":
            logger.warning(
                "Denied remote %s action (origin=%s): %s",
                request.risk.value,
                request.origin,
                request.action_name,
            )
            self._record_audit(request, origin, False)
            return False
        if request.risk == RiskLevel.MEDIUM and request.action_name in self._trusted_medium_actions:
            self._record_audit(request, origin, True)
            return True
        if self._confirm_callback is None:
            logger.warning("Denied %s action (no confirmation handler): %s", request.risk.value, request.action_name)
            self._record_audit(request, origin, False)
            return False
        approved = bool(self._confirm_callback(request))
        logger.info("Permission result: action=%s approved=%s", request.action_name, approved)
        self._record_audit(request, origin, approved)
        return approved
