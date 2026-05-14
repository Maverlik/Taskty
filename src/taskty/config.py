from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


DEFAULT_MODEL = "qwen/qwen3-30b-a3b-instruct-2507"


@dataclass(frozen=True)
class Settings:
    bot_token: str
    database_path: Path
    database_url: str | None
    openrouter_api_key: str | None
    openrouter_model: str
    webhook_secret: str | None

    @property
    def ai_enabled(self) -> bool:
        return bool(self.openrouter_api_key)


def load_settings() -> Settings:
    load_dotenv()
    load_dotenv(".env.local")
    load_dotenv(".env.production.local")

    bot_token = (os.getenv("BOT_API_KEY") or os.getenv("BOT_TOKEN") or "").strip()
    if not bot_token:
        raise RuntimeError(
            "BOT_API_KEY is required. Put it into .env or the process environment."
        )

    database_path = Path(os.getenv("DATABASE_PATH", "taskty.sqlite3")).expanduser()
    database_url = (os.getenv("DATABASE_URL") or os.getenv("POSTGRES_URL") or "").strip() or None
    openrouter_api_key = os.getenv("OPENROUTER_API_KEY", "").strip() or None
    openrouter_model = os.getenv("OPENROUTER_MODEL", DEFAULT_MODEL).strip() or DEFAULT_MODEL
    webhook_secret = os.getenv("WEBHOOK_SECRET", "").strip() or None

    return Settings(
        bot_token=bot_token,
        database_path=database_path,
        database_url=database_url,
        openrouter_api_key=openrouter_api_key,
        openrouter_model=openrouter_model,
        webhook_secret=webhook_secret,
    )
