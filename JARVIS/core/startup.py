"""Per-user Windows 11 startup registration without requiring administrator privileges."""
from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import Protocol

from .paths import is_frozen

logger = logging.getLogger("jarvis.startup")

RUN_KEY_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
APP_VALUE_NAME = "JARVIS"


class RegistryBackend(Protocol):
    def get_value(self, name: str) -> str | None: ...
    def set_value(self, name: str, command: str) -> None: ...
    def delete_value(self, name: str) -> None: ...


class WindowsRunRegistryBackend:
    """Uses HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run (per-user, no admin)."""

    def get_value(self, name: str) -> str | None:
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg.KEY_READ) as key:
                value, _ = winreg.QueryValueEx(key, name)
                return str(value)
        except FileNotFoundError:
            return None

    def set_value(self, name: str, command: str) -> None:
        import winreg

        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY_PATH) as key:
            winreg.SetValueEx(key, name, 0, winreg.REG_SZ, command)

    def delete_value(self, name: str) -> None:
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg.KEY_SET_VALUE) as key:
                winreg.DeleteValue(key, name)
        except FileNotFoundError:
            return


class InMemoryRegistryBackend:
    """Cross-platform backend for automated verification."""

    def __init__(self) -> None:
        self._store: dict[str, str] = {}

    def get_value(self, name: str) -> str | None:
        return self._store.get(name)

    def set_value(self, name: str, command: str) -> None:
        self._store[name] = command

    def delete_value(self, name: str) -> None:
        self._store.pop(name, None)


def build_startup_command(minimized: bool = True, entry_script: Path | None = None) -> str:
    flag = " --minimized" if minimized else ""
    if is_frozen():
        return f'"{Path(sys.executable).resolve()}"{flag}'
    script = entry_script or (Path(__file__).resolve().parent.parent / "main.py")
    python_exe = Path(sys.executable).resolve()
    if sys.platform == "win32":
        pythonw = python_exe.with_name("pythonw.exe")
        if pythonw.exists():
            python_exe = pythonw
    return f'"{python_exe}" "{script.resolve()}"{flag}'


class StartupManager:
    """Idempotent startup registration manager."""

    def __init__(self, backend: RegistryBackend | None = None) -> None:
        if backend is not None:
            self._backend = backend
        elif sys.platform == "win32":
            self._backend = WindowsRunRegistryBackend()
        else:
            self._backend = InMemoryRegistryBackend()

    def is_enabled(self) -> bool:
        return self._backend.get_value(APP_VALUE_NAME) is not None

    def current_command(self) -> str | None:
        return self._backend.get_value(APP_VALUE_NAME)

    def enable(self, minimized: bool = True, entry_script: Path | None = None) -> str:
        command = build_startup_command(minimized=minimized, entry_script=entry_script)
        existing = self._backend.get_value(APP_VALUE_NAME)
        if existing != command:
            self._backend.set_value(APP_VALUE_NAME, command)
            logger.info("Registered per-user startup entry: %s", command)
        return command

    def disable(self) -> None:
        if self._backend.get_value(APP_VALUE_NAME) is not None:
            self._backend.delete_value(APP_VALUE_NAME)
            logger.info("Removed per-user startup entry")

    def sync(self, enabled: bool, minimized: bool = True) -> None:
        if enabled:
            self.enable(minimized=minimized)
        else:
            self.disable()
