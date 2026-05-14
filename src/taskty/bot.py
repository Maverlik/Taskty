from __future__ import annotations

import asyncio
import logging
import re
from html import escape

from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandObject
from aiogram.types import (
    BotCommand,
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)
from aiogram.utils.keyboard import InlineKeyboardBuilder

from taskty.ai import OpenRouterClient
from taskty.config import load_settings
from taskty.formatting import added_message, task_line, task_list_message
from taskty.models import Task
from taskty.store_factory import create_store
from taskty.storage import TaskStore


router = Router()
TASK_BUTTONS_PER_ROW = 5
MAX_TASK_BUTTONS = 50


def action_keyboard(task: Task) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    if task.status == "active":
        builder.button(text="Готово", callback_data=f"done:{task.id}")
        builder.button(text="Удалить", callback_data=f"delete:{task.id}")
    elif task.status == "done":
        builder.button(text="Вернуть", callback_data=f"restore:{task.id}")
    builder.adjust(2)
    return builder.as_markup()


def list_keyboard(tasks: list[Task]) -> InlineKeyboardMarkup | None:
    if not tasks:
        return InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="Упорядочить", callback_data="organize")]
            ]
        )

    buttons = [
        InlineKeyboardButton(text=f"✓{task.id}", callback_data=f"done:{task.id}")
        for task in tasks[:MAX_TASK_BUTTONS]
    ]
    rows = [
        buttons[index : index + TASK_BUTTONS_PER_ROW]
        for index in range(0, len(buttons), TASK_BUTTONS_PER_ROW)
    ]
    rows.append(
        [
            InlineKeyboardButton(text="Править", callback_data="manage"),
            InlineKeyboardButton(text="Упорядочить", callback_data="organize"),
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def done_tasks_keyboard(tasks: list[Task]) -> InlineKeyboardMarkup | None:
    if not tasks:
        return None
    buttons = [
        InlineKeyboardButton(text=f"↩{task.id}", callback_data=f"restore:{task.id}")
        for task in tasks[:MAX_TASK_BUTTONS]
    ]
    rows = [
        buttons[index : index + TASK_BUTTONS_PER_ROW]
        for index in range(0, len(buttons), TASK_BUTTONS_PER_ROW)
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def manage_keyboard(tasks: list[Task]) -> InlineKeyboardMarkup:
    buttons = [
        InlineKeyboardButton(text=f"#{task.id}", callback_data=f"editpick:{task.id}")
        for task in tasks[:MAX_TASK_BUTTONS]
    ]
    rows = [
        buttons[index : index + TASK_BUTTONS_PER_ROW]
        for index in range(0, len(buttons), TASK_BUTTONS_PER_ROW)
    ]
    rows.append(
        [
            InlineKeyboardButton(text="Категории", callback_data="catmanage"),
            InlineKeyboardButton(text="Назад", callback_data="list"),
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def task_editor_message(task: Task) -> str:
    category = escape(task.category or "Без категории")
    return (
        "<b>Редактирование задачи</b>\n\n"
        f"{task_line(task)}\n\n"
        f"<b>Категория:</b> {category}\n"
        f"<b>Приоритет:</b> {task.priority}"
    )


def task_editor_keyboard(task: Task) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="Текст", callback_data=f"prompt:text:{task.id}"),
                InlineKeyboardButton(text="Категория", callback_data=f"catmenu:{task.id}"),
            ],
            [
                InlineKeyboardButton(text="P1", callback_data=f"priority:{task.id}:1"),
                InlineKeyboardButton(text="P2", callback_data=f"priority:{task.id}:2"),
                InlineKeyboardButton(text="P3", callback_data=f"priority:{task.id}:3"),
            ],
            [
                InlineKeyboardButton(text="Готово", callback_data=f"done:{task.id}"),
                InlineKeyboardButton(text="Удалить", callback_data=f"delete:{task.id}"),
            ],
            [InlineKeyboardButton(text="Назад к списку", callback_data="manage")],
        ]
    )


def category_keyboard(task_id: int, categories: list[str]) -> InlineKeyboardMarkup:
    rows = []
    for index in range(0, len(categories), 3):
        rows.append(
            [
                InlineKeyboardButton(
                    text=name,
                    callback_data=f"catsetidx:{task_id}:{category_index}",
                )
                for category_index, name in enumerate(categories[index : index + 3], start=index)
            ]
        )
    rows.append(
        [
            InlineKeyboardButton(text="Без категории", callback_data=f"catclear:{task_id}"),
            InlineKeyboardButton(text="Другая...", callback_data=f"prompt:category:{task_id}"),
        ]
    )
    rows.append([InlineKeyboardButton(text="Назад", callback_data=f"editpick:{task_id}")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def category_manage_message(categories: list[str]) -> str:
    if not categories:
        return "<b>Категории</b>\n\nПока категорий нет."
    lines = ["<b>Категории</b>"]
    lines.extend(f"- {escape(category)}" for category in categories)
    return "\n".join(lines)


def category_manage_keyboard(categories: list[str]) -> InlineKeyboardMarkup:
    rows = []
    for index, category in enumerate(categories):
        rows.append(
            [
                InlineKeyboardButton(text=category, callback_data=f"catpick:{index}"),
            ]
        )
    rows.append([InlineKeyboardButton(text="Добавить", callback_data="catadd")])
    rows.append([InlineKeyboardButton(text="Назад", callback_data="manage")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def category_editor_message(category: str) -> str:
    return f"<b>Категория</b>\n\n{escape(category)}"


def category_editor_keyboard(category_index: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="Переименовать", callback_data=f"catrename:{category_index}")],
            [InlineKeyboardButton(text="Удалить", callback_data=f"catdelete:{category_index}")],
            [InlineKeyboardButton(text="Назад", callback_data="catmanage")],
        ]
    )


async def edit_message_safely(message: Message, text: str, reply_markup: InlineKeyboardMarkup) -> None:
    try:
        await message.edit_text(text, reply_markup=reply_markup)
    except TelegramBadRequest as exc:
        if "message is not modified" not in str(exc):
            raise


async def show_task_list(message: Message, store: TaskStore, user_id: int) -> None:
    active = store.list_tasks(user_id)
    await edit_message_safely(message, task_list_message(active), list_keyboard(active))


@router.message(Command("start"))
async def start(message: Message) -> None:
    await message.answer(
        "<b>Taskty на связи.</b>\n\n"
        "Просто кидай мне задачи обычным текстом. Можно списком, можно отдельными сообщениями.\n\n"
        "Команды:\n"
        "/tasks - список активных\n"
        "/organize - разложить задачи по категориям и приоритетам через AI\n"
        "/done 12 - закрыть задачу\n"
        "/edit 12 новый текст - поправить задачу\n"
        "/delete 12 - удалить задачу\n"
        "/help - подсказка",
    )


@router.message(Command("help"))
async def help_command(message: Message) -> None:
    await start(message)


@router.message(Command("tasks"))
async def tasks(message: Message, store: TaskStore) -> None:
    active = store.list_tasks(message.from_user.id)
    await message.answer(task_list_message(active), reply_markup=list_keyboard(active))


@router.message(Command("done_tasks"))
async def done_tasks(message: Message, store: TaskStore) -> None:
    done = store.list_tasks(message.from_user.id, status="done")
    await message.answer(
        task_list_message(done, title="Выполненные задачи"),
        reply_markup=done_tasks_keyboard(done),
    )


@router.callback_query(F.data == "list")
async def list_callback(query: CallbackQuery, store: TaskStore) -> None:
    await query.answer()
    if query.message:
        await show_task_list(query.message, store, query.from_user.id)


@router.callback_query(F.data == "manage")
async def manage_callback(query: CallbackQuery, store: TaskStore) -> None:
    await query.answer()
    if not query.message:
        return
    active = store.list_tasks(query.from_user.id)
    await edit_message_safely(
        query.message,
        task_list_message(active, title="Выбери задачу для редактирования"),
        manage_keyboard(active),
    )


@router.callback_query(F.data.startswith("editpick:"))
async def edit_pick_callback(query: CallbackQuery, store: TaskStore) -> None:
    task_id = int(query.data.split(":", 1)[1])
    try:
        task = store.get_task(query.from_user.id, task_id)
    except LookupError:
        await query.answer("Не нашел задачу", show_alert=True)
        return
    await query.answer()
    if query.message:
        await edit_message_safely(
            query.message,
            task_editor_message(task),
            task_editor_keyboard(task),
        )


@router.callback_query(F.data.startswith("priority:"))
async def priority_callback(query: CallbackQuery, store: TaskStore) -> None:
    _, task_id_raw, priority_raw = query.data.split(":", 2)
    try:
        task = store.update_priority(query.from_user.id, int(task_id_raw), int(priority_raw))
    except LookupError:
        await query.answer("Не нашел задачу", show_alert=True)
        return
    await query.answer(f"Приоритет P{task.priority}")
    if query.message:
        await edit_message_safely(
            query.message,
            task_editor_message(task),
            task_editor_keyboard(task),
        )


@router.callback_query(F.data.startswith("catmenu:"))
async def category_menu_callback(query: CallbackQuery, store: TaskStore) -> None:
    task_id = int(query.data.split(":", 1)[1])
    try:
        task = store.get_task(query.from_user.id, task_id)
    except LookupError:
        await query.answer("Не нашел задачу", show_alert=True)
        return
    await query.answer()
    if query.message:
        await edit_message_safely(
            query.message,
            "Выбери категорию:\n\n" + task_line(task),
            category_keyboard(task.id, store.list_categories(query.from_user.id)),
        )


@router.callback_query(F.data.startswith("catsetidx:"))
async def category_set_callback(query: CallbackQuery, store: TaskStore) -> None:
    _, task_id_raw, category_index_raw = query.data.split(":", 2)
    categories = store.list_categories(query.from_user.id)
    category_index = int(category_index_raw)
    if category_index < 0 or category_index >= len(categories):
        await query.answer("Не нашел категорию", show_alert=True)
        return
    category = categories[category_index]
    try:
        task = store.update_category(query.from_user.id, int(task_id_raw), category)
    except LookupError:
        await query.answer("Не нашел задачу", show_alert=True)
        return
    await query.answer("Категория обновлена")
    if query.message:
        await edit_message_safely(
            query.message,
            task_editor_message(task),
            task_editor_keyboard(task),
        )


@router.callback_query(F.data == "catmanage")
async def category_manage_callback(query: CallbackQuery, store: TaskStore) -> None:
    await query.answer()
    if query.message:
        categories = store.list_categories(query.from_user.id)
        await edit_message_safely(
            query.message,
            category_manage_message(categories),
            category_manage_keyboard(categories),
        )


@router.callback_query(F.data.startswith("catpick:"))
async def category_pick_callback(query: CallbackQuery, store: TaskStore) -> None:
    category_index = int(query.data.split(":", 1)[1])
    categories = store.list_categories(query.from_user.id)
    if category_index < 0 or category_index >= len(categories):
        await query.answer("Не нашел категорию", show_alert=True)
        return
    await query.answer()
    if query.message:
        await edit_message_safely(
            query.message,
            category_editor_message(categories[category_index]),
            category_editor_keyboard(category_index),
        )


@router.callback_query(F.data == "catadd")
async def category_add_callback(query: CallbackQuery, store: TaskStore) -> None:
    chat_id = query.message.chat.id if query.message else None
    message_id = query.message.message_id if query.message else None
    store.set_edit_state(query.from_user.id, "category_add", 0, chat_id, message_id)
    await query.answer()
    if query.message:
        await query.message.answer(
            "Пришли название новой категории.\nДля отмены: /cancel",
            reply_markup=InlineKeyboardMarkup(
                inline_keyboard=[
                    [InlineKeyboardButton(text="Отмена", callback_data="cancel_edit")]
                ]
            ),
        )


@router.callback_query(F.data.startswith("catrename:"))
async def category_rename_callback(query: CallbackQuery, store: TaskStore) -> None:
    category_index = int(query.data.split(":", 1)[1])
    categories = store.list_categories(query.from_user.id)
    if category_index < 0 or category_index >= len(categories):
        await query.answer("Не нашел категорию", show_alert=True)
        return
    chat_id = query.message.chat.id if query.message else None
    message_id = query.message.message_id if query.message else None
    store.set_edit_state(
        query.from_user.id,
        "category_rename",
        0,
        chat_id,
        message_id,
        payload=categories[category_index],
    )
    await query.answer()
    if query.message:
        await query.message.answer(
            f"Пришли новое название для категории «{categories[category_index]}».\n"
            "Для отмены: /cancel",
            reply_markup=InlineKeyboardMarkup(
                inline_keyboard=[
                    [InlineKeyboardButton(text="Отмена", callback_data="cancel_edit")]
                ]
            ),
        )


@router.callback_query(F.data.startswith("catdelete:"))
async def category_delete_callback(query: CallbackQuery, store: TaskStore) -> None:
    category_index = int(query.data.split(":", 1)[1])
    categories = store.list_categories(query.from_user.id)
    if category_index < 0 or category_index >= len(categories):
        await query.answer("Не нашел категорию", show_alert=True)
        return
    store.delete_category(query.from_user.id, categories[category_index])
    await query.answer("Категория удалена")
    if query.message:
        updated = store.list_categories(query.from_user.id)
        await edit_message_safely(
            query.message,
            category_manage_message(updated),
            category_manage_keyboard(updated),
        )


@router.callback_query(F.data.startswith("catclear:"))
async def category_clear_callback(query: CallbackQuery, store: TaskStore) -> None:
    task_id = int(query.data.split(":", 1)[1])
    try:
        task = store.update_category(query.from_user.id, task_id, None)
    except LookupError:
        await query.answer("Не нашел задачу", show_alert=True)
        return
    await query.answer("Категория очищена")
    if query.message:
        await edit_message_safely(
            query.message,
            task_editor_message(task),
            task_editor_keyboard(task),
        )


@router.callback_query(F.data.startswith("prompt:"))
async def prompt_callback(query: CallbackQuery, store: TaskStore) -> None:
    _, action, task_id_raw = query.data.split(":", 2)
    task_id = int(task_id_raw)
    try:
        store.get_task(query.from_user.id, task_id)
    except LookupError:
        await query.answer("Не нашел задачу", show_alert=True)
        return
    chat_id = query.message.chat.id if query.message else None
    message_id = query.message.message_id if query.message else None
    store.set_edit_state(query.from_user.id, action, task_id, chat_id, message_id)
    await query.answer()
    prompt = "Пришли новый текст задачи." if action == "text" else "Пришли новую категорию."
    if query.message:
        await query.message.answer(
            f"{prompt}\nДля отмены: /cancel",
            reply_markup=InlineKeyboardMarkup(
                inline_keyboard=[
                    [InlineKeyboardButton(text="Отмена", callback_data="cancel_edit")]
                ]
            ),
        )


@router.callback_query(F.data == "cancel_edit")
async def cancel_edit_callback(query: CallbackQuery, store: TaskStore) -> None:
    store.clear_edit_state(query.from_user.id)
    await query.answer("Отменено")
    if query.message:
        await query.message.delete()


@router.message(Command("cancel"))
async def cancel_command(message: Message, store: TaskStore) -> None:
    store.clear_edit_state(message.from_user.id)
    await message.answer("Ок, отменил редактирование.")


@router.message(Command("organize"))
async def organize_command(message: Message, store: TaskStore, ai: OpenRouterClient) -> None:
    await organize_for_user(message, store, ai)


@router.callback_query(F.data == "organize")
async def organize_callback(
    query: CallbackQuery, store: TaskStore, ai: OpenRouterClient
) -> None:
    await query.answer("Раскладываю задачи")
    if query.message:
        await organize_for_user(query.message, store, ai, user_id=query.from_user.id)


async def organize_for_user(
    message: Message,
    store: TaskStore,
    ai: OpenRouterClient,
    user_id: int | None = None,
) -> None:
    user_id = user_id or message.from_user.id
    active = store.list_tasks(user_id)
    if not active:
        await message.answer("Активных задач пока нет.")
        return
    if not ai.enabled:
        await message.answer(
            "AI пока не включен: добавь OPENROUTER_API_KEY в окружение и перезапусти бота."
        )
        return

    progress = await message.answer("Смотрю на список и навожу порядок...")
    updates = await ai.organize(active)
    if not updates:
        await progress.edit_text("Не получилось уверенно упорядочить задачи. Список не менял.")
        return

    changed = store.apply_updates(user_id, updates)
    await progress.edit_text(
        task_list_message(changed, title="Упорядочил"),
        reply_markup=list_keyboard(store.list_tasks(user_id)),
    )


@router.message(Command("done"))
async def done_command(message: Message, command: CommandObject, store: TaskStore) -> None:
    task_id = parse_task_id(command.args)
    if task_id is None:
        await message.answer("Напиши так: /done 12")
        return
    await mark_done(message, store, task_id)


@router.callback_query(F.data.startswith("done:"))
async def done_callback(query: CallbackQuery, store: TaskStore) -> None:
    task_id = int(query.data.split(":", 1)[1])
    try:
        store.mark_done(query.from_user.id, task_id)
    except LookupError:
        await query.answer("Не нашел активную задачу", show_alert=True)
        return
    await query.answer("Готово")
    if query.message:
        await show_task_list(query.message, store, query.from_user.id)


async def mark_done(
    message: Message,
    store: TaskStore,
    task_id: int,
    user_id: int | None = None,
) -> None:
    try:
        task = store.mark_done(user_id or message.from_user.id, task_id)
    except LookupError:
        await message.answer(f"Не нашел активную задачу #{task_id}.")
        return
    await message.answer("Закрыл:\n" + task_line(task), reply_markup=action_keyboard(task))


@router.callback_query(F.data.startswith("restore:"))
async def restore_callback(query: CallbackQuery, store: TaskStore) -> None:
    task_id = int(query.data.split(":", 1)[1])
    try:
        task = store.restore(query.from_user.id, task_id)
    except LookupError:
        await query.answer("Не нашел задачу", show_alert=True)
        return
    await query.answer("Вернул")
    if query.message:
        await query.message.answer("Вернул в активные:\n" + task_line(task))


@router.message(Command("delete"))
async def delete_command(message: Message, command: CommandObject, store: TaskStore) -> None:
    task_id = parse_task_id(command.args)
    if task_id is None:
        await message.answer("Напиши так: /delete 12")
        return
    await delete_task(message, store, task_id)


@router.callback_query(F.data.startswith("delete:"))
async def delete_callback(query: CallbackQuery, store: TaskStore) -> None:
    task_id = int(query.data.split(":", 1)[1])
    try:
        store.delete(query.from_user.id, task_id)
    except LookupError:
        await query.answer("Не нашел задачу", show_alert=True)
        return
    await query.answer("Удалил")
    if query.message:
        await show_task_list(query.message, store, query.from_user.id)


async def delete_task(
    message: Message,
    store: TaskStore,
    task_id: int,
    user_id: int | None = None,
) -> None:
    try:
        task = store.delete(user_id or message.from_user.id, task_id)
    except LookupError:
        await message.answer(f"Не нашел задачу #{task_id}.")
        return
    await message.answer("Удалил:\n" + task_line(task))


@router.message(Command("edit"))
async def edit_command(message: Message, command: CommandObject, store: TaskStore) -> None:
    match = re.match(r"^\s*(\d+)\s+(.+)$", command.args or "", flags=re.DOTALL)
    if not match:
        await message.answer("Напиши так: /edit 12 новый текст задачи")
        return
    task_id = int(match.group(1))
    text = match.group(2).strip()
    try:
        task = store.update_text(message.from_user.id, task_id, text)
    except LookupError:
        await message.answer(f"Не нашел задачу #{task_id}.")
        return
    await message.answer("Обновил:\n" + task_line(task), reply_markup=action_keyboard(task))


@router.message(F.text)
async def add_task(message: Message, store: TaskStore, ai: OpenRouterClient) -> None:
    text = message.text.strip()
    if not text:
        return

    state = store.get_edit_state(message.from_user.id)
    if state is not None:
        await apply_edit_response(message, store, state.action, state.task_id, text, state.payload)
        if state.chat_id and state.message_id:
            try:
                if state.action in {"text", "category"}:
                    task = store.get_task(message.from_user.id, state.task_id)
                    await message.bot.edit_message_text(
                        chat_id=state.chat_id,
                        message_id=state.message_id,
                        text=task_editor_message(task),
                        reply_markup=task_editor_keyboard(task),
                    )
                elif state.action in {"category_add", "category_rename"}:
                    categories = store.list_categories(message.from_user.id)
                    await message.bot.edit_message_text(
                        chat_id=state.chat_id,
                        message_id=state.message_id,
                        text=category_manage_message(categories),
                        reply_markup=category_manage_keyboard(categories),
                    )
            except TelegramBadRequest:
                pass
        store.clear_edit_state(message.from_user.id)
        return

    drafts = await ai.parse_tasks(text)
    if not drafts:
        await message.answer("Не увидел задачи в сообщении. Попробуй написать чуть конкретнее.")
        return
    created = store.add_tasks(message.from_user.id, drafts)
    await message.answer(added_message(created), reply_markup=list_keyboard(created))


async def apply_edit_response(
    message: Message,
    store: TaskStore,
    action: str,
    task_id: int,
    text: str,
    payload: str | None = None,
) -> None:
    try:
        if action == "text":
            task = store.update_text(message.from_user.id, task_id, text)
        elif action == "category":
            category = None if text.lower() in {"-", "нет", "без", "без категории"} else text
            task = store.update_category(message.from_user.id, task_id, category)
        elif action == "category_add":
            category = store.add_category(message.from_user.id, text)
            if category is None:
                await message.answer("Название категории пустое или служебное. Пришли другое.")
                return
            await message.answer(f"Добавил категорию: {category}")
            return
        elif action == "category_rename":
            if not payload:
                await message.answer("Не помню, какую категорию переименовываем. Попробуй через /tasks.")
                return
            category = store.rename_category(message.from_user.id, payload, text)
            if category is None:
                await message.answer("Новое название категории пустое или служебное. Пришли другое.")
                return
            await message.answer(f"Переименовал категорию: {payload} -> {category}")
            return
        else:
            await message.answer("Не понял, что редактируем. Попробуй еще раз через /tasks.")
            return
    except LookupError:
        await message.answer(f"Не нашел задачу #{task_id}.")
        return
    await message.answer("Обновил:\n" + task_line(task), reply_markup=task_editor_keyboard(task))


def parse_task_id(args: str | None) -> int | None:
    if not args:
        return None
    match = re.search(r"\d+", args)
    return int(match.group(0)) if match else None


async def run_bot() -> None:
    logging.basicConfig(level=logging.INFO)
    settings = load_settings()
    store = create_store(settings)
    ai = OpenRouterClient(settings.openrouter_api_key, settings.openrouter_model)

    bot = Bot(settings.bot_token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    await configure_bot_commands(bot)

    dispatcher = Dispatcher()
    dispatcher.include_router(router)

    try:
        await dispatcher.start_polling(bot, store=store, ai=ai)
    finally:
        store.close()
        await bot.session.close()


def main() -> None:
    asyncio.run(run_bot())


async def configure_bot_commands(bot: Bot) -> None:
    await bot.set_my_commands(
        [
            BotCommand(command="tasks", description="Показать активные задачи"),
            BotCommand(command="done_tasks", description="Показать выполненные задачи"),
            BotCommand(command="organize", description="Разложить задачи через AI"),
            BotCommand(command="cancel", description="Отменить ввод/редактирование"),
            BotCommand(command="help", description="Подсказка по боту"),
        ]
    )


if __name__ == "__main__":
    main()
