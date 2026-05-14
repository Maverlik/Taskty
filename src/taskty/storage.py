from __future__ import annotations

import sqlite3
from collections.abc import Iterable
from datetime import datetime, timezone
from pathlib import Path

from taskty.models import EditState, Task, TaskDraft, TaskUpdate


EMPTY_CATEGORY_LABELS = {
    "без категории",
    "нет",
    "none",
    "null",
    "-",
    "uncategorized",
    "no category",
}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    return datetime.fromisoformat(value)


class TaskStore:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.init_schema()

    def close(self) -> None:
        self.conn.close()

    def init_schema(self) -> None:
        self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                text TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'active',
                category TEXT,
                priority INTEGER NOT NULL DEFAULT 2,
                due_at TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                completed_at TEXT
            )
            """
        )
        self.conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_tasks_user_status
            ON tasks (user_id, status, priority, created_at)
            """
        )
        self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS edit_states (
                user_id INTEGER PRIMARY KEY,
                action TEXT NOT NULL,
                task_id INTEGER NOT NULL,
                chat_id INTEGER,
                message_id INTEGER,
                payload TEXT,
                created_at TEXT NOT NULL
            )
            """
        )
        self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS categories (
                user_id INTEGER NOT NULL,
                name TEXT NOT NULL,
                created_at TEXT NOT NULL,
                PRIMARY KEY (user_id, name)
            )
            """
        )
        ensure_column(self.conn, "edit_states", "payload", "TEXT")
        self.conn.execute(
            """
            UPDATE tasks SET category = NULL
            WHERE category IS NOT NULL
              AND LOWER(TRIM(category)) IN ('без категории', 'нет', 'none', 'null', '-', 'uncategorized', 'no category')
            """
        )
        self.conn.commit()

    def add_tasks(self, user_id: int, drafts: Iterable[TaskDraft]) -> list[Task]:
        now = utc_now()
        rows: list[Task] = []
        with self.conn:
            for draft in drafts:
                cursor = self.conn.execute(
                    """
                    INSERT INTO tasks (
                        user_id, text, status, category, priority, due_at, created_at, updated_at
                    )
                    VALUES (?, ?, 'active', ?, ?, ?, ?, ?)
                    """,
                    (
                        user_id,
                        draft.text.strip(),
                        self.ensure_category(user_id, draft.category),
                        normalize_priority(draft.priority),
                        clean_optional(draft.due_at),
                        now,
                        now,
                    ),
                )
                rows.append(self.get_task(user_id, cursor.lastrowid))
        return rows

    def get_task(self, user_id: int, task_id: int) -> Task:
        row = self.conn.execute(
            "SELECT * FROM tasks WHERE user_id = ? AND id = ?",
            (user_id, task_id),
        ).fetchone()
        if row is None:
            raise LookupError(f"Task #{task_id} not found")
        return row_to_task(row)

    def list_tasks(self, user_id: int, status: str = "active", limit: int = 50) -> list[Task]:
        rows = self.conn.execute(
            """
            SELECT * FROM tasks
            WHERE user_id = ? AND status = ?
            ORDER BY priority ASC, COALESCE(category, 'zzz') ASC, created_at ASC
            LIMIT ?
            """,
            (user_id, status, limit),
        ).fetchall()
        return [row_to_task(row) for row in rows]

    def mark_done(self, user_id: int, task_id: int) -> Task:
        now = utc_now()
        with self.conn:
            self.conn.execute(
                """
                UPDATE tasks
                SET status = 'done', completed_at = ?, updated_at = ?
                WHERE user_id = ? AND id = ? AND status = 'active'
                """,
                (now, now, user_id, task_id),
            )
        return self.get_task(user_id, task_id)

    def restore(self, user_id: int, task_id: int) -> Task:
        now = utc_now()
        with self.conn:
            self.conn.execute(
                """
                UPDATE tasks
                SET status = 'active', completed_at = NULL, updated_at = ?
                WHERE user_id = ? AND id = ? AND status = 'done'
                """,
                (now, user_id, task_id),
            )
        return self.get_task(user_id, task_id)

    def delete(self, user_id: int, task_id: int) -> Task:
        now = utc_now()
        task = self.get_task(user_id, task_id)
        with self.conn:
            self.conn.execute(
                """
                UPDATE tasks
                SET status = 'deleted', updated_at = ?
                WHERE user_id = ? AND id = ?
                """,
                (now, user_id, task_id),
            )
        return task

    def update_text(self, user_id: int, task_id: int, text: str) -> Task:
        now = utc_now()
        with self.conn:
            self.conn.execute(
                """
                UPDATE tasks
                SET text = ?, updated_at = ?
                WHERE user_id = ? AND id = ?
                """,
                (text.strip(), now, user_id, task_id),
            )
        return self.get_task(user_id, task_id)

    def update_category(self, user_id: int, task_id: int, category: str | None) -> Task:
        now = utc_now()
        category = self.ensure_category(user_id, category)
        with self.conn:
            self.conn.execute(
                """
                UPDATE tasks
                SET category = ?, updated_at = ?
                WHERE user_id = ? AND id = ?
                """,
                (category, now, user_id, task_id),
            )
        return self.get_task(user_id, task_id)

    def list_categories(self, user_id: int) -> list[str]:
        rows = self.conn.execute(
            """
            SELECT name FROM categories WHERE user_id = ?
            UNION
            SELECT category AS name FROM tasks
            WHERE user_id = ? AND category IS NOT NULL AND TRIM(category) != ''
            ORDER BY name COLLATE NOCASE
            """,
            (user_id, user_id),
        ).fetchall()
        names = {row["name"] for row in rows if clean_optional(row["name"])}
        return sorted(names, key=str.casefold)

    def add_category(self, user_id: int, name: str) -> str | None:
        category = clean_optional(name)
        if category is None:
            return None
        with self.conn:
            self.conn.execute(
                """
                INSERT OR IGNORE INTO categories (user_id, name, created_at)
                VALUES (?, ?, ?)
                """,
                (user_id, category, utc_now()),
            )
        return category

    def rename_category(self, user_id: int, old_name: str, new_name: str) -> str | None:
        old_category = clean_optional(old_name)
        new_category = clean_optional(new_name)
        if old_category is None or new_category is None:
            return None
        now = utc_now()
        with self.conn:
            self.conn.execute(
                "DELETE FROM categories WHERE user_id = ? AND name = ?",
                (user_id, old_category),
            )
            self.conn.execute(
                """
                INSERT OR IGNORE INTO categories (user_id, name, created_at)
                VALUES (?, ?, ?)
                """,
                (user_id, new_category, now),
            )
            self.conn.execute(
                """
                UPDATE tasks SET category = ?, updated_at = ?
                WHERE user_id = ? AND category = ?
                """,
                (new_category, now, user_id, old_category),
            )
        return new_category

    def delete_category(self, user_id: int, name: str) -> None:
        category = clean_optional(name)
        if category is None:
            return
        now = utc_now()
        with self.conn:
            self.conn.execute(
                "DELETE FROM categories WHERE user_id = ? AND name = ?",
                (user_id, category),
            )
            self.conn.execute(
                """
                UPDATE tasks SET category = NULL, updated_at = ?
                WHERE user_id = ? AND category = ?
                """,
                (now, user_id, category),
            )

    def ensure_category(self, user_id: int, name: str | None) -> str | None:
        category = clean_optional(name)
        if category is not None:
            self.add_category(user_id, category)
        return category

    def update_priority(self, user_id: int, task_id: int, priority: int) -> Task:
        now = utc_now()
        with self.conn:
            self.conn.execute(
                """
                UPDATE tasks
                SET priority = ?, updated_at = ?
                WHERE user_id = ? AND id = ?
                """,
                (normalize_priority(priority), now, user_id, task_id),
            )
        return self.get_task(user_id, task_id)

    def set_edit_state(
        self,
        user_id: int,
        action: str,
        task_id: int,
        chat_id: int | None = None,
        message_id: int | None = None,
        payload: str | None = None,
    ) -> None:
        now = utc_now()
        with self.conn:
            self.conn.execute(
                """
                INSERT INTO edit_states (
                    user_id, action, task_id, chat_id, message_id, payload, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    action = excluded.action,
                    task_id = excluded.task_id,
                    chat_id = excluded.chat_id,
                    message_id = excluded.message_id,
                    payload = excluded.payload,
                    created_at = excluded.created_at
                """,
                (user_id, action, task_id, chat_id, message_id, clean_optional(payload), now),
            )

    def get_edit_state(self, user_id: int) -> EditState | None:
        row = self.conn.execute(
            "SELECT * FROM edit_states WHERE user_id = ?",
            (user_id,),
        ).fetchone()
        if row is None:
            return None
        return EditState(
            user_id=row["user_id"],
            action=row["action"],
            task_id=row["task_id"],
            chat_id=row["chat_id"],
            message_id=row["message_id"],
            payload=row["payload"],
        )

    def clear_edit_state(self, user_id: int) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM edit_states WHERE user_id = ?", (user_id,))

    def apply_updates(self, user_id: int, updates: Iterable[TaskUpdate]) -> list[Task]:
        now = utc_now()
        changed: list[Task] = []
        with self.conn:
            for update in updates:
                task = self.get_task(user_id, update.id)
                self.conn.execute(
                    """
                    UPDATE tasks
                    SET text = ?, category = ?, priority = ?, due_at = ?, updated_at = ?
                    WHERE user_id = ? AND id = ? AND status = 'active'
                    """,
                    (
                        (update.text or task.text).strip(),
                        self.ensure_category(user_id, update.category),
                        normalize_priority(update.priority or task.priority),
                        clean_optional(update.due_at),
                        now,
                        user_id,
                        update.id,
                    ),
                )
                changed.append(self.get_task(user_id, update.id))
        return changed


def clean_optional(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    if not value:
        return None
    if value.casefold() in EMPTY_CATEGORY_LABELS:
        return None
    return value


def ensure_column(conn: sqlite3.Connection, table: str, column: str, definition: str) -> None:
    columns = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    if column not in columns:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def normalize_priority(value: int | None) -> int:
    if value is None:
        return 2
    return min(3, max(1, int(value)))


def row_to_task(row: sqlite3.Row) -> Task:
    completed = parse_dt(row["completed_at"])
    return Task(
        id=row["id"],
        user_id=row["user_id"],
        text=row["text"],
        status=row["status"],
        category=row["category"],
        priority=row["priority"],
        due_at=row["due_at"],
        created_at=parse_dt(row["created_at"]) or datetime.now(timezone.utc),
        updated_at=parse_dt(row["updated_at"]) or datetime.now(timezone.utc),
        completed_at=completed,
    )
