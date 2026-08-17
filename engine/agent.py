"""Agent = role prompt (markdown file) + LLM backend.

Prompts live in prompts/<role>.md and are version-controlled like code.
Dependency artifacts are injected into the user prompt as context blocks.
"""
from __future__ import annotations

from pathlib import Path

from .llm import BaseLLM


class Agent:
    def __init__(self, role: str, prompts_dir: Path, llm: BaseLLM):
        self.role = role
        self.llm = llm
        prompt_path = Path(prompts_dir) / f"{role}.md"
        if not prompt_path.exists():
            raise FileNotFoundError(f"missing role prompt: {prompt_path}")
        self.system = prompt_path.read_text()

    def run(self, task: str, context: "dict[str, str]") -> str:
        parts = [f"## Task\n{task}"]
        for name, content in context.items():
            parts.append(f"## Input artifact: {name}\n{content}")
        return self.llm.complete(self.system, "\n\n".join(parts))
