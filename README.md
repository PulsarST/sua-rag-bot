# sua-bot

Telegram-бот и бот для мессенджера sudosym — ИИ-ассистент для студентов.
Отвечает на вопросы по загруженным PDF-документам с помощью RAG: Qdrant
(векторная база) + OpenAI (эмбеддинги и генерация ответа) + LLM-реранкер.
Оба транспорта используют один RAG-пайплайн и одну коллекцию Qdrant.

## Как это работает

```
PDF → текст по страницам → чанки (1000 символов, overlap 200)
    → text-embedding-3-small → Qdrant

/ask <вопрос> → эмбеддинг вопроса
    → поиск top-20 в Qdrant
    → LLM-реранкер (gpt-6-luna) → top-3 релевантных фрагмента
    → ответ строго по контексту + источники (файл, страница)
```

## Быстрый старт (Docker)

1. Заполните `.env`:

   ```bash
   cp .env.example .env
   # BOT_TOKEN — токен от @BotFather
   # OPENAI_API_KEY — ключ OpenAI
   # SUDOSYM_BOT_TOKEN — токен бота sudosym (если нужен этот транспорт)
   ```

2. Положите PDF-файлы в `docs/`.

3. Запустите Qdrant:

   ```bash
   docker compose up -d qdrant
   ```

4. Загрузите документы в векторную базу:

   ```bash
   docker compose run --rm bot sua-bot-ingest --docs /app/docs
   ```

   При изменении настроек чанков или модели эмбеддингов:

   ```bash
   docker compose run --rm bot sua-bot-ingest --docs /app/docs --recreate
   ```

5. Запустите Telegram-бота:

   ```bash
   docker compose up -d bot
   docker compose logs -f bot
   ```

   Для sudosym укажите `SUDOSYM_BOT_TOKEN` и запустите
   `docker compose --profile sudosym up -d sudosym-bot` (см. раздел ниже).

Панель Qdrant: <http://localhost:6333/dashboard>.

## Локальная разработка

```bash
uv sync
docker compose up -d qdrant

# в .env QDRANT_URL=http://localhost:6333
uv run sua-bot-ingest --docs docs
uv run sua-bot            # Telegram
uv run sua-bot-sudosym    # sudosym
```

## Интеграция с sudosym

Бот подключается к глобальному WebSocket `ws://<host>/ws/bots?token=<BOT_TOKEN>`
и получает события из всех чатов, где состоит. Отвечает только на `/ask`
(и `/start`, `/help`), остальные сообщения игнорирует. Собственные сообщения
бота (`is_bot: true`) отфильтровываются, поэтому эхо-цикла нет.

1. В Android-приложении sudosym откройте «Мои боты», создайте бота
   (например, `sua_assistant`) и скопируйте его токен. Если бот уже создан
   на этом сервере, возьмите токен из его карточки.
2. Укажите адрес сервера и токен в `.env`:

   ```env
   # Docker на том же хосте:
   SUDOSYM_API_URL=http://host.docker.internal:8000
   # Локальный запуск без Docker: http://localhost:8000
   SUDOSYM_BOT_TOKEN=<токен бота>
   ```

   Бот сам добавит `/ws/bots` и преобразует `http://` в `ws://`, а
   `https://` в `wss://`. Укажите базовый адрес того же сервера, к которому
   подключается приложение. Если `SUDOSYM_API_URL` не задан, используются
   `SUDOSYM_WS_URL` (базовый WS(S)-адрес или полный адрес сокета) или `URL`
   из примера эхо-бота.
3. Запустите сервис:

   ```bash
   docker compose --profile sudosym up -d --build sudosym-bot
   docker compose logs -f sudosym-bot
   ```

4. В приложении откройте личный чат бота и отправьте обычным сообщением
   `/ask Где найти расписание занятий?`. Ответ с источниками появится
   в том же чате. Личный чат доступен владельцу бота; для других
   пользователей добавьте бота в общий чат (`POST /users/{bot_id}/chats/{chat_id}`).

При обрыве соединения клиент переподключается с экспоненциальной задержкой
(1–30 с). При отказе в доступе (HTTP 401/403 или close 1008) бот завершается с
понятной ошибкой в логах и не перезапускается автоматически: исправьте
`SUDOSYM_BOT_TOKEN` и выполните `docker compose --profile sudosym up -d
sudosym-bot` снова. Токен должен принадлежать боту на сервере, указанном в `.env`.

Приложение отправляет вопрос через `/ws/chats/{chat_id}`. Сервер
доставляет боту событие `created` через `/ws/bots`, а приложение получает
ответ в том же пользовательском сокете. Токен бота хранится у сервиса
`sudosym-bot`; для переписки пользователю достаточно своей сессии в приложении.

## Команды бота

| Команда | Описание |
| --- | --- |
| `/start` | Приветствие и краткая инструкция |
| `/help` | Как пользоваться ботом |
| `/ask <вопрос>` | Найти ответ в базе знаний |

Доступ можно ограничить: укажите Telegram ID через запятую в
`ALLOWED_USER_IDS`. Пустое значение — бот открыт всем.

## Переменные окружения

| Переменная | По умолчанию | Назначение |
| --- | --- | --- |
| `BOT_TOKEN` | — | Токен Telegram-бота |
| `OPENAI_API_KEY` | — | Ключ OpenAI |
| `OPENAI_BASE_URL` | api.openai.com | Кастомный прокси/шлюз (формат `https://host/v1`) |
| `EMBEDDING_MODEL` | `text-embedding-3-small` | Модель эмбеддингов |
| `CHAT_MODEL` | `gpt-6-luna` | Модель для реранка и ответа |
| `QDRANT_URL` | `http://localhost:6333` | Адрес Qdrant |
| `QDRANT_API_KEY` | — | Ключ Qdrant Cloud (локально не нужен) |
| `QDRANT_COLLECTION` | `student_knowledge` | Имя коллекции |
| `EMBEDDING_DIM` | `1536` | Размерность вектора |
| `RETRIEVE_TOP_K` | `20` | Сколько кандидатов достать из Qdrant |
| `RERANK_TOP_K` | `3` | Сколько оставить после реранка |
| `RERANK_MIN_SCORE` | `4` | Порог релевантности 0..10 |
| `CHUNK_SIZE` | `1000` | Размер чанка в символах |
| `CHUNK_OVERLAP` | `200` | Перекрытие чанков |
| `MAX_QUESTION_LEN` | `2000` | Максимальная длина вопроса |
| `REQUEST_TIMEOUT` | `60` | Таймаут запросов к API, секунды |
| `ALLOWED_USER_IDS` | — | Whitelist Telegram ID |
| `SUDOSYM_API_URL` | — | Базовый HTTP(S)-адрес sudosym |
| `SUDOSYM_WS_URL` | — | Базовый или полный WebSocket-адрес, если `SUDOSYM_API_URL` не задан |
| `URL` | `http://localhost:8000` | Базовый адрес из конфигурации эхо-бота, если оба значения выше пусты |
| `SUDOSYM_BOT_TOKEN` | — | Токен бота sudosym |
| `SUDOSYM_MAX_CONCURRENCY` | `2` | Одновременных RAG-запросов из sudosym |

## Структура проекта

```
src/sua_bot/
  config.py            # настройки из .env
  runtime.py           # общая инициализация RAG-зависимостей
  bot/
    handlers.py        # /start, /help, /ask (Telegram)
    utils.py           # разбиение длинных сообщений
  sudosym/
    client.py          # WebSocket-клиент, reconnect, фильтр эха
    handlers.py        # /start, /help, /ask (sudosym)
  rag/
    pdf.py             # извлечение текста из PDF (pypdf)
    chunking.py        # чанки с перекрытием
    embeddings.py      # эмбеддинги OpenAI
    store.py           # Qdrant: коллекция, upsert, поиск
    reranker.py        # LLM-реранкер
    pipeline.py        # поиск → реранк → ответ
    ingest.py          # CLI загрузки документов
```

## Ограничения

- Поддерживаются только PDF с текстовым слоем. Сканы без OCR пропускаются
  с предупреждением в логах.
- Если ответа нет в документах, бот сообщает об этом и не придумывает факты.
- LLM-реранкер добавляет один запрос к модели на каждый `/ask` (задержка и
  стоимость). При ошибке реранкера бот использует результаты векторного поиска.
- При смене `EMBEDDING_MODEL` или `EMBEDDING_DIM` нужен `--recreate` и повторная
  загрузка документов.
- Доступность `gpt-6-luna` зависит от вашего аккаунта или шлюза; при
  необходимости задайте `OPENAI_BASE_URL` и `CHAT_MODEL`.
