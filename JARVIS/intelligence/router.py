"""Adaptive hybrid AI router balancing privacy, complexity, availability, and user preference."""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Iterator

from config.settings import AISettings

from .base import ChatMessage, ProviderHealth, StreamChunk
from .gemini_provider import GeminiProvider
from .ollama_provider import OllamaProvider

logger = logging.getLogger("jarvis.intelligence.router")

PRIVATE_DATA_PATTERNS = re.compile(
    r"\b(password|passwd|secret|credential|private|ssn|tax|bank|salary|confidential|local\s+file|medical)\b",
    re.I,
)
HIGH_COMPLEXITY_PATTERNS = re.compile(
    r"\b(architect|architecture|deep\s+dive|multi-step|refactor|debug\s+entire|research\s+report|compare\s+frameworks)\b",
    re.I,
)


@dataclass(frozen=True)
class RoutingDecision:
    provider_name: str  # ollama | gemini
    model: str
    reason: str
    privacy_restricted: bool


class HybridRouter:
    """Selects between local Ollama and cloud Gemini based on policy, privacy, and health."""

    def __init__(
        self,
        settings: AISettings,
        ollama: OllamaProvider,
        gemini: GeminiProvider,
    ) -> None:
        self.settings = settings
        self.ollama = ollama
        self.gemini = gemini

    def update_settings(self, settings: AISettings) -> None:
        self.settings = settings
        self.ollama.update_config(settings.ollama_url, settings.ollama_model)
        self.gemini.default_model = settings.gemini_model

    def status_snapshot(self) -> dict[str, ProviderHealth]:
        return {
            "ollama": self.ollama.health_check(),
            "gemini": self.gemini.health_check(),
        }

    def decide(
        self,
        prompt: str,
        explicit_provider: str | None = None,
        has_image: bool = False,
    ) -> RoutingDecision:
        mode = (explicit_provider or self.settings.routing_mode).lower()
        is_private = bool(PRIVATE_DATA_PATTERNS.search(prompt)) and not self.settings.allow_cloud_for_private
        is_complex = bool(HIGH_COMPLEXITY_PATTERNS.search(prompt)) or len(prompt) > 1200

        ollama_health = self.ollama.health_check()
        gemini_health = self.gemini.health_check()

        # Respect strict privacy boundary first
        if is_private and mode == "auto":
            if ollama_health.available:
                return RoutingDecision(
                    provider_name="ollama",
                    model=ollama_health.active_model,
                    reason="Privacy-sensitive query kept strictly on local Ollama.",
                    privacy_restricted=True,
                )
            raise RuntimeError(
                "Query contains sensitive/private terms and cloud usage is restricted, "
                "but local Ollama is unavailable."
            )

        if mode == "local":
            if not ollama_health.available:
                raise RuntimeError(ollama_health.detail)
            return RoutingDecision(
                provider_name="ollama",
                model=ollama_health.active_model,
                reason="Manual local provider selected.",
                privacy_restricted=is_private,
            )

        if mode == "cloud":
            if is_private:
                raise PermissionError(
                    "Cloud routing blocked: query contains private data and 'Allow cloud for private' is disabled."
                )
            if not gemini_health.available:
                raise RuntimeError(gemini_health.detail)
            chosen_model = (
                self.settings.gemini_complex_model if is_complex else self.settings.gemini_model
            )
            return RoutingDecision(
                provider_name="gemini",
                model=chosen_model,
                reason="Manual cloud provider selected.",
                privacy_restricted=False,
            )

        # Auto routing: Local-first by default; escalate to Gemini for multimodal or complex tasks when available
        if has_image and gemini_health.available:
            # Prefer Gemini vision unless local model is explicitly multimodal (e.g. llava/qwen-vl)
            local_model = (ollama_health.active_model or "").lower()
            if not any(tag in local_model for tag in ("vl", "llava", "vision", "minicpm")):
                return RoutingDecision(
                    provider_name="gemini",
                    model=self.settings.gemini_model,
                    reason="Vision query routed to Gemini multimodal model.",
                    privacy_restricted=False,
                )

        if is_complex and gemini_health.available and not is_private:
            return RoutingDecision(
                provider_name="gemini",
                model=self.settings.gemini_complex_model,
                reason="High-complexity reasoning routed to Gemini.",
                privacy_restricted=False,
            )

        if ollama_health.available:
            return RoutingDecision(
                provider_name="ollama",
                model=ollama_health.active_model,
                reason="Local-first default routed to Ollama.",
                privacy_restricted=is_private,
            )

        if gemini_health.available:
            return RoutingDecision(
                provider_name="gemini",
                model=self.settings.gemini_model,
                reason="Ollama unavailable; fell back to Gemini cloud.",
                privacy_restricted=False,
            )

        raise RuntimeError(
            "No AI provider is currently available. Start Ollama locally or configure a Gemini API key in Settings."
        )

    def stream_response(
        self,
        messages: list[ChatMessage],
        system_prompt: str = "",
        explicit_provider: str | None = None,
    ) -> tuple[RoutingDecision, Iterator[StreamChunk]]:
        last_user = next((m for m in reversed(messages) if m.role == "user"), ChatMessage(role="user", content=""))
        decision = self.decide(
            prompt=last_user.content,
            explicit_provider=explicit_provider,
            has_image=last_user.image_bytes is not None,
        )
        mode = (explicit_provider or self.settings.routing_mode).lower()

        def _invoke_provider(provider_name: str, model_name: str) -> Iterator[StreamChunk]:
            if provider_name == "ollama":
                return self.ollama.stream_chat(
                    messages=messages,
                    model=model_name,
                    system_prompt=system_prompt,
                    timeout_sec=self.settings.ollama_timeout_sec,
                )
            return self.gemini.stream_chat(
                messages=messages,
                model=model_name,
                system_prompt=system_prompt,
                timeout_sec=self.settings.gemini_timeout_sec,
            )

        primary_iter = _invoke_provider(decision.provider_name, decision.model)
        if mode != "auto" or decision.privacy_restricted:
            return decision, primary_iter

        def _resilient_stream() -> Iterator[StreamChunk]:
            emitted_any = False
            try:
                for chunk in primary_iter:
                    if chunk.text:
                        emitted_any = True
                    yield chunk
                return
            except Exception as primary_exc:
                if emitted_any:
                    raise
                fallback_name = "ollama" if decision.provider_name == "gemini" else "gemini"
                fallback_health = (
                    self.ollama.health_check() if fallback_name == "ollama" else self.gemini.health_check()
                )
                if not fallback_health.available:
                    raise primary_exc
                logger.warning(
                    "%s failed (%s); automatically falling back to %s (%s).",
                    decision.provider_name,
                    primary_exc,
                    fallback_name,
                    fallback_health.active_model,
                )
                fb_model = fallback_health.active_model or (
                    self.settings.gemini_model if fallback_name == "gemini" else ""
                )
                for chunk in _invoke_provider(fallback_name, fb_model):
                    yield chunk

        return decision, _resilient_stream()
