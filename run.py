#!/usr/bin/env python3
"""Run a scenario: python3 run.py scenarios/concept_docs.yaml --brief "..." [--stub] [--yes]"""
import argparse
from pathlib import Path

from engine.artifacts import ArtifactStore
from engine.llm import make_llm
from engine.runner import Runner
from engine.scenario import load_scenario

ROOT = Path(__file__).parent


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("scenario", type=Path)
    ap.add_argument("--brief", required=True)
    ap.add_argument("--run-dir", type=Path, default=ROOT / "artifacts" / "default")
    ap.add_argument("--stub", action="store_true", help="offline mode, no API calls")
    ap.add_argument("--yes", action="store_true", help="auto-approve human gates")
    args = ap.parse_args()

    scenario = load_scenario(args.scenario)
    llm = make_llm("stub" if args.stub else "auto")
    store = ArtifactStore(args.run_dir)
    print(f"Scenario '{scenario.name}', order: {' -> '.join(scenario.order)}")
    Runner(scenario, store, llm, ROOT / "prompts", args.brief,
           auto_approve_gates=args.yes).run()
    print(f"LLM usage: {llm.usage}")


if __name__ == "__main__":
    main()
