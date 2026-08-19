#!/usr/bin/env python3
"""Telegram-плагин: чат с аналитиком + управление студией из телеграма.

Плагин по архитектуре: знает ТОЛЬКО REST studiod (:8500), к ядру не
прикасается. Zero-dependency: стандартная библиотека, long polling.

  export TELEGRAM_BOT_TOKEN=123:ABC...   # у @BotFather
  .venv/bin/python plugins/telegram_bot.py [--api http://127.0.0.1:8500]

Команды:
  /projects                     — портфель со статусами
  /gates                        — кто ждёт решения (+push при появлении новых)
  /approve <proj> | /reject <proj>
  /run <proj>                   — запуск (автопилот, подписка)
  /report <proj>                — сводка: агенты, артефакты, граф
  /research <proj> <цель>       — агент-аналитик: исследование -> карточки задач
  /ask <proj> <вопрос>          — разовый вопрос аналитику (может думать минуты)
"""
from __future__ import annotations

import argparse
import json
import os
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

STATE_FILE = Path(os.environ.get("STUDIO_HOME", Path.home() / ".studio")) / "telegram.json"


def md2tg(text: str) -> str:
    """Markdown от моделей -> телеграм-HTML (безопасное подмножество)."""
    import html
    import re
    blocks: "list[str]" = []
    def stash(m):
        blocks.append(m.group(1))
        return f"\x00{len(blocks) - 1}\x00"
    text = re.sub(r"```[a-zA-Z]*\n?(.*?)```", stash, text, flags=re.S)
    text = html.escape(text)
    text = re.sub(r"^#{1,6}\s*(.+)$", r"<b>\1</b>", text, flags=re.M)   # ## H -> bold
    text = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text)               # **b**
    text = re.sub(r"(?<!\w)_([^_\n]+)_(?!\w)", r"<i>\1</i>", text)     # _i_
    text = re.sub(r"`([^`\n]+)`", r"<code>\1</code>", text)             # `code`
    text = re.sub(r"\[([^\]]+)\]\((https?://[^)]+)\)",
                  r'<a href="\2">\1</a>', text)                          # [t](url)
    text = re.sub(r"^\s*[-*]\s+", "• ", text, flags=re.M)               # bullets
    text = re.sub(r"^-{3,}$", "", text, flags=re.M)                       # ---
    for i, b in enumerate(blocks):
        text = text.replace(f"\x00{i}\x00", f"<pre>{html.escape(b)}</pre>")
    return text


def http_bytes(url: str, timeout: int = 120) -> bytes:
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return r.read()


def http_json(url: str, payload: "dict | None" = None, timeout: int = 900) -> dict:
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(
        url, data=data, headers={"Content-Type": "application/json"},
        method="POST" if payload is not None else "GET")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


class StudioClient:
    def __init__(self, base: str):
        self.base = base

    def projects(self) -> list: return http_json(f"{self.base}/projects")
    def gates(self) -> list: return http_json(f"{self.base}/gates")
    def report(self, name: str) -> dict: return http_json(f"{self.base}/projects/{name}/report")
    def file(self, name: str, path: str) -> dict:
        import urllib.parse as _up
        return http_json(f"{self.base}/projects/{name}/file?path={_up.quote(path)}")
    def run(self, name: str) -> dict:
        return http_json(f"{self.base}/projects/{name}/run", {"llm": "claude-code", "yes": True})
    def approve(self, name: str) -> dict: return http_json(f"{self.base}/projects/{name}/approve", {})
    def reject(self, name: str) -> dict: return http_json(f"{self.base}/projects/{name}/reject", {})
    def research(self, name: str, goal: str, scenario: str = "research") -> dict:
        return http_json(f"{self.base}/projects/{name}/research",
                         {"goal": goal, "scenario": scenario})
    def ask(self, name: str, question: str) -> dict:
        return http_json(f"{self.base}/projects/{name}/ask", {"question": question})
    def chat(self, message: str, default_project: "str | None",
             history: "list | None" = None) -> dict:
        return http_json(f"{self.base}/chat",
                         {"message": message, "default_project": default_project,
                          "history": history or []})


GLYPH = {"new": "○", "running": "◐", "waiting_gate": "◑", "done": "●",
         "failed": "✕", "crashed": "✕"}


def route(text: str, studio: StudioClient) -> str:
    """Команда -> ответ. Отделено от транспорта, тестируется без телеграма."""
    parts = text.strip().split(maxsplit=2)
    cmd = parts[0].lower().split("@")[0] if parts else ""
    try:
        if cmd in ("/start", "/help"):
            return ("🏭 AI Studio\n/projects /gates\n/approve|/reject <proj>\n"
                    "/run <proj>\n/report <proj>\n/research <proj> <цель>\n"
                    "/ask <proj> <вопрос>\n"
                    "/strategy <proj> <цель> — ИИ-стратег: рынок, ЦА,\n"
                    "  коммуникационная стратегия (реальный веб-поиск)")
        if cmd == "/projects":
            rows = [f"{GLYPH.get(p['status']['state'], '?')} {p['name']} — {p['status']['state']}"
                    for p in studio.projects()]
            return "\n".join(rows) or "проектов нет"
        if cmd == "/gates":
            gates = studio.gates()
            if not gates:
                return "никто не ждёт решений"
            out = []
            for g in gates:
                for gate in g["gates"]:
                    out.append(f"◑ {g['project']}: {gate.get('pipeline')} — {gate.get('reason')}")
                out.append(f"   /approve {g['project']}  |  /reject {g['project']}")
            return "\n".join(out)
        if cmd in ("/approve", "/reject", "/run", "/report", "/research",
                   "/strategy", "/ask"):
            if len(parts) < 2:
                return f"формат: {cmd} <project>" + (
                    " <текст>" if cmd in ("/research", "/strategy", "/ask") else "")
            name = parts[1]
            if cmd == "/approve":
                studio.approve(name); return f"✔ approve {name} — воркер перезапущен"
            if cmd == "/reject":
                studio.reject(name); return f"✕ reject {name}"
            if cmd == "/run":
                studio.run(name); return f"▶ {name} запущен (автопилот)"
            if cmd == "/report":
                r = studio.report(name)
                k = r.get("knowledge")
                return (f"📊 {name}: {r['status'].get('state')}\n"
                        f"агентов: {len(r.get('agents', []))} | "
                        f"артефактов: {len(r.get('artifacts', []))} | "
                        f"файлов: {len(r.get('workspace', []))}\n"
                        + (f"📚 граф: {k['nodes']} узлов" if k else ""))
            if len(parts) < 3:
                return f"формат: {cmd} <project> <текст>"
            if cmd in ("/research", "/strategy"):
                scen = "market_research" if cmd == "/strategy" else "research"
                r = studio.research(name, parts[2], scen)
                icon = "📈" if scen == "market_research" else "🔬"
                return (f"{icon} запущено (тред {r.get('thread')}).\n"
                        f"Отчёт: {r.get('report')}; карточки: {r.get('cards')}.\n"
                        f"Готовность: /report {name}") if r.get("ok") else f"ошибка: {r.get('error')}"
            r = studio.ask(name, parts[2])   # /ask — синхронно, ждём ответ
            return ("🧠 " + r["answer"][:3800]) if r.get("ok") else f"ошибка: {r.get('error')}"
        return "не понял; /help"
    except Exception as e:
        return f"⚠️ {e}"


# --- transport ---------------------------------------------------------------

class Bot:
    def __init__(self, token: str, studio: StudioClient):
        self.api = f"https://api.telegram.org/bot{token}"
        self.studio = studio
        self.state = (json.loads(STATE_FILE.read_text())
                      if STATE_FILE.exists() else {"offset": 0, "chats": []})
        self.state.setdefault("ctx", {})            # chat_id -> липкий проект
        self.state.setdefault("allowed_chats", [])  # lock: работаем только тут
        self.state.setdefault("hist", {})           # chat_id -> последние реплики
        self.state.setdefault("pending", [])        # принятые, но не отвеченные
        self.state.setdefault("dm_notified", [])    # кому уже отказали в личке
        self._rate: "dict[int, list[float]]" = {}   # user_id -> времена запросов
        self._busy = threading.Semaphore(int(os.environ.get("STUDIO_BOT_MAX_PARALLEL", "3")))
        me = http_json(f"{self.api}/getMe")
        self.username = me["result"]["username"]
        print(f"telegram bot: @{self.username}")

    def _save(self) -> None:
        STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        STATE_FILE.write_text(json.dumps(self.state))

    def send(self, chat_id: int, text: str) -> None:
        try:
            http_json(f"{self.api}/sendMessage",
                      {"chat_id": chat_id, "text": md2tg(text),
                       "parse_mode": "HTML",
                       "disable_web_page_preview": True})
        except Exception:   # кривой HTML -> откат на plain
            http_json(f"{self.api}/sendMessage", {"chat_id": chat_id, "text": text})

    def typing(self, chat_id: int) -> None:
        try:
            http_json(f"{self.api}/sendChatAction",
                      {"chat_id": chat_id, "action": "typing"}, timeout=15)
        except Exception:
            pass

    def react_seen(self, chat_id: int, message_id: "int | None") -> None:
        """Метка «прочитал»: реакция 👀 на сообщение."""
        if not message_id:
            return
        try:
            http_json(f"{self.api}/setMessageReaction",
                      {"chat_id": chat_id, "message_id": message_id,
                       "reaction": [{"type": "emoji", "emoji": "👀"}]}, timeout=15)
        except Exception:
            pass

    def send_document(self, chat_id: int, filename: str, data: bytes,
                      caption: str = "") -> None:
        boundary = "----studio-boundary-7fa91"
        parts = []
        for k, v in (("chat_id", str(chat_id)), ("caption", caption[:1000])):
            parts.append(f"--{boundary}\r\nContent-Disposition: form-data; "
                         f"name=\"{k}\"\r\n\r\n{v}\r\n".encode())
        parts.append(f"--{boundary}\r\nContent-Disposition: form-data; "
                     f"name=\"document\"; filename=\"{filename}\"\r\n"
                     f"Content-Type: application/octet-stream\r\n\r\n".encode())
        body = b"".join(parts) + data + f"\r\n--{boundary}--\r\n".encode()
        req = urllib.request.Request(
            f"{self.api}/sendDocument", data=body,
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
        urllib.request.urlopen(req, timeout=120).read()

    def attach(self, chat_id: int, project: str, rel_path: str, caption: str = "") -> None:
        import urllib.parse as _up
        data = http_bytes(f"{self.studio.base}/projects/{project}/download"
                          f"?path={_up.quote(rel_path)}")
        self.send_document(chat_id, rel_path.split("/")[-1], data,
                           caption or f"{project}: {rel_path}")

    def gate_watcher(self) -> None:
        """Push-уведомления о новых гейтах — только в привязанные чаты."""
        seen: "set[str]" = set()
        while True:
            try:
                current = {f"{g['project']}:{gate.get('pipeline')}"
                           for g in self.studio.gates() for gate in g["gates"]}
                for key in current - seen:
                    proj = key.split(":")[0]
                    for chat in self.state["allowed_chats"]:
                        self.send(chat, f"◑ {key} ждёт решения:\n/approve {proj} | /reject {proj}")
                seen = current
            except Exception:
                pass
            time.sleep(30)

    def status_watcher(self) -> None:
        """Апдейты о фоновых прогонах: завершение/падение — сразу в группу,
        для research/strategy — с выдержкой отчёта."""
        last: "dict[str, str]" = {}
        first_pass = True
        while True:
            try:
                for p in self.studio.projects():
                    name, st = p["name"], p["status"]
                    state, thread = st.get("state", "?"), st.get("thread", "")
                    prev = last.get(name)
                    last[name] = state
                    if first_pass or prev == state or state == prev:
                        continue
                    if state == "running" and prev in (None, "new"):
                        continue                      # старт инициировал сам человек
                    text = None
                    attach_path = None
                    if state == "done":
                        approved = st.get("approved", [])
                        text = (f"✅ {name}: готово, действий не требуется.\n"
                                f"(тред «{thread}», {len(approved)} pipelines)")
                        if thread.startswith(("research", "market_research", "taskforce")):
                            if thread.startswith("market_research"):
                                path = "artifacts/strategy/report.md"
                            elif thread.startswith("taskforce"):
                                path = "artifacts/work/work-notes.md"
                            else:
                                path = "artifacts/research/report.md"
                            attach_path = path        # полный отчёт — файлом
                            r = self.studio.file(name, path)
                            if r.get("ok"):
                                body = r["content"]
                                # мета-преамбулы отсекаем: с первого заголовка
                                idx = body.find("\n# ")
                                if idx < 0:
                                    idx = body.find("\n## ")
                                if idx >= 0:
                                    body = body[idx + 1:]
                                text += ("\n\n📄 Итог (" + path + "):\n" + body[:1400]
                                         + f"\n\n…полный отчёт в дашборде; вопросы: "
                                           f"@{self.username} <вопрос про {name}>")
                    elif state in ("failed", "crashed"):
                        text = (f"✕ {name}: воркер {state}"
                                f" — {st.get('error', '')[:200]}\n"
                                f"перезапуск: /run {name} (продолжит с checkpoint)")
                    elif state == "waiting_gate":
                        pass                          # gate_watcher уже сообщит
                    elif state == "running":
                        text = f"◐ {name}: тред «{thread}» снова в работе"
                    if text:
                        for chat in self.state["allowed_chats"]:
                            self.send(chat, text)
                            if attach_path:
                                try:
                                    self.attach(chat, name, attach_path)
                                except Exception:
                                    pass
                first_pass = False
            except Exception:
                pass
            time.sleep(20)

    def register_plugin(self) -> None:
        while True:
            try:
                http_json(f"{self.studio.base}/plugins/register", {
                    "name": "telegram",
                    "kind": "chat-interface",
                    "description": "Групповой Telegram-чат: свободный язык (роутер "
                                   "намерений), файлы-вложения, push о гейтах и "
                                   "завершении фоновых задач, восстановление после рестарта",
                    "commands": ["/projects", "/gates", "/approve", "/reject", "/run",
                                  "/report", "/research", "/strategy", "/ask", "/help"],
                })
            except Exception:
                pass
            time.sleep(60)

    def loop(self) -> None:
        threading.Thread(target=self.register_plugin, daemon=True).start()
        self.recover_pending()
        threading.Thread(target=self.gate_watcher, daemon=True).start()
        threading.Thread(target=self.status_watcher, daemon=True).start()
        print("telegram bot: polling…")
        while True:
            try:
                upd = http_json(f"{self.api}/getUpdates?timeout=25&offset={self.state['offset']}",
                                timeout=35)
            except Exception:
                time.sleep(5)
                continue
            for u in upd.get("result", []):
                self.state["offset"] = u["update_id"] + 1
                msg = u.get("message") or {}
                chat, text = msg.get("chat", {}).get("id"), msg.get("text", "")
                if not chat or not text:
                    continue
                chat_type = msg.get("chat", {}).get("type", "private")
                mention = f"@{self.username}"
                user_id = msg.get("from", {}).get("id", 0)
                # личка: один вежливый отказ на пользователя, дальше молчание
                if chat_type == "private":
                    if user_id and user_id not in self.state["dm_notified"]:
                        self.state["dm_notified"].append(user_id)
                        self._save()
                        self.send(chat, "Я работаю только в группе MetaForge и "
                                        "только по упоминанию. В личке не отвечаю.")
                    continue
                # строгий режим: только группы, только явное упоминание
                if chat_type not in ("group", "supergroup") or mention not in text:
                    self._save()
                    continue
                if self.state["allowed_chats"]:
                    if chat not in self.state["allowed_chats"]:
                        self._save()
                        continue          # чужая группа — молчим
                    ok = self._rate_ok(user_id)
                    if ok is None:
                        continue          # спамит — молча игнорируем
                    if ok is False:
                        self.send(chat, f"⏳ Слишком часто (лимит "
                                        f"{self.RATE_PER_MIN}/мин на человека). "
                                        f"Подожди минуту.")
                        continue
                else:
                    # первая группа, где нас упомянули — привязываемся к ней
                    self.state["allowed_chats"].append(chat)
                    title = msg.get("chat", {}).get("title", chat)
                    print(f"locked to group: {title} ({chat})")
                    self.send(chat, f"🔒 Привязан к этой группе («{title}»). "
                                    f"Отвечаю только здесь и только на @{self.username}.")
                self._save()
                # ответы могут занять минуты — каждый в своём потоке
                threading.Thread(target=self.handle,
                                 args=(chat, text, msg.get("message_id")),
                                 daemon=True).start()

    def handle(self, chat: int, text: str, message_id: "int | None" = None,
               recovered: bool = False) -> None:
        # 1) фиксируем в pending ДО обработки: рестарт не потеряет сообщение
        entry = {"id": f"{chat}:{message_id or time.time()}", "chat": chat,
                 "text": text, "message_id": message_id, "ts": time.time()}
        if not recovered:
            self.state["pending"].append(entry)
            self._save()
            self.react_seen(chat, message_id)     # 👀 = принял
        # 1b) потолок одновременных обработок: не даём завалить LLM-сессиями
        if not self._busy.acquire(blocking=False):
            self.send(chat, "⏳ Занят другими запросами, повтори через минуту.")
            self.state["pending"] = [x for x in self.state["pending"]
                                     if x["id"] != entry["id"]]
            self._save()
            return
        # 2) «печатает…» пока думаем (каждые ~4с, телеграм гасит через 5)
        stop = threading.Event()
        def typer():
            while not stop.is_set():
                self.typing(chat)
                stop.wait(4)
        threading.Thread(target=typer, daemon=True).start()
        prefix = "🔁 Отвечаю на сообщение, принятое до рестарта:\n" if recovered else ""
        try:
            clean = text.replace(f"@{self.username}", "").strip()
            if clean.startswith("/"):
                self.send(chat, prefix + route(clean, self.studio))
                return
            hist = self.state["hist"].setdefault(str(chat), [])
            r = self.studio.chat(clean, self.state["ctx"].get(str(chat)), hist)
            reply = r.get("reply") or f"ошибка: {r.get('error')}"
            if r.get("project"):
                self.state["ctx"][str(chat)] = r["project"]
            hist.append({"user": clean[:300]})
            hist.append({"bot": reply[:300]})
            del hist[:-10]
            self._save()
            self.send(chat, prefix + reply)
            for rel in r.get("files", []) or []:      # интент file: вложения
                try:
                    self.attach(chat, r["project"], rel)
                except Exception as e:
                    self.send(chat, f"⚠️ не смог приложить {rel}: {e}")
        except Exception as e:
            self.send(chat, f"⚠️ {e}")
        finally:
            stop.set()
            self._busy.release()
            self.state["pending"] = [x for x in self.state["pending"]
                                     if x["id"] != entry["id"]]
            self._save()

    RECOVER_MAX_S = int(os.environ.get("STUDIO_BOT_RECOVER_MIN", "30")) * 60
    RATE_PER_MIN = int(os.environ.get("STUDIO_BOT_RATE_PER_MIN", "6"))

    def _rate_ok(self, user_id: int) -> "bool | None":
        """True — можно; False — превышение (уведомить); None — уже уведомляли,
        молча игнорировать до конца окна."""
        now = time.time()
        times = self._rate.setdefault(user_id, [])
        times[:] = [t for t in times if now - t < 60]
        if len(times) < self.RATE_PER_MIN:
            times.append(now)
            return True
        if len(times) == self.RATE_PER_MIN:      # первое превышение в окне
            times.append(now)
            return False
        return None

    def recover_pending(self) -> None:
        """После рестарта: свежие неотвеченные — дообработать, старые —
        одна сводка «пропустил, повторите если актуально»."""
        pending, self.state["pending"] = self.state["pending"], []
        self._save()
        stale_by_chat: "dict[int, list[str]]" = {}
        now = time.time()
        for e in pending:
            if now - e["ts"] <= self.RECOVER_MAX_S:
                threading.Thread(target=self.handle,
                                 args=(e["chat"], e["text"], e.get("message_id"), True),
                                 daemon=True).start()
            else:
                stale_by_chat.setdefault(e["chat"], []).append(e["text"][:80])
        for chat, texts in stale_by_chat.items():
            self.send(chat, "🔁 Я перезапускался и пропустил сообщения "
                            f"(старше {self.RECOVER_MAX_S // 60} мин):\n— "
                      + "\n— ".join(texts)
                      + "\nЕсли актуально — повторите, отвечу.")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--api", default="http://127.0.0.1:8500")
    args = ap.parse_args()
    token_file = STATE_FILE.parent / "telegram.token"
    token = os.environ.get("TELEGRAM_BOT_TOKEN") or (
        token_file.read_text().strip() if token_file.exists() else None)
    if not token:
        raise SystemExit("нужен TELEGRAM_BOT_TOKEN (env или ~/.studio/telegram.token)")
    Bot(token, StudioClient(args.api)).loop()


if __name__ == "__main__":
    main()
