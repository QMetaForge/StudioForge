"""Project spec (project.yaml) -> brief text injected into every agent."""
from __future__ import annotations

from pathlib import Path

import yaml


def load_project(path: Path) -> dict:
    return yaml.safe_load(Path(path).read_text())


def render_brief(spec: dict) -> str:
    """Flatten the spec into a readable brief; agents get the whole thing."""
    lines = [f"# Project: {spec['project']}"]

    def walk(d: dict, prefix: str = "") -> None:
        for key, value in d.items():
            if isinstance(value, dict):
                lines.append(f"\n## {prefix}{key}")
                walk(value, "")
            elif isinstance(value, list):
                lines.append(f"- {key}: {', '.join(str(v) for v in value)}")
            else:
                lines.append(f"- {key}: {str(value).strip()}")

    walk({k: v for k, v in spec.items() if k not in ("project", "scenario")})
    return "\n".join(lines)
