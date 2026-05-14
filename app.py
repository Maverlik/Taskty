from __future__ import annotations

import sys
from pathlib import Path

from fastapi import FastAPI, Header, HTTPException, Request


ROOT = Path(__file__).resolve().parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from taskty.config import load_settings  # noqa: E402
from taskty.webhook import process_update  # noqa: E402


app = FastAPI()


@app.get("/")
@app.get("/api/telegram")
async def health() -> dict[str, str | bool]:
    return {"ok": True, "service": "taskty"}


@app.post("/api/telegram")
async def telegram_webhook(
    request: Request,
    x_telegram_bot_api_secret_token: str | None = Header(default=None),
) -> dict[str, bool]:
    settings = load_settings()
    if settings.webhook_secret and x_telegram_bot_api_secret_token != settings.webhook_secret:
        raise HTTPException(status_code=401, detail="bad secret")

    update = await request.json()
    if not isinstance(update, dict):
        raise HTTPException(status_code=400, detail="bad update")

    await process_update(update, settings)
    return {"ok": True}
