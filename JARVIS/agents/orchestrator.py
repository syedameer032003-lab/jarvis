"""Autonomous task planning, bounded execution, cancellation, and result verification."""
from __future__ import annotations

import logging
import threading
import uuid
from dataclasses import asdict, dataclass, field
from typing import Any

from core.events import EventBus, OrbState
from memory.manager import MemoryManager

from .tooling import ToolExecutionResult, ToolRegistry

logger = logging.getLogger("jarvis.agents.orchestrator")

MAX_STEPS_PER_TASK = 8
MAX_RETRIES_PER_STEP = 1


@dataclass
class PlannedStep:
    step_id: int
    tool_id: str
    arguments: dict[str, Any]
    description: str
    status: str = "pending"  # pending | running | completed | failed | cancelled
    verified: bool = False
    summary: str = ""


@dataclass
class TaskRecord:
    task_id: str
    objective: str
    status: str = "planned"  # planned | running | completed | failed | cancelled
    steps: list[PlannedStep] = field(default_factory=list)
    final_report: str = ""


class AgentOrchestrator:
    """Executes structured multi-step tasks with explicit permission checks and verification."""

    def __init__(
        self,
        registry: ToolRegistry,
        memory: MemoryManager,
        bus: EventBus,
    ) -> None:
        self.registry = registry
        self.memory = memory
        self.bus = bus
        self._cancel_flags: dict[str, threading.Event] = {}
        self._active_tasks: dict[str, TaskRecord] = {}

    def create_task(self, objective: str, steps: list[PlannedStep]) -> TaskRecord:
        bounded = steps[:MAX_STEPS_PER_TASK]
        task_id = uuid.uuid4().hex[:10]
        record = TaskRecord(task_id=task_id, objective=objective, status="planned", steps=bounded)
        self._cancel_flags[task_id] = threading.Event()
        self._active_tasks[task_id] = record
        self._persist(record)
        self.bus.publish("task.updated", task=self._serialize(record))
        return record

    def cancel_task(self, task_id: str) -> bool:
        flag = self._cancel_flags.get(task_id)
        if flag is None:
            return False
        flag.set()
        record = self._active_tasks.get(task_id)
        if record and record.status in {"planned", "running"}:
            record.status = "cancelled"
            record.final_report = "Task cancelled by user."
            self._persist(record)
            self.bus.publish("task.updated", task=self._serialize(record))
        return True

    def execute_task(self, task: TaskRecord) -> TaskRecord:
        cancel_event = self._cancel_flags.setdefault(task.task_id, threading.Event())
        task.status = "running"
        self.bus.publish("orb.state_changed", state=OrbState.EXECUTING)
        self._persist(task)
        self.bus.publish("task.updated", task=self._serialize(task))

        completed_count = 0
        for step in task.steps:
            if cancel_event.is_set():
                step.status = "cancelled"
                task.status = "cancelled"
                task.final_report = f"Cancelled after {completed_count} verified step(s)."
                self._persist(task)
                self.bus.publish("task.updated", task=self._serialize(task))
                self.bus.publish("orb.state_changed", state=OrbState.IDLE)
                return task

            step.status = "running"
            self.bus.publish("task.updated", task=self._serialize(task))

            result: ToolExecutionResult | None = None
            attempts = 0
            while attempts <= MAX_RETRIES_PER_STEP:
                attempts += 1
                result = self.registry.invoke(step.tool_id, step.arguments)
                if result.success and result.verified:
                    break
                if result.decision in {"DENY", "APPROVAL_DECLINED", "INVALID_ARGS"}:
                    break

            assert result is not None
            if result.success and result.verified:
                step.status = "completed"
                step.verified = True
                step.summary = f"Verified ({result.duration_ms} ms)"
                completed_count += 1
            else:
                step.status = "failed"
                step.verified = False
                step.summary = result.error or "Verification failed."
                task.status = "failed"
                task.final_report = (
                    f"Step {step.step_id} ({step.tool_id}) failed: {step.summary}"
                )
                self._persist(task)
                self.bus.publish("task.updated", task=self._serialize(task))
                self.bus.publish("orb.state_changed", state=OrbState.ERROR)
                return task

            self._persist(task)
            self.bus.publish("task.updated", task=self._serialize(task))

        task.status = "completed"
        task.final_report = f"Completed and verified {completed_count}/{len(task.steps)} step(s)."
        self._persist(task)
        self.bus.publish("task.updated", task=self._serialize(task))
        self.bus.publish("orb.state_changed", state=OrbState.IDLE)
        return task

    def _persist(self, task: TaskRecord) -> None:
        self.memory.save_task(
            task_id=task.task_id,
            objective=task.objective,
            status=task.status,
            plan=[asdict(s) for s in task.steps],
            result_summary=task.final_report,
        )

    @staticmethod
    def _serialize(task: TaskRecord) -> dict[str, Any]:
        return {
            "task_id": task.task_id,
            "objective": task.objective,
            "status": task.status,
            "final_report": task.final_report,
            "steps": [asdict(s) for s in task.steps],
        }
