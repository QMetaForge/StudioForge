"""WebSocket bridge: events.jsonl -> connected consumers (Pixel Agents provider).

Decoupling by design: the orchestrator only appends to events.jsonl; this
bridge tails the file and broadcasts. Neither side knows about the other —
both speak the Studio Event Protocol. Swap file-tail for Redis Streams later
without touching producers or consumers.

Usage:
    .venv/bin/python -m engine.ws_bridge --log artifacts/lg3/events.jsonl --port 8765

Client contract: on connect, full replay of past events (one JSON per message),
then live tail. Consumers must ignore unknown event types.
"""
from __future__ import annotations

import argparse
import asyncio
import functools
import http.server
import threading
from pathlib import Path

import websockets

VIEWER_DIR = Path(__file__).parent.parent / "viewer"


class Bridge:
    def __init__(self, log: Path):
        self.log = Path(log)
        self.clients: "set" = set()
        self.history: "list[str]" = []
        self._offset = 0

    def _read_new(self) -> "list[str]":
        if not self.log.exists():
            return []
        with self.log.open() as f:
            f.seek(self._offset)
            lines = [ln.strip() for ln in f.readlines() if ln.strip()]
            self._offset = f.tell()
        return lines

    async def tail(self) -> None:
        while True:
            for line in self._read_new():
                self.history.append(line)
                await asyncio.gather(
                    *(c.send(line) for c in list(self.clients)),
                    return_exceptions=True)
            await asyncio.sleep(0.3)

    async def handler(self, ws) -> None:
        for line in self.history:          # replay for late joiners
            await ws.send(line)
        self.clients.add(ws)
        try:
            await ws.wait_closed()
        finally:
            self.clients.discard(ws)


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--log", type=Path, required=True)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--viewer", action="store_true",
                    help="также поднять офис-визуализатор на http://<host>:<port+1>")
    args = ap.parse_args()

    bridge = Bridge(args.log)
    if args.viewer:
        http_port = args.port + 1
        handler = functools.partial(http.server.SimpleHTTPRequestHandler,
                                    directory=str(VIEWER_DIR))
        server = http.server.ThreadingHTTPServer((args.host, http_port), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        print(f"🏢 office viewer: http://{args.host}:{http_port}/office.html"
              f"?ws=ws://{args.host}:{args.port}")
    async with websockets.serve(bridge.handler, args.host, args.port):
        print(f"studio event bridge on ws://{args.host}:{args.port} (log: {args.log})")
        await bridge.tail()


if __name__ == "__main__":
    asyncio.run(main())
