"""Secure credential storage backed by Windows Credential Manager (keyring) with safe fallback."""
from __future__ import annotations

import json
import logging
import os
from pathlib import Path

from core.paths import AppPaths

logger = logging.getLogger("jarvis.security.credentials")

SERVICE_NAME = "PROJECT_JARVIS_DESKTOP"


class CredentialStore:
    """Stores API keys in the OS keyring rather than plaintext settings or source code."""

    def __init__(self, paths: AppPaths, use_keyring: bool = True) -> None:
        self.paths = paths
        self._use_keyring = use_keyring
        self._fallback_file: Path = paths.config / ".credentials.json"

    def _keyring_module(self):
        if not self._use_keyring:
            return None
        try:
            import keyring  # type: ignore

            return keyring
        except Exception:
            return None

    def set_secret(self, key_name: str, value: str) -> None:
        cleaned = value.strip()
        if not cleaned:
            self.delete_secret(key_name)
            return

        kr = self._keyring_module()
        if kr is not None:
            try:
                kr.set_password(SERVICE_NAME, key_name, cleaned)
                # Verify read-back succeeds in this runtime environment
                if kr.get_password(SERVICE_NAME, key_name) == cleaned:
                    return
            except Exception as exc:
                logger.warning("OS keyring write failed, using restricted local fallback: %s", exc)

        data = self._read_fallback()
        data[key_name] = cleaned
        self._write_fallback(data)

    def get_secret(self, key_name: str, env_var: str | None = None) -> str | None:
        kr = self._keyring_module()
        if kr is not None:
            try:
                val = kr.get_password(SERVICE_NAME, key_name)
                if val:
                    return val.strip()
            except Exception as exc:
                logger.debug("OS keyring read unavailable: %s", exc)

        data = self._read_fallback()
        val = data.get(key_name)
        if isinstance(val, str) and val.strip():
            return val.strip()

        if env_var:
            env_val = os.environ.get(env_var, "").strip()
            if env_val:
                return env_val

        return None

    def delete_secret(self, key_name: str) -> None:
        kr = self._keyring_module()
        if kr is not None:
            try:
                kr.delete_password(SERVICE_NAME, key_name)
            except Exception:
                pass
        data = self._read_fallback()
        if key_name in data:
            del data[key_name]
            self._write_fallback(data)

    def _read_fallback(self) -> dict[str, str]:
        if not self._fallback_file.exists():
            return {}
        try:
            raw = json.loads(self._fallback_file.read_text(encoding="utf-8"))
            return raw if isinstance(raw, dict) else {}
        except (OSError, json.JSONDecodeError):
            return {}

    def _write_fallback(self, data: dict[str, str]) -> None:
        self.paths.config.mkdir(parents=True, exist_ok=True)
        tmp = self._fallback_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        os.replace(tmp, self._fallback_file)
        try:
            os.chmod(self._fallback_file, 0o600)
        except OSError:
            pass
