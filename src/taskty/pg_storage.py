from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime, timezone

import psycopg
from psycopg.rows import dict_row

from taskty.models import EditState, Task, TaskDraft, TaskUpdate
from taskty.storage import clean_optional, normalize_priority


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class PostgresTaskStore:
    def __init__(self, database_url: str) -> None:
        self.database_url = database_url
        self.init_schema()

    def close(self) -> None:
        return None

    def connect(self) -> psycopg.Connection:
        return psycopg.connect(self.database_url, row_factory=dict_row)

    def init_schema(self) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS tasks (
                    id BIGSERIAL PRIMARY KEY,
                    user_id BIGINT NOT NULL,
                    text TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'active',
                    category TEXT,
                    priority INTEGER NOT NULL DEFAULT 2,
                    due_at TEXT,
                    created_at TIMESTAMPTZ NOT NULL,
                    updated_at TIMESTAMPTZ NOT NULL,
                    completed_at TIMESTAMPTZ
                )
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_tasks_user_status
                ON tasks (user_id, status, priority, created_at)
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS edit_states (
                    user_id BIGINT PRIMARY KEY,
                    action TEXT NOT NULL,
                    task_id BIGINT NOT NULL,
                    chat_id BIGINT,
                    message_id BIGINT,
                    payload TEXT,
                    created_at TIMESTAMPTZ NOT NULL
                )
                """
            )
            conn.execute("ALTER TABLE edit_states ADD COLUMN IF NOT EXISTS payload TEXT")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS categories (
                    user_id BIGINT NOT NULL,
                    name TEXT NOT NULL,
                    created_at TIMESTAMPTZ NOT NULL,
                    PRIMARY KEY (user_id, name)
                )
                """
            )
            conn.execute(
                """
                UPDATE tasks SET category = NULL
                WHERE category IS NOT NULL
                  AND LOWER(TRIM(category)) IN (
                    'без категории', 'нет', 'none', 'null', '-', 'uncategorized', 'no category'
                  )
                """
            )

    def add_tasks(self, user_id: int, drafts: Iterable[TaskDraft]) -> list[Task]:
        now = utc_now()
        rows: list[Task] = []
        with self.connect() as conn:
            for draft in drafts:
                row = conn.execute(
                    """
                    INSERT INTO tasks (
                        user_id, text, status, category, priority, due_at, created_at, updated_at
                    )
                    VALUES (%s, %s, 'active', %s, %s, %s, %s, %s)
                    RETURNING *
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
                ).fetchone()
                rows.append(row_to_task(row))
        return rows

    def get_task(self, user_id: int, task_id: int) -> Task:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM tasks WHERE user_id = %s AND id = %s",
                (user_id, task_id),
            ).fetchone()
        if row is None:
            raise LookupError(f"Task #{task_id} not found")
        return row_to_task(row)

    def list_tasks(self, user_id: int, status: str = "active", limit: int = 50) -> list[Task]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM tasks
                WHERE user_id = %s AND status = %s
                ORDER BY priority ASC, COALESCE(category, 'zzz') ASC, created_at ASC
                LIMIT %s
                """,
                (user_id, status, limit),
            ).fetchall()
        return [row_to_task(row) for row in rows]

    def mark_done(self, user_id: int, task_id: int) -> Task:
        now = utc_now()
        with self.connect() as conn:
            row = conn.execute(
                """
                UPDATE tasks
                SET status = 'done', completed_at = %s, updated_at = %s
                WHERE user_id = %s AND id = %s AND status = 'active'
                RETURNING *
                """,
                (now, now, user_id, task_id),
            ).fetchone()
        if row is None:
            raise LookupError(f"Task #{task_id} not found")
        return row_to_task(row)

    def restore(self, user_id: int, task_id: int) -> Task:
        now = utc_now()
        with self.connect() as conn:
            row = conn.execute(
                """
                UPDATE tasks
                SET status = 'active', completed_at = NULL, updated_at = %s
                WHERE user_id = %s AND id = %s AND status = 'done'
                RETURNING *
                """,
                (now, user_id, task_id),
            ).fetchone()
        if row is None:
            raise LookupError(f"Task #{task_id} not found")
        return row_to_task(row)

    def delete(self, user_id: int, task_id: int) -> Task:
        task = self.get_task(user_id, task_id)
        now = utc_now()
        with self.connect() as conn:
            conn.execute(
                """
                UPDATE tasks
                SET status = 'deleted', updated_at = %s
                WHERE user_id = %s AND id = %s
                """,
                (now, user_id, task_id),
            )
        return task

    def update_text(self, user_id: int, task_id: int, text: str) -> Task:
        now = utc_now()
        with self.connect() as conn:
            row = conn.execute(
                """
                UPDATE tasks
                SET text = %s, updated_at = %s
                WHERE user_id = %s AND id = %s
                RETURNING *
                """,
                (text.strip(), now, user_id, task_id),
            ).fetchone()
        if row is None:
            raise LookupError(f"Task #{task_id} not found")
        return row_to_task(row)

    def update_category(self, user_id: int, task_id: int, category: str | None) -> Task:
        now = utc_now()
        category = self.ensure_category(user_id, category)
        with self.connect() as conn:
            row = conn.execute(
                """
                UPDATE tasks
                SET category = %s, updated_at = %s
                WHERE user_id = %s AND id = %s
                RETURNING *
                """,
                (category, now, user_id, task_id),
            ).fetchone()
        if row is None:
            raise LookupError(f"Task #{task_id} not found")
        return row_to_task(row)

    def list_categories(self, user_id: int) -> list[str]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT name FROM categories WHERE user_id = %s
                UNION
                SELECT category AS name FROM tasks
                WHERE user_id = %s AND category IS NOT NULL AND TRIM(category) != ''
                ORDER BY name
                """,
                (user_id, user_id),
            ).fetchall()
        names = {row["name"] for row in rows if clean_optional(row["name"])}
        return sorted(names, key=str.casefold)

    def add_category(self, user_id: int, name: str) -> str | None:
        category = clean_optional(name)
        if category is None:
            return None
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO categories (user_id, name, created_at)
                VALUES (%s, %s, %s)
                ON CONFLICT (user_id, name) DO NOTHING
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
        with self.connect() as conn:
            conn.execute(
                "DELETE FROM categories WHERE user_id = %s AND name = %s",
                (user_id, old_category),
            )
            conn.execute(
                """
                INSERT INTO categories (user_id, name, created_at)
                VALUES (%s, %s, %s)
                ON CONFLICT (user_id, name) DO NOTHING
                """,
                (user_id, new_category, now),
            )
            conn.execute(
                """
                UPDATE tasks SET category = %s, updated_at = %s
                WHERE user_id = %s AND category = %s
                """,
                (new_category, now, user_id, old_category),
            )
        return new_category

    def delete_category(self, user_id: int, name: str) -> None:
        category = clean_optional(name)
        if category is None:
            return
        now = utc_now()
        with self.connect() as conn:
            conn.execute(
                "DELETE FROM categories WHERE user_id = %s AND name = %s",
                (user_id, category),
            )
            conn.execute(
                """
                UPDATE tasks SET category = NULL, updated_at = %s
                WHERE user_id = %s AND category = %s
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
        with self.connect() as conn:
            row = conn.execute(
                """
                UPDATE tasks
                SET priority = %s, updated_at = %s
                WHERE user_id = %s AND id = %s
                RETURNING *
                """,
                (normalize_priority(priority), now, user_id, task_id),
            ).fetchone()
        if row is None:
            raise LookupError(f"Task #{task_id} not found")
        return row_to_task(row)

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
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO edit_states (
                    user_id, action, task_id, chat_id, message_id, payload, created_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s)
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
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM edit_states WHERE user_id = %s",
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
        with self.connect() as conn:
            conn.execute("DELETE FROM edit_states WHERE user_id = %s", (user_id,))

    def apply_updates(self, user_id: int, updates: Iterable[TaskUpdate]) -> list[Task]:
        now = utc_now()
        changed: list[Task] = []
        with self.connect() as conn:
            for update in updates:
                task = self.get_task(user_id, update.id)
                row = conn.execute(
                    """
                    UPDATE tasks
                    SET text = %s, category = %s, priority = %s, due_at = %s, updated_at = %s
                    WHERE user_id = %s AND id = %s AND status = 'active'
                    RETURNING *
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
                ).fetchone()
                if row is not None:
                    changed.append(row_to_task(row))
        return changed


def row_to_task(row: dict) -> Task:
    return Task(
        id=row["id"],
        user_id=row["user_id"],
        text=row["text"],
        status=row["status"],
        category=row["category"],
        priority=row["priority"],
        due_at=row["due_at"],
        created_at=ensure_dt(row["created_at"]),
        updated_at=ensure_dt(row["updated_at"]),
        completed_at=ensure_dt(row["completed_at"]) if row["completed_at"] else None,
    )


def ensure_dt(value: datetime | str) -> datetime:
    if isinstance(value, datetime):
        return value
    return datetime.fromisoformat(value)
