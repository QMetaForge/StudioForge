#!/usr/bin/env python3
"""Studio control plane, step 1: multi-project CLI.

  studio add <project.yaml>        зарегистрировать проект
  studio list                      все проекты + живые статусы
  studio run <name> [--yes] [--llm X] [--model Y]
  studio gates                     кто ждёт человеческого решения
  studio approve <name> / reject <name>
  studio status <name>             подробности + хвост лога
  studio stop <name>               остановить воркер

1 воркер-процесс run_graph = 1 проект. Реестр: ~/.studio/registry.json.
Статус берётся из <home>/status.json, который пишет сам воркер.
"""
from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import yaml

ROOT = Path(__file__).parent
_venv_python = ROOT / ".venv" / "bin" / "python"
PYTHON = str(_venv_python) if _venv_python.exists() else sys.executable
STUDIO_HOME = Path(os.environ.get("STUDIO_HOME", Path.home() / ".studio"))
REGISTRY = STUDIO_HOME / "registry.json"


def load_registry() -> dict:
    if REGISTRY.exists():
        return json.loads(REGISTRY.read_text())
    return {"projects": {}}


def save_registry(reg: dict) -> None:
    STUDIO_HOME.mkdir(parents=True, exist_ok=True)
    REGISTRY.write_text(json.dumps(reg, ensure_ascii=False, indent=2))


def pid_alive(pid: "int | None") -> bool:
    if not pid:
        return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def read_state(home: Path) -> dict:
    """Derived project state: worker's status.json + liveness of its pid."""
    sf = home / "status.json"
    if not sf.exists():
        return {"state": "new"}
    st = json.loads(sf.read_text())
    if st.get("state") == "running" and not pid_alive(st.get("pid")):
        st["state"] = "crashed"        # stale status: worker died mid-run
    return st


def project(reg: dict, name: str) -> dict:
    p = reg["projects"].get(name)
    if not p:
        sys.exit(f"неизвестный проект '{name}'; studio list")
    return p


# --- commands -----------------------------------------------------------------

def cmd_add(args) -> None:
    spec_path = Path(args.spec).resolve()
    spec = yaml.safe_load(spec_path.read_text())
    name = spec["project"]
    home = Path(str(spec.get("output", Path.home() / "StudioProjects" / name))).expanduser()
    reg = load_registry()
    reg["projects"][name] = {
        "spec": str(spec_path),
        "scenario": spec.get("scenario", "product_studio"),
        "home": str(home),
        "thread": "main",
        "added_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    save_registry(reg)
    print(f"✚ {name} -> {home} (scenario: {reg['projects'][name]['scenario']})")


STATE_GLYPH = {"new": "○", "running": "◐", "waiting_gate": "◑",
               "done": "●", "failed": "✕", "crashed": "✕"}


def cmd_list(_args) -> None:
    reg = load_registry()
    if not reg["projects"]:
        print("проектов нет; studio add <project.yaml>")
        return
    for name, p in reg["projects"].items():
        st = read_state(Path(p["home"]))
        glyph = STATE_GLYPH.get(st.get("state", "?"), "?")
        extra = ""
        if st.get("state") == "waiting_gate":
            gates = st.get("gates", [])
            extra = " — ждёт: " + ", ".join(g.get("pipeline", "?") for g in gates)
        if st.get("state") == "done":
            extra = f" — approved: {len(st.get('approved', []))} pipelines"
        print(f" {glyph} {name:<20} {st.get('state', '?'):<13} {p['home']}{extra}")


def spawn_worker(p: dict, extra_args: "list[str]", scenario: "str | None" = None,
                 thread: "str | None" = None) -> None:
    home = Path(p["home"])
    (home / "logs").mkdir(parents=True, exist_ok=True)
    log = (home / "logs" / "worker.log").open("a")
    cmd = [PYTHON, str(ROOT / "run_graph.py"),
           str(ROOT / "scenarios" / f"{scenario or p['scenario']}.yaml"),
           "--project-file", p["spec"], "--thread", thread or p["thread"], *extra_args]
    proc = subprocess.Popen(cmd, cwd=ROOT, stdout=log, stderr=log,
                            start_new_session=True)
    print(f"▶ worker pid {proc.pid} | лог: {home / 'logs' / 'worker.log'}")


def cmd_run(args) -> None:
    reg = load_registry()
    p = project(reg, args.name)
    st = read_state(Path(p["home"]))
    if st.get("state") == "running":
        sys.exit(f"{args.name} уже выполняется (pid {st.get('pid')})")
    # запомнить опции прогона: approve/reject переиспользуют их же,
    # чтобы resume не переключил проект на другой backend/модель
    p["run_opts"] = {"llm": args.llm, "model": args.model, "yes": bool(args.yes)}
    save_registry(reg)
    spawn_worker(p, _opts_to_args(p["run_opts"]))


def _opts_to_args(opts: dict) -> "list[str]":
    extra = []
    if opts.get("yes"):
        extra.append("--yes")
    if opts.get("llm"):
        extra += ["--llm", opts["llm"]]
    if opts.get("model"):
        extra += ["--model", opts["model"]]
    return extra


def cmd_gates(_args) -> None:
    reg = load_registry()
    found = False
    for name, p in reg["projects"].items():
        st = read_state(Path(p["home"]))
        if st.get("state") != "waiting_gate":
            continue
        found = True
        for g in st.get("gates", []):
            print(f" ◑ {name}: {g.get('pipeline')} — {g.get('reason')}")
            if g.get("notes"):
                print(f"      {str(g['notes'])[:200]}")
        print(f"      → studio approve {name}  |  studio reject {name}")
    if not found:
        print("никто не ждёт решений")


def _resume(args, decision: str) -> None:
    reg = load_registry()
    p = project(reg, args.name)
    opts = dict(p.get("run_opts", {}))
    if getattr(args, "yes", False):
        opts["yes"] = True
    spawn_worker(p, ["--resume", decision] + _opts_to_args(opts))


def cmd_approve(args) -> None: _resume(args, "approve")
def cmd_reject(args) -> None: _resume(args, "reject")


def cmd_status(args) -> None:
    reg = load_registry()
    p = project(reg, args.name)
    home = Path(p["home"])
    print(json.dumps(read_state(home), ensure_ascii=False, indent=2))
    log = home / "logs" / "run.log"
    if log.exists():
        print("--- run.log (хвост):")
        print("\n".join(log.read_text().splitlines()[-10:]))


def cmd_stop(args) -> None:
    reg = load_registry()
    p = project(reg, args.name)
    st = read_state(Path(p["home"]))
    pid = st.get("pid")
    if st.get("state") == "running" and pid:
        os.killpg(os.getpgid(pid), signal.SIGTERM)
        print(f"⏹ SIGTERM группе процесса {pid} (checkpoint цел, resume продолжит)")
    else:
        print("воркер не запущен")


def main() -> None:
    ap = argparse.ArgumentParser(prog="studio")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("add"); a.add_argument("spec"); a.set_defaults(fn=cmd_add)
    a = sub.add_parser("list"); a.set_defaults(fn=cmd_list)
    a = sub.add_parser("run"); a.add_argument("name")
    a.add_argument("--yes", action="store_true"); a.add_argument("--llm"); a.add_argument("--model")
    a.set_defaults(fn=cmd_run)
    a = sub.add_parser("gates"); a.set_defaults(fn=cmd_gates)
    a = sub.add_parser("approve"); a.add_argument("name")
    a.add_argument("--yes", action="store_true"); a.set_defaults(fn=cmd_approve)
    a = sub.add_parser("reject"); a.add_argument("name"); a.set_defaults(fn=cmd_reject)
    a = sub.add_parser("status"); a.add_argument("name"); a.set_defaults(fn=cmd_status)
    a = sub.add_parser("stop"); a.add_argument("name"); a.set_defaults(fn=cmd_stop)
    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
