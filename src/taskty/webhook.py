from __future__ import annotations

import json
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.types import Update

from taskty.ai import OpenRouterClient
from taskty.bot import router
from taskty.config import Settings, load_settings
from taskty.store_factory import create_store


logger = logging.getLogger(__name__)
_dispatcher: Dispatcher | None = None


def get_dispatcher() -> Dispatcher:
    global _dispatcher
    if _dispatcher is None:
        _dispatcher = Dispatcher()
        _dispatcher.include_router(router)
    return _dispatcher


async def process_update(raw_update: dict, settings: Settings | None = None) -> None:
    settings = settings or load_settings()
    store = create_store(settings)
    ai = OpenRouterClient(settings.openrouter_api_key, settings.openrouter_model)
    bot = Bot(settings.bot_token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dispatcher = get_dispatcher()

    try:
        update = Update.model_validate(raw_update, context={"bot": bot})
        await dispatcher.feed_update(bot, update, store=store, ai=ai)
    finally:
        store.close()
        await bot.session.close()


def load_update(body: bytes) -> dict:
    if not body:
        raise ValueError("Empty webhook body")
    data = json.loads(body.decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError("Webhook body must be a JSON object")
    return data
