# X — AI Studio

Автономная продуктовая студия: заполняешь `project.yaml` — конвейер агентов
(LangGraph) выдаёт нейминг, брендбук, игру с verify-loop'ом, лендинг,
UGC-сценарии, медиа-промпты и docker-упаковку. Работает на подписке Claude
(headless-сессии) или по API-токену. Несколькими проектами управляет
контрол-плоскость `studio`/`studiod` с дашбордом.

## Quickstart

```bash
python3.12 -m venv .venv && .venv/bin/pip install -r requirements.txt

# один проект (офлайн-проба): стоп на human-гейте -> resume
.venv/bin/python run_graph.py scenarios/product_studio.yaml --stub \
  --project-file project.yaml --thread run1
.venv/bin/python run_graph.py scenarios/product_studio.yaml --stub \
  --thread run1 --resume approve --project-file project.yaml

# по-настоящему, на подписке, до финала, с автоподъёмом визуализатора:
.venv/bin/python run_graph.py scenarios/product_studio.yaml \
  --llm claude-code --project-file project.yaml --thread run1 --yes --watch

# портфель проектов:
.venv/bin/python studio.py add project.yaml && .venv/bin/python studio.py run chromadrop --yes
.venv/bin/uvicorn studiod:app --port 8500          # REST + агрегат-WS
cd viewer-next && npm install && npm run dev        # дашборд на :3000
```

## Документация (docs/)

| Файл | Про что |
|---|---|
| [docs/architecture.md](docs/architecture.md) | Схема, компоненты, Studio Event Protocol, папка проекта |
| [docs/cli.md](docs/cli.md) | Запуск, все флаги, resume/восстановление |
| [docs/backends.md](docs/backends.md) | Подписка (claude-code/codex) vs API-токен, enum моделей, per-role |
| [docs/pipelines.md](docs/pipelines.md) | Конвейер product_studio: files mode, verify-loop, release |
| [docs/observability.md](docs/observability.md) | Логи, стрим «мыслей», дашборд, пиксельный офис, graphify |
| [docs/orchestration.md](docs/orchestration.md) | Мультипроект: studio CLI, studiod, Redis Streams |
| [docs/plugins.md](docs/plugins.md) | Агент-аналитик (research → карточки задач), Telegram-бот |
| [docs/roadmap.md](docs/roadmap.md) | Что дальше |
