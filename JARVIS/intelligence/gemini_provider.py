"""Cloud AI provider adapter for Google Gemini using the official google-genai SDK."""
from __future__ import annotations

import logging
import socket
from typing import Iterator

from security.credentials import CredentialStore

from .base import ChatMessage, ProviderHealth, StreamChunk

logger = logging.getLogger("jarvis.intelligence.gemini")

SECRET_KEY_NAME = "gemini_api_key"
DEFAULT_GEMINI_MODELS = [
    "gemini-2.5-flash",
    "gemini-2.5-pro",
    "gemini-2.5-flash-lite",
]


class GeminiProvider:
    name = "gemini"

    def __init__(
        self,
        credentials: CredentialStore,
        default_model: str = "gemini-2.5-flash",
    ) -> None:
        self.credentials = credentials
        self.default_model = default_model

    def get_api_key(self) -> str | None:
        return self.credentials.get_secret(SECRET_KEY_NAME, env_var="GEMINI_API_KEY")

    def has_api_key(self) -> bool:
        return bool(self.get_api_key())

    def has_network(self, timeout: float = 1.5) -> bool:
        try:
            with socket.create_connection(("generativelanguage.googleapis.com", 443), timeout=timeout):
                return True
        except OSError:
            return False

    def _create_client(self):
        api_key = self.get_api_key()
        if not api_key:
            raise RuntimeError("Gemini API key is not configured.")
        try:
            from google import genai  # type: ignore
        except ImportError as exc:
            raise RuntimeError("google-genai package is not installed.") from exc
        return genai.Client(api_key=api_key)

    def list_models(self) -> list[str]:
        if not self.has_api_key():
            return []
        try:
            client = self._create_client()
            discovered: list[str] = []
            for model in client.models.list():
                name = getattr(model, "name", "") or ""
                short = name.replace("models/", "")
                low = short.lower()
                if (
                    short
                    and "gemini" in low
                    and not any(skip in low for skip in ("embedding", "imagen", "veo", "tts", "aqa"))
                ):
                    discovered.append(short)
            return discovered or list(DEFAULT_GEMINI_MODELS)
        except Exception:
            return list(DEFAULT_GEMINI_MODELS)

    def health_check(self) -> ProviderHealth:
        if not self.has_api_key():
            return ProviderHealth(
                provider=self.name,
                available=False,
                models=[],
                detail="Gemini API key not configured (optional)",
            )
        if not self.has_network():
            return ProviderHealth(
                provider=self.name,
                available=False,
                models=list(DEFAULT_GEMINI_MODELS),
                active_model=self.default_model,
                detail="No internet connection to Gemini endpoint",
            )
        return ProviderHealth(
            provider=self.name,
            available=True,
            models=list(DEFAULT_GEMINI_MODELS),
            active_model=self.default_model,
            detail="Gemini API configured and reachable",
        )

    def stream_chat(
        self,
        messages: list[ChatMessage],
        model: str | None = None,
        system_prompt: str = "",
        timeout_sec: int = 60,
    ) -> Iterator[StreamChunk]:
        from google.genai import types  # type: ignore

        client = self._create_client()
        chosen = model or self.default_model or "gemini-2.5-flash"

        contents: list = []
        for msg in messages:
            parts: list = []
            if msg.content:
                parts.append(types.Part.from_text(text=msg.content))
            if msg.image_bytes:
                parts.append(
                    types.Part.from_bytes(data=msg.image_bytes, mime_type=msg.image_mime)
                )
            role = "model" if msg.role == "assistant" else "user"
            if parts:
                contents.append(types.Content(role=role, parts=parts))

        config = types.GenerateContentConfig(
            system_instruction=system_prompt.strip() or None,
        )

        candidates = [chosen]
        if chosen != "gemini-2.5-flash":
            candidates.append("gemini-2.5-flash")

        last_exc: Exception | None = None
        for idx, candidate_model in enumerate(candidates):
            try:
                stream = client.models.generate_content_stream(
                    model=candidate_model,
                    contents=contents,
                    config=config,
                )
                for chunk in stream:
                    text = getattr(chunk, "text", None) or ""
                    if text:
                        yield StreamChunk(
                            text=text,
                            done=False,
                            provider=self.name,
                            model=candidate_model,
                        )
                yield StreamChunk(text="", done=True, provider=self.name, model=candidate_model)
                return
            except Exception as exc:
                last_exc = exc
                msg = str(exc)
                if "API_KEY_INVALID" in msg or "403" in msg or "PERMISSION_DENIED" in msg:
                    raise PermissionError("Gemini API key was rejected. Please verify your key in Settings.") from exc
                if ("404" in msg or "NOT_FOUND" in msg) and idx + 1 < len(candidates):
                    logger.warning("Gemini model '%s' returned 404; retrying with %s.", candidate_model, candidates[idx + 1])
                    continue
                if "503" in msg or "UNAVAILABLE" in msg:
                    raise RuntimeError("Gemini servers are temporarily busy (503). Falling back to local Ollama if available.") from exc
                if "429" in msg or "RESOURCE_EXHAUSTED" in msg:
                    raise RuntimeError("Gemini rate limit or quota exceeded. Falling back to local AI if available.") from exc
                raise

        if last_exc is not None:
            raise last_exc
