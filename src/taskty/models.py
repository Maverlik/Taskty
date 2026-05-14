from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class Task:
    id: int
    user_id: int
    text: str
    status: str
    category: str | None
    priority: int
    due_at: str | None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None


@dataclass(frozen=True)
class TaskDraft:
    text: str
    category: str | None = None
    priority: int = 2
    due_at: str | None = None


@dataclass(frozen=True)
class TaskUpdate:
    id: int
    text: str | None = None
    category: str | None = None
    priority: int | None = None
    due_at: str | None = None


@dataclass(frozen=True)
class EditState:
    user_id: int
    action: str
    task_id: int
    chat_id: int | None = None
    message_id: int | None = None
    payload: str | None = None
