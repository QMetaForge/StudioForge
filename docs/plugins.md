# Плагины и агент-аналитик

## Агент-аналитик (scenarios/research.yaml)

Исследует заданную цель в контексте существующего проекта и превращает
результат в карточки задач.

```
goal ──► analyst (tools: graphify + Read/Grep/Glob, ревью критиком)
              │  artifacts/research/report.md   ← индексируется в graphify:
              ▼                                    контекст исследований копится
         task_writer ──► workspace/tasks/cards.json + CARDS.md
```

- **Запуск**: `POST /projects/{name}/research {"goal": "..."}` (отдельный
  тред `research-<ts>`, основные пайплайны проекта не трогаются — артефакт-кэш),
  либо CLI: `run_graph.py scenarios/research.yaml --project-file ... --goal "..."`.
- **Память**: отчёты — обычные артефакты, после прогона graphify их
  индексирует; следующее исследование видит предыдущие через граф.
  (Примечание: graphify — knowledge graph, не векторная БД: AST + явные
  связи, запросы `explain/path/query`. Роль «персистентного контекста»
  выполняет он.)
- **Карточка задачи** (cards.json): id, title, project, goal, description,
  acceptance (проверяемые критерии), priority, effort, depends_on, sources.
- **Разовый вопрос без полного исследования**:
  `POST /projects/{name}/ask {"question": "..."}` — синхронная headless-сессия
  в папке проекта с доступом к графу и файлам. Проверено вживую: на вопрос
  о подсчёте очков аналитик ответил с точными file:line и формулой.

## ИИ-стратег (scenarios/market_research.yaml)

Тот же паттерн, что research, но наружу: **strategist** с реальным
веб-поиском (WebSearch/WebFetch) + знанием продукта из графа. Отчёт:
потенциал рынка с источниками, конкуренты, 2-3 сегмента ЦА с выбором
основного, коммуникационная стратегия по каналам, риски и дешёвые тесты
гипотез → карточки задач. Запуск: телеграм `/strategy <proj> <цель>` или
`POST /projects/{name}/research {"goal": "...", "scenario": "market_research"}`.

## Telegram-бот (plugins/telegram_bot.py)

Подключаемый плагин: знает только REST studiod, ядро не трогает,
зависимостей нет (stdlib, long polling).

```bash
export TELEGRAM_BOT_TOKEN=...   # @BotFather
make start                      # studiod должен работать
.venv/bin/python plugins/telegram_bot.py
```

Команды: `/projects`, `/gates`, `/approve|/reject <proj>`, `/run <proj>`,
`/report <proj>`, `/research <proj> <цель>`, `/strategy <proj> <цель>`, `/ask <proj> <вопрос>`.
Плюс push: бот сам присылает уведомление, когда какой-то проект встал на
human-гейт (поллинг /gates каждые 30с, подписка чата — по /start).

Паттерн для новых плагинов тот же: потребляй WS `/ws` (события) и REST
studiod (действия) — Slack/Discord/JIRA подключаются аналогично.

## Capability Registry: система описывает себя сама

Ответ на «что ты можешь?» не захардкожен — консьерж (haiku) генерирует его
из живого реестра `GET /capabilities`:

- **сценарии** — из `description:` в `scenarios/*.yaml` (добавил сценарий —
  бот сам начнёт его предлагать);
- **плагины** — регистрируются сами: `POST /plugins/register` (name, kind,
  description, commands) + heartbeat раз в 60с; молчит 3 минуты — выпадает
  из ответа (упавший телеграм-бот не обещается);
- **backend'ы** — фактические: есть ли claude CLI / codex / API-токен;
- **портфель** — живые проекты и статусы;
- **суть системы** — манифест `docs/essence.md`, подмешивается консьержу
  (та самая «суть проекта в весах», только в контексте, а не в весах).

Хардкод остался только как fallback при недоступности LLM. Новый плагин
обязан лишь дергать /plugins/register — и он автоматически появляется в
самоописании системы.
