"""File-emitting agents: parse ===FILE: path=== blocks and write a workspace.

Contract given to agents in `files` mode:

    ===FILE: relative/path.ext===
    <content>
    ===END===

Any number of blocks per response. Paths are confined to the workspace dir.
"""
from __future__ import annotations

import re
from pathlib import Path

FILE_BLOCK = re.compile(r"===FILE:\s*(.+?)\s*===\n(.*?)\n?===END===", re.DOTALL)

FILES_CONTRACT = (
    "\n\nOutput real files. For EVERY file use exactly this format:\n"
    "===FILE: relative/path.ext===\n<full file content>\n===END===\n"
    "No prose outside file blocks except a short summary at the top."
)


def extract_files(text: str) -> "dict[str, str]":
    return {m.group(1): m.group(2) for m in FILE_BLOCK.finditer(text)}


def write_files(workspace: Path, files: "dict[str, str]") -> "list[Path]":
    root = Path(workspace).resolve()
    root.mkdir(parents=True, exist_ok=True)
    written = []
    for rel, content in files.items():
        target = (root / rel).resolve()
        if not str(target).startswith(str(root)):
            raise ValueError(f"path escapes workspace: {rel}")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content)
        written.append(target)
    return written
