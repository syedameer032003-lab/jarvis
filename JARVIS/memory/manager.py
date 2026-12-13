"""Memory subsystem handling conversations, contextual retrieval, preferences, and user controls."""
from __future__ import annotations

import json
import uuid
from dataclasses import asdict, dataclass
from enum import Enum
from pathlib import Path
from typing import Any

from .database import JarvisDatabase


class MemoryCategory(str, Enum):
    PREFERENCE = "preference"
    LONG_TERM = "long_term"
    PROJECT = "project"
    TASK_HISTORY = "task_history"


@dataclass
class MemoryEntry:
    id: str
    category: MemoryCategory
    project: str
    content: str
    source: str
    confirmed: bool
    confidence: float
    created_at: float
    updated_at: float


class MemoryManager:
    """Manages session context, persistent conversations, curated memories, and audit logs."""

    def __init__(self, db: JarvisDatabase) -> None:
        self.db = db

    # --- Conversations & Messages ---

    def create_conversation(self, title: str = "New Session", project: str = "default") -> str:
        conv_id = uuid.uuid4().hex[:12]
        now = self.db.now()
        self.db.execute(
            "INSERT INTO conversations(id, title, project, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
            (conv_id, title.strip() or "New Session", project, now, now),
        )
        return conv_id

    def list_conversations(self, project: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        if project:
            rows = self.db.fetchall(
                "SELECT * FROM conversations WHERE project = ? ORDER BY updated_at DESC LIMIT ?",
                (project, limit),
            )
        else:
            rows = self.db.fetchall(
                "SELECT * FROM conversations ORDER BY updated_at DESC LIMIT ?",
                (limit,),
            )
        return [dict(r) for r in rows]

    def append_message(
        self,
        conversation_id: str,
        role: str,
        content: str,
        provider: str = "",
        model: str = "",
    ) -> int:
        now = self.db.now()
        cur = self.db.execute(
            """
            INSERT INTO messages(conversation_id, role, content, provider, model, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (conversation_id, role, content, provider, model, now),
        )
        self.db.execute(
            "UPDATE conversations SET updated_at = ? WHERE id = ?",
            (now, conversation_id),
        )
        # Auto-title new conversations from the first user prompt
        if role == "user":
            row = self.db.fetchone(
                "SELECT title FROM conversations WHERE id = ?", (conversation_id,)
            )
            if row and row["title"] == "New Session":
                snippet = " ".join(content.strip().split())[:56]
                if snippet:
                    self.db.execute(
                        "UPDATE conversations SET title = ? WHERE id = ?",
                        (snippet, conversation_id),
                    )
        return int(cur.lastrowid or 0)

    def get_messages(self, conversation_id: str, limit: int = 40) -> list[dict[str, Any]]:
        rows = self.db.fetchall(
            """
            SELECT * FROM (
                SELECT * FROM messages WHERE conversation_id = ?
                ORDER BY created_at DESC, id DESC LIMIT ?
            ) ORDER BY created_at ASC, id ASC
            """,
            (conversation_id, limit),
        )
        return [dict(r) for r in rows]

    def search_history(self, query: str, limit: int = 20) -> list[dict[str, Any]]:
        needle = f"%{query.strip()}%"
        rows = self.db.fetchall(
            """
            SELECT m.*, c.title AS conversation_title, c.project
            FROM messages m
            JOIN conversations c ON c.id = m.conversation_id
            WHERE m.content LIKE ?
            ORDER BY m.created_at DESC
            LIMIT ?
            """,
            (needle, limit),
        )
        return [dict(r) for r in rows]

    def delete_conversation(self, conversation_id: str) -> None:
        self.db.execute("DELETE FROM conversations WHERE id = ?", (conversation_id,))

    # --- Long-Term & Project Memory (Strict Confirmed vs Inferred Separation) ---

    def add_memory(
        self,
        content: str,
        category: MemoryCategory = MemoryCategory.LONG_TERM,
        project: str = "default",
        source: str = "user",
        confirmed: bool = True,
        confidence: float = 1.0,
    ) -> MemoryEntry:
        """Store a memory entry.

        AI-generated assumptions must pass confirmed=False so they are never treated
        as confirmed user facts until reviewed.
        """
        mem_id = uuid.uuid4().hex[:12]
        now = self.db.now()
        clean_content = content.strip()
        self.db.execute(
            """
            INSERT INTO memories(id, category, project, content, source, confirmed, confidence, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                mem_id,
                category.value,
                project,
                clean_content,
                source,
                1 if confirmed else 0,
                float(confidence),
                now,
                now,
            ),
        )
        return MemoryEntry(
            id=mem_id,
            category=category,
            project=project,
            content=clean_content,
            source=source,
            confirmed=confirmed,
            confidence=confidence,
            created_at=now,
            updated_at=now,
        )

    def update_memory(self, memory_id: str, content: str | None = None, confirmed: bool | None = None) -> bool:
        existing = self.db.fetchone("SELECT * FROM memories WHERE id = ?", (memory_id,))
        if not existing:
            return False
        new_content = content.strip() if content is not None else existing["content"]
        new_confirmed = (1 if confirmed else 0) if confirmed is not None else existing["confirmed"]
        self.db.execute(
            "UPDATE memories SET content = ?, confirmed = ?, updated_at = ? WHERE id = ?",
            (new_content, new_confirmed, self.db.now(), memory_id),
        )
        return True

    def delete_memory(self, memory_id: str) -> None:
        self.db.execute("DELETE FROM memories WHERE id = ?", (memory_id,))

    def list_memories(
        self,
        project: str | None = None,
        category: MemoryCategory | None = None,
        confirmed_only: bool = False,
    ) -> list[MemoryEntry]:
        clauses: list[str] = []
        params: list[Any] = []
        if project:
            clauses.append("(project = ? OR project = 'default')")
            params.append(project)
        if category:
            clauses.append("category = ?")
            params.append(category.value)
        if confirmed_only:
            clauses.append("confirmed = 1")
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self.db.fetchall(
            f"SELECT * FROM memories {where} ORDER BY confirmed DESC, updated_at DESC",
            tuple(params),
        )
        return [
            MemoryEntry(
                id=r["id"],
                category=MemoryCategory(r["category"]),
                project=r["project"],
                content=r["content"],
                source=r["source"],
                confirmed=bool(r["confirmed"]),
                confidence=float(r["confidence"]),
                created_at=float(r["created_at"]),
                updated_at=float(r["updated_at"]),
            )
            for r in rows
        ]

    def retrieve_context(self, query: str, project: str = "default", limit: int = 8) -> list[MemoryEntry]:
        """Retrieve confirmed memories relevant to the query and active project."""
        tokens = [t.lower() for t in query.split() if len(t) > 2]
        candidates = self.list_memories(project=project, confirmed_only=True)
        if not tokens:
            return candidates[:limit]

        scored: list[tuple[int, MemoryEntry]] = []
        for entry in candidates:
            haystack = entry.content.lower()
            score = sum(1 for tok in tokens if tok in haystack)
            if entry.project == project:
                score += 1
            if entry.category == MemoryCategory.PREFERENCE:
                score += 1
            if score > 0:
                scored.append((score, entry))
        scored.sort(key=lambda item: (item[0], item[1].updated_at), reverse=True)
        return [item[1] for item in scored[:limit]]

    def export_all(self, export_path: Path) -> Path:
        conversations = self.list_conversations(limit=500)
        for conv in conversations:
            conv["messages"] = self.get_messages(conv["id"], limit=500)
        memories = [asdict(m) | {"category": m.category.value} for m in self.list_memories()]
        payload = {
            "exported_at": self.db.now(),
            "conversations": conversations,
            "memories": memories,
        }
        export_path.parent.mkdir(parents=True, exist_ok=True)
        export_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        return export_path

    def prune_expired(self, retention_days: int) -> int:
        cutoff = self.db.now() - (retention_days * 86400)
        cur = self.db.execute(
            "DELETE FROM conversations WHERE updated_at < ?",
            (cutoff,),
        )
        return int(cur.rowcount or 0)

    # --- Audit & Task Persistence ---

    def record_audit(
        self,
        tool_id: str,
        arguments: dict[str, Any],
        decision: str,
        success: bool,
        output_summary: str,
    ) -> None:
        self.db.execute(
            """
            INSERT INTO audit_logs(tool_id, arguments_json, decision, success, output_summary, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                tool_id,
                json.dumps(arguments, default=str),
                decision,
                1 if success else 0,
                output_summary[:1000],
                self.db.now(),
            ),
        )

    def list_audit_logs(self, limit: int = 100) -> list[dict[str, Any]]:
        rows = self.db.fetchall(
            "SELECT * FROM audit_logs ORDER BY created_at DESC, id DESC LIMIT ?",
            (limit,),
        )
        return [dict(r) for r in rows]

    def save_task(
        self,
        task_id: str,
        objective: str,
        status: str,
        plan: list[dict[str, Any]],
        result_summary: str = "",
    ) -> None:
        now = self.db.now()
        existing = self.db.fetchone("SELECT id FROM tasks WHERE id = ?", (task_id,))
        if existing:
            self.db.execute(
                "UPDATE tasks SET status = ?, plan_json = ?, result_summary = ?, updated_at = ? WHERE id = ?",
                (status, json.dumps(plan), result_summary, now, task_id),
            )
        else:
            self.db.execute(
                """
                INSERT INTO tasks(id, objective, status, plan_json, result_summary, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (task_id, objective, status, json.dumps(plan), result_summary, now, now),
            )

    def list_tasks(self, limit: int = 30) -> list[dict[str, Any]]:
        rows = self.db.fetchall(
            "SELECT * FROM tasks ORDER BY updated_at DESC LIMIT ?",
            (limit,),
        )
        return [dict(r) for r in rows]
