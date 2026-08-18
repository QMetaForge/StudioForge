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

## Telegram-бот (plugins/telegram_bot.py)

Подключаемый плагин: знает только REST studiod, ядро не трогает,
зависимостей нет (stdlib, long polling).

```bash
export TELEGRAM_BOT_TOKEN=...   # @BotFather
make start                      # studiod должен работать
.venv/bin/python plugins/telegram_bot.py
```

Команды: `/projects`, `/gates`, `/approve|/reject <proj>`, `/run <proj>`,
`/report <proj>`, `/research <proj> <цель>`, `/ask <proj> <вопрос>`.
Плюс push: бот сам присылает уведомление, когда какой-то проект встал на
human-гейт (поллинг /gates каждые 30с, подписка чата — по /start).

Паттерн для новых плагинов тот же: потребляй WS `/ws` (события) и REST
studiod (действия) — Slack/Discord/JIRA подключаются аналогично.
