# Наблюдение: логи, дашборд, офис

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


## Graphify: как он теперь реально используется

1. **Чистый индекс**: graphify уважает `.gitignore` проекта — `logs/`,
   `events.jsonl`, `status.json`, checkpoints исключены (в chromadrop это
   срезало 241 мусорный узел). Индекс = только артефакты + workspace-код.
2. **Агенты запрашивают граф**: узлы сценария с
   `tools: ["Bash(graphify:*)"]` (game_dev, landing) получают в
   headless-сессии право запускать `graphify explain/path/query`, PATH
   дополняется `.venv/bin`, а в task автоматически добавляется подсказка,
   как спрашивать граф перед большими изменениями. Проверено вживую: агент
   в chromadrop сам вызвал `graphify explain "applyGravity"` и корректно
   описал call-граф.
3. **В отчёте проекта** (UI/REST `/projects/{name}/report`) — размер графа
   и путь к graph.html.
