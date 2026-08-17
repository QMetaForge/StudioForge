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
from fastapi.middleware.cors import CORSMiddleware

import studio

app = FastAPI(title="studiod")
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
