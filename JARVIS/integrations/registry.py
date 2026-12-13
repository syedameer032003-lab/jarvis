"""Independent optional integration registry."""
from __future__ import annotations

import shutil
from dataclasses import dataclass


@dataclass(frozen=True)
class IntegrationDescriptor:
    integration_id: str
    display_name: str
    configured: bool
    requires_approval: bool
    detail: str


class IntegrationRegistry:
    """Tracks optional external integrations without blocking core assistant operation."""

    def discover(self, has_github_token: bool = False, has_email_cfg: bool = False) -> list[IntegrationDescriptor]:
        return [
            IntegrationDescriptor(
                integration_id="browser",
                display_name="Default Web Browser",
                configured=True,
                requires_approval=False,
                detail="Opens verified HTTP/HTTPS URLs via system browser.",
            ),
            IntegrationDescriptor(
                integration_id="github",
                display_name="GitHub & Local Git",
                configured=bool(shutil.which("git")) or has_github_token,
                requires_approval=True,
                detail="Clones and inspects repositories inside JARVIS workspace.",
            ),
            IntegrationDescriptor(
                integration_id="android_adb",
                display_name="Android ADB / WSA",
                configured=bool(shutil.which("adb")),
                requires_approval=True,
                detail="Detects Android devices and installs verified APKs when ADB is present.",
            ),
            IntegrationDescriptor(
                integration_id="email",
                display_name="Email Connector",
                configured=has_email_cfg,
                requires_approval=True,
                detail="Optional; requires explicit user approval before sending messages.",
            ),
            IntegrationDescriptor(
                integration_id="calendar",
                display_name="Calendar Connector",
                configured=False,
                requires_approval=True,
                detail="Optional; connect external calendar credentials when needed.",
            ),
        ]
