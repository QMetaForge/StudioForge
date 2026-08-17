"""Mini terminal status display: live agent table instead of a log stream.

Subscribes to the EventBus; full logs keep going to <project>/logs/run.log —
the console shows a compact, self-updating picture of the engine.
"""
from __future__ import annotations

import sys
import time

from .events import StudioEvent

ROLE_EMOJI = {
    "brand_strategist": "🧠", "brand_designer": "🎨", "game_designer": "📐",
    "game_developer": "👨‍💻", "landing_developer": "🌐", "ugc_director": "🎬",
    "storyboarder": "🖼️", "prompt_engineer": "✍️", "critic": "🧐",
    "creative_director": "🧑‍💼", "art_director": "🎨", "developer": "👨‍💻",
    "marketer": "📈", "knowledge_service": "📚",
}

STATE_LABEL = {
    "think": "💭 думает", "work": "⚙️ работает", "tool": "🔧 инструмент",
    "wait": "❓ ждёт человека", "fail": "⚠️ ошибка", "done": "✅ готов",
    "review": "🔎 ревьюит", "idle": "· idle",
}


class StatusDisplay:
    def __init__(self, project: str, thread: str, hints: "list[str]"):
        self.project = project
        self.thread = thread
        self.hints = hints
        self.agents: "dict[str, dict]" = {}
        self.pipelines_done: "list[str]" = []
        self.current: "dict[str, str]" = {}
        self.started = time.time()
        self.last_draw = 0.0
        self.tty = sys.stdout.isatty()

    def _touch(self, agent: str, state: str, detail: str = "", pipeline: str = "") -> None:
        a = self.agents.setdefault(agent, {"since": time.time()})
        if a.get("state") != state:
            a["since"] = time.time()
        a["state"] = state
        a["detail"] = detail[:110]
        if pipeline:
            a["pipeline"] = pipeline

    def on_event(self, e: StudioEvent) -> None:
        a, p = e.agent_id, e.pipeline_id
        if e.type in ("agent.spawned", "agent.assigned"):
            self._touch(a, "idle", pipeline=p)
        elif e.type in ("agent.started",):
            self._touch(a, "work", pipeline=p)
        elif e.type == "agent.thinking":
            text = (e.payload.get("text") or "").replace("\n", " ").strip()
            self._touch(a, "think", detail=text[-110:], pipeline=p)
        elif e.type == "tool.started":
            self._touch(a, "tool", detail=e.payload.get("tool", ""), pipeline=p)
        elif e.type in ("tool.finished",):
            self._touch(a, "work", pipeline=p)
        elif e.type in ("tool.failed", "agent.failed"):
            self._touch(a, "fail", detail=(e.payload.get("error") or "")[:110], pipeline=p)
        elif e.type == "agent.waiting":
            self._touch(a, "wait", detail=e.payload.get("reason", ""), pipeline=p)
        elif e.type == "review.started":
            self._touch(a, "review", detail=e.payload.get("artifact", ""), pipeline=p)
        elif e.type in ("review.approved", "artifact.approved"):
            self._touch(a, "done", detail=e.payload.get("artifact", ""), pipeline=p)
        elif e.type == "agent.finished":
            self._touch(a, "done", pipeline=p)
        elif e.type == "pipeline.finished":
            self.pipelines_done.append(f"{p}:{e.payload.get('status', 'ok')}")
        self.draw()

    def draw(self, force: bool = False) -> None:
        now = time.time()
        if not force and now - self.last_draw < 0.25:
            return
        self.last_draw = now
        if not self.tty:
            return
        out = ["\x1b[H\x1b[2J"]  # home + clear
        elapsed = int(now - self.started)
        out.append(f"🏭 studio | project {self.project} | thread {self.thread} | "
                   f"{elapsed // 60}m{elapsed % 60:02d}s\n")
        out.append("─" * 78 + "\n")
        for name, a in self.agents.items():
            emoji = ROLE_EMOJI.get(name, "🤖")
            state = STATE_LABEL.get(a.get("state", "idle"), a.get("state", ""))
            dur = int(now - a.get("since", now))
            line = (f" {emoji} {name:<18} {state:<16} {dur:>4}s  "
                    f"[{a.get('pipeline', '')}]")
            out.append(line + "\n")
            if a.get("detail"):
                out.append(f"      └ {a['detail']}\n")
        if self.pipelines_done:
            out.append("─" * 78 + "\n")
            out.append(" done: " + ", ".join(self.pipelines_done[-8:]) + "\n")
        out.append("─" * 78 + "\n")
        for h in self.hints:
            out.append(" " + h + "\n")
        sys.stdout.write("".join(out))
        sys.stdout.flush()
