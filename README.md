# НЕЙМАРК · Виртуальный холодильник

Telegram Mini App и Telegram-бот для учёта личных продуктов в общем холодильнике общежития, обмена с соседями, контроля долгов и генерации рецептов с помощью GigaChat. Весь проект написан на **Python** (модульный монолит).

- 🌐 **Telegram Mini App**: `http://127.0.0.1:8000/app` *(или публичный `MINI_APP_URL`)*
- 🤖 **Telegram-бот**: [@neimark_fridge_bot](https://t.me/neimark_fridge_bot)

## Технологический стек

- **Backend API**: Python 3.12+, FastAPI, SQLAlchemy (async), Alembic, PostgreSQL, Pydantic, HTTPX
- **Telegram-бот**: Aiogram 3 (`bot/`)
- **Telegram Mini App**: FastAPI + Jinja2 + HTMX (`frontend/`) в фирменном стиле ИТ-Кампуса НЕЙМАРК
- **Внешние сервисы**: GigaChat API (распознавание текста, фото/чеков, рецепты, аналитика), Open Food Facts API (штрихкоды)
- **Качество кода и тесты**: Pytest, Ruff, Mypy (`strict`), Docker Compose

## Структура проекта

```text
neimark-fridge/
├── backend/       # FastAPI модульный монолит (15 модулей)
├── bot/           # Telegram-бот (Aiogram): /start, ИИ-ввод текста/чека, воркер уведомлений и быстрые кнопки
├── frontend/      # Telegram Mini App (Jinja2 + HTMX + CSS НЕЙМАРК): 8 экранов
├── migrations/    # Миграции Alembic
├── tests/         # Тесты Pytest (бэкенд, бот, Mini App)
├── compose.yaml   # PostgreSQL + FastAPI/Mini App + Telegram-бот
└── Dockerfile
```

## Быстрый старт (локально)

1. Скопируйте `.env.example` в `.env` и заполните секреты (`BOT_TOKEN`, `JWT_SECRET`, `BOT_API_SECRET` длиной от 32 символов, `LLM_API_KEY`, `POSTGRES_PASSWORD`, `MINI_APP_URL`):
   ```bash
   cp .env.example .env
   ```
2. Поднимите PostgreSQL:
   ```bash
   docker compose up -d db
   ```
3. Установите зависимости и примените миграции:
   ```bash
   uv sync
   uv run alembic upgrade head
   ```
4. Запустите сервер API + Telegram Mini App (`/app`):
   ```bash
   uv run python -m backend.run
   ```
   *(На Linux/macOS также можно запускать напрямую через `uv run uvicorn backend.main:app --reload`.)*
5. В отдельном терминале запустите Telegram-бота:
   ```bash
   uv run python -m bot.main
   ```

## Запуск всех сервисов через Docker Compose

```bash
docker compose up --build
```

## Тесты и проверки

```bash
uv run pytest
uv run ruff check .
uv run mypy backend bot frontend tests
```
