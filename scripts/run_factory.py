#!/usr/bin/env python3
"""Unattended entrypoint: brief + document folder -> audited agent artifacts."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from forgeai.config import load_config
from forgeai.orchestrator import run_factory


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the ForgeAI factory end to end")
    parser.add_argument("--brief", required=True, help="Path to the one-paragraph brief")
    parser.add_argument("--docs", required=True, help="Folder of documents")
    parser.add_argument("--out", required=True, help="Run output folder")
    parser.add_argument("--backend", choices=["ollama", "openai_compat", "mock"])
    parser.add_argument("--model")
    parser.add_argument("--answers", help="JSON file mapping question IDs to answers")
    parser.add_argument("--interactive", action="store_true", help="Ask intake questions on the CLI")
    parser.add_argument("--max-iterations", type=int)
    parser.add_argument("--min-eval-cases", type=int)
    parser.add_argument("--budget-tokens", type=int)
    parser.add_argument("--budget-seconds", type=int)
    args = parser.parse_args()

    config = load_config().with_overrides(
        backend=args.backend,
        model=args.model,
        max_iterations=args.max_iterations,
        min_eval_cases=args.min_eval_cases,
        budget_tokens=args.budget_tokens,
        budget_seconds=args.budget_seconds,
    )
    result = run_factory(
        brief_path=args.brief,
        docs_dir=args.docs,
        out_dir=args.out,
        config=config,
        answers_path=args.answers,
        unattended=not args.interactive,
    )
    print(f"Status: {result['status']}")
    print(f"Artifacts: {result['run_dir']}")
    if result["scorecards"]:
        print(f"Final score: {result['final_score']:.3f}")
    return 0 if result["status"] != "blocked" else 2


if __name__ == "__main__":
    raise SystemExit(main())
