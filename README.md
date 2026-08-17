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

## Что дальше

- Форк Pixel Agents: реальный provider по `StudioProvider.ts`, departments→Areas.
- MCP gateway + per-role allowlist (image/video/Godot/git инструменты).
- Domain Graph (Task→KPI→Objective) отдельно от Graphify; общий Knowledge API → MCP.
- KPI engine как ещё один подписчик шины (`kpi.updated` уже в протоколе).
- Вложенные шаблоны пайплайнов (`template: design_bureau`) = переиспользуемые subgraph'ы.
- Redis Streams вместо file-tail, когда появится больше одного процесса.
