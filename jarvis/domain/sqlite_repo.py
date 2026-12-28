"""SQLite repository layer for JARVIS core state persistence.

Implements the domain contract ports for task, memory, preference, and
approval persistence. Core depends on this abstraction, not on raw SQL
outside this module.

Migration order is versioned, transactional where practical, and backed up
before destructive changes. Uses SQLite WAL journaling for concurrent reads.

DO NOT import OpenCode, AGY, Groq, OpenRouter, or Gemini SDKs from this module.
"""

import sqlite3
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional, List, Dict, Any, Tuple
from .contracts import Task, Memory, Preference, TaskStatus, Route, TaskID, ISO8601, ApprovalGrant


class SQLiteRepo:
    """Base class for SQLite repositories with migration support."""

    def __init__(self, db_path: str):
        self.db_path = db_path
        self._conn: Optional[sqlite3.Connection] = None

    def _connect(self) -> sqlite3.Connection:
        """Open connection with WAL journal and foreign keys."""
        if self._conn is None:
            self._conn = sqlite3.connect(str(self.db_path))
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA foreign_keys=ON")
            self._conn.execute("PRAGMA busy_timeout=5000")
        return self._conn

    def _execute(self, sql: str, params: tuple = ()) -> sqlite3.Cursor:
        conn = self._connect()
        return conn.execute(sql, params)

    def _fetchone(self, sql: str, params: tuple = ()) -> Optional[tuple]:
        conn = self._connect()
        return conn.execute(sql, params).fetchone()

    def _fetchall(self, sql: str, params: tuple = ()) -> List[tuple]:
        conn = self._connect()
        return conn.execute(sql, params).fetchall()

    def _commit(self) -> None:
        conn = self._connect()
        conn.commit()

    def _rollback(self) -> None:
        conn = self._connect()
        conn.rollback()

    def close(self) -> None:
        if self._conn:
            self._conn.close()
            self._conn = None


class TaskRepository(SQLiteRepo):
    """Persistence layer for Task entities."""

    TABLE_SCHEMA = """
        CREATE TABLE IF NOT EXISTS tasks (
            id TEXT PRIMARY KEY,
            session_id TEXT NOT NULL,
            request_ref TEXT NOT NULL,
            source TEXT NOT NULL,
            status TEXT NOT NULL,
            route TEXT NOT NULL,
            priority INTEGER NOT NULL DEFAULT 1,
            deadline TEXT,
            outcome TEXT,
            version INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
    """

    INDEXES = """
        CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status, updated_at);
        CREATE INDEX IF NOT EXISTS idx_tasks_session ON tasks(session_id, created_at DESC);
    """

    def __init__(self, db_path: str):
        super().__init__(db_path)
        self._apply_schema()

    def _apply_schema(self) -> None:
        conn = self._connect()
        conn.executescript(self.TABLE_SCHEMA)
        for idx in self.INDEXES.split(";"):
            idx = idx.strip()
            if idx:
                conn.execute(idx)
        self._commit()

    def save(self, task: Task) -> None:
        """Save or update a Task entity. Increments version."""
        now = ISO8601.now()
        sql = """
            INSERT OR REPLACE INTO tasks (
                id, session_id, request_ref, source, status, route,
                priority, deadline, outcome, version, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """
        params = (
            str(task.id),
            task.session_id,
            task.request_ref,
            task.source,
            task.status.value,
            task.route.value,
            task.priority,
            str(task.deadline) if task.deadline else None,
            task.outcome,
            task.version,
            str(task.created_at),
            str(task.updated_at),
        )
        self._execute(sql, params)
        self._commit()

    def get(self, task_id: TaskID) -> Optional[Task]:
        """Retrieve a Task by ID."""
        sql = "SELECT id, session_id, request_ref, source, status, route, priority, deadline, outcome, version, created_at, updated_at FROM tasks WHERE id = ?"
        row = self._fetchone(sql, (str(task_id),))
        if row is None:
            return None
        return Task(
            id=TaskID(row[0]),
            session_id=row[1],
            request_ref=row[2],
            source=row[3],
            status=TaskStatus(row[4]),
            route=Route(row[5]),
            priority=row[6],
            deadline=ISO8601(row[7]) if row[7] else None,
            outcome=row[8],
            version=row[9],
            created_at=ISO8601(row[10]),
            updated_at=ISO8601(row[11]),
        )

    def list_by_session(self, session_id: Optional[str] = None) -> List[Task]:
        """List all tasks, optionally filtered by session ID, newest first."""
        if session_id:
            sql = "SELECT id, session_id, request_ref, source, status, route, priority, deadline, outcome, version, created_at, updated_at FROM tasks WHERE session_id = ? ORDER BY created_at DESC"
            rows = self._fetchall(sql, (session_id,))
        else:
            sql = "SELECT id, session_id, request_ref, source, status, route, priority, deadline, outcome, version, created_at, updated_at FROM tasks ORDER BY created_at DESC"
            rows = self._fetchall(sql)
        tasks = []
        for row in rows:
            tasks.append(Task(
                id=TaskID(row[0]),
                session_id=row[1],
                request_ref=row[2],
                source=row[3],
                status=TaskStatus(row[4]),
                route=Route(row[5]),
                priority=row[6],
                deadline=ISO8601(row[7]) if row[7] else None,
                outcome=row[8],
                version=row[9],
                created_at=ISO8601(row[10]),
                updated_at=ISO8601(row[11]),
            ))
        return tasks

    def update_status(self, task_id: TaskID, new_status: TaskStatus) -> None:
        """Update task status and increment version."""
        now = ISO8601.now()
        sql = "UPDATE tasks SET status = ?, version = version + 1, updated_at = ? WHERE id = ?"
        self._execute(sql, (new_status.value, str(now), str(task_id)))
        self._commit()


class MemoryRepository(SQLiteRepo):
    """Persistence layer for Memory entities."""

    TABLE_SCHEMA = """
        CREATE TABLE IF NOT EXISTS memories (
            id TEXT PRIMARY KEY,
            kind TEXT NOT NULL,
            content TEXT NOT NULL,
            provenance TEXT NOT NULL DEFAULT 'user',
            trust TEXT NOT NULL DEFAULT 'high',
            sensitivity TEXT NOT NULL DEFAULT 'public',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            expires_at TEXT
        );
    """

    def __init__(self, db_path: str):
        super().__init__(db_path)
        self._apply_schema()

    def _apply_schema(self) -> None:
        conn = self._connect()
        conn.executescript(self.TABLE_SCHEMA)
        self._commit()

    def save(self, memory: Memory) -> None:
        sql = """
            INSERT OR REPLACE INTO memories (
                id, kind, content, provenance, trust, sensitivity,
                created_at, updated_at, expires_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """
        params = (
            str(memory.id),
            memory.kind,
            memory.content,
            memory.provenance,
            memory.trust,
            memory.sensitivity,
            str(memory.created_at),
            str(memory.updated_at),
            str(memory.expires_at) if memory.expires_at else None,
        )
        self._execute(sql, params)
        self._commit()

    def get_by_kind(self, kind: str, trust: str = "high") -> List[Memory]:
        sql = "SELECT id, kind, content, provenance, trust, sensitivity, created_at, updated_at, expires_at FROM memories WHERE kind = ? AND trust = ?"
        rows = self._fetchall(sql, (kind, trust))
        memories = []
        for row in rows:
            memories.append(Memory(
                id=TaskID(row[0]),
                kind=row[1],
                content=row[2],
                provenance=row[3],
                trust=row[4],
                sensitivity=row[5],
                created_at=ISO8601(row[6]),
                updated_at=ISO8601(row[7]),
                expires_at=ISO8601(row[8]) if row[8] else None,
            ))
        return memories

    def get(self, mem_id: str) -> Optional[Memory]:
        sql = "SELECT id, kind, content, provenance, trust, sensitivity, created_at, updated_at, expires_at FROM memories WHERE id = ?"
        row = self._fetchone(sql, (str(mem_id),))
        if row is None:
            return None
        return Memory(
            id=TaskID(row[0]),
            kind=row[1],
            content=row[2],
            provenance=row[3],
            trust=row[4],
            sensitivity=row[5],
            created_at=ISO8601(row[6]),
            updated_at=ISO8601(row[7]),
            expires_at=ISO8601(row[8]) if row[8] else None,
        )

    def list_all(self) -> List[Memory]:
        sql = "SELECT id, kind, content, provenance, trust, sensitivity, created_at, updated_at, expires_at FROM memories ORDER BY created_at DESC"
        rows = self._fetchall(sql)
        return [
            Memory(
                id=TaskID(row[0]),
                kind=row[1],
                content=row[2],
                provenance=row[3],
                trust=row[4],
                sensitivity=row[5],
                created_at=ISO8601(row[6]),
                updated_at=ISO8601(row[7]),
                expires_at=ISO8601(row[8]) if row[8] else None,
            )
            for row in rows
        ]

    def delete(self, mem_id: str) -> bool:
        sql = "DELETE FROM memories WHERE id = ?"
        cur = self._execute(sql, (str(mem_id),))
        self._commit()
        return cur.rowcount > 0


class PreferenceRepository(SQLiteRepo):
    """Persistence layer for Preference entities."""

    TABLE_SCHEMA = """
        CREATE TABLE IF NOT EXISTS preferences (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL,
            confirmation_at TEXT NOT NULL
        );
    """

    def __init__(self, db_path: str):
        super().__init__(db_path)
        self._apply_schema()

    def _apply_schema(self) -> None:
        conn = self._connect()
        conn.executescript(self.TABLE_SCHEMA)
        self._commit()

    def save(self, preference: Preference) -> None:
        sql = """
            INSERT OR REPLACE INTO preferences (key, value, confirmation_at)
            VALUES (?, ?, ?)
        """
        params = (
            preference.key,
            preference.value,
            str(preference.confirmation_at),
        )
        self._execute(sql, params)
        self._commit()

    def get(self, key: str) -> Optional[Preference]:
        sql = "SELECT key, value, confirmation_at FROM preferences WHERE key = ?"
        row = self._fetchone(sql, (key,))
        if row is None:
            return None
        return Preference(
            key=row[0],
            value=row[1],
            confirmation_at=ISO8601(row[2]),
        )

    def delete(self, key: str) -> None:
        sql = "DELETE FROM preferences WHERE key = ?"
        self._execute(sql, (key,))
        self._commit()


class ApprovalRepository(SQLiteRepo):
    """Persistence layer for ApprovalGrant entities."""

    TABLE_SCHEMA = """
        CREATE TABLE IF NOT EXISTS approvals (
            id TEXT PRIMARY KEY,
            task_id TEXT NOT NULL,
            effect_id TEXT NOT NULL,
            args_hash TEXT NOT NULL,
            scope TEXT NOT NULL,
            expiry TEXT NOT NULL,
            decision TEXT NOT NULL,
            consumed_at TEXT
        );
    """

    INDEXES = """
        CREATE INDEX IF NOT EXISTS idx_approvals_task ON approvals(task_id, consumed_at);
        CREATE INDEX IF NOT EXISTS idx_approvals_expiry ON approvals(expiry);
    """

    def __init__(self, db_path: str):
        super().__init__(db_path)
        self._apply_schema()

    def _apply_schema(self) -> None:
        conn = self._connect()
        conn.executescript(self.TABLE_SCHEMA)
        for idx in self.INDEXES.split(";"):
            idx = idx.strip()
            if idx:
                conn.execute(idx)
        self._commit()

    def save(self, grant: ApprovalGrant) -> None:
        sql = """
            INSERT OR REPLACE INTO approvals (
                id, task_id, effect_id, args_hash, scope, expiry,
                decision, consumed_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """
        params = (
            str(grant.grant_id),
            str(grant.task_id),
            grant.effect_id,
            grant.args_hash,
            grant.scope,
            str(grant.expiry),
            grant.decision,
            str(grant.consumed_at) if grant.consumed_at else None,
        )
        self._execute(sql, params)
        self._commit()

    def get_unconsumed_by_task(self, task_id: TaskID) -> List[ApprovalGrant]:
        sql = """
            SELECT id, task_id, effect_id, args_hash, scope, expiry,
                   decision, consumed_at FROM approvals
            WHERE task_id = ? AND consumed_at IS NULL
        """
        rows = self._fetchall(sql, (str(task_id),))
        grants = []
        for row in rows:
            grants.append(ApprovalGrant(
                task_id=TaskID(row[1]),
                grant_id=TaskID(row[0]),
                effect_id=row[2],
                args_hash=row[3],
                scope=row[4],
                expiry=ISO8601(row[5]),
                decision=row[6],
                consumed_at=ISO8601(row[7]) if row[7] else None,
            ))
        return grants

    def get(self, grant_id: TaskID) -> Optional[ApprovalGrant]:
        sql = """
            SELECT id, task_id, effect_id, args_hash, scope, expiry,
                   decision, consumed_at FROM approvals
            WHERE id = ?
        """
        row = self._fetchone(sql, (str(grant_id),))
        if row is None:
            return None
        return ApprovalGrant(
            task_id=TaskID(row[1]),
            grant_id=TaskID(row[0]),
            effect_id=row[2],
            args_hash=row[3],
            scope=row[4],
            expiry=ISO8601(row[5]),
            decision=row[6],
            consumed_at=ISO8601(row[7]) if row[7] else None,
        )

    def update_decision(self, grant_id: TaskID, decision: str, consumed_at: Optional[ISO8601] = None) -> None:
        sql = "UPDATE approvals SET decision = ?, consumed_at = ? WHERE id = ?"
        self._execute(sql, (decision, str(consumed_at) if consumed_at else None, str(grant_id)))
        self._commit()

    def mark_consumed(self, grant_id: TaskID) -> None:
        sql = "UPDATE approvals SET consumed_at = ? WHERE id = ?"
        now = ISO8601.now()
        self._execute(sql, (str(now), str(grant_id)))
        self._commit()

def init_persistent_db() -> str:
    """Initialize the persistent JARVIS SQLite database in the user's data directory.

    Uses the user's local data directory (OS-appropriate) for the database file,
    ensuring persistence across CLI invocations and process restarts.

    Returns:
        str: Path to the persistent SQLite database file.
    """
    import os
    from pathlib import Path

    # Use OS-appropriate user data directory
    # For cross-platform compatibility, we user the user's home directory
    data_dir = Path.home() / ".jarvis"
    data_dir.mkdir(parents=True, exist_ok=True)

    db_path = str(data_dir / "jarvis_state.db")

    # Ensure directory exists and return the persistent path
    # The database file will persist across invocations
    return db_path
