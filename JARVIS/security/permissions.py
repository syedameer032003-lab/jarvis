"""Permission evaluation, allowlists, denylists, workspace containment, and emergency stop."""
from __future__ import annotations

import re
import threading
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Callable

from config.settings import SecuritySettings


class PermissionLevel(str, Enum):
    READ_ONLY = "READ_ONLY"
    STANDARD = "STANDARD"
    APPROVAL_REQUIRED = "APPROVAL_REQUIRED"
    BLOCKED = "BLOCKED"


class ApprovalDecision(str, Enum):
    ALLOW = "ALLOW"
    REQUIRE_APPROVAL = "REQUIRE_APPROVAL"
    DENY = "DENY"


@dataclass(frozen=True)
class PolicyCheckResult:
    decision: ApprovalDecision
    reason: str
    risk_level: str


# Commands strictly denied even if requested by an external webpage, repo, or AI prompt.
DENIED_COMMAND_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\bformat\s+[a-z]:", re.I), "Disk formatting is prohibited."),
    (re.compile(r"\bdiskpart\b", re.I), "Direct partition manipulation is prohibited."),
    (re.compile(r"\bbcdedit\b", re.I), "Boot configuration edits are prohibited."),
    (re.compile(r"\breg\s+delete\s+HKLM", re.I), "Machine-wide registry deletion is prohibited."),
    (re.compile(r"\bRemove-Item\b.*(-Recurse|-Force).*C:\\Windows", re.I), "System directory deletion is prohibited."),
    (re.compile(r"\brm\s+-rf\s+(/|C:\\)", re.I), "Root filesystem deletion is prohibited."),
    (re.compile(r"\bInvoke-Expression\b|\biex\b", re.I), "Dynamic remote script execution (Invoke-Expression) is blocked."),
    (re.compile(r"\bStart-Process\b.*-Verb\s+RunAs", re.I), "Automatic UAC elevation is prohibited."),
    (re.compile(r"\bshutdown\b\s+/[rs]", re.I), "Unattended system shutdown/reboot is blocked."),
]

# Safe read-only PowerShell cmdlets permitted automatically when not touching denied targets.
SAFE_POWERSHELL_PREFIXES: tuple[str, ...] = (
    "get-date",
    "get-location",
    "get-childitem",
    "get-process",
    "get-service",
    "get-computerinfo",
    "get-ciminstance",
    "test-path",
    "resolve-path",
    "where-object",
    "select-object",
    "git status",
    "git log",
    "git diff",
    "git branch",
    "python --version",
    "ollama list",
    "ollama ps",
    "adb devices",
)

# Protected system folders that tools must never write to or delete inside.
PROTECTED_PATH_MARKERS: tuple[str, ...] = (
    "\\windows\\",
    "\\program files\\",
    "\\program files (x86)\\",
    "/etc/",
    "/usr/",
    "/bin/",
    "/sbin/",
)


class PermissionManager:
    """Evaluates every tool invocation against JARVIS security policies."""

    def __init__(
        self,
        settings: SecuritySettings,
        workspace_root: Path,
        approval_callback: Callable[[str, str, dict], bool] | None = None,
    ) -> None:
        self.settings = settings
        self.workspace_root = workspace_root.resolve()
        self._approval_callback = approval_callback
        self._emergency_stop = threading.Event()

    def trigger_emergency_stop(self) -> None:
        self._emergency_stop.set()

    def clear_emergency_stop(self) -> None:
        self._emergency_stop.clear()

    @property
    def emergency_stopped(self) -> bool:
        return self._emergency_stop.is_set()

    def set_approval_callback(self, callback: Callable[[str, str, dict], bool] | None) -> None:
        self._approval_callback = callback

    def is_path_protected(self, target: Path) -> bool:
        normalized = str(target.resolve()).lower().replace("/", "\\")
        raw_lower = str(target).lower()
        for marker in PROTECTED_PATH_MARKERS:
            if marker in normalized or marker in raw_lower:
                return True
        return False

    def is_within_workspace(self, target: Path) -> bool:
        try:
            target.resolve().relative_to(self.workspace_root)
            return True
        except ValueError:
            return False

    def evaluate_command(self, command: str) -> PolicyCheckResult:
        if self.emergency_stopped:
            return PolicyCheckResult(
                ApprovalDecision.DENY,
                "Emergency stop is active.",
                "critical",
            )
        stripped = command.strip()
        if not stripped:
            return PolicyCheckResult(ApprovalDecision.DENY, "Empty command rejected.", "low")

        for pattern, reason in DENIED_COMMAND_PATTERNS:
            if pattern.search(stripped):
                return PolicyCheckResult(ApprovalDecision.DENY, reason, "critical")

        lower = stripped.lower()
        if any(lower.startswith(prefix) for prefix in SAFE_POWERSHELL_PREFIXES) and ";" not in lower and "|" not in lower:
            return PolicyCheckResult(
                ApprovalDecision.ALLOW,
                "Read-only command matches safe allowlist.",
                "low",
            )

        if self.settings.autonomy_mode == "god_mode":
            return PolicyCheckResult(
                ApprovalDecision.ALLOW,
                "Command permitted under God Mode policy (outside denylist).",
                "medium",
            )

        if self.settings.require_approval_for_powershell or self.settings.autonomy_mode == "safe":
            return PolicyCheckResult(
                ApprovalDecision.REQUIRE_APPROVAL,
                "PowerShell execution outside read-only allowlist requires explicit user approval.",
                "high",
            )
        return PolicyCheckResult(ApprovalDecision.ALLOW, "Command permitted by policy.", "medium")

    def evaluate_tool(
        self,
        tool_id: str,
        permission_level: PermissionLevel,
        arguments: dict,
    ) -> PolicyCheckResult:
        if self.emergency_stopped:
            return PolicyCheckResult(
                ApprovalDecision.DENY,
                "Emergency stop is active; all tool execution is halted.",
                "critical",
            )

        if permission_level == PermissionLevel.BLOCKED:
            return PolicyCheckResult(ApprovalDecision.DENY, f"Tool '{tool_id}' is disabled.", "critical")

        mode = getattr(self.settings, "autonomy_mode", "balanced")

        # Validate path arguments when present
        shortcut_dirs = {
            "workspace": self.workspace_root,
            "jarvis workspace": self.workspace_root,
            "downloads": Path.home() / "Downloads",
            "download": Path.home() / "Downloads",
            "documents": Path.home() / "Documents",
            "document": Path.home() / "Documents",
            "desktop": Path.home() / "Desktop",
            "pictures": Path.home() / "Pictures",
            "music": Path.home() / "Music",
            "videos": Path.home() / "Videos",
            "home": Path.home(),
        }
        for key in ("path", "target_path", "destination", "directory"):
            val = arguments.get(key)
            if isinstance(val, str) and val.strip():
                low_val = val.strip().lower()
                if low_val in shortcut_dirs:
                    candidate = shortcut_dirs[low_val]
                else:
                    raw_candidate = Path(val).expanduser()
                    candidate = (
                        raw_candidate
                        if raw_candidate.is_absolute()
                        else (self.workspace_root / raw_candidate)
                    )
                if self.is_path_protected(candidate):
                    return PolicyCheckResult(
                        ApprovalDecision.DENY,
                        f"Access to protected system path '{val}' is denied.",
                        "critical",
                    )
                if (
                    tool_id
                    in {
                        "create_file",
                        "create_directory",
                        "organize_files",
                        "delete_file",
                        "move_or_rename",
                    }
                    and mode != "god_mode"
                    and self.settings.workspace_only_writes
                    and not self.is_within_workspace(candidate)
                ):
                    return PolicyCheckResult(
                        ApprovalDecision.REQUIRE_APPROVAL,
                        f"Write outside JARVIS workspace ('{val}') requires user approval.",
                        "high",
                    )

        if tool_id == "run_powershell":
            return self.evaluate_command(str(arguments.get("command", "")))

        if tool_id in {"delete_file", "delete_directory"}:
            if arguments.get("permanent") is True:
                return PolicyCheckResult(
                    ApprovalDecision.REQUIRE_APPROVAL,
                    "Permanent file deletion bypasses Recycle Bin and requires user approval.",
                    "high",
                )
            if mode == "god_mode":
                return PolicyCheckResult(
                    ApprovalDecision.ALLOW,
                    "Soft delete permitted under God Mode.",
                    "medium",
                )
            if self.settings.require_approval_for_destructive_fs:
                raw_path = str(arguments.get("path", "")).strip()
                if raw_path:
                    cand = Path(raw_path).expanduser()
                    cand = cand if cand.is_absolute() else (self.workspace_root / cand)
                    if self.is_within_workspace(cand):
                        return PolicyCheckResult(ApprovalDecision.ALLOW, "Authorized workspace file operation.", "medium")
                return PolicyCheckResult(
                    ApprovalDecision.REQUIRE_APPROVAL,
                    "Destructive filesystem operation requires user approval.",
                    "high",
                )

        # Irreversible or external actions ALWAYS require approval, even in God Mode
        if tool_id in {"empty_recycle_bin", "lock_screen"}:
            return PolicyCheckResult(
                ApprovalDecision.REQUIRE_APPROVAL,
                f"Irreversible or workstation-locking action '{tool_id}' requires explicit approval.",
                "high",
            )

        if tool_id in {"install_apk", "install_software"} and self.settings.require_approval_for_installs:
            return PolicyCheckResult(
                ApprovalDecision.REQUIRE_APPROVAL,
                "Software or APK installation requires user approval.",
                "high",
            )

        if tool_id in {"send_email", "send_message"} and self.settings.require_approval_for_network_send:
            return PolicyCheckResult(
                ApprovalDecision.REQUIRE_APPROVAL,
                "Sending external communications requires user approval.",
                "high",
            )

        if mode == "safe" and permission_level != PermissionLevel.READ_ONLY:
            return PolicyCheckResult(
                ApprovalDecision.REQUIRE_APPROVAL,
                f"Safe autonomy profile requires approval for '{tool_id}'.",
                "medium",
            )

        if permission_level == PermissionLevel.APPROVAL_REQUIRED and mode != "god_mode":
            return PolicyCheckResult(
                ApprovalDecision.REQUIRE_APPROVAL,
                f"Tool '{tool_id}' requires explicit approval.",
                "medium",
            )

        return PolicyCheckResult(ApprovalDecision.ALLOW, "Authorized by security policy.", "low")

    def request_user_approval(self, tool_id: str, reason: str, arguments: dict) -> bool:
        if self.emergency_stopped or self._approval_callback is None:
            return False
        return bool(self._approval_callback(tool_id, reason, arguments))
