"""End-to-end factory test with the deterministic backend."""

from __future__ import annotations

import json
from pathlib import Path

from forgeai.orchestrator import run_factory

ROOT = Path(__file__).resolve().parents[1]


def test_full_factory_run_writes_all_artifacts(tmp_path, config):
    result = run_factory(
        ROOT / "demos" / "hr_policy" / "brief.txt",
        ROOT / "demos" / "hr_policy" / "docs",
        tmp_path / "run",
        config=config,
    )
    run_dir = Path(result["run_dir"])
    assert result["status"] == "completed"
    for name in (
        "requirements.json", "agent.json", "eval_set.json", "eval_cases.jsonl",
        "scorecard.json", "iterations.jsonl", "report.md", "budget.json",
    ):
        assert (run_dir / name).exists(), name

    requirements = json.loads((run_dir / "requirements.json").read_text(encoding="utf-8"))
    agent = json.loads((run_dir / "agent.json").read_text(encoding="utf-8"))
    evals = json.loads((run_dir / "eval_set.json").read_text(encoding="utf-8"))
    assert len(requirements["clarifications"]) <= 5
    assert agent["tools"] == []
    assert len(evals["cases"]) >= 20
    assert {case["category"] for case in evals["cases"]} == {"answerable", "refusal", "edge"}
    assert len(result["scorecards"]) <= config.max_iterations + 1
    assert "What still fails" in (run_dir / "report.md").read_text(encoding="utf-8")
