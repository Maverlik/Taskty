from __future__ import annotations

import os
import sys

import httpx
from dotenv import load_dotenv


def main() -> None:
    load_dotenv()
    load_dotenv(".env.local")
    load_dotenv(".env.production.local")

    token = (os.getenv("BOT_API_KEY") or os.getenv("BOT_TOKEN") or "").strip()
    webhook_url = (os.getenv("WEBHOOK_URL") or "").strip().rstrip("/")
    webhook_secret = (os.getenv("WEBHOOK_SECRET") or "").strip()

    if not token:
        raise SystemExit("BOT_API_KEY is required")
    if not webhook_url:
        raise SystemExit("WEBHOOK_URL is required, for example https://taskty.vercel.app")
    if not webhook_secret:
        raise SystemExit("WEBHOOK_SECRET is required so Telegram and Vercel use the same secret")

    payload = {
        "url": f"{webhook_url}/api/telegram",
        "drop_pending_updates": True,
        "allowed_updates": ["message", "callback_query"],
        "secret_token": webhook_secret,
    }

    response = httpx.post(f"https://api.telegram.org/bot{token}/setWebhook", json=payload, timeout=30)
    print(response.text)
    response.raise_for_status()

    data = response.json()
    if not data.get("ok"):
        raise SystemExit("Telegram did not accept webhook")

    print(f"Webhook installed: {payload['url']}")
    set_bot_commands(token)


def set_bot_commands(token: str) -> None:
    payload = {
        "commands": [
            {"command": "tasks", "description": "Показать активные задачи"},
            {"command": "done_tasks", "description": "Показать выполненные задачи"},
            {"command": "organize", "description": "Разложить задачи через AI"},
            {"command": "cancel", "description": "Отменить ввод/редактирование"},
            {"command": "help", "description": "Подсказка по боту"},
        ]
    }
    response = httpx.post(
        f"https://api.telegram.org/bot{token}/setMyCommands",
        json=payload,
        timeout=30,
    )
    response.raise_for_status()
    data = response.json()
    if not data.get("ok"):
        raise SystemExit("Telegram did not accept bot commands")
    print("Bot command menu updated")


if __name__ == "__main__":
    try:
        main()
    except httpx.HTTPError as exc:
        print(f"HTTP error: {exc}", file=sys.stderr)
        raise SystemExit(1)
