"""Local AI provider adapter for Ollama with model discovery, streaming, and RAM unloading."""
from __future__ import annotations

import base64
import json
import logging
import urllib.error
import urllib.request
from typing import Iterator

from .base import ChatMessage, ProviderHealth, StreamChunk

logger = logging.getLogger("jarvis.intelligence.ollama")


class OllamaProvider:
    name = "ollama"

    def __init__(self, base_url: str = "http://127.0.0.1:11434", default_model: str = "") -> None:
        self.base_url = base_url.rstrip("/")
        self.default_model = default_model

    def update_config(self, base_url: str, default_model: str = "") -> None:
        self.base_url = base_url.rstrip("/")
        self.default_model = default_model

    def _get_json(self, path: str, timeout: float = 3.0) -> dict:
        req = urllib.request.Request(f"{self.base_url}{path}", method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def list_models(self) -> list[str]:
        try:
            data = self._get_json("/api/tags", timeout=3.0)
            models = [m.get("name", "") for m in data.get("models", []) if m.get("name")]
            return models
        except Exception as exc:
            logger.debug("Ollama model discovery failed: %s", exc)
            return []

    def list_running_models(self) -> list[str]:
        try:
            data = self._get_json("/api/ps", timeout=2.5)
            return [m.get("name", "") for m in data.get("models", []) if m.get("name")]
        except Exception:
            return []

    def select_best_model(self, requested: str | None = None) -> str | None:
        available = self.list_models()
        if not available:
            return requested or (self.default_model or None)
        if requested and requested in available:
            return requested
        if self.default_model and self.default_model in available:
            return self.default_model
        # Skip embedding/rerank models, and prefer general chat/instruct models over translation-only models
        non_embed = [m for m in available if not any(t in m.lower() for t in ("embed", "rerank", "bge-"))]
        chat_candidates = [m for m in non_embed if "translate" not in m.lower()]
        if chat_candidates:
            return chat_candidates[0]
        return non_embed[0] if non_embed else available[0]

    def health_check(self) -> ProviderHealth:
        models = self.list_models()
        if not models:
            # Check if service responds at all even with zero models pulled
            try:
                self._get_json("/api/version", timeout=2.0)
                return ProviderHealth(
                    provider=self.name,
                    available=False,
                    models=[],
                    detail="Ollama is running but no local models are pulled yet.",
                )
            except Exception:
                return ProviderHealth(
                    provider=self.name,
                    available=False,
                    models=[],
                    detail=f"Ollama service unreachable at {self.base_url}",
                )
        active = self.select_best_model() or ""
        return ProviderHealth(
            provider=self.name,
            available=True,
            models=models,
            active_model=active,
            detail=f"{len(models)} local model(s) ready",
        )

    def unload_model(self, model: str) -> bool:
        """Ask Ollama to release RAM/VRAM for an idle model (important on 16GB laptops)."""
        if not model:
            return False
        payload = json.dumps({"model": model, "keep_alive": 0}).encode("utf-8")
        req = urllib.request.Request(
            f"{self.base_url}/api/generate",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=5.0) as resp:
                resp.read()
            return True
        except Exception as exc:
            logger.debug("Could not unload Ollama model %s: %s", model, exc)
            return False

    def stream_chat(
        self,
        messages: list[ChatMessage],
        model: str | None = None,
        system_prompt: str = "",
        timeout_sec: int = 90,
    ) -> Iterator[StreamChunk]:
        chosen = self.select_best_model(model)
        if not chosen:
            raise RuntimeError(
                "No local Ollama model available. Start Ollama or pull a model (e.g. ollama pull llama3.2)."
            )

        payload_messages: list[dict] = []
        if system_prompt.strip():
            payload_messages.append({"role": "system", "content": system_prompt.strip()})

        for msg in messages:
            entry: dict = {"role": msg.role, "content": msg.content}
            if msg.image_bytes:
                entry["images"] = [base64.b64encode(msg.image_bytes).decode("ascii")]
            payload_messages.append(entry)

        body = json.dumps(
            {
                "model": chosen,
                "messages": payload_messages,
                "stream": True,
            }
        ).encode("utf-8")

        req = urllib.request.Request(
            f"{self.base_url}/api/chat",
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )

        try:
            with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
                for raw_line in resp:
                    if not raw_line.strip():
                        continue
                    chunk_data = json.loads(raw_line.decode("utf-8"))
                    if chunk_data.get("error"):
                        raise RuntimeError(str(chunk_data["error"]))
                    token = chunk_data.get("message", {}).get("content", "")
                    done = bool(chunk_data.get("done", False))
                    if token or done:
                        yield StreamChunk(
                            text=token,
                            done=done,
                            provider=self.name,
                            model=chosen,
                        )
                    if done:
                        break
        except urllib.error.URLError as exc:
            raise ConnectionError(f"Ollama connection error at {self.base_url}: {exc.reason}") from exc
