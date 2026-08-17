"""Executes a scenario DAG: produce -> review loop -> approve/escalate.

Idempotency: a node is skipped when its approved artifact exists and the
hash of (prompt, task, brief, dependency artifact hashes) is unchanged,
so a crashed/interrupted run resumes for free.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

from .agent import Agent
from .artifacts import ArtifactStore
from .llm import BaseLLM
from .scenario import Node, Scenario


class Runner:
    def __init__(self, scenario: Scenario, store: ArtifactStore, llm: BaseLLM,
                 prompts_dir: Path, brief: str, auto_approve_gates: bool = False):
        self.scenario = scenario
        self.store = store
        self.llm = llm
        self.prompts_dir = Path(prompts_dir)
        self.brief = brief
        self.auto_approve_gates = auto_approve_gates
        self._agents: "dict[str, Agent]" = {}

    def _agent(self, role: str) -> Agent:
        if role not in self._agents:
            self._agents[role] = Agent(role, self.prompts_dir, self.llm)
        return self._agents[role]

    def run(self) -> None:
        blocked: "set[str]" = set()
        for name in self.scenario.order:
            node = self.scenario.nodes[name]
            if any(dep in blocked for dep in node.depends_on):
                print(f"[skip] {name}: upstream blocked on human gate")
                blocked.add(name)
                continue
            ok = self._run_node(node)
            if not ok:
                blocked.add(name)
        print(f"\nArtifacts: {self.store.root}  (see manifest.json)")

    def _inputs_hash(self, node: Node) -> str:
        h = hashlib.sha256()
        h.update(self.brief.encode())
        h.update(node.task.encode())
        h.update(self._agent(node.agent).system.encode())
        for dep in node.depends_on:
            entry = self.store.get(dep, self.scenario.nodes[dep].output)
            h.update((entry or {}).get("sha256", "").encode())
        return h.hexdigest()[:16]

    def _context(self, node: Node) -> "dict[str, str]":
        ctx = {"brief": self.brief}
        for dep in node.depends_on:
            dep_node = self.scenario.nodes[dep]
            ctx[f"{dep}/{dep_node.output}"] = self.store.read(dep, dep_node.output)
        return ctx

    def _run_node(self, node: Node) -> bool:
        """Returns True when the node's artifact is approved (dependents may run)."""
        inputs_hash = self._inputs_hash(node)
        if self.store.is_current(node.name, node.output, inputs_hash):
            print(f"[cache] {node.name}: approved artifact up to date")
            return True

        print(f"[run] {node.name} -> agent '{node.agent}'")
        agent = self._agent(node.agent)
        context = self._context(node)
        content = agent.run(node.task, context)
        self.store.save(node.name, node.output, content,
                        produced_by=node.agent, inputs_hash=inputs_hash)

        if node.review:
            approved = self._review_loop(node, agent, context, content, inputs_hash)
            if not approved:
                self.store.set_status(node.name, node.output, "pending_human",
                                      by=node.review["agent"], note="review budget exhausted")
                print(f"[escalate] {node.name}: review budget exhausted -> pending_human")
                return False
        else:
            self.store.set_status(node.name, node.output, "approved", by="auto")

        if node.gate == "human":
            if self.auto_approve_gates:
                print(f"[gate] {node.name}: human gate auto-approved (--yes)")
            else:
                self.store.set_status(node.name, node.output, "pending_human", by="gate")
                print(f"[gate] {node.name}: waiting for human approval (re-run with --yes)")
                return False
        return True

    def _review_loop(self, node: Node, agent: Agent, context: "dict[str, str]",
                     content: str, inputs_hash: str) -> bool:
        reviewer = self._agent(node.review["agent"])
        max_iter = int(node.review.get("max_iterations", 2))
        for i in range(1, max_iter + 1):
            verdict = reviewer.run(
                f"Review the artifact below against the inputs. "
                f"Reply 'VERDICT: APPROVED' or 'VERDICT: REVISE' plus concrete notes.",
                {**context, f"{node.name}/{node.output} (under review)": content})
            if "VERDICT: APPROVED" in verdict.upper():
                self.store.set_status(node.name, node.output, "approved",
                                      by=node.review["agent"])
                print(f"[review] {node.name}: approved on iteration {i}")
                return True
            print(f"[review] {node.name}: revise (iteration {i}/{max_iter})")
            content = agent.run(
                f"{node.task}\n\nRevise your previous artifact using reviewer notes:\n{verdict}",
                context)
            self.store.save(node.name, node.output, content,
                            produced_by=node.agent, inputs_hash=inputs_hash)
        return False
