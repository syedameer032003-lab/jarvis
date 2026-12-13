"""Persistent, validated application settings stored outside the executable bundle."""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from core.paths import AppPaths


@dataclass
class AISettings:
    routing_mode: str = "auto"  # auto | local | cloud
    ollama_url: str = "http://127.0.0.1:11434"
    ollama_model: str = ""  # Empty means auto-discover first suitable local model
    ollama_timeout_sec: int = 90
    gemini_model: str = "gemini-2.5-flash"
    gemini_complex_model: str = "gemini-2.5-pro"
    gemini_timeout_sec: int = 60
    allow_cloud_for_private: bool = False
    unload_unused_local_models: bool = True  # Conserves 16GB RAM on i5-13420H


@dataclass
class VoiceSettings:
    enabled: bool = True
    microphone_device: str = "default"
    vad_threshold: float = 0.008
    whisper_model: str = "base.en"  # Optimized for Intel Core i5-13420H CPU int8
    tts_engine: str = "auto"  # auto | piper | kokoro | sapi5
    tts_voice: str = "en_US-ryan-medium"
    speech_rate: float = 1.0
    interrupt_on_speech: bool = True
    continuous_listening: bool = True
    wake_word: str = "jarvis"
    wake_word_required: bool = False
    auto_listen_on_start: bool = False


@dataclass
class MemorySettings:
    retention_days: int = 90
    auto_extract_preferences: bool = False
    active_project: str = "default"
    max_context_messages: int = 16


@dataclass
class SecuritySettings:
    autonomy_mode: str = "balanced"  # safe | balanced | god_mode
    soft_delete_to_trash: bool = True
    require_approval_for_powershell: bool = True
    require_approval_for_destructive_fs: bool = True
    require_approval_for_installs: bool = True
    require_approval_for_network_send: bool = True
    workspace_only_writes: bool = True


@dataclass
class UISettings:
    launch_at_startup: bool = False
    start_minimized: bool = False
    minimize_to_tray: bool = True
    orb_fps: int = 45
    show_system_metrics: bool = True
    window_width: int = 1280
    window_height: int = 820


@dataclass
class JarvisSettings:
    schema_version: int = 1
    assistant_name: str = "JARVIS"
    user_title: str = "Sir"
    ai: AISettings = field(default_factory=AISettings)
    voice: VoiceSettings = field(default_factory=VoiceSettings)
    memory: MemorySettings = field(default_factory=MemorySettings)
    security: SecuritySettings = field(default_factory=SecuritySettings)
    ui: UISettings = field(default_factory=UISettings)

    def validate(self) -> "JarvisSettings":
        if self.ai.routing_mode not in {"auto", "local", "cloud"}:
            self.ai.routing_mode = "auto"
        bad_gemini = (
            not self.ai.gemini_model
            or self.ai.gemini_model.startswith(("gemini-1.", "gemini-2.0", "gemini-3.5"))
            or self.ai.gemini_model == "gemini-pro"
        )
        if bad_gemini:
            self.ai.gemini_model = "gemini-2.5-flash"
        if not self.ai.gemini_complex_model or self.ai.gemini_complex_model.startswith(
            ("gemini-1.", "gemini-2.0", "gemini-3.5")
        ):
            self.ai.gemini_complex_model = "gemini-2.5-pro"
        self.ai.ollama_timeout_sec = max(5, min(300, int(self.ai.ollama_timeout_sec)))
        self.ai.gemini_timeout_sec = max(5, min(300, int(self.ai.gemini_timeout_sec)))
        self.voice.vad_threshold = max(0.002, min(0.25, float(self.voice.vad_threshold)))
        self.voice.speech_rate = max(0.6, min(1.8, float(self.voice.speech_rate)))
        self.voice.wake_word = (self.voice.wake_word or "jarvis").strip().lower() or "jarvis"
        if self.security.autonomy_mode not in {"safe", "balanced", "god_mode"}:
            self.security.autonomy_mode = "balanced"
        self.memory.retention_days = max(1, min(3650, int(self.memory.retention_days)))
        self.memory.max_context_messages = max(4, min(64, int(self.memory.max_context_messages)))
        self.ui.orb_fps = max(15, min(60, int(self.ui.orb_fps)))
        return self

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "JarvisSettings":
        ai_raw = raw.get("ai", {})
        voice_raw = raw.get("voice", {})
        mem_raw = raw.get("memory", {})
        sec_raw = raw.get("security", {})
        ui_raw = raw.get("ui", {})

        def _filter(dc: type, data: dict[str, Any]) -> dict[str, Any]:
            valid = set(dc.__dataclass_fields__.keys())
            return {k: v for k, v in data.items() if k in valid}

        settings = cls(
            schema_version=int(raw.get("schema_version", 1)),
            assistant_name=str(raw.get("assistant_name", "JARVIS")),
            user_title=str(raw.get("user_title", "Sir")),
            ai=AISettings(**_filter(AISettings, ai_raw)),
            voice=VoiceSettings(**_filter(VoiceSettings, voice_raw)),
            memory=MemorySettings(**_filter(MemorySettings, mem_raw)),
            security=SecuritySettings(**_filter(SecuritySettings, sec_raw)),
            ui=UISettings(**_filter(UISettings, ui_raw)),
        )
        return settings.validate()


class SettingsManager:
    """Loads and atomically persists settings.json in %LOCALAPPDATA%\\JARVIS\\config."""

    def __init__(self, paths: AppPaths) -> None:
        self.paths = paths
        self.file_path: Path = paths.config / "settings.json"
        self.settings: JarvisSettings = self.load()

    def load(self) -> JarvisSettings:
        if not self.file_path.exists():
            settings = JarvisSettings().validate()
            self._apply_env_overrides(settings)
            self.save(settings)
            return settings
        try:
            raw = json.loads(self.file_path.read_text(encoding="utf-8"))
            settings = JarvisSettings.from_dict(raw if isinstance(raw, dict) else {})
        except (OSError, json.JSONDecodeError, TypeError, ValueError):
            settings = JarvisSettings().validate()
        self._apply_env_overrides(settings)
        return settings

    def _apply_env_overrides(self, settings: JarvisSettings) -> None:
        ollama_url = os.environ.get("JARVIS_OLLAMA_URL", "").strip()
        if ollama_url:
            settings.ai.ollama_url = ollama_url
        ai_mode = os.environ.get("JARVIS_AI_MODE", "").strip().lower()
        if ai_mode in {"auto", "local", "cloud"}:
            settings.ai.routing_mode = ai_mode

    def save(self, settings: JarvisSettings | None = None) -> Path:
        if settings is not None:
            self.settings = settings.validate()
        self.paths.config.mkdir(parents=True, exist_ok=True)
        tmp_path = self.file_path.with_suffix(".tmp")
        tmp_path.write_text(
            json.dumps(self.settings.to_dict(), indent=2), encoding="utf-8"
        )
        os.replace(tmp_path, self.file_path)
        return self.file_path
