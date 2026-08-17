#!/usr/bin/env python3
"""LangGraph-based studio run.

  .venv/bin/python run_graph.py scenarios/game_studio.yaml --brief "..." --stub
  # ... stops on human gate (interrupt) ...
  .venv/bin/python run_graph.py scenarios/game_studio.yaml --brief "..." --stub --resume approve

State (checkpoints) lives in <run-dir>/checkpoints.sqlite under --thread,
so resume continues the same run. Events stream to console + <run-dir>/events.jsonl.
"""
import argparse
import sqlite3
from pathlib import Path

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command

from engine.artifacts import ArtifactStore
from engine.events import EventBus, JsonlSink, console_sink
from engine.graph import GraphBuilder
from engine.knowledge import KnowledgeService
from engine.llm import make_llm
from engine.scenario import load_scenario

ROOT = Path(__file__).parent


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("scenario", type=Path)
    ap.add_argument("--brief")
    ap.add_argument("--project-file", type=Path,
                    help="project.yaml spec; overrides --brief")
    ap.add_argument("--run-dir", type=Path, default=ROOT / "artifacts" / "default")
    ap.add_argument("--project", default="project-1")
    ap.add_argument("--thread", default="run-1")
    ap.add_argument("--llm", default="auto",
                    choices=["auto", "stub", "api", "claude-code", "codex"],
                    help="auto: claude-code CLI (подписка) -> api (токен) -> stub")
    ap.add_argument("--model", help="model override for claude-code backend")
    ap.add_argument("--allow-tools", action="append", default=[],
                    help="claude-code tool allowlist, напр. 'mcp__higgsfield__*' (можно несколько раз)")
    ap.add_argument("--stub", action="store_true", help="alias for --llm stub")
    ap.add_argument("--resume", choices=["approve", "reject"],
                    help="resume a run stopped on interrupt (human gate / escalation)")
    ap.add_argument("--no-knowledge", action="store_true",
                    help="skip graphify indexing on approved artifacts")
    ap.add_argument("--no-verify", action="store_true",
                    help="skip verify (build/test) steps — e.g. for stub runs")
    args = ap.parse_args()

    if args.project_file:
        from engine.project import load_project, render_brief
        spec = load_project(args.project_file)
        args.brief = render_brief(spec)
        args.project = spec.get("project", args.project)
    if not args.brief and not args.resume:
        ap.error("either --brief or --project-file is required")

    scenario = load_scenario(args.scenario)
    store = ArtifactStore(args.run_dir)
    backend = "stub" if args.stub else args.llm
    kwargs = {}
    if backend in ("auto", "claude-code"):
        kwargs = {"model": args.model, "allowed_tools": args.allow_tools}
    llm = make_llm(backend, **kwargs)

    bus = EventBus()
    bus.subscribe(console_sink)
    bus.subscribe(JsonlSink(args.run_dir / "events.jsonl"))
    knowledge = None
    if not args.no_knowledge:
        knowledge = KnowledgeService(args.run_dir, bus, project_id=args.project)
        bus.subscribe(knowledge.on_event)

    builder = GraphBuilder(scenario, store, llm, ROOT / "prompts", bus, args.project,
                           workspace_root=args.run_dir / "workspace",
                           skip_verify=args.no_verify)
    conn = sqlite3.connect(args.run_dir / "checkpoints.sqlite", check_same_thread=False)
    app = builder.build().compile(checkpointer=SqliteSaver(conn))
    config = {"configurable": {"thread_id": args.thread}}

    if args.resume:
        payload = Command(resume=args.resume)
        print(f"Resuming thread '{args.thread}' with decision: {args.resume}")
    else:
        payload = {"brief": args.brief, "approved": [], "iters": {}}
        bus.emit("project.started", project_id=args.project,
                 scenario_id=scenario.name, brief=args.brief)

    result = app.invoke(payload, config)

    interrupts = result.get("__interrupt__", [])
    if interrupts:
        print("\n⏸  Run paused, human input required:")
        for intr in interrupts:
            print(f"   - {intr.value}")
        print(f"   Re-run with --resume approve|reject (--thread {args.thread})")
    else:
        bus.emit("project.finished", project_id=args.project,
                 scenario_id=scenario.name,
                 approved=sorted(result.get("approved", [])))
        if knowledge:
            knowledge.flush()
        print(f"\nDone. Approved pipelines: {sorted(result.get('approved', []))}")
    print(f"Artifacts: {args.run_dir} | events: {args.run_dir / 'events.jsonl'}")
    print(f"LLM usage: {llm.usage}")


if __name__ == "__main__":
    main()
