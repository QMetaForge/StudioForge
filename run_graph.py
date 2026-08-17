#!/usr/bin/env python3
"""LangGraph-based studio run.

  .venv/bin/python run_graph.py scenarios/game_studio.yaml --brief "..." --stub
  # ... stops on human gate (interrupt) ...
  .venv/bin/python run_graph.py scenarios/game_studio.yaml --brief "..." --stub --resume approve

State (checkpoints) lives in <run-dir>/checkpoints.sqlite under --thread,
so resume continues the same run. Events stream to console + <run-dir>/events.jsonl.
"""
import argparse
import shutil
import sqlite3
import subprocess
from pathlib import Path

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command

from engine.artifacts import ArtifactStore
from engine.events import EventBus, JsonlSink, TextLogSink, console_sink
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
    ap.add_argument("--run-dir", type=Path,
                    help="project home; default: project.yaml 'output', else ~/StudioProjects/<project>")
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
                    help="decision for a pending interrupt (human gate / escalation)")
    ap.add_argument("--yes", action="store_true",
                    help="автопилот: продолжить незавершённый прогон, все гейты approve, до финала")
    ap.add_argument("--no-knowledge", action="store_true",
                    help="skip graphify indexing on approved artifacts")
    ap.add_argument("--no-verify", action="store_true",
                    help="skip verify (build/test) steps — e.g. for stub runs")
    args = ap.parse_args()

    spec = {}
    if args.project_file:
        from engine.project import load_project, render_brief
        spec = load_project(args.project_file)
        args.brief = render_brief(spec)
        args.project = spec.get("project", args.project)
    # project home: engine repo and project outputs are separate by design
    out = args.run_dir or spec.get("output")
    if not out:
        out = Path.home() / "StudioProjects" / args.project
    out = Path(str(out)).expanduser().resolve()
    out.mkdir(parents=True, exist_ok=True)
    if not (out / ".git").exists():
        subprocess.run(["git", "init", "-q"], cwd=out, check=False)
        (out / ".gitignore").write_text("checkpoints.sqlite*\ngraphify-out/cache/\n")
    if args.project_file:
        shutil.copy(args.project_file, out / "project.yaml")  # spec travels with project

    scenario = load_scenario(args.scenario)
    store = ArtifactStore(out / "artifacts")
    backend = "stub" if args.stub else args.llm
    kwargs = {}
    if backend in ("auto", "claude-code"):
        # cwd=project home: subagent sessions belong to the project workspace,
        # so `npx pixel-agents` started there sees them as characters
        kwargs = {"model": args.model, "allowed_tools": args.allow_tools, "cwd": out}
    from engine.llm import LoggingLLM
    llm = LoggingLLM(make_llm(backend, **kwargs), out / "logs")

    bus = EventBus()
    bus.subscribe(console_sink)
    bus.subscribe(JsonlSink(out / "events.jsonl"))
    bus.subscribe(TextLogSink(out / "logs" / "run.log"))
    knowledge = None
    if not args.no_knowledge:
        knowledge = KnowledgeService(out, bus, project_id=args.project)
        bus.subscribe(knowledge.on_event)

    builder = GraphBuilder(scenario, store, llm, ROOT / "prompts", bus, args.project,
                           workspace_root=out / "workspace",
                           skip_verify=args.no_verify)
    conn = sqlite3.connect(out / "checkpoints.sqlite", check_same_thread=False)
    app = builder.build().compile(checkpointer=SqliteSaver(conn))
    config = {"configurable": {"thread_id": args.thread}}

    # --- resume detection: unfinished thread continues by default -------------
    state = app.get_state(config)
    pending_interrupt = any(t.interrupts for t in state.tasks)
    in_progress = bool(state.next)

    if args.resume or (pending_interrupt and args.yes):
        decision = args.resume or "approve"
        payload = Command(resume=decision)
        print(f"Resuming thread '{args.thread}' with decision: {decision}")
    elif pending_interrupt:
        print(f"⏸  Thread '{args.thread}' ждёт решения по гейту:")
        for t in state.tasks:
            for intr in t.interrupts:
                print(f"   - {intr.value}")
        print("   Продолжить: --resume approve|reject, либо --yes (автопилот)")
        return
    elif in_progress:
        payload = None  # continue from checkpoint, no new input
        print(f"Continuing unfinished thread '{args.thread}' from checkpoint "
              f"(next: {', '.join(state.next)})")
    else:
        if not args.brief:
            ap.error("new run needs --brief or --project-file")
        payload = {"brief": args.brief, "approved": [], "iters": {}}
        bus.emit("project.started", project_id=args.project,
                 scenario_id=scenario.name, brief=args.brief)

    result = app.invoke(payload, config)
    # autopilot: keep approving interrupts until the graph completes
    while args.yes and result.get("__interrupt__"):
        for intr in result["__interrupt__"]:
            print(f"   [auto-approve] {intr.value.get('pipeline')}: {intr.value.get('reason')}")
        result = app.invoke(Command(resume="approve"), config)

    interrupts = result.get("__interrupt__", [])
    if interrupts:
        print("\n⏸  Run paused, human input required:")
        for intr in interrupts:
            print(f"   - {intr.value}")
        print(f"   Re-run with --resume approve|reject or --yes (--thread {args.thread})")
    else:
        bus.emit("project.finished", project_id=args.project,
                 scenario_id=scenario.name,
                 approved=sorted(result.get("approved", [])))
        if knowledge:
            knowledge.flush()
        print(f"\nDone. Approved pipelines: {sorted(result.get('approved', []))}")
    print(f"Project home: {out} | events: {out / 'events.jsonl'}")
    print(f"LLM usage: {llm.usage}")


if __name__ == "__main__":
    main()
