# CLI и запуск

## Запуск

```bash
python3.12 -m venv .venv && .venv/bin/pip install -r requirements.txt

# 1. Запуск (офлайн-stub; без --stub пойдёт в Claude API)
.venv/bin/python run_graph.py scenarios/concept_docs.yaml --stub \
  --run-dir artifacts/demo --thread run1 \
  --brief "Небольшой roguelike. Постсоветская станция, 1994. PS1+VHS. 2 часа. Godot."
# ⏸ остановится на human gate (concept/vision) — это interrupt() c checkpoint'ом

# 2. Читаешь artifacts/demo/concept/vision.md, решаешь:
.venv/bin/python run_graph.py scenarios/concept_docs.yaml --stub \
  --run-dir artifacts/demo --thread run1 --brief x --resume approve
# досчитает DAG (development+marketing параллельно), затем graphify-индексация

# 3. Событийный мост для визуализатора
.venv/bin/python -m engine.ws_bridge --log artifacts/demo/events.jsonl --port 8765
# клиент получает полный replay + live tail

# Граф знаний
open artifacts/demo/graphify-out/graph.html
.venv/bin/graphify explain "vision" --graph artifacts/demo/graphify-out/graph.json
```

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

