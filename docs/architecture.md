# Архитектура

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

## Studio Event Protocol

Один JSON на событие (см. `engine/events.py`, `EVENT_TYPES`):

```json
{"event_id":"evt_000017","timestamp":"2026-08-17T13:02:11Z",
 "project_id":"project-1","scenario_id":"concept_docs",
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

