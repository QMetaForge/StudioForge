# Product Studio: конвейер продукта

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

