"""Scenario DSL: YAML -> validated DAG of pipeline nodes."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml


@dataclass
class Node:
    name: str
    agent: str
    task: str
    output: str
    depends_on: "list[str]" = field(default_factory=list)
    review: "dict | None" = None      # {agent}
    verify: "dict | None" = None      # {command, workdir?} — build/test loop
    gate: "str | None" = None         # "human" -> requires approval before dependents run
    mode: str = "doc"                 # "doc" | "files"
    tools: "list[str]" = field(default_factory=list)  # claude-code allowlist для узла
    cache: bool = True                # False: не пропускать по approved-артефакту
    workspace: "str | None" = None    # subdir for files mode (workspace/<name>)
    budget: int = 2                   # total produce iterations before escalation


@dataclass
class Scenario:
    name: str
    description: str
    nodes: "dict[str, Node]"
    order: "list[str]"                # topological


def load_scenario(path: Path) -> Scenario:
    raw = yaml.safe_load(Path(path).read_text())
    nodes: "dict[str, Node]" = {}
    for name, spec in raw["pipelines"].items():
        deps = spec.get("depends_on", [])
        if isinstance(deps, str):
            deps = [deps]
        review = spec.get("review")
        budget = spec.get("budget")
        if budget is None:
            budget = int((review or {}).get("max_iterations", 2))
        nodes[name] = Node(
            name=name,
            agent=spec["agent"],
            task=spec["task"],
            output=spec.get("output", name),
            depends_on=deps,
            review=review,
            verify=spec.get("verify"),
            gate=spec.get("gate"),
            mode=spec.get("mode", "doc"),
            tools=spec.get("tools", []),
            cache=bool(spec.get("cache", True)),
            workspace=spec.get("workspace"),
            budget=budget,
        )

    for node in nodes.values():
        for dep in node.depends_on:
            if dep not in nodes:
                raise ValueError(f"{node.name}: unknown dependency '{dep}'")

    order = _toposort(nodes)
    return Scenario(name=raw["scenario"], description=raw.get("description", "").strip(),
                    nodes=nodes, order=order)


def _toposort(nodes: "dict[str, Node]") -> "list[str]":
    visited: "dict[str, int]" = {}  # 0=visiting, 1=done
    order: "list[str]" = []

    def visit(name: str) -> None:
        state = visited.get(name)
        if state == 1:
            return
        if state == 0:
            raise ValueError(f"cycle detected at '{name}'")
        visited[name] = 0
        for dep in nodes[name].depends_on:
            visit(dep)
        visited[name] = 1
        order.append(name)

    for name in nodes:
        visit(name)
    return order
