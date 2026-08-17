# LLM backends и модели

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

