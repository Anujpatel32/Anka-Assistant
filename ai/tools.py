"""Tool registry and selection for ANKA capabilities."""
from __future__ import annotations

from dataclasses import dataclass
import inspect
from typing import Any, Callable

from security.permissions import ActionRequest, PermissionManager, RiskLevel


@dataclass
class ToolDefinition:
    name: str
    description: str
    risk: RiskLevel
    handler: Callable[..., Any]
    # Optional: raise or lower the risk based on the arguments of one call.
    risk_for: Callable[[dict[str, Any]], RiskLevel] | None = None
    risk_evaluator: Callable[[dict[str, Any]], RiskLevel] | None = None
    allow_remote: bool = True


class ToolRegistry:
    """Registers and executes tools behind PermissionManager checks."""

    def __init__(self, permission_manager: PermissionManager) -> None:
        self._permissions = permission_manager
        self._tools: dict[str, ToolDefinition] = {}

    def register(self, tool: ToolDefinition) -> None:
        self._tools[tool.name] = tool

    def list_tools(self) -> list[ToolDefinition]:
        return list(self._tools.values())

    def get(self, name: str) -> ToolDefinition | None:
        return self._tools.get(name)

    def execute(self, tool_name: str, target: str = "", origin: str = "remote", **kwargs: Any) -> Any:
        tool = self._tools.get(tool_name)
        if tool is None:
            raise KeyError(f"Unknown tool: {tool_name}")
        evaluator = tool.risk_for or tool.risk_evaluator
        req = ActionRequest(
            action_name=tool.name,
            description=tool.description,
            risk=evaluator(kwargs) if evaluator else tool.risk,
            target=target,
            origin=origin if origin in ("local", "approved_phone") else "remote",
            allow_remote=tool.allow_remote,
        )
        if not self._permissions.authorize(req):
            raise PermissionError(f"Action '{tool.name}' was not authorized.")
        sig = inspect.signature(tool.handler)
        has_var_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values())
        if has_var_kw:
            return tool.handler(**kwargs)
        filtered = {k: v for k, v in kwargs.items() if k in sig.parameters}
        return tool.handler(**filtered)
