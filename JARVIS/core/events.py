"""Thread-safe event bus and canonical orb states for JARVIS."""
from __future__ import annotations

import threading
import time
from collections import defaultdict
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable


class OrbState(str, Enum):
    IDLE = "IDLE"
    LISTENING = "LISTENING"
    PROCESSING = "PROCESSING"
    REASONING = "REASONING"
    SPEAKING = "SPEAKING"
    EXECUTING = "EXECUTING"
    APPROVAL = "APPROVAL"
    ERROR = "ERROR"


@dataclass(frozen=True)
class JarvisEvent:
    topic: str
    payload: dict[str, Any] = field(default_factory=dict)
    timestamp: float = field(default_factory=time.time)


EventHandler = Callable[[JarvisEvent], None]


class EventBus:
    """Thread-safe publish/subscribe bus decoupling workers from the UI thread."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._subscribers: dict[str, list[EventHandler]] = defaultdict(list)

    def subscribe(self, topic: str, handler: EventHandler) -> Callable[[], None]:
        with self._lock:
            if handler not in self._subscribers[topic]:
                self._subscribers[topic].append(handler)

        def unsubscribe() -> None:
            with self._lock:
                handlers = self._subscribers.get(topic)
                if handlers and handler in handlers:
                    handlers.remove(handler)

        return unsubscribe

    def publish(self, topic: str, **payload: Any) -> JarvisEvent:
        event = JarvisEvent(topic=topic, payload=payload)
        with self._lock:
            handlers = list(self._subscribers.get(topic, [])) + list(
                self._subscribers.get("*", [])
            )
        for handler in handlers:
            try:
                handler(event)
            except Exception:
                # Individual subscriber failures must not disrupt event delivery.
                continue
        return event
