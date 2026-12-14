"""SQLite-backed personal memory system for JARVIS.

Stores user profile/name, preferences, conversation history, notes, and
tasks/reminders with full thread-safe CRUD operations so users can view,
edit, and delete memories from both voice commands and the GUI Memory Manager.
"""

from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator


class MemoryManager:
    """Thread-safe SQLite storage for JARVIS personal memory."""

    def __init__(self, db_path: Path | str) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    @contextmanager
    def _session(self) -> Iterator[sqlite3.Connection]:
        """Provide a thread-safe SQLite connection that commits and closes cleanly."""
        with self._lock:
            conn = self._connect()
            try:
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()

    def _init_db(self) -> None:
        """Create tables if they do not already exist."""
        with self._session() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS preferences (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS conversations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    role TEXT NOT NULL CHECK(role IN ('user', 'assistant', 'system')),
                    content TEXT NOT NULL,
                    language TEXT NOT NULL DEFAULT 'en',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS notes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS tasks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    due_time TEXT DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending', 'completed')),
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                """
            )
            now = self._now()
            # Ensure primary owner identity & verified profile are permanently stored in SQLite
            defaults = (
                ("user_name", "Govind Kumar"),
                ("owner_name", "Govind Kumar"),
                ("education", "B.Tech student"),
                ("college", "Bansal Institute of Science and Technology, Bhopal"),
                ("branch", "Computer Science and Engineering with specialization in AIML"),
                ("career_interest", "AI/ML Developer"),
            )
            for pref_key, pref_val in defaults:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO preferences (key, value, updated_at)
                    VALUES (?, ?, ?)
                    """,
                    (pref_key, pref_val, now),
                )
            conn.commit()

    @staticmethod
    def _now() -> str:
        return datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    # ------------------------------------------------------------------
    # Profile & Preferences
    # ------------------------------------------------------------------

    def get_user_name(self) -> str | None:
        """Return the stored user name, if set."""
        return self.get_preference("user_name")

    def set_user_name(self, name: str) -> None:
        """Save or update the user's preferred name."""
        self.set_preference("user_name", name.strip())

    def set_preference(self, key: str, value: str) -> None:
        """Insert or update a personal preference key-value pair."""
        clean_key = key.strip().lower().replace(" ", "_")
        clean_val = value.strip()
        if not clean_key:
            raise ValueError("Preference key cannot be empty.")
        now = self._now()
        with self._session() as conn:
            conn.execute(
                """
                INSERT INTO preferences (key, value, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    value = excluded.value,
                    updated_at = excluded.updated_at
                """,
                (clean_key, clean_val, now),
            )
            conn.commit()

    def get_preference(self, key: str, default: str | None = None) -> str | None:
        """Fetch a single preference value by key."""
        clean_key = key.strip().lower().replace(" ", "_")
        with self._session() as conn:
            row = conn.execute(
                "SELECT value FROM preferences WHERE key = ?",
                (clean_key,),
            ).fetchone()
            return row["value"] if row else default

    def get_all_preferences(self) -> list[dict[str, Any]]:
        """Return all stored preferences sorted alphabetically."""
        with self._session() as conn:
            rows = conn.execute(
                "SELECT key, value, updated_at FROM preferences ORDER BY key ASC"
            ).fetchall()
            return [dict(r) for r in rows]

    def delete_preference(self, key: str) -> bool:
        """Delete a preference by key. Returns True if a row was removed."""
        clean_key = key.strip().lower().replace(" ", "_")
        with self._session() as conn:
            cur = conn.execute("DELETE FROM preferences WHERE key = ?", (clean_key,))
            conn.commit()
            return cur.rowcount > 0

    # ------------------------------------------------------------------
    # Conversation History
    # ------------------------------------------------------------------

    def add_message(self, role: str, content: str, language: str = "en") -> int:
        """Persist a chat message and return its new row ID."""
        if role not in ("user", "assistant", "system"):
            role = "user"
        now = self._now()
        with self._session() as conn:
            cur = conn.execute(
                """
                INSERT INTO conversations (role, content, language, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (role, content.strip(), language, now),
            )
            conn.commit()
            return int(cur.lastrowid)

    def get_recent_messages(self, limit: int = 16) -> list[dict[str, Any]]:
        """Return the most recent `limit` messages in chronological order."""
        with self._session() as conn:
            rows = conn.execute(
                """
                SELECT id, role, content, language, created_at
                FROM conversations
                ORDER BY id DESC
                LIMIT ?
                """,
                (max(1, limit),),
            ).fetchall()
            return [dict(r) for r in reversed(rows)]

    def get_all_messages(self, limit: int = 200) -> list[dict[str, Any]]:
        """Return conversation messages for display in the Memory Manager."""
        with self._session() as conn:
            rows = conn.execute(
                """
                SELECT id, role, content, language, created_at
                FROM conversations
                ORDER BY id DESC
                LIMIT ?
                """,
                (max(1, limit),),
            ).fetchall()
            return [dict(r) for r in rows]

    def delete_message(self, message_id: int) -> bool:
        """Delete a single conversation message by ID."""
        with self._session() as conn:
            cur = conn.execute("DELETE FROM conversations WHERE id = ?", (message_id,))
            conn.commit()
            return cur.rowcount > 0

    def clear_conversations(self) -> int:
        """Delete all conversation history and return deleted row count."""
        with self._session() as conn:
            cur = conn.execute("DELETE FROM conversations")
            conn.commit()
            return cur.rowcount

    # ------------------------------------------------------------------
    # Notes
    # ------------------------------------------------------------------

    def add_note(self, title: str, content: str) -> int:
        """Create a new note and return its ID."""
        now = self._now()
        clean_title = title.strip() or "Untitled Note"
        with self._session() as conn:
            cur = conn.execute(
                """
                INSERT INTO notes (title, content, created_at, updated_at)
                VALUES (?, ?, ?, ?)
                """,
                (clean_title, content.strip(), now, now),
            )
            conn.commit()
            return int(cur.lastrowid)

    def get_notes(self) -> list[dict[str, Any]]:
        """Return all notes ordered newest first."""
        with self._session() as conn:
            rows = conn.execute(
                "SELECT id, title, content, created_at, updated_at FROM notes ORDER BY id DESC"
            ).fetchall()
            return [dict(r) for r in rows]

    def update_note(self, note_id: int, title: str, content: str) -> bool:
        """Edit an existing note by ID."""
        now = self._now()
        with self._session() as conn:
            cur = conn.execute(
                """
                UPDATE notes
                SET title = ?, content = ?, updated_at = ?
                WHERE id = ?
                """,
                (title.strip() or "Untitled Note", content.strip(), now, note_id),
            )
            conn.commit()
            return cur.rowcount > 0

    def delete_note(self, note_id: int) -> bool:
        """Delete a note by ID."""
        with self._session() as conn:
            cur = conn.execute("DELETE FROM notes WHERE id = ?", (note_id,))
            conn.commit()
            return cur.rowcount > 0

    # ------------------------------------------------------------------
    # Tasks & Reminders
    # ------------------------------------------------------------------

    def add_task(self, title: str, due_time: str = "") -> int:
        """Add a task or reminder and return its ID."""
        now = self._now()
        with self._session() as conn:
            cur = conn.execute(
                """
                INSERT INTO tasks (title, due_time, status, created_at, updated_at)
                VALUES (?, ?, 'pending', ?, ?)
                """,
                (title.strip(), due_time.strip(), now, now),
            )
            conn.commit()
            return int(cur.lastrowid)

    def get_tasks(self, status: str | None = None) -> list[dict[str, Any]]:
        """Return tasks, optionally filtered by 'pending' or 'completed'."""
        with self._session() as conn:
            if status in ("pending", "completed"):
                rows = conn.execute(
                    """
                    SELECT id, title, due_time, status, created_at, updated_at
                    FROM tasks WHERE status = ?
                    ORDER BY id DESC
                    """,
                    (status,),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT id, title, due_time, status, created_at, updated_at
                    FROM tasks
                    ORDER BY CASE WHEN status = 'pending' THEN 0 ELSE 1 END, id DESC
                    """
                ).fetchall()
            return [dict(r) for r in rows]

    def update_task(
        self,
        task_id: int,
        title: str | None = None,
        due_time: str | None = None,
        status: str | None = None,
    ) -> bool:
        """Update title, due_time, and/or status of a task."""
        with self._session() as conn:
            row = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
            if not row:
                return False
            new_title = title.strip() if title is not None else row["title"]
            new_due = due_time.strip() if due_time is not None else row["due_time"]
            new_status = status if status in ("pending", "completed") else row["status"]
            cur = conn.execute(
                """
                UPDATE tasks
                SET title = ?, due_time = ?, status = ?, updated_at = ?
                WHERE id = ?
                """,
                (new_title, new_due, new_status, self._now(), task_id),
            )
            conn.commit()
            return cur.rowcount > 0

    def delete_task(self, task_id: int) -> bool:
        """Delete a task by ID."""
        with self._session() as conn:
            cur = conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
            conn.commit()
            return cur.rowcount > 0

    # ------------------------------------------------------------------
    # Context Builder for AI Prompting
    # ------------------------------------------------------------------

    def build_memory_context(self) -> str:
        """Assemble a compact summary of user profile, preferences, notes, and tasks."""
        parts: list[str] = []

        prefs = self.get_all_preferences()
        if prefs:
            pref_lines = [f"- {p['key']}: {p['value']}" for p in prefs[:15]]
            parts.append("User Profile & Preferences:\n" + "\n".join(pref_lines))

        pending_tasks = self.get_tasks(status="pending")
        if pending_tasks:
            task_lines = [
                f"- [#{t['id']}] {t['title']}" + (f" (Due: {t['due_time']})" if t["due_time"] else "")
                for t in pending_tasks[:10]
            ]
            parts.append("Pending Tasks & Reminders:\n" + "\n".join(task_lines))

        notes = self.get_notes()
        if notes:
            note_lines = [f"- [#{n['id']}] {n['title']}: {n['content'][:120]}" for n in notes[:8]]
            parts.append("Important Notes:\n" + "\n".join(note_lines))

        return "\n\n".join(parts)
