"""LangGraph orchestrator: Scenario -> parent StateGraph of pipeline subgraphs.

Each pipeline compiles into its own subgraph:

    check_deps -> produce -> review -+-> gate -> done
                     ^        |      (interrupt() on gate:human
                     +--------+       and on review-budget escalation)

Subgraphs inherit the parent's checkpointer, so a run interrupted on a human
gate is resumed with `Command(resume="approve")` under the same thread_id.
Every state transition is emitted to the EventBus (Studio Event Protocol).
"""
from __future__ import annotations

from pathlib import Path
from typing import Annotated, TypedDict

from langgraph.graph import StateGraph, START, END
from langgraph.types import interrupt

from .agent import Agent
from .artifacts import ArtifactStore
from .events import EventBus
from .llm import BaseLLM
from .scenario import Node, Scenario


def _merge(a: dict, b: dict) -> dict:
    return {**a, **b}


def _keep(a: str, b: str) -> str:
    """Parallel subgraphs echo the whole state back; tolerate identical writes."""
    return b or a


def _union(a: list, b: list) -> list:
    """Dedup: subgraphs echo the accumulated list back on every completion."""
    return a + [x for x in b if x not in a]


class StudioState(TypedDict):
    brief: Annotated[str, _keep]
    approved: Annotated[list, _union]         # pipeline names with approved output
    iters: Annotated[dict, _merge]            # pipeline -> produce iterations


class GraphBuilder:
    def __init__(self, scenario: Scenario, store: ArtifactStore, llm: BaseLLM,
                 prompts_dir: Path, bus: EventBus, project_id: str):
        self.scenario = scenario
        self.store = store
        self.llm = llm
        self.prompts_dir = Path(prompts_dir)
        self.bus = bus
        self.project_id = project_id
        self._agents: "dict[str, Agent]" = {}
        self._drafts: "dict[str, str]" = {}     # pipeline -> current draft content
        self._notes: "dict[str, str]" = {}      # pipeline -> reviewer notes
        self._spawned: "set[str]" = set()

    # -- helpers ---------------------------------------------------------------

    def _agent(self, role: str) -> Agent:
        if role not in self._agents:
            self._agents[role] = Agent(role, self.prompts_dir, self.llm)
        return self._agents[role]

    def _emit(self, type: str, node: Node, agent_id: str = "", **payload) -> None:
        self.bus.emit(type, project_id=self.project_id,
                      scenario_id=self.scenario.name, pipeline_id=node.name,
                      agent_id=agent_id or node.agent, **payload)

    def _spawn(self, node: Node, role: str) -> None:
        if role not in self._spawned:
            self._spawned.add(role)
            self._emit("agent.spawned", node, agent_id=role, role=role)
            self._emit("agent.assigned", node, agent_id=role, department=node.name)

    def _context(self, node: Node, brief: str) -> "dict[str, str]":
        ctx = {"brief": brief}
        for dep in node.depends_on:
            dep_node = self.scenario.nodes[dep]
            ctx[f"{dep}/{dep_node.output}"] = self.store.read(dep, dep_node.output)
        return ctx

    # -- subgraph node functions ----------------------------------------------

    def _make_produce(self, node: Node):
        def produce(state: StudioState) -> dict:
            iteration = state["iters"].get(node.name, 0) + 1
            self._spawn(node, node.agent)
            self._emit("agent.started", node)
            self._emit("agent.thinking", node)
            task = node.task
            if node.name in self._notes:
                task += f"\n\nRevise your previous artifact using reviewer notes:\n{self._notes[node.name]}"
            context = self._context(node, state["brief"])
            content = self._agent(node.agent).run(task, context)
            self._drafts[node.name] = content
            self.store.save(node.name, node.output, content,
                            produced_by=node.agent, inputs_hash="")
            event = "artifact.updated" if iteration > 1 else "artifact.created"
            self._emit(event, node, artifact=f"{node.name}/{node.output}",
                       iteration=iteration)
            return {"iters": {node.name: iteration}}
        return produce

    def _make_review(self, node: Node):
        def review(state: StudioState) -> dict:
            reviewer_role = node.review["agent"]
            self._spawn(node, reviewer_role)
            self._emit("review.started", node, agent_id=reviewer_role,
                       artifact=f"{node.name}/{node.output}")
            verdict = self._agent(reviewer_role).run(
                "Review the artifact below against the inputs. "
                "Reply 'VERDICT: APPROVED' or 'VERDICT: REVISE' plus concrete notes.",
                {**self._context(node, state["brief"]),
                 f"{node.name}/{node.output} (under review)": self._drafts[node.name]})
            if "VERDICT: APPROVED" in verdict.upper():
                self._notes.pop(node.name, None)
                self.store.set_status(node.name, node.output, "approved", by=reviewer_role)
                self._emit("review.approved", node, agent_id=reviewer_role,
                           artifact=f"{node.name}/{node.output}")
            else:
                self._notes[node.name] = verdict
                self._emit("review.rejected", node, agent_id=reviewer_role,
                           artifact=f"{node.name}/{node.output}")
            return {}
        return review

    def _route_after_review(self, node: Node):
        max_iter = int(node.review.get("max_iterations", 2)) if node.review else 0

        def route(state: StudioState) -> str:
            if node.name not in self._notes:
                return "gate"
            if state["iters"].get(node.name, 0) < max_iter:
                return "produce"
            return "escalate"
        return route

    def _make_escalate(self, node: Node):
        def escalate(state: StudioState) -> dict:
            self._emit("agent.waiting", node,
                       reason="review budget exhausted, needs human decision")
            self.store.set_status(node.name, node.output, "pending_human",
                                  by=node.review["agent"], note="review budget exhausted")
            decision = interrupt({
                "pipeline": node.name,
                "reason": "review budget exhausted",
                "notes": self._notes.get(node.name, ""),
                "options": ["approve", "reject"],
            })
            if str(decision).lower().startswith("approve"):
                self.store.set_status(node.name, node.output, "approved", by="human")
                self._emit("review.approved", node, agent_id="human",
                           artifact=f"{node.name}/{node.output}")
                return {}
            self.store.set_status(node.name, node.output, "rejected", by="human")
            self._emit("artifact.rejected", node, agent_id="human",
                       artifact=f"{node.name}/{node.output}")
            return {"iters": {node.name: -1}}   # marker: rejected
        return escalate

    def _make_gate(self, node: Node):
        def gate(state: StudioState) -> dict:
            if state["iters"].get(node.name) == -1:      # rejected at escalation
                self._emit("pipeline.finished", node, status="rejected")
                return {}
            if not node.review:
                self.store.set_status(node.name, node.output, "approved", by="auto")
            if node.gate == "human":
                self._emit("agent.waiting", node, reason="human gate")
                self.store.set_status(node.name, node.output, "pending_human", by="gate")
                decision = interrupt({
                    "pipeline": node.name,
                    "artifact": f"{node.name}/{node.output}",
                    "reason": "human gate",
                    "options": ["approve", "reject"],
                })
                if not str(decision).lower().startswith("approve"):
                    self.store.set_status(node.name, node.output, "rejected", by="human")
                    self._emit("artifact.rejected", node, agent_id="human",
                               artifact=f"{node.name}/{node.output}")
                    self._emit("pipeline.finished", node, status="rejected")
                    return {}
                self.store.set_status(node.name, node.output, "approved", by="human")
            self._emit("artifact.approved", node, artifact=f"{node.name}/{node.output}")
            self._emit("agent.finished", node)
            self._emit("pipeline.finished", node, status="approved")
            return {"approved": [node.name]}
        return gate

    # -- subgraph & parent graph ----------------------------------------------

    def _build_pipeline_subgraph(self, node: Node):
        sub = StateGraph(StudioState)

        def check_deps(state: StudioState) -> dict:
            return {}

        def deps_router(state: StudioState) -> str:
            missing = [d for d in node.depends_on if d not in state["approved"]]
            if missing:
                self._emit("pipeline.blocked", node, missing=missing)
                return "blocked"
            self._emit("pipeline.started", node)
            return "produce"

        sub.add_node("check_deps", check_deps)
        sub.add_node("produce", self._make_produce(node))
        sub.add_node("gate", self._make_gate(node))
        sub.add_edge(START, "check_deps")
        sub.add_conditional_edges("check_deps", deps_router,
                                  {"produce": "produce", "blocked": END})
        if node.review:
            sub.add_node("review", self._make_review(node))
            sub.add_node("escalate", self._make_escalate(node))
            sub.add_edge("produce", "review")
            sub.add_conditional_edges("review", self._route_after_review(node),
                                      {"gate": "gate", "produce": "produce",
                                       "escalate": "escalate"})
            sub.add_edge("escalate", "gate")
        else:
            sub.add_edge("produce", "gate")
        sub.add_edge("gate", END)
        return sub.compile()

    def build(self):
        g = StateGraph(StudioState)
        for name, node in self.scenario.nodes.items():
            g.add_node(name, self._build_pipeline_subgraph(node))
        for name, node in self.scenario.nodes.items():
            if not node.depends_on:
                g.add_edge(START, name)
            elif len(node.depends_on) == 1:
                g.add_edge(node.depends_on[0], name)
            else:
                # join: run only after ALL dependencies completed
                g.add_edge(list(node.depends_on), name)
        leaves = [n for n in self.scenario.nodes
                  if not any(n in m.depends_on for m in self.scenario.nodes.values())]
        for leaf in leaves:
            g.add_edge(leaf, END)
        return g
