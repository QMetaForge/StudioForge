"""Knowledge Service: Graphify wrapper behind our own API.

Consumes `artifact.approved` events, re-indexes the artifact directory with
`graphify update` (deterministic, no LLM) and exposes query helpers.
Business edges (task -> KPI -> objective) belong to the domain model, NOT here —
Graphify only owns the discovered content graph.
"""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

from .events import EventBus, StudioEvent


class KnowledgeService:
    def __init__(self, root: Path, bus: EventBus, project_id: str):
        self.root = Path(root)
        self.bus = bus
        self.project_id = project_id
        self.dirty = False
        self.binary = self._find_binary()

    @staticmethod
    def _find_binary() -> "str | None":
        candidate = Path(sys.executable).parent / "graphify"
        if candidate.exists():
            return str(candidate)
        return shutil.which("graphify")

    def on_event(self, event: StudioEvent) -> None:
        if event.type == "artifact.approved":
            self.dirty = True

    def flush(self) -> None:
        """Re-index once per run (debounced), after approvals landed."""
        if not self.dirty:
            return
        if not self.binary:
            print("[knowledge] graphify CLI not found; skipping indexing")
            return
        self.bus.emit("tool.started", project_id=self.project_id,
                      agent_id="knowledge_service", tool="graphify",
                      description=f"indexing {self.root}")
        result = subprocess.run(
            [self.binary, "update", str(self.root), "--force"],
            capture_output=True, text=True, timeout=300)
        if result.returncode == 0:
            graph_json = self.root / "graphify-out" / "graph.json"
            self.bus.emit("tool.finished", project_id=self.project_id,
                          agent_id="knowledge_service", tool="graphify")
            self.bus.emit("knowledge.indexed", project_id=self.project_id,
                          graph=str(graph_json))
            self.dirty = False
        else:
            self.bus.emit("tool.failed", project_id=self.project_id,
                          agent_id="knowledge_service", tool="graphify",
                          error=(result.stderr or result.stdout)[-500:])

    # --- query surface (later exposed to agents via MCP) ----------------------

    def _run(self, *args: str) -> str:
        if not self.binary:
            return "graphify CLI not available"
        graph = self.root / "graphify-out" / "graph.json"
        result = subprocess.run(
            [self.binary, *args, "--graph", str(graph)],
            capture_output=True, text=True, timeout=60)
        return result.stdout or result.stderr

    def explain(self, term: str) -> str:
        return self._run("explain", term)

    def path(self, a: str, b: str) -> str:
        return self._run("path", a, b)
