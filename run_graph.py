#!/usr/bin/env python3
"""LangGraph-based studio run.

  .venv/bin/python run_graph.py scenarios/game_studio.yaml --brief "..." --stub
  # ... stops on human gate (interrupt) ...
  .venv/bin/python run_graph.py scenarios/game_studio.yaml --brief "..." --stub --resume approve

State (checkpoints) lives in <run-dir>/checkpoints.sqlite under --thread,
so resume continues the same run. Events stream to console + <run-dir>/events.jsonl.
"""
import argparse
import json
import os
import shutil
import sqlite3
import subprocess
import time
from pathlib import Path


def write_status(out: Path, state: str, thread: str, **extra) -> None:
    """Machine-readable worker state for the studio control plane."""
    (out / "status.json").write_text(json.dumps({
        "state": state, "pid": os.getpid(), "thread": thread,
        "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        **extra}, ensure_ascii=False, indent=2))

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command

from engine.artifacts import ArtifactStore
from engine.events import EventBus, JsonlSink, TextLogSink, console_sink
from engine.graph import GraphBuilder
from engine.knowledge import KnowledgeService
from engine.llm import make_llm
from engine.scenario import load_scenario

ROOT = Path(__file__).parent


def resume_interrupts(interrupts, decision: str) -> Command:
    """Build a targeted resume command for one or more LangGraph interrupts.

    Parallel pipeline branches can reach a human gate in the same graph step.
    A scalar resume value is ambiguous in that case, so every pending
    interrupt must be addressed explicitly.
    """
    return Command(resume={intr.id: decision for intr in interrupts})


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("scenario", type=Path)
    ap.add_argument("--brief")
    ap.add_argument("--project-file", type=Path,
                    help="project.yaml spec; overrides --brief")
    ap.add_argument("--goal",
                    help="цель исследования; добавляется к брифу секцией '## Research goal'")
    ap.add_argument("--run-dir", type=Path,
                    help="project home; default: project.yaml 'output', else ~/StudioProjects/<project>")
    ap.add_argument("--project", default="project-1")
    ap.add_argument("--thread", default="run-1")
    ap.add_argument("--llm", default="auto",
                    choices=["auto", "stub", "api", "claude-code", "codex"],
                    help="auto: claude-code CLI (подписка) -> api (токен) -> stub")
    ap.add_argument("--model",
                    help="модель по умолчанию: алиас (fable|opus|sonnet|haiku) "
                         "или полный claude-* id; приоритет над models.default из project.yaml")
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
    ap.add_argument("--verbose", action="store_true",
                    help="поток событий в консоль вместо мини-статуса")
    ap.add_argument("--watch", action="store_true",
                    help="автоматически поднять event-мост + офис-визуализатор")
    args = ap.parse_args()

    spec = {}
    if args.project_file:
        from engine.project import load_project, render_brief
        spec = load_project(args.project_file)
        args.brief = render_brief(spec)
        args.project = spec.get("project", args.project)
    if args.goal:
        args.brief = (args.brief or "") + f"\n\n## Research goal\n{args.goal}"
    # project home: engine repo and project outputs are separate by design
    out = args.run_dir or spec.get("output")
    if not out:
        out = Path.home() / "StudioProjects" / args.project
    out = Path(str(out)).expanduser().resolve()
    out.mkdir(parents=True, exist_ok=True)
    if not (out / ".git").exists():
        subprocess.run(["git", "init", "-q"], cwd=out, check=False)
        (out / ".gitignore").write_text(
            "checkpoints.sqlite*\ngraphify-out/cache/\nlogs/\n"
            "events.jsonl\nstatus.json\n")   # runtime; also excluded from graphify index
    if args.project_file:
        shutil.copy(args.project_file, out / "project.yaml")  # spec travels with project

    scenario = load_scenario(args.scenario)
    store = ArtifactStore(out / "artifacts")

    # model config: project.yaml models.{default,roles} + CLI --model override
    from engine.models import resolve_model
    models_spec = spec.get("models", {}) or {}
    models = {
        "default": resolve_model(args.model or models_spec.get("default")),
        "roles": {role: resolve_model(m)
                  for role, m in (models_spec.get("roles") or {}).items()},
    }

    backend = "stub" if args.stub else args.llm
    kwargs = {}
    if backend in ("auto", "claude-code"):
        # cwd=project home: subagent sessions belong to the project workspace,
        # so `npx pixel-agents` started there sees them as characters
        kwargs = {"model": models["default"], "allowed_tools": args.allow_tools, "cwd": out}
    import socket
    import sys

    quiet_tui = sys.stdout.isatty() and not args.verbose
    from engine.llm import ClaudeCodeLLM, LoggingLLM
    llm = LoggingLLM(make_llm(backend, **kwargs), out / "logs", quiet=quiet_tui)

    # --watch: bridge + office viewer, reuse if already running
    ws_port = 8765
    viewer_url = f"http://127.0.0.1:{ws_port + 1}/office.html?ws=ws://127.0.0.1:{ws_port}"
    if args.watch:
        with socket.socket() as s:
            port_busy = s.connect_ex(("127.0.0.1", ws_port)) == 0
        if not port_busy:
            subprocess.Popen(
                [sys.executable, "-m", "engine.ws_bridge", "--log",
                 str(out / "events.jsonl"), "--port", str(ws_port), "--viewer"],
                cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    hints = [
        f"логи:    tail -f {out / 'logs' / 'run.log'}",
        f"вызовы:  ls {out / 'logs' / 'calls'}/",
        f"офис:    {viewer_url}" + ("" if args.watch else
            f"   (поднять: --watch, или .venv/bin/python -m engine.ws_bridge --log {out / 'events.jsonl'} --port {ws_port} --viewer)"),
        f"pixel:   cd {out} && npx pixel-agents",
        f"resume:  та же команда; ручной гейт: --resume approve|reject; автопилот: --yes",
    ]
    print(f"🏭 project {args.project} | home {out} | thread {args.thread} | llm {llm.name}")
    for h in hints:
        print("   " + h)
    print()

    bus = EventBus()
    if quiet_tui:
        from engine.status import StatusDisplay
        status = StatusDisplay(args.project, args.thread, hints)
        bus.subscribe(status.on_event)
    else:
        bus.subscribe(console_sink)
    bus.subscribe(JsonlSink(out / "events.jsonl"))
    bus.subscribe(TextLogSink(out / "logs" / "run.log"))
    # step 3: distributed transport (workers on other machines) — opt-in
    from engine.redis_bus import RedisSink, redis_url
    if redis_url():
        try:
            bus.subscribe(RedisSink(redis_url()))
        except Exception as e:
            print(f"[redis] transport disabled: {e}")

    # stream "what the agent is thinking" from headless sessions into the bus
    inner = llm.inner
    if isinstance(inner, ClaudeCodeLLM):
        from engine.context import current_agent, current_pipeline
        inner.on_progress = lambda text: bus.emit(
            "agent.thinking", project_id=args.project, scenario_id=scenario.name,
            pipeline_id=current_pipeline.get(), agent_id=current_agent.get(),
            text=text[-400:])
    knowledge = None
    if not args.no_knowledge:
        knowledge = KnowledgeService(out, bus, project_id=args.project)
        bus.subscribe(knowledge.on_event)

    builder = GraphBuilder(scenario, store, llm, ROOT / "prompts", bus, args.project,
                           workspace_root=out / "workspace",
                           skip_verify=args.no_verify, models=models)
    conn = sqlite3.connect(out / "checkpoints.sqlite", check_same_thread=False)
    app = builder.build().compile(checkpointer=SqliteSaver(conn))
    config = {"configurable": {"thread_id": args.thread}}

    # --- resume detection: unfinished thread continues by default -------------
    state = app.get_state(config)
    pending_interrupts = [intr for task in state.tasks for intr in task.interrupts]
    pending_interrupt = bool(pending_interrupts)
    in_progress = bool(state.next)

    if args.resume or (pending_interrupt and args.yes):
        decision = args.resume or "approve"
        payload = resume_interrupts(pending_interrupts, decision)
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

    write_status(out, "running", args.thread)
    try:
        result = app.invoke(payload, config)
        # autopilot: keep approving interrupts until the graph completes
        while args.yes and result.get("__interrupt__"):
            interrupts = result["__interrupt__"]
            for intr in interrupts:
                print(f"   [auto-approve] {intr.value.get('pipeline')}: {intr.value.get('reason')}")
            result = app.invoke(resume_interrupts(interrupts, "approve"), config)
    except BaseException as e:
        write_status(out, "failed", args.thread, error=str(e)[-500:])
        raise

    interrupts = result.get("__interrupt__", [])
    if interrupts:
        write_status(out, "waiting_gate", args.thread,
                     gates=[i.value for i in interrupts])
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
        write_status(out, "done", args.thread,
                     approved=sorted(result.get("approved", [])))
        print(f"\nDone. Approved pipelines: {sorted(result.get('approved', []))}")
    print(f"Project home: {out} | events: {out / 'events.jsonl'}")
    print(f"LLM usage: {llm.usage}")


if __name__ == "__main__":
    main()
