from __future__ import annotations

from collections import defaultdict
from html import escape

from taskty.models import Task


PRIORITY_LABELS = {
    1: "!!",
    2: "!",
    3: "-",
}


def task_line(task: Task) -> str:
    category = f" [{escape(task.category)}]" if task.category else ""
    due = f" / {escape(task.due_at)}" if task.due_at else ""
    priority = PRIORITY_LABELS.get(task.priority, "!")
    return f"{priority} <b>#{task.id}</b>{category} {escape(task.text)}{due}"


def task_list_message(tasks: list[Task], *, title: str = "Активные задачи") -> str:
    if not tasks:
        return "Пока задач нет. Просто напиши мне что нужно сделать, одной строкой или списком."

    grouped: dict[str, list[Task]] = defaultdict(list)
    for task in tasks:
        grouped[task.category or "Без категории"].append(task)

    chunks = [f"<b>{escape(title)}</b>"]
    for category, category_tasks in grouped.items():
        chunks.append(f"\n<b>{escape(category)}</b>")
        chunks.extend(task_line(task) for task in category_tasks)
    return "\n".join(chunks)


def added_message(tasks: list[Task]) -> str:
    if len(tasks) == 1:
        return "Добавил:\n" + task_line(tasks[0])
    lines = ["Добавил задачи:"]
    lines.extend(task_line(task) for task in tasks)
    return "\n".join(lines)
