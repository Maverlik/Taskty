# Taskty

Telegram-бот для личных задач: ему можно писать обычные сообщения, списки дел,
черновики и мысли. Он сохраняет задачи в SQLite, показывает активный список,
позволяет закрывать, удалять и редактировать задачи, а командой `/organize`
раскладывает их по категориям и приоритетам через OpenRouter.

## Что умеет

- Добавлять одну задачу или список задач из обычного сообщения.
- Работать без AI: строки сообщения сохраняются как отдельные задачи.
- С AI через OpenRouter: аккуратнее выделять задачи, категории, приоритеты и сроки.
- Показывать список активных задач: `/tasks`.
- Упорядочивать задачи: `/organize` или кнопка под списком.
- Закрывать задачи кнопкой или командой `/done 12`.
- Редактировать задачу: `/edit 12 новый текст`.
- Удалять задачу: `/delete 12`.

## Быстрый старт

1. Создай и активируй виртуальное окружение:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

2. Установи зависимости:

```powershell
pip install -e .
```

3. Создай `.env` рядом с `pyproject.toml`:

```dotenv
BOT_API_KEY=токен_из_BotFather
OPENROUTER_API_KEY=ключ_openrouter
OPENROUTER_MODEL=qwen/qwen3-30b-a3b-instruct-2507
DATABASE_PATH=taskty.sqlite3
```

`OPENROUTER_API_KEY` можно временно оставить пустым. Тогда бот будет работать
как простой тасктрекер без умного разбора и `/organize`.

4. Запусти бота:

```powershell
taskty
```

Или напрямую:

```powershell
python -m taskty.bot
```

## Деплой на Vercel

Для Vercel бот работает не через polling, а через webhook:

- Telegram присылает апдейты на `https://your-project.vercel.app/api/telegram`.
- Vercel поднимает Python Function на каждый апдейт.
- Задачи должны храниться во внешней базе через `DATABASE_URL`.

Локальный SQLite на Vercel использовать не стоит: файловая система serverless-функций
не является надежным постоянным диском. Самый простой вариант - создать Postgres
в Neon или через Vercel Marketplace и положить connection string в `DATABASE_URL`.

Переменные окружения для Vercel:

```dotenv
BOT_API_KEY=токен_из_BotFather
OPENROUTER_API_KEY=ключ_openrouter
OPENROUTER_MODEL=qwen/qwen3-30b-a3b-instruct-2507
DATABASE_URL=postgresql://...
WEBHOOK_SECRET=длинная_случайная_строка
```

После деплоя один раз установи webhook:

```powershell
$env:WEBHOOK_URL="https://your-project.vercel.app"
python scripts/set_webhook.py
```

То же самое после `pip install -e .`:

```powershell
taskty-set-webhook
```

Если переменные не подтягиваются локально, добавь их в `.env` или выполни
`vercel env pull` перед запуском скрипта.

## Важное про токен

Если токен бота уже был отправлен в чат, лог или публичный репозиторий, лучше
перевыпустить его через BotFather: `BotFather -> /mybots -> Bot Settings ->
API Token -> Revoke current token`.

## Модель

По умолчанию используется `qwen/qwen3-30b-a3b-instruct-2507`: это недорогая
instruct-модель, которой достаточно для JSON-разбора коротких задач. Для более
умной сортировки можно заменить `OPENROUTER_MODEL` на модель сильнее.
