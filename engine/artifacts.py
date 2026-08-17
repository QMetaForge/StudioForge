"""Artifact store: file on disk + manifest with status and provenance.

Artifacts are the only communication channel between agents.
Status lifecycle: draft -> approved | rejected | pending_human.
"""
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Optional


class ArtifactStore:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.manifest_path = self.root / "manifest.json"
        self.manifest = self._load_manifest()

    def _load_manifest(self) -> dict:
        if self.manifest_path.exists():
            return json.loads(self.manifest_path.read_text())
        return {"artifacts": {}}

    def _flush(self) -> None:
        self.manifest_path.write_text(json.dumps(self.manifest, indent=2, ensure_ascii=False))

    def key(self, pipeline: str, name: str) -> str:
        return f"{pipeline}/{name}"

    def save(self, pipeline: str, name: str, content: str, *, produced_by: str,
             inputs_hash: str, status: str = "draft") -> Path:
        path = self.root / pipeline / f"{name}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
        entry = self.manifest["artifacts"].setdefault(self.key(pipeline, name), {"versions": 0})
        entry["versions"] += 1
        entry.update({
            "path": str(path.relative_to(self.root)),
            "status": status,
            "produced_by": produced_by,
            "inputs_hash": inputs_hash,
            "sha256": hashlib.sha256(content.encode()).hexdigest()[:16],
            "updated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        })
        self._flush()
        return path

    def set_status(self, pipeline: str, name: str, status: str, *, by: str, note: str = "") -> None:
        entry = self.manifest["artifacts"][self.key(pipeline, name)]
        entry["status"] = status
        entry["reviewed_by"] = by
        if note:
            entry["review_note"] = note
        self._flush()

    def get(self, pipeline: str, name: str) -> Optional[dict]:
        return self.manifest["artifacts"].get(self.key(pipeline, name))

    def read(self, pipeline: str, name: str) -> str:
        entry = self.get(pipeline, name)
        if entry is None:
            raise KeyError(f"artifact not found: {pipeline}/{name}")
        return (self.root / entry["path"]).read_text()

    def is_current(self, pipeline: str, name: str, inputs_hash: str) -> bool:
        """Node result cache: artifact exists, approved, and inputs unchanged."""
        entry = self.get(pipeline, name)
        return bool(entry and entry["status"] == "approved" and entry.get("inputs_hash") == inputs_hash)
