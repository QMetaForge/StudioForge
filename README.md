# X — AI Studio: LangGraph + Event Bus + Graphify + Pixel Agents

Прототип «автономной студии». Зафиксированная архитектура:

```
scenario.yaml ─► LangGraph (parent graph)
                   └─ pipeline subgraphs: produce ─► review-loop ─► gate
                        │        (interrupt() на human gate / эскалации)
                        ▼
                  Artifact Store (файлы + manifest: статус, provenance)
                        │ artifact.approved
                        ▼
                  Knowledge Service ──► graphify update ──► graph.json/html
                        
ВСЕ СЛОИ ──► Event Bus (Studio Event Protocol)
               ├─ console sink
               ├─ events.jsonl (append-only, replayable)
               └─ ws_bridge ──► Pixel Agents provider / Grafana / dashboard
```

Ключевая развязка: оркестратор пишет только события протокола; UI читает только
события протокола. Никто ни про кого не знает.

## Компоненты

| Файл | Что делает |
|---|---|
| `engine/events.py` | Studio Event Protocol (словарь MVP-событий) + EventBus + sinks |
| `engine/graph.py` | Scenario → LangGraph: subgraph на пайплайн, join-рёбра по `depends_on`, review-петля как conditional edge, `interrupt()` на `gate: human` и на исчерпании review-бюджета, SQLite checkpointer |
| `engine/knowledge.py` | Knowledge Service: `artifact.approved` → `graphify update` (детерминированный AST-индекс, без LLM) + `explain`/`path` запросы |
| `engine/ws_bridge.py` | WebSocket-мост: tail `events.jsonl` → replay + live для подключённых клиентов |
| `engine/artifacts.py` | Artifact store: статусы `draft/approved/pending_human/rejected`, версии, хэши входов |
| `engine/scenario.py` | YAML DSL → DAG (валидация, топосортировка) |
| `engine/llm.py`, `engine/agent.py` | Claude (`claude-opus-5`) или офлайн-stub; роль = `prompts/<role>.md` |
| `integrations/pixel-agents/StudioProvider.ts` | Reference-скетч provider'а для форка Pixel Agents: маппинг событий → AgentEvent, department→area, tool→станция в офисе |
| `run_graph.py` | CLI: запуск / resume по `thread_id` |
| `run.py` | Легаси-раннер без LangGraph (оставлен для сравнения) |

## LLM backends: подписка сейчас, токен потом

`--llm auto|claude-code|codex|api|stub` (auto: claude-code CLI → api → stub):

| Backend | Чем платишь | Как работает |
|---|---|---|
| `claude-code` | подписка Claude (Pro/Max) | каждый агент = headless-сессия `claude -p`; наследует твои MCP-серверы; `--allow-tools 'mcp__higgsfield__*'` даёт субагенту реальные инструменты |
| `codex` | подписка Codex | headless `codex exec` на вызов |
| `api` | API-токен (за токены) | anthropic SDK, `claude-opus-5`; «воткнул ANTHROPIC_API_KEY — работает то же самое» |
| `stub` | ничего | офлайн, детерминированный |

Интерфейс один (`BaseLLM.complete`), так что миграция подписка → API — один флаг.
Пример субагента с MCP-доступом (медиа-генерация через higgsfield):

```bash
.venv/bin/python run_graph.py scenarios/product_studio.yaml \
  --llm claude-code --allow-tools 'mcp__higgsfield__*' \
  --project-file project.yaml --run-dir artifacts/real --thread run1
```

## Запуск

```bash
python3.12 -m venv .venv && .venv/bin/pip install -r requirements.txt

# 1. Запуск (офлайн-stub; без --stub пойдёт в Claude API)
.venv/bin/python run_graph.py scenarios/game_studio.yaml --stub \
  --run-dir artifacts/demo --thread run1 \
  --brief "Небольшой roguelike. Постсоветская станция, 1994. PS1+VHS. 2 часа. Godot."
# ⏸ остановится на human gate (concept/vision) — это interrupt() c checkpoint'ом

# 2. Читаешь artifacts/demo/concept/vision.md, решаешь:
.venv/bin/python run_graph.py scenarios/game_studio.yaml --stub \
  --run-dir artifacts/demo --thread run1 --brief x --resume approve
# досчитает DAG (development+marketing параллельно), затем graphify-индексация

# 3. Событийный мост для визуализатора
.venv/bin/python -m engine.ws_bridge --log artifacts/demo/events.jsonl --port 8765
# клиент получает полный replay + live tail

# Граф знаний
open artifacts/demo/graphify-out/graph.html
.venv/bin/graphify explain "vision" --graph artifacts/demo/graphify-out/graph.json
```

## Studio Event Protocol

Один JSON на событие (см. `engine/events.py`, `EVENT_TYPES`):

```json
{"event_id":"evt_000017","timestamp":"2026-08-17T13:02:11Z",
 "project_id":"project-1","scenario_id":"game_studio",
 "pipeline_id":"art_direction","agent_id":"art_director",
 "type":"tool.started","payload":{"tool":"image_generation"}}
```

Правила: consumers игнорируют неизвестные типы; `events.jsonl` — источник
истины и replay-лог; шина in-process сейчас, Redis Streams потом — интерфейс
`emit()` не меняется.

## Проектная папка отдельно от конвейера

Движок (этот репо) и проект разделены. `output:` в project.yaml задаёт
домашнюю папку проекта — там всё копится, авто-`git init`:

```
~/git/chromadrop/            # output: из project.yaml
├── project.yaml             # копия спецификации (едет с проектом)
├── artifacts/               # документы + manifest.json (статусы, provenance)
├── workspace/               # brand/ game/ landing/ media/ — реальные файлы
├── events.jsonl             # полная история событий (replay для визуализатора)
├── checkpoints.sqlite       # состояние LangGraph (resume по --thread)
└── graphify-out/            # knowledge graph проекта
```

Приоритет: `--run-dir` (явный) → `output:` из спеки → `~/StudioProjects/<project>`.

## Продолжение и восстановление

Запуск той же команды на незавершённом проекте **продолжает** его, не начинает заново:

- нет checkpoint'а → новый прогон (нужен `--project-file`/`--brief`);
- тред ждёт гейта → без флагов покажет, что именно ждёт, и выйдет;
  `--resume approve|reject` — ручное решение; `--yes` — автопилот:
  апрувит все гейты/эскалации и едет до финала;
- тред прерван не на гейте (упал процесс, ctrl-c) → продолжит с checkpoint'а,
  завершённые узлы не пересчитываются.

Что сохраняется между запусками (всё в папке проекта):
`checkpoints.sqlite` — состояние LangGraph по `--thread`; `artifacts/` +
`manifest.json` — все версии документов и статусы; `artifacts/notes.json` —
замечания ревьюера/ошибки verify (петля доработки переживает рестарт);
`workspace/` — код и файлы; `events.jsonl` — полная история; `graphify-out/` —
граф знаний (обновляется после каждого прогона по approved-артефактам).

## Смотреть процесс и граф

```bash
open ~/git/chromadrop/graphify-out/graph.html        # интерактивный knowledge graph
.venv/bin/graphify explain "Chromadrop" --graph ~/git/chromadrop/graphify-out/graph.json

.venv/bin/python -m engine.ws_bridge --log ~/git/chromadrop/events.jsonl --port 8765
# ws://127.0.0.1:8765 — replay + live поток событий (сюда подключается
# Pixel Agents provider; пока UI-форк не собран — любой ws-клиент)
tail -f ~/git/chromadrop/events.jsonl                # или просто так
```

## Product Studio: от project.yaml до игры + лендинга + промо

Заполняешь один файл — `project.yaml` (идея, deliverables, стиль, маркетинг,
стек, бюджеты) — и запускаешь полный конвейер:

```
naming (gate: human) ─► brand_identity (files: brandbook.md, logo.svg, palette.json)
        │                    │
        ├─► game_design ─────┤
        │                    ▼
        │              game_dev (files + verify: node smoke.test.mjs, loop до budget)
        │                    │
        │                    ▼
        │              landing (Next.js static, files + verify)
        └─► ugc_scripts ─► storyboards ─► media_tasks (files: tasks.json для higgsfield)
```

```bash
.venv/bin/python run_graph.py scenarios/product_studio.yaml \
  --project-file project.yaml --run-dir artifacts/ps --thread run1
# ⏸ гейт: утверждаешь имя (naming/concept.md), затем:
.venv/bin/python run_graph.py scenarios/product_studio.yaml \
  --run-dir artifacts/ps --thread run1 --resume approve
```

Новые механики движка:
- **files mode** — агент отдаёт настоящие файлы блоками `===FILE: path===`,
  движок пишет их в `workspace/<dir>` (пути изолированы).
- **verify loop** — после produce запускается команда (`node smoke.test.mjs`,
  `npm run build`, ...); при падении stderr уходит агенту как revision notes,
  до `budget` итераций, дальше эскалация человеку через interrupt.
- **project.yaml** — единая спецификация проекта вместо `--brief`.

Медиа: `workspace/media/tasks.json` — готовые higgsfield-задания (изображения
key art/баннеров + видео-шоты UGC с палитрой из брендбука в каждом промпте).
Исполняются через higgsfield MCP (оператор/Claude Code сейчас, MCP gateway потом).

## Что дальше

- Форк Pixel Agents: реальный provider по `StudioProvider.ts`, departments→Areas.
- MCP gateway + per-role allowlist (image/video/Godot/git инструменты).
- Domain Graph (Task→KPI→Objective) отдельно от Graphify; общий Knowledge API → MCP.
- KPI engine как ещё один подписчик шины (`kpi.updated` уже в протоколе).
- Вложенные шаблоны пайплайнов (`template: design_bureau`) = переиспользуемые subgraph'ы.
- Redis Streams вместо file-tail, когда появится больше одного процесса.
