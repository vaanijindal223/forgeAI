#!/usr/bin/env python3
"""Verify that a factory run contains every required, schema-valid artifact."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from jsonschema import ValidationError, validate

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from forgeai.utils.io import read_json

SCHEMAS = Path(__file__).resolve().parents[1] / "schemas"


def _validate_file(path: Path, schema_name: str, errors: list[str]) -> dict | None:
    if not path.exists():
        errors.append(f"missing {path.name}")
        return None
    try:
        value = read_json(path)
        validate(instance=value, schema=read_json(SCHEMAS / schema_name))
        return value
    except (ValidationError, ValueError, OSError) as exc:
        errors.append(f"invalid {path.name}: {str(exc)[:200]}")
        return None


def verify(run_dir: Path) -> list[str]:
    errors: list[str] = []
    report_path = run_dir / "report.md"
    if not report_path.exists():
        errors.append("missing report.md")
        report = ""
    else:
        report = report_path.read_text(encoding="utf-8")
    blocked = "Status: **blocked" in report

    requirements = _validate_file(run_dir / "requirements.json", "requirements.schema.json", errors)
    if (SCHEMAS / "budget.schema.json").exists():
        _validate_file(run_dir / "budget.json", "budget.schema.json", errors)
    elif not (run_dir / "budget.json").exists():
        errors.append("missing budget.json")
    if requirements is not None and len(requirements.get("clarifications", [])) > 5:
        errors.append("more than five clarifying questions")

    if blocked:
        if "Groundability" not in report or "Gaps:" not in report:
            errors.append("blocked report is missing groundability detail")
        return errors

    for name in ("scorecard.json", "iterations.jsonl"):
        if not (run_dir / name).exists():
            errors.append(f"missing {name}")

    agent = _validate_file(run_dir / "agent.json", "agent.schema.json", errors)
    eval_set = _validate_file(run_dir / "eval_set.json", "evalset.schema.json", errors)
    _validate_file(run_dir / "scorecard.json", "scorecard.schema.json", errors)

    if eval_set is not None:
        cases = eval_set.get("cases", [])
        if len(cases) < 20:
            errors.append(f"only {len(cases)} eval cases")
        categories = {case["category"] for case in cases}
        if categories != {"answerable", "refusal", "edge"}:
            errors.append(f"eval categories incomplete: {categories}")

    cases_path = run_dir / "eval_cases.jsonl"
    if cases_path.exists():
        rows = [json.loads(line) for line in cases_path.read_text(encoding="utf-8").splitlines() if line.strip()]
        if eval_set is not None and len(rows) != len(eval_set.get("cases", [])):
            errors.append("eval_cases.jsonl count differs from eval_set.json")
    else:
        errors.append("missing eval_cases.jsonl")

    if agent is not None:
        if not all(t.get("rationale") for t in agent.get("tools", [])):
            errors.append("tool without rationale")
        if not all(t.get("reason") for t in agent.get("rejected_tools", [])):
            errors.append("rejected tool without reason")

    if (run_dir / "iterations.jsonl").exists():
        try:
            records = [
                json.loads(line)
                for line in (run_dir / "iterations.jsonl").read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            if len(records) > 3 * 6:
                errors.append("iteration log too long (more than 3 iterations x 6 patch ops)")
        except json.JSONDecodeError as exc:
            errors.append(f"invalid iterations.jsonl: {exc}")

    for marker in ("Scorecard per iteration", "What still fails", "Judge bias controls", "Limitations"):
        if marker not in report:
            errors.append(f"report is missing section: {marker}")
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify ForgeAI run artifacts")
    parser.add_argument("--run", required=True)
    args = parser.parse_args()
    errors = verify(Path(args.run))
    if errors:
        for error in errors:
            print(f"FAIL: {error}")
        return 1
    print("PASS: all required artifacts present and valid")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
