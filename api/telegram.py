from __future__ import annotations

import asyncio
import json
import sys
from http.server import BaseHTTPRequestHandler
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from taskty.config import load_settings  # noqa: E402
from taskty.webhook import load_update, process_update  # noqa: E402


class handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        self._send_json(200, {"ok": True, "service": "taskty"})

    def do_POST(self) -> None:
        settings = load_settings()
        if settings.webhook_secret:
            got = self.headers.get("X-Telegram-Bot-Api-Secret-Token")
            if got != settings.webhook_secret:
                self._send_json(401, {"ok": False, "error": "bad secret"})
                return

        try:
            length = int(self.headers.get("content-length", "0"))
            raw_body = self.rfile.read(length)
            update = load_update(raw_body)
            asyncio.run(process_update(update, settings))
        except Exception as exc:
            self._send_json(500, {"ok": False, "error": str(exc)})
            return

        self._send_json(200, {"ok": True})

    def _send_json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("content-type", "application/json; charset=utf-8")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
