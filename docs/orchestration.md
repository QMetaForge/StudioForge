# Мультипроектная оркестрация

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


## Администрирование из UI

Дашборд (`viewer-next`, :3000) — полная админка поверх REST studiod:

- **«+ проект»** в шапке — форма: имя, идея (бриф), стиль, папка, сценарий,
  модель. POST /projects генерирует project.yaml в `~/.studio/specs/` и
  регистрирует проект.
- **Чипы проектов** показывают живой статус (○ new ◐ running ◑ гейт ● done ✕ crash),
  клик — переключение.
- **Панель DETAIL** выбранного проекта: кнопки «▶ запуск (автопилот)» /
  «▶ запуск (с гейтами)» / «▶ stub-проба» / «⏹ остановить»; на гейте — текст
  утверждаемого артефакта прямо в панели + «✔ approve» / «✕ reject».
- Статусы поллятся каждые 3с (GET /projects); события — по WS как раньше.

REST для интеграций: `GET /scenarios`, `POST /projects` (создание из формы),
`GET /projects/{name}/file?path=` (чтение файла проекта, путь заперт в home),
плюс run/approve/reject/stop.

### Отчёт проекта в UI

Панель проекта в дашборде показывает: сколько агентов работало и их
активность (по событиям), список артефактов со статусами/авторами/версиями
(клик — открыть текст), файлы workspace (клик — открыть), размер knowledge
graph. Форма «+ проект» умеет «создать и запустить» в одном действии:
с гейтами / автопилот / stub-проба.

## Public layer: платформа «промпт → игра» (MVP)

Соцсеть вайб-промптеров: любой пишет фразу — студия строит игру и публикует.

```
/arcade (витрина) ──промпт──► POST /public/create
   │                             │ user_token (аноним, localStorage) = скоуп:
   │                             │ свои проекты в ~/StudioProjects/users/<token>/,
   │                             │ квота STUDIO_PUBLIC_QUOTA (3 игры/день)
   │                             ▼
   │                    scenario web_game (без гейтов, sonnet):
   │                    game_concept (энхансер идеи) → game_developer
   │                    (canvas-игра + verify-loop) → publisher (card.json)
   │                             │ done → автопубликация
   ▼                             ▼
GET /public/catalog ◄── /games/<slug>/ (статика) + карточка каталога
/play/<slug> — iframe игры + описание + управление
```

- Публикация существующего проекта: `POST /projects/{name}/publish`
  (так в каталог попал chromadrop).
- Backend публичных прогонов: `STUDIO_PUBLIC_LLM` (default claude-code).
- Честные ограничения MVP (roadmap): auth (сейчас аноним-токен), изоляция
  прогонов только namespace'ом (нужны docker-песочницы для verify),
  модерация каталога, домены/хостинг наружу.
