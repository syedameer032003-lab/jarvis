"""SQLite storage engine for JARVIS user data, conversations, memory, tasks, and audit logs."""
from __future__ import annotations

import shutil
import sqlite3
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from core.paths import AppPaths

SCHEMA_VERSION = 1

SCHEMA_SQL = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS schema_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS conversations (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    project TEXT NOT NULL DEFAULT 'default',
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id TEXT NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    provider TEXT DEFAULT '',
    model TEXT DEFAULT '',
    created_at REAL NOT NULL,
    FOREIGN KEY (conversation_id) REFERENCES conversations(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_messages_conv_time
    ON messages(conversation_id, created_at);

CREATE TABLE IF NOT EXISTS memories (
    id TEXT PRIMARY KEY,
    category TEXT NOT NULL,
    project TEXT NOT NULL DEFAULT 'default',
    content TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'user',
    confirmed INTEGER NOT NULL DEFAULT 0,
    confidence REAL NOT NULL DEFAULT 1.0,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_memories_category_project
    ON memories(category, project, confirmed);

CREATE TABLE IF NOT EXISTS tasks (
    id TEXT PRIMARY KEY,
    objective TEXT NOT NULL,
    status TEXT NOT NULL,
    plan_json TEXT NOT NULL,
    result_summary TEXT DEFAULT '',
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tool_id TEXT NOT NULL,
    arguments_json TEXT NOT NULL,
    decision TEXT NOT NULL,
    success INTEGER NOT NULL,
    output_summary TEXT NOT NULL,
    created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS scheduled_jobs (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    interval_sec INTEGER NOT NULL,
    action_type TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1,
    last_run_at REAL DEFAULT 0,
    created_at REAL NOT NULL
);
"""


class JarvisDatabase:
    """Thread-safe SQLite database wrapper with atomic backup and recovery."""

    def __init__(self, paths: AppPaths) -> None:
        self.paths = paths
        self.db_path: Path = paths.database / "jarvis.db"
        self._lock = threading.RLock()
        self._conn: sqlite3.Connection | None = None
        self.initialize()

    def initialize(self) -> None:
        self.paths.database.mkdir(parents=True, exist_ok=True)
        with self._lock:
            self._conn = sqlite3.connect(
                str(self.db_path),
                check_same_thread=False,
                isolation_level=None,
            )
            self._conn.row_factory = sqlite3.Row
            self._conn.executescript(SCHEMA_SQL)
            self._conn.execute(
                "INSERT OR REPLACE INTO schema_meta(key, value) VALUES ('schema_version', ?)",
                (str(SCHEMA_VERSION),),
            )

    @property
    def connection(self) -> sqlite3.Connection:
        if self._conn is None:
            self.initialize()
        assert self._conn is not None
        return self._conn

    def execute(self, sql: str, params: tuple = ()) -> sqlite3.Cursor:
        with self._lock:
            return self.connection.execute(sql, params)

    def fetchall(self, sql: str, params: tuple = ()) -> list[sqlite3.Row]:
        with self._lock:
            cur = self.connection.execute(sql, params)
            return cur.fetchall()

    def fetchone(self, sql: str, params: tuple = ()) -> sqlite3.Row | None:
        with self._lock:
            cur = self.connection.execute(sql, params)
            return cur.fetchone()

    def create_backup(self, label: str = "manual") -> Path:
        self.paths.backups.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        backup_file = self.paths.backups / f"jarvis_{label}_{stamp}.db"
        with self._lock:
            dst = sqlite3.connect(str(backup_file))
            try:
                self.connection.backup(dst)
            finally:
                dst.close()
        return backup_file

    def restore_backup(self, backup_file: Path) -> None:
        if not backup_file.exists():
            raise FileNotFoundError(f"Backup not found: {backup_file}")
        with self._lock:
            self.close()
            shutil.copy2(backup_file, self.db_path)
            self.initialize()

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None

    @staticmethod
    def now() -> float:
        return time.time()
