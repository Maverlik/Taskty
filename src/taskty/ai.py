from __future__ import annotations

import json
import re
from collections.abc import Iterable
from typing import Any

import httpx

from taskty.models import Task, TaskDraft, TaskUpdate


OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"


class OpenRouterClient:
    def __init__(self, api_key: str | None, model: str) -> None:
        self.api_key = api_key
        self.model = model

    @property
    def enabled(self) -> bool:
        return bool(self.api_key)

    async def parse_tasks(self, message_text: str) -> list[TaskDraft]:
        if not self.enabled:
            return fallback_parse_tasks(message_text)

        system = (
            "Ты превращаешь свободный русский текст в список задач для тасктрекера. "
            "Верни только JSON-объект без Markdown. Формат: "
            '{"tasks":[{"text":"...", "category":null|string, "priority":1|2|3, '
            '"due_at":null|string}]}. '
            "priority: 1 срочно/важно, 2 обычно, 3 низко. "
            "due_at заполняй коротко и понятно, только если срок явно указан. "
            "Не выдумывай задачи, не добавляй пояснения."
        )
        user = f"Сообщение пользователя:\n{message_text}"

        try:
            data = await self._json_chat(system, user)
            drafts = []
            for item in data.get("tasks", []):
                text = str(item.get("text", "")).strip()
                if text:
                    drafts.append(
                        TaskDraft(
                            text=text,
                            category=optional_str(item.get("category")),
                            priority=priority_value(item.get("priority")),
                            due_at=optional_str(item.get("due_at")),
                        )
                    )
            return drafts or fallback_parse_tasks(message_text)
        except (httpx.HTTPError, ValueError, TypeError, KeyError):
            return fallback_parse_tasks(message_text)

    async def organize(self, tasks: Iterable[Task]) -> list[TaskUpdate]:
        task_list = list(tasks)
        if not self.enabled or not task_list:
            return []

        system = (
            "Ты упорядочиваешь список задач в личном тасктрекере. "
            "Верни только JSON-объект без Markdown. Формат: "
            '{"updates":[{"id":123, "text":"...", "category":"...", "priority":1|2|3, '
            '"due_at":null|string}]}. '
            "Можно слегка подчистить формулировку text, но не меняй смысл. "
            "Категории делай короткими: Работа, Код, Дом, Здоровье, Финансы, Учеба, Личное "
            "или другая короткая категория, если подходит лучше. "
            "priority: 1 срочно/важно, 2 обычно, 3 низко. "
            "due_at заполняй только из явного срока в задаче."
        )
        payload = {
            "tasks": [
                {"id": task.id, "text": task.text, "category": task.category, "priority": task.priority}
                for task in task_list
            ]
        }
        user = "Задачи:\n" + json.dumps(payload, ensure_ascii=False)

        try:
            data = await self._json_chat(system, user)
            known_ids = {task.id for task in task_list}
            updates = []
            for item in data.get("updates", []):
                task_id = int(item["id"])
                if task_id in known_ids:
                    updates.append(
                        TaskUpdate(
                            id=task_id,
                            text=optional_str(item.get("text")),
                            category=optional_str(item.get("category")),
                            priority=priority_value(item.get("priority")),
                            due_at=optional_str(item.get("due_at")),
                        )
                    )
            return updates
        except (httpx.HTTPError, ValueError, TypeError, KeyError):
            return []

    async def _json_chat(self, system: str, user: str) -> dict[str, Any]:
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "HTTP-Referer": "https://github.com/local/taskty",
            "X-Title": "Taskty",
        }
        body = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": 0.1,
            "response_format": {"type": "json_object"},
        }
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.post(OPENROUTER_URL, headers=headers, json=body)
            response.raise_for_status()
        content = response.json()["choices"][0]["message"]["content"]
        return extract_json(content)


def fallback_parse_tasks(message_text: str) -> list[TaskDraft]:
    lines = []
    for raw in re.split(r"\n+|;\s*", message_text):
        line = raw.strip()
        line = re.sub(r"^\s*[-*•\d.)]+\s*", "", line)
        if line:
            lines.append(line)
    if not lines and message_text.strip():
        lines = [message_text.strip()]
    return [TaskDraft(text=line) for line in lines]


def extract_json(content: str) -> dict[str, Any]:
    text = content.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    if not text.startswith("{"):
        match = re.search(r"\{.*\}", text, flags=re.DOTALL)
        if not match:
            raise ValueError("No JSON object in model response")
        text = match.group(0)
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("Model response is not a JSON object")
    return data


def optional_str(value: object) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text or text.lower() in {"null", "none", "нет"}:
        return None
    return text


def priority_value(value: object) -> int:
    try:
        priority = int(value)
    except (TypeError, ValueError):
        return 2
    return min(3, max(1, priority))
