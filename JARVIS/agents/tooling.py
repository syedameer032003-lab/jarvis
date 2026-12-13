"""Validated tool definitions, permission checks, execution, and audit logging."""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from memory.manager import MemoryManager
from security.permissions import ApprovalDecision, PermissionLevel, PermissionManager

logger = logging.getLogger("jarvis.agents.tooling")


@dataclass(frozen=True)
class ToolDefinition:
    tool_id: str
    description: str
    input_schema: dict[str, Any]
    permission_level: PermissionLevel
    handler: Callable[..., dict[str, Any]]
    timeout_sec: int = 30
    verification_note: str = "Checks returned 'verified' flag and post-condition state."


@dataclass(frozen=True)
class ToolExecutionResult:
    tool_id: str
    success: bool
    verified: bool
    decision: str
    output: dict[str, Any] = field(default_factory=dict)
    error: str = ""
    duration_ms: float = 0.0


class ToolRegistry:
    """Central registry enforcing schema validation, permissions, and audit trails."""

    def __init__(self, permissions: PermissionManager, memory: MemoryManager) -> None:
        self.permissions = permissions
        self.memory = memory
        self._tools: dict[str, ToolDefinition] = {}

    def register(self, tool: ToolDefinition) -> None:
        self._tools[tool.tool_id] = tool

    def get(self, tool_id: str) -> ToolDefinition | None:
        return self._tools.get(tool_id)

    def list_tools(self) -> list[ToolDefinition]:
        return list(self._tools.values())

    def validate_arguments(self, tool: ToolDefinition, arguments: dict[str, Any]) -> str | None:
        schema = tool.input_schema
        required = schema.get("required", [])
        properties = schema.get("properties", {})
        if not isinstance(arguments, dict):
            return "Arguments must be a JSON object."

        for req_key in required:
            if req_key not in arguments or arguments[req_key] in (None, ""):
                return f"Missing required argument '{req_key}'."

        for key, val in arguments.items():
            if key not in properties:
                return f"Unexpected argument '{key}'."
            expected_type = properties[key].get("type")
            if expected_type == "string" and not isinstance(val, str):
                return f"Argument '{key}' must be a string."
            if expected_type == "boolean" and not isinstance(val, bool):
                return f"Argument '{key}' must be a boolean."
            if expected_type == "integer" and not isinstance(val, int):
                return f"Argument '{key}' must be an integer."
        return None

    def invoke(self, tool_id: str, arguments: dict[str, Any] | None = None) -> ToolExecutionResult:
        args = arguments or {}
        start = time.perf_counter()
        tool = self._tools.get(tool_id)
        if tool is None:
            return ToolExecutionResult(
                tool_id=tool_id,
                success=False,
                verified=False,
                decision="DENY",
                error=f"Unknown tool '{tool_id}'.",
            )

        validation_err = self.validate_arguments(tool, args)
        if validation_err:
            self.memory.record_audit(tool_id, args, "INVALID_ARGS", False, validation_err)
            return ToolExecutionResult(
                tool_id=tool_id,
                success=False,
                verified=False,
                decision="INVALID_ARGS",
                error=validation_err,
            )

        policy = self.permissions.evaluate_tool(tool_id, tool.permission_level, args)
        decision_str = policy.decision.value

        if policy.decision == ApprovalDecision.DENY:
            self.memory.record_audit(tool_id, args, decision_str, False, policy.reason)
            return ToolExecutionResult(
                tool_id=tool_id,
                success=False,
                verified=False,
                decision=decision_str,
                error=policy.reason,
            )

        if policy.decision == ApprovalDecision.REQUIRE_APPROVAL:
            approved = self.permissions.request_user_approval(tool_id, policy.reason, args)
            if not approved:
                self.memory.record_audit(tool_id, args, "APPROVAL_DECLINED", False, policy.reason)
                return ToolExecutionResult(
                    tool_id=tool_id,
                    success=False,
                    verified=False,
                    decision="APPROVAL_DECLINED",
                    error=f"Action not approved: {policy.reason}",
                )
            decision_str = "APPROVED_BY_USER"

        try:
            result = tool.handler(**args)
            verified = bool(result.get("verified", False))
            err = str(result.get("error", ""))
            success = verified and not err
            elapsed = (time.perf_counter() - start) * 1000.0
            self.memory.record_audit(
                tool_id,
                args,
                decision_str,
                success,
                err or f"verified={verified}",
            )
            return ToolExecutionResult(
                tool_id=tool_id,
                success=success,
                verified=verified,
                decision=decision_str,
                output=result,
                error=err,
                duration_ms=round(elapsed, 2),
            )
        except Exception as exc:
            elapsed = (time.perf_counter() - start) * 1000.0
            logger.error("Tool '%s' raised exception: %s", tool_id, exc)
            self.memory.record_audit(tool_id, args, decision_str, False, str(exc))
            return ToolExecutionResult(
                tool_id=tool_id,
                success=False,
                verified=False,
                decision=decision_str,
                error=str(exc),
                duration_ms=round(elapsed, 2),
            )
