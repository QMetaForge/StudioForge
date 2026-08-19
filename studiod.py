#!/usr/bin/env python3
"""studiod — control-plane daemon (step 2).

REST поверх реестра studio.py + единый WebSocket всех проектов:
тейлит <home>/events.jsonl каждого зарегистрированного проекта и мержит
в один поток (project_id уже есть в каждом событии протокола).

  .venv/bin/uvicorn studiod:app --port 8500
  GET  /projects                 список + живые статусы
  POST /projects/{name}/run      {"llm": "stub", "model": null, "yes": true}
  POST /projects/{name}/approve  | /reject
  GET  /gates                    все ожидающие решения
  WS   /ws                       replay всех событий + live
"""
from __future__ import annotations

import asyncio
import json
import threading
from pathlib import Path

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware

import studio

app = FastAPI(title="studiod")

# --- Public layer: публикация игр и каталог ---------------------------------
PUBLIC_DIR = studio.STUDIO_HOME / "public"
GAMES_DIR = PUBLIC_DIR / "games"
CATALOG = PUBLIC_DIR / "catalog.json"
GAMES_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/games", StaticFiles(directory=GAMES_DIR, html=True), name="games")
app.add_middleware(CORSMiddleware, allow_origins=["*"],
                   allow_methods=["*"], allow_headers=["*"])


# --- REST --------------------------------------------------------------------

def _project_view(name: str, p: dict) -> dict:
    return {"name": name, **p, "status": studio.read_state(Path(p["home"]))}


@app.get("/projects")
def projects() -> list:
    reg = studio.load_registry()
    return [_project_view(n, p) for n, p in reg["projects"].items()]


@app.get("/gates")
def gates() -> list:
    out = []
    reg = studio.load_registry()
    for name, p in reg["projects"].items():
        st = studio.read_state(Path(p["home"]))
        if st.get("state") == "waiting_gate":
            out.append({"project": name, "gates": st.get("gates", [])})
    return out


class _Args:  # adapter for studio.py command functions
    def __init__(self, **kw): self.__dict__.update(kw)


@app.get("/scenarios")
def scenarios() -> list:
    import yaml as _yaml
    out = []
    for f in sorted((Path(__file__).parent / "scenarios").glob("*.yaml")):
        raw = _yaml.safe_load(f.read_text())
        out.append({"name": f.stem,
                    "description": str(raw.get("description", "")).strip()})
    return out


@app.post("/projects")
def create_project(body: dict) -> dict:
    """Создать проект из формы UI: генерирует project.yaml + регистрирует."""
    import yaml as _yaml
    name = str(body.get("name", "")).strip()
    idea = str(body.get("idea", "")).strip()
    if not name or not idea:
        return {"ok": False, "error": "нужны name и idea"}
    spec = {
        "project": name,
        "scenario": body.get("scenario") or "product_studio",
        "output": body.get("output") or f"~/StudioProjects/{name}",
        "product": {"idea": idea},
        "style": {"direction": body.get("style", "")},
        "marketing": {"tone": body.get("tone", "лёгкий, без корпоративщины")},
        "budgets": {"review_iterations": 2, "build_fix_iterations": 3},
    }
    if body.get("model"):
        spec["models"] = {"default": body["model"]}
    specs_dir = studio.STUDIO_HOME / "specs"
    specs_dir.mkdir(parents=True, exist_ok=True)
    spec_path = specs_dir / f"{name}.yaml"
    spec_path.write_text(_yaml.safe_dump(spec, allow_unicode=True, sort_keys=False))
    studio.cmd_add(_Args(spec=str(spec_path)))
    return {"ok": True, "spec": str(spec_path)}


@app.get("/projects/{name}/report")
def report(name: str) -> dict:
    """Сводка проекта: артефакты, агенты, файлы workspace, knowledge graph."""
    reg = studio.load_registry()
    p = studio.project(reg, name)
    home = Path(p["home"])
    out: dict = {"name": name, "status": studio.read_state(home)}

    manifest = home / "artifacts" / "manifest.json"
    if manifest.exists():
        arts = json.loads(manifest.read_text()).get("artifacts", {})
        out["artifacts"] = [
            {"key": k, "path": f"artifacts/{v['path']}", "status": v.get("status"),
             "by": v.get("produced_by"), "reviewed_by": v.get("reviewed_by"),
             "versions": v.get("versions")} for k, v in arts.items()]

    events_f = home / "events.jsonl"
    agents: "dict[str, int]" = {}
    llm_events = 0
    if events_f.exists():
        for ln in events_f.read_text().splitlines():
            try:
                e = json.loads(ln)
            except ValueError:
                continue
            if e.get("agent_id"):
                agents[e["agent_id"]] = agents.get(e["agent_id"], 0) + 1
            if e.get("type") == "agent.thinking":
                llm_events += 1
    out["agents"] = [{"id": a, "events": n} for a, n in
                     sorted(agents.items(), key=lambda kv: -kv[1])]

    ws = home / "workspace"
    if ws.exists():
        files = [str(f.relative_to(ws)) for f in sorted(ws.rglob("*"))
                 if f.is_file() and "node_modules" not in f.parts][:300]
        out["workspace"] = files

    graph = home / "graphify-out" / "graph.json"
    if graph.exists():
        try:
            g = json.loads(graph.read_text())
            out["knowledge"] = {"nodes": len(g.get("nodes", [])),
                                "edges": len(g.get("edges", g.get("links", []))),
                                "html": str(home / "graphify-out" / "graph.html")}
        except ValueError:
            pass
    return out


@app.get("/projects/{name}/file")
def project_file(name: str, path: str) -> dict:
    """Читать файл проекта (артефакт для ревью на гейте). Путь заперт в home."""
    reg = studio.load_registry()
    p = studio.project(reg, name)
    home = Path(p["home"]).resolve()
    target = (home / path).resolve()
    if not str(target).startswith(str(home)):
        return {"ok": False, "error": "path escapes project home"}
    if not target.exists():
        return {"ok": False, "error": f"нет файла: {path}"}
    return {"ok": True, "path": path, "content": target.read_text()[:40000]}


@app.get("/projects/{name}/download")
def download(name: str, path: str):
    """Файл проекта как вложение (для телеграм-бота и т.п.)."""
    reg = studio.load_registry()
    p = studio.project(reg, name)
    home = Path(p["home"]).resolve()
    target = (home / path).resolve()
    if not str(target).startswith(str(home)) or not target.exists():
        return {"ok": False, "error": "bad path"}
    return FileResponse(target, filename=target.name)


def _guess_files(name: str, text: str) -> "list[str]":
    """Какие файлы проекта человек просит прислать."""
    reg = studio.load_registry()
    home = Path(studio.project(reg, name)["home"])
    tl = text.lower()
    want: "list[str]" = []
    def add(rel):
        if (home / rel).exists() and rel not in want:
            want.append(rel)
    if any(k in tl for k in ("отчёт", "отчет", "report", "исследован", "стратег")):
        add("artifacts/strategy/report.md"); add("artifacts/research/report.md")
    if any(k in tl for k in ("карточк", "задач", "cards", "task")):
        add("workspace/tasks/CARDS.md"); add("workspace/tasks/cards.json")
    if any(k in tl for k in ("лого", "logo")):
        add("workspace/brand/logo.svg")
    if any(k in tl for k in ("брендбук", "brand")):
        add("workspace/brand/brandbook.md")
    if not want:   # дефолт: свежие отчёты, потом карточки
        for rel in ("artifacts/strategy/report.md", "artifacts/research/report.md",
                    "workspace/tasks/CARDS.md"):
            add(rel)
    return want[:4]


@app.post("/projects/{name}/research")
def research(name: str, body: dict) -> dict:
    """Агент-аналитик: исследование цели в контексте проекта.
    Отчёт -> artifacts (индексируется в graphify) -> карточки задач в tasks/."""
    import time as _time
    goal = str(body.get("goal", "")).strip()
    if not goal:
        return {"ok": False, "error": "нужна goal"}
    reg = studio.load_registry()
    p = studio.project(reg, name)
    scenario = body.get("scenario") or "research"   # research | market_research
    if scenario not in ("research", "market_research", "taskforce"):
        return {"ok": False, "error": f"неизвестный сценарий: {scenario}"}
    thread = f"{scenario}-{int(_time.time())}"
    llm = body.get("llm") or p.get("run_opts", {}).get("llm") or "claude-code"
    studio.spawn_worker(p, ["--yes", "--goal", goal, "--llm", llm],
                        scenario=scenario, thread=thread)
    return {"ok": True, "thread": thread,
            "scenario": scenario,
            "report": {"market_research": "artifacts/strategy/report.md",
                        "taskforce": "artifacts/work/work-notes.md"}.get(
                           scenario, "artifacts/research/report.md"),
            "cards": "workspace/tasks/cards.json"}


def _analyst_answer(name: str, question: str, stub: bool = False) -> str:
    reg = studio.load_registry()
    p = studio.project(reg, name)
    system = (Path(__file__).parent / "prompts" / "analyst.md").read_text()
    prompt = (f"Вопрос по проекту «{name}»:\n{question}\n\n"
              "Ответь по фактическому состоянию проекта (граф/файлы), "
              "кратко, с указанием источников. Это разовый вопрос — "
              "полный отчёт не нужен.")
    if stub:
        from engine.llm import StubLLM
        return StubLLM().complete(system, prompt)
    from engine.llm import ClaudeCodeLLM
    llm = ClaudeCodeLLM(cwd=p["home"],
                        allowed_tools=["Bash(graphify:*)", "Read", "Grep", "Glob"],
                        disallowed_tools=["Write", "Edit", "MultiEdit",
                                           "NotebookEdit", "Task"])
    return llm.complete(system, prompt)


@app.post("/projects/{name}/ask")
def ask(name: str, body: dict) -> dict:
    """Разовый вопрос аналитику: headless-сессия в папке проекта с доступом
    к knowledge graph и файлам. Синхронно (может занять минуты)."""
    question = str(body.get("question", "")).strip()
    if not question:
        return {"ok": False, "error": "нужен question"}
    try:
        return {"ok": True,
                "answer": _analyst_answer(name, question, body.get("llm") == "stub")}
    except Exception as e:
        return {"ok": False, "error": str(e)[-300:]}


def _catalog() -> "list[dict]":
    """Каталог проектов для роутера: имя + идея из спеки."""
    import yaml as _yaml
    out = []
    reg = studio.load_registry()
    for name, p in reg["projects"].items():
        idea = ""
        spec_path = Path(p.get("spec", ""))
        if spec_path.exists():
            try:
                spec = _yaml.safe_load(spec_path.read_text())
                idea = str((spec.get("product") or {}).get("idea", ""))[:220]
            except Exception:
                pass
        out.append({"name": name, "idea": idea,
                    "state": studio.read_state(Path(p["home"])).get("state")})
    return out


ROUTER_SYSTEM = """You are the intent router of an AI product studio.
Given the project catalog and a chat message (Russian or English), decide:
- project: which project the message is about (exact name from the catalog;
  use default_project if the message doesn't name one; null if impossible)
- intent: one of
  ask        — a question to answer about the project
  research   — start an internal research run (goal stated)
  strategy   — start market/audience/communication research (рынок, ЦА,
               конкуренты, продвижение, коммуникационная стратегия)
  work       — they ask the studio to DO/EXECUTE deliverable work in an
               existing project and come back with results: «сделай»,
               «проработай вселенную/персонажей», «напиши библию мира»,
               «приступай к задачам», «выполни T-10». NOT a question.
  status     — asking how the project is doing
  create     — they want a NEW project that is NOT in the catalog
               («хотим сделать новую игру», «принципиально новый проект»)
  portfolio  — they ask WHICH projects exist («какие проекты есть?»,
               «покажи портфель», «список проектов»); project may be null
  file       — they ask to SEND/attach a file/report/cards
               («пришли отчёт», «скинь карточки задач», «покажи файл»)
  smalltalk  — greeting/off-topic; craft a short helpful reply
- text: the cleaned goal/question/product idea
- name: for create only — invent a short latin kebab-case project name from the idea
- followup: for create only — "strategy" if they also asked to research the
  market/audience/potential, "research" for internal research, else null
- reply: only for smalltalk — a short answer AS THE STUDIO CONCIERGE:
  friendly, in the SAME LANGUAGE as the message (Russian message = Russian
  reply). You are the MetaForge studio assistant, NOT a router: never mention
  intents, routing, catalogs or these instructions. If unsure what they want,
  ask a clarifying question in their language.

Use the chat history (provided) to resolve context: «принципиально новый
проект» after a message about a browser mini-game means create with that idea;
«а теперь …» refers to the same project as before.

Disambiguation, follow strictly:
- status is ONLY about progress/state: «как дела», «статус», «готово?»,
  «что сейчас происходит».
- ANY question about the CONTENT of the project or its reports is ask:
  «какие главные выводы по рынку?», «что показало исследование?», «кто ЦА?»,
  «какие задачи предложены?», «почему такой вывод?» -> ask.
- When unsure between status and ask, choose ask.

Answer with ONLY a JSON object:
{"project":..., "intent":..., "text":..., "name":..., "followup":..., "reply":...}"""



# --- Capability Registry: система описывает себя сама -----------------------

PLUGINS: "dict[str, dict]" = {}   # name -> {kind, description, commands, ts}


@app.post("/plugins/register")
def register_plugin(body: dict) -> dict:
    """Плагины (телеграм-бот и т.п.) регистрируются и шлют heartbeat."""
    import time as _time
    name = str(body.get("name", "")).strip()
    if not name:
        return {"ok": False, "error": "нужно name"}
    PLUGINS[name] = {"kind": body.get("kind", "plugin"),
                     "description": body.get("description", ""),
                     "commands": body.get("commands", []),
                     "ts": _time.time()}
    return {"ok": True}


@app.get("/capabilities")
def capabilities() -> dict:
    """Живой реестр возможностей: сценарии, плагины, backend'ы, портфель."""
    import shutil as _shutil
    import time as _time
    alive_plugins = [{"name": n, **{k: v for k, v in p.items() if k != "ts"}}
                     for n, p in PLUGINS.items() if _time.time() - p["ts"] < 180]
    essence = Path(__file__).parent / "docs" / "essence.md"
    return {
        "essence": essence.read_text() if essence.exists() else "",
        "scenarios": scenarios(),
        "plugins": alive_plugins,
        "backends": {
            "claude_subscription_cli": bool(_shutil.which("claude")),
            "codex_cli": bool(_shutil.which("codex")),
            "api_token": bool(__import__("os").environ.get("ANTHROPIC_API_KEY")),
        },
        "models": ["fable", "opus", "sonnet", "haiku"],
        "chat_intents": ["ask", "research", "strategy", "status", "create",
                          "portfolio", "file", "smalltalk"],
        "projects": [{"name": c["name"], "state": c["state"]} for c in _catalog()],
    }


CAPABILITIES_RU = """🏭 Я — ассистент студии MetaForge. Говорите обычным языком (с @упоминанием):
• «создай проект: <идея>» — заведу проект, могу сразу запустить исследование
• «исследуй рынок / найди ЦА для X» — стратег с веб-поиском, отчёт пришлю сюда
• «изучи <вопрос> в X» — внутреннее исследование по коду и артефактам
• «какие выводы? кто ЦА? как устроено ...?» — вопрос аналитику проекта
• «запускай разработку X» — полный конвейер: брендбук → игра → лендинг → медиа
• «как дела у X?» / «какие проекты есть?» — статусы и портфель
• «пришли отчёт / карточки задач / логотип X» — файлы прямо в чат
Команды — через «/» (есть меню). Контекст диалога помню; долгие задачи
делаю в фоне и сам отчитываюсь сюда."""


def _is_capability_question(msg: str) -> bool:
    m = msg.lower()
    return (("что ты" in m or "что вы" in m) and ("може" in m or "умее" in m)) \
        or "кто ты" in m or m.strip() in ("help", "помощь", "справка") \
        or "как с тобой" in m or "what can you do" in m


@app.post("/chat")
def chat(body: dict) -> dict:
    """Свободное сообщение (телеграм-группа и т.п.): роутинг по проектам
    и намерению, затем действие. Синхронно для ask/status."""
    message = str(body.get("message", "")).strip()
    if not message:
        return {"ok": False, "error": "пустое сообщение"}
    if _is_capability_question(message):
        # консьерж отвечает по ЖИВОМУ реестру возможностей, не по хардкоду
        try:
            if body.get("llm") == "stub":
                raise RuntimeError("stub mode")
            from engine.llm import ClaudeCodeLLM
            concierge = ClaudeCodeLLM(model="claude-haiku-4-5")
            reply = concierge.complete(
                "Ты — консьерж ИИ-студии MetaForge. Ниже манифест системы и "
                "живой реестр её возможностей (сценарии, подключённые плагины, "
                "backend'ы, проекты). Ответь на вопрос пользователя на ЕГО языке, "
                "коротко и практично: что система реально умеет ПРЯМО СЕЙЧАС, "
                "с примерами фраз, которыми это вызывается в чате. Формат — для "
                "мессенджера: коротко, без таблиц, заголовки не глубже одного "
                "уровня. Не упоминай "
                "внутренние названия интентов/эндпоинтов.\n\n"
                + json.dumps(capabilities(), ensure_ascii=False),
                f"Вопрос: {message}")
            return {"ok": True, "reply": reply[:3800],
                    "project": body.get("default_project")}
        except Exception:
            return {"ok": True, "reply": CAPABILITIES_RU,      # fallback
                    "project": body.get("default_project")}
    default_project = body.get("default_project")
    history = body.get("history") or []          # последние реплики чата
    stub = body.get("llm") == "stub"
    catalog = _catalog()

    prompt = json.dumps({"catalog": catalog, "default_project": default_project,
                         "history": history, "message": message},
                        ensure_ascii=False)
    try:
        if stub:
            decision = {"project": default_project or (catalog[0]["name"] if catalog else None),
                        "intent": "ask", "text": message}
        else:
            from engine.llm import ClaudeCodeLLM
            router = ClaudeCodeLLM(model="claude-haiku-4-5")  # быстрый дешёвый роутер
            raw = router.complete(ROUTER_SYSTEM, prompt)
            start, end = raw.find("{"), raw.rfind("}")
            decision = json.loads(raw[start:end + 1])
    except Exception as e:
        return {"ok": False, "error": f"router: {str(e)[-200:]}"}

    intent = decision.get("intent")
    project_name = decision.get("project")
    text = decision.get("text") or message

    if intent == "portfolio":
        glyph = {"new": "○", "running": "◐", "waiting_gate": "◑",
                 "done": "●", "failed": "✕", "crashed": "✕"}
        rows = [f"{glyph.get(c['state'], '?')} {c['name']} — {c['state']}"
                + (f": {c['idea'][:80]}" if c.get("idea") else "")
                for c in catalog]
        return {"ok": True, "project": default_project,
                "reply": "🏭 Портфель:\n" + ("\n".join(rows) or "пусто")}
    if intent == "create":
        import re as _re, time as _time
        name = decision.get("name") or f"proj-{int(_time.time())}"
        name = _re.sub(r"[^a-z0-9-]", "-", name.lower()).strip("-") or f"proj-{int(_time.time())}"
        r = create_project({"name": name, "idea": text})
        if not r.get("ok"):
            return {"ok": True, "reply": f"не смог создать проект: {r.get('error')}"}
        reply = f"✚ Создал проект «{name}»: {text[:140]}"
        followup = decision.get("followup")
        if followup in ("strategy", "research"):
            scen = "market_research" if followup == "strategy" else "research"
            rr = research(name, {"goal": text, "scenario": scen,
                                 **({"llm": "stub"} if stub else {})})
            icon = "📈" if scen == "market_research" else "🔬"
            reply += (f"\n{icon} Запустил {scen} (тред {rr.get('thread')}) — "
                      f"отчёт пришлю сюда, как будет готов.")
        else:
            reply += f"\nЗапустить разработку: /run {name}; исследование рынка: «исследуй рынок для {name}»"
        return {"ok": True, "project": name, "reply": reply}
    if intent == "smalltalk":
        return {"ok": True, "reply": decision.get("reply") or "🏭 Я студийный бот; /help",
                "project": project_name}
    if not project_name or project_name not in {c["name"] for c in catalog}:
        names = ", ".join(c["name"] for c in catalog) or "—"
        return {"ok": True, "project": None,
                "reply": f"Не понял, о каком проекте речь. Есть: {names}. "
                         f"Уточни: «в проекте X …»"}
    if intent in ("research", "strategy", "work"):
        scenario = {"strategy": "market_research",
                     "work": "taskforce"}.get(intent, "research")
        r = research(project_name, {"goal": text, "scenario": scenario,
                                    **({"llm": "stub"} if stub else {})})
        icon = {"strategy": "📈", "work": "🛠"}.get(intent, "🔬")
        return {"ok": True, "project": project_name,
                "reply": f"{icon} {project_name}: запустил {scenario} — «{text[:120]}». "
                         f"Тред {r.get('thread')}; готовность: /report {project_name}"}
    if intent == "file":
        files = _guess_files(project_name, text)
        if not files:
            return {"ok": True, "project": project_name,
                    "reply": f"не нашёл подходящих файлов в {project_name}"}
        return {"ok": True, "project": project_name,
                "reply": f"📎 {project_name}: прикладываю {len(files)} файл(а)",
                "files": files}
    if intent == "status":
        r = report(project_name)
        k = r.get("knowledge")
        return {"ok": True, "project": project_name,
                "reply": f"📊 {project_name}: {r['status'].get('state')} | "
                         f"агентов {len(r.get('agents', []))}, "
                         f"артефактов {len(r.get('artifacts', []))}"
                         + (f", граф {k['nodes']} узлов" if k else "")}
    # default: ask
    try:
        answer = _analyst_answer(project_name, text, stub)
        return {"ok": True, "project": project_name, "reply": "🧠 " + answer[:3800]}
    except Exception as e:
        return {"ok": False, "error": str(e)[-300:]}


@app.post("/projects/{name}/run")
def run(name: str, body: "dict | None" = None) -> dict:
    body = body or {}
    studio.cmd_run(_Args(name=name, llm=body.get("llm"),
                         model=body.get("model"), yes=bool(body.get("yes"))))
    return {"ok": True}


@app.post("/projects/{name}/approve")
def approve(name: str) -> dict:
    studio.cmd_approve(_Args(name=name, yes=False))
    return {"ok": True}


@app.post("/projects/{name}/reject")
def reject(name: str) -> dict:
    studio.cmd_reject(_Args(name=name))
    return {"ok": True}


@app.post("/projects/{name}/stop")
def stop(name: str) -> dict:
    studio.cmd_stop(_Args(name=name))
    return {"ok": True}


# --- Public layer ------------------------------------------------------------

def _load_catalog() -> list:
    return json.loads(CATALOG.read_text()) if CATALOG.exists() else []


def _save_catalog(cat: list) -> None:
    CATALOG.write_text(json.dumps(cat, ensure_ascii=False, indent=2))


def _publish(name: str) -> dict:
    """done-проект -> статика игры в /games/<slug> + карточка в каталоге."""
    import shutil as _shutil
    import time as _time
    reg = studio.load_registry()
    p = studio.project(reg, name)
    home = Path(p["home"])
    game = home / "workspace" / "game"
    if not (game / "index.html").exists():
        return {"ok": False, "error": "нет собранной игры (workspace/game/index.html)"}
    slug = p.get("slug") or name
    target = GAMES_DIR / slug
    if target.exists():
        _shutil.rmtree(target)
    _shutil.copytree(game, target)
    card = {}
    card_file = home / "workspace" / "meta" / "card.json"
    if card_file.exists():
        try:
            card = json.loads(card_file.read_text())
        except ValueError:
            pass
    entry = {
        "slug": slug,
        "title": card.get("title") or name,
        "tagline": card.get("tagline", ""),
        "description": card.get("description", ""),
        "emoji": card.get("emoji", "🎮"),
        "controls": card.get("controls", ""),
        "tags": card.get("tags", []),
        "author": (p.get("owner") or "studio")[:8],
        "project": name,
        "published_at": _time.strftime("%Y-%m-%dT%H:%M:%SZ", _time.gmtime()),
    }
    cat = [c for c in _load_catalog() if c["slug"] != slug]
    cat.insert(0, entry)
    _save_catalog(cat)
    return {"ok": True, "slug": slug, "play": f"/games/{slug}/"}


@app.post("/projects/{name}/publish")
def publish(name: str) -> dict:
    return _publish(name)


@app.get("/public/catalog")
def public_catalog() -> list:
    return _load_catalog()


PUBLIC_DAILY_QUOTA = int(__import__("os").environ.get("STUDIO_PUBLIC_QUOTA", "3"))


@app.post("/public/create")
def public_create(body: dict) -> dict:
    """Пользовательский вход платформы: промпт -> проект -> автопрогон ->
    автопубликация. user_token определяет скоуп и квоту."""
    import re as _re
    import threading as _threading
    import time as _time
    import uuid as _uuid
    prompt = str(body.get("prompt", "")).strip()
    if len(prompt) < 10:
        return {"ok": False, "error": "опиши игру хотя бы одной фразой"}
    token = str(body.get("user_token") or _uuid.uuid4().hex)

    reg = studio.load_registry()
    today = _time.strftime("%Y-%m-%d", _time.gmtime())
    mine_today = [n for n, pr in reg["projects"].items()
                  if pr.get("owner") == token
                  and pr.get("added_at", "").startswith(today)]
    if len(mine_today) >= PUBLIC_DAILY_QUOTA:
        return {"ok": False, "error": f"квота: {PUBLIC_DAILY_QUOTA} игры в день; завтра ещё"}

    words = _re.findall(r"[a-zA-Zа-яА-Я0-9]+", prompt.lower())[:3]
    translit = {"а":"a","б":"b","в":"v","г":"g","д":"d","е":"e","ж":"zh","з":"z",
                "и":"i","й":"y","к":"k","л":"l","м":"m","н":"n","о":"o","п":"p",
                "р":"r","с":"s","т":"t","у":"u","ф":"f","х":"h","ц":"c","ч":"ch",
                "ш":"sh","щ":"sch","ъ":"","ы":"y","ь":"","э":"e","ю":"yu","я":"ya"}
    import hashlib as _hashlib
    slug = "-".join("".join(translit.get(ch, ch) for ch in w) for w in words)
    slug = _re.sub(r"[^a-z0-9-]", "", slug) or "game"
    # уникальность: хэш полного промпта + суффикс владельца
    slug = f"{slug}-{_hashlib.md5(prompt.encode()).hexdigest()[:4]}"
    name = f"g-{token[:4]}-{slug}"[:48]
    if name in reg["projects"]:
        return {"ok": False, "error": "такая игра у тебя уже строится/есть"}

    r = create_project({"name": name, "idea": prompt, "scenario": "web_game",
                        "output": str(Path.home() / "StudioProjects" / "users"
                                      / token[:12] / slug),
                        "model": body.get("model") or "sonnet"})
    if not r.get("ok"):
        return r
    reg = studio.load_registry()
    reg["projects"][name]["owner"] = token
    reg["projects"][name]["slug"] = slug
    studio.save_registry(reg)

    llm = __import__("os").environ.get("STUDIO_PUBLIC_LLM", "claude-code")
    studio.cmd_run(_Args(name=name, llm=llm, model=None, yes=True))

    def autopublish() -> None:      # дождаться done и выложить в каталог
        deadline = _time.time() + 45 * 60
        while _time.time() < deadline:
            st = studio.read_state(Path(reg["projects"][name]["home"]))
            if st.get("state") == "done":
                _publish(name)
                return
            if st.get("state") in ("failed", "crashed"):
                return
            _time.sleep(15)
    _threading.Thread(target=autopublish, daemon=True).start()
    return {"ok": True, "user_token": token, "project": name, "slug": slug}


@app.get("/public/status/{name}")
def public_status(name: str, user_token: str = "") -> dict:
    reg = studio.load_registry()
    p = reg["projects"].get(name)
    if not p or p.get("owner") != user_token:
        return {"ok": False, "error": "not yours"}
    st = studio.read_state(Path(p["home"]))
    published = any(c["project"] == name for c in _load_catalog())
    return {"ok": True, "state": st.get("state"), "slug": p.get("slug"),
            "published": published}


# --- WS aggregator -----------------------------------------------------------

class Aggregator:
    """Tails every registered project's events.jsonl; one merged stream."""

    def __init__(self):
        self.offsets: "dict[Path, int]" = {}
        self.history: "list[str]" = []
        self.clients: "set[WebSocket]" = set()

    def _files(self) -> "list[Path]":
        reg = studio.load_registry()
        return [Path(p["home"]) / "events.jsonl" for p in reg["projects"].values()]

    def _read_new(self) -> "list[str]":
        lines: "list[str]" = []
        for f in self._files():
            if not f.exists():
                continue
            offset = self.offsets.get(f, 0)
            with f.open() as fh:
                fh.seek(offset)
                lines += [ln.strip() for ln in fh.readlines() if ln.strip()]
                self.offsets[f] = fh.tell()
        return lines

    async def _broadcast(self, line: str) -> None:
        self.history.append(line)
        if len(self.history) > 20000:
            self.history = self.history[-10000:]
        dead = set()
        for ws in self.clients:
            try:
                await ws.send_text(line)
            except Exception:
                dead.add(ws)
        self.clients -= dead

    async def loop(self) -> None:
        from engine.redis_bus import redis_url, tail_stream
        url = redis_url()
        if url:
            # distributed mode: consume the shared Redis stream
            queue: "asyncio.Queue[str]" = asyncio.Queue()
            main_loop = asyncio.get_running_loop()

            def reader() -> None:
                for line in tail_stream(url):
                    asyncio.run_coroutine_threadsafe(queue.put(line), main_loop)

            threading.Thread(target=reader, daemon=True).start()
            while True:
                await self._broadcast(await queue.get())
        # local mode: tail every project's events.jsonl
        while True:
            for line in self._read_new():
                await self._broadcast(line)
            await asyncio.sleep(0.3)


agg = Aggregator()


@app.on_event("startup")
async def _start() -> None:
    asyncio.create_task(agg.loop())


@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket) -> None:
    await ws.accept()
    for line in agg.history:      # replay for late joiners
        await ws.send_text(line)
    agg.clients.add(ws)
    try:
        while True:
            await ws.receive_text()   # keepalive; клиент ничего не шлёт
    except WebSocketDisconnect:
        pass
    finally:
        agg.clients.discard(ws)
