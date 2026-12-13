"""Lightweight background task scheduler backed by SQLite."""
from __future__ import annotations

import json
import threading
import time
import uuid
from dataclasses import dataclass
from typing import Callable

from memory.database import JarvisDatabase


@dataclass
class ScheduledJob:
    id: str
    name: str
    interval_sec: int
    action_type: str
    payload: dict
    enabled: bool = True
    last_run_at: float = 0.0


class AutomationScheduler:
    """Runs enabled periodic jobs in a background daemon thread."""

    def __init__(self, db: JarvisDatabase) -> None:
        self.db = db
        self._handlers: dict[str, Callable[[dict], None]] = {}
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def register_handler(self, action_type: str, handler: Callable[[dict], None]) -> None:
        self._handlers[action_type] = handler

    def add_job(self, name: str, interval_sec: int, action_type: str, payload: dict) -> ScheduledJob:
        job_id = uuid.uuid4().hex[:10]
        now = time.time()
        safe_interval = max(10, int(interval_sec))
        self.db.execute(
            """
            INSERT INTO scheduled_jobs(id, name, interval_sec, action_type, payload_json, enabled, last_run_at, created_at)
            VALUES (?, ?, ?, ?, ?, 1, 0, ?)
            """,
            (job_id, name, safe_interval, action_type, json.dumps(payload), now),
        )
        return ScheduledJob(
            id=job_id,
            name=name,
            interval_sec=safe_interval,
            action_type=action_type,
            payload=payload,
        )

    def list_jobs(self) -> list[ScheduledJob]:
        rows = self.db.fetchall("SELECT * FROM scheduled_jobs ORDER BY created_at DESC")
        return [
            ScheduledJob(
                id=r["id"],
                name=r["name"],
                interval_sec=int(r["interval_sec"]),
                action_type=r["action_type"],
                payload=json.loads(r["payload_json"]),
                enabled=bool(r["enabled"]),
                last_run_at=float(r["last_run_at"]),
            )
            for r in rows
        ]

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._loop, name="jarvis-scheduler", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()

    def _loop(self) -> None:
        while not self._stop_event.is_set():
            now = time.time()
            for job in self.list_jobs():
                if not job.enabled:
                    continue
                if now - job.last_run_at >= job.interval_sec:
                    handler = self._handlers.get(job.action_type)
                    if handler is not None:
                        try:
                            handler(job.payload)
                        except Exception:
                            pass
                    self.db.execute(
                        "UPDATE scheduled_jobs SET last_run_at = ? WHERE id = ?",
                        (now, job.id),
                    )
            self._stop_event.wait(5.0)
