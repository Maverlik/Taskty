from __future__ import annotations

from taskty.config import Settings
from taskty.pg_storage import PostgresTaskStore
from taskty.storage import TaskStore


def create_store(settings: Settings) -> PostgresTaskStore | TaskStore:
    if settings.database_url:
        return PostgresTaskStore(settings.database_url)
    return TaskStore(settings.database_path)
