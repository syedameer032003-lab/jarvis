"""Provider-independent AI data structures and abstract interface."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterator, Protocol


@dataclass(frozen=True)
class ChatMessage:
    role: str  # system | user | assistant
    content: str
    image_bytes: bytes | None = None
    image_mime: str = "image/png"


@dataclass(frozen=True)
class StreamChunk:
    text: str
    done: bool = False
    provider: str = ""
    model: str = ""


@dataclass(frozen=True)
class AIResponse:
    text: str
    provider: str
    model: str
    latency_ms: float
    prompt_tokens: int = 0
    completion_tokens: int = 0


@dataclass(frozen=True)
class ProviderHealth:
    provider: str
    available: bool
    models: list[str] = field(default_factory=list)
    active_model: str = ""
    detail: str = ""


class AIProvider(Protocol):
    name: str

    def health_check(self) -> ProviderHealth: ...
    def list_models(self) -> list[str]: ...
    def stream_chat(
        self,
        messages: list[ChatMessage],
        model: str | None = None,
        system_prompt: str = "",
        timeout_sec: int = 60,
    ) -> Iterator[StreamChunk]: ...
