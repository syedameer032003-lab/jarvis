"""Hybrid AI provider interfaces, Ollama local adapter, Gemini cloud adapter, and adaptive router."""
from .base import AIProvider, AIResponse, ChatMessage, ProviderHealth, StreamChunk
from .gemini_provider import GeminiProvider
from .ollama_provider import OllamaProvider
from .router import HybridRouter, RoutingDecision

__all__ = [
    "AIProvider",
    "AIResponse",
    "ChatMessage",
    "GeminiProvider",
    "HybridRouter",
    "OllamaProvider",
    "ProviderHealth",
    "RoutingDecision",
    "StreamChunk",
]
