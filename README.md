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

## Логи и realtime-наблюдение

Всё пишется в папку проекта, наблюдать можно четырьмя способами:

```bash
# 1. Консоль запущенного процесса: [HH:MM:SS] ⚡ события + llm#NNN ▶/✔ тайминги
# 2. Единый лог (события + LLM-вызовы с длительностями), живой tail:
tail -f ~/git/chromadrop/logs/run.log
# 3. Полные system/prompt/response КАЖДОГО вызова агента:
ls ~/git/chromadrop/logs/calls/          # 0001.md, 0002.md, ...
# 4. Машиночитаемый поток для визуализаторов:
tail -f ~/git/chromadrop/events.jsonl
.venv/bin/python -m engine.ws_bridge --log ~/git/chromadrop/events.jsonl --port 8765
#   ws://127.0.0.1:8765 — replay + live (сюда подключается Pixel Agents provider)

# Knowledge graph (после прогона):
open ~/git/chromadrop/graphify-out/graph.html
.venv/bin/graphify explain "Chromadrop" --graph ~/git/chromadrop/graphify-out/graph.json
```

## Модели: enum-алиасы + per-role

Алиасы `fable | opus | sonnet | haiku` (engine/models.py; полные `claude-*` id
проходят насквозь). Задание — в project.yaml:

```yaml
models:
  default: opus
  roles:
    critic: haiku            # ревью дешёвой быстрой моделью
    game_developer: fable    # самое сложное — самой сильной
```

CLI `--model sonnet` перекрывает `models.default`. Работает в обоих backend'ах:
claude-code (`--model` у headless-сессии) и api (model в запросе SDK). Механика:
per-role модель кладётся в contextvar перед вызовом агента.

## Мультяшный офис

Два варианта:

**1. Свой viewer (встроен, работает сразу).** Canvas-офис поверх Studio Event
Protocol: комнаты = пайплайны, агенты-эмодзи ходят к столам/станциям
(verify → Build rig, graphify → Library), думают, ждут человека с ❓,
падают с ⚠️, апрувы ✅. Архитектура three.js-ready: мир в world-координатах
(тайлы), Sim отделена от рендера — миграция на WebGL = замена класса
`CanvasRenderer`, мир и симуляция не трогаются.

```bash
.venv/bin/python -m engine.ws_bridge --log ~/git/chromadrop/events.jsonl \
  --port 8765 --viewer
open "http://127.0.0.1:8766/office.html?ws=ws://127.0.0.1:8765"
# replay всей истории + live; работает и во время прогона, и после
```

**1b. Next.js-визуализатор** (`viewer-next/`) — та же симуляция, нормальная
архитектура: `lib/protocol.ts` (контракт событий) / `lib/sim.ts` (мир в world
units, без DOM) / `components/OfficeCanvas.tsx` (Canvas2D-рендерер за
интерфейсом `IRenderer` — three.js подключается новым классом) /
`AgentSidebar` — живой список агентов **со стримом их «мыслей»** (частичный
вывод модели через throttled `agent.thinking` события из stream-json
headless-сессий) / `EventTicker`.

```bash
cd viewer-next && npm install && npm run dev
open "http://127.0.0.1:3000/?ws=ws://127.0.0.1:8765"   # мост должен быть поднят
```

**2. Pixel Agents (пиксель-арт, сторонний).** Наши субагенты — это headless
Claude Code-сессии, и они стартуют с cwd = папка проекта, поэтому:

```bash
cd ~/git/chromadrop && npx pixel-agents
# открой URL с ?token=, в Settings разреши установку hooks (один раз),
# затем запусти конвейер — агенты появятся персонажами в офисе
```

Ограничение Pixel Agents: персонажи анонимные (он не знает наших ролей),
именованные департаменты/станции — это наш viewer или форк с
`integrations/pixel-agents/StudioProvider.ts`.

## Справочник CLI

`run_graph.py <scenario.yaml> [flags]`:

| Флаг | Значение |
|---|---|
| `--project-file P` | project.yaml: бриф + `output:` (папка проекта) + имя проекта |
| `--brief "..."` | бриф строкой (альтернатива project-file) |
| `--run-dir DIR` | явная папка проекта; приоритет над `output:`; дефолт `~/StudioProjects/<project>` |
| `--thread ID` | id прогона в checkpoints.sqlite (default `run-1`); тот же id = продолжение |
| `--llm auto\|claude-code\|codex\|api\|stub` | backend; `auto`: claude-code → api → stub |
| `--model M` | модель для claude-code (`claude --model`) |
| `--allow-tools PAT` | allowlist инструментов headless-сессий, напр. `'mcp__higgsfield__*'`; повторяемый |
| `--resume approve\|reject` | ручное решение по ожидающему гейту/эскалации |
| `--verbose` | поток событий в консоль вместо мини-статуса TUI |
| `--watch` | автоподъём event-моста + офис-визуализатора (порт 8765/8766) |
| `--yes` | автопилот: продолжить, все гейты/эскалации approve, до финала |
| `--no-verify` | пропустить build/test-петли |
| `--no-knowledge` | не индексировать graphify |
| `--stub` | алиас `--llm stub` |

Поведение без `--resume`/`--yes`: новый тред — новый прогон; тред на гейте —
печатает, чего ждёт, и выходит; тред, прерванный не на гейте — продолжает
с checkpoint'а. `engine/ws_bridge.py`: `--log <events.jsonl> --host --port`.
Легаси-раннер `run.py` (без LangGraph): `--brief --run-dir --stub --yes`.

Настройки не в CLI: `project.yaml` (спека: deliverables, стиль, бюджеты
итераций — `budget` на узел из `budgets:` пока проставляется в сценарии),
`scenarios/*.yaml` (DAG: `agent, task, depends_on, review, verify, gate,
mode, workspace, budget`), `prompts/<role>.md` (роли агентов).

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

## Мультипроектная оркестрация (studio / studiod)

Ядро не менялось: 1 воркер-процесс `run_graph` = 1 проект, всё состояние —
в папке проекта. Мультипроектность — слой сверху, три ступени включения:

### Ступень 1: CLI `studio.py`

```bash
.venv/bin/python studio.py add project.yaml     # регистрация (имя/scenario/output из спеки)
.venv/bin/python studio.py run chromadrop --llm claude-code --yes
.venv/bin/python studio.py list                 # ○ new ◐ running ◑ waiting_gate ● done ✕ crashed
.venv/bin/python studio.py gates                # все проекты, ждущие человека
.venv/bin/python studio.py approve chromadrop   # resume с опциями исходного прогона
.venv/bin/python studio.py status chromadrop    # status.json + хвост лога
.venv/bin/python studio.py stop chromadrop      # SIGTERM группе; checkpoint цел
```

Механика: реестр `~/.studio/registry.json` (`STUDIO_HOME` переопределяет);
воркер пишет `<home>/status.json` (running/waiting_gate/done/failed + pid,
гейты с причинами) — контрол-плоскость читает состояние без парсинга логов,
мёртвый pid детектится как crashed (лечится повторным `run` — auto-resume).
Опции прогона (llm/model/yes) запоминаются в реестре: `approve` не может
случайно переключить проект со stub на подписку. Глобальный лимит
headless-сессий на ВСЕ проекты: файловые локи `~/.studio/sessions`
(`STUDIO_MAX_SESSIONS`, default 3) — N воркеров делят одну подписку.

### Ступень 2: демон `studiod` + мультипроектный дашборд

```bash
.venv/bin/uvicorn studiod:app --port 8500
# REST: GET /projects, /gates; POST /projects/{name}/run|approve|reject|stop
# WS /ws: агрегат событий ВСЕХ проектов (replay + live)
cd viewer-next && npm run dev
open http://127.0.0.1:3000        # дашборд по умолчанию слушает ws://127.0.0.1:8500/ws
```

Агрегатор тейлит `events.jsonl` каждого зарегистрированного проекта и мержит
в один WS — `project_id` уже есть в каждом событии протокола. В шапке
дашборда — чипы проектов (клик = переключение), состояние — отдельный
reducer на проект.

### Ступень 3: Redis Streams (воркеры на разных машинах)

```bash
export STUDIO_REDIS_URL=redis://127.0.0.1:6379/0   # включает транспорт
# нет Redis: docker compose -f docker-compose.studio.yml up -d
```

Воркеры дополнительно публикуют события в стрим `studio:events`
(XADD, maxlen), studiod при заданном `STUDIO_REDIS_URL` читает стрим вместо
файлов. `events.jsonl` остаётся всегда — источник истины и replay проекта;
Redis — только транспорт. Протокол не меняется. Проверено end-to-end:
воркер → XADD → studiod → WS-клиент.

Узкие места по дизайну: общая подписка (решается глобальными слотами сессий)
и человек на гейтах (решается единым inbox: `studio gates` / GET /gates).

## Что дальше

- Форк Pixel Agents: реальный provider по `StudioProvider.ts`, departments→Areas.
- MCP gateway + per-role allowlist (image/video/Godot/git инструменты).
- Domain Graph (Task→KPI→Objective) отдельно от Graphify; общий Knowledge API → MCP.
- KPI engine как ещё один подписчик шины (`kpi.updated` уже в протоколе).
- Вложенные шаблоны пайплайнов (`template: design_bureau`) = переиспользуемые subgraph'ы.
- Per-project бюджеты вызовов/токенов в реестре + KPI engine.
- Кнопки run/approve в дашборде (REST уже есть в studiod).
# StudioForge
