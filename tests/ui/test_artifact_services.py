"""Artifact service tests using real and synthetic run directories."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from ui.services import artifacts


def _write_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


def test_discover_runs_reads_real_demos() -> None:
    runs = artifacts.discover_runs()
    paths = set(runs)
    assert artifacts.ROOT / "demos" / "hr_policy" / "run" in paths
    assert artifacts.ROOT / "demos" / "ship_spares" / "run" in paths
    assert all(artifacts.is_run_dir(run) for run in runs)


def test_discover_runs_skips_hidden_workspaces(tmp_path: Path) -> None:
    (tmp_path / "runs" / ".ui_work").mkdir(parents=True)
    (tmp_path / "runs" / "real").mkdir(parents=True)
    assert artifacts.discover_runs(tmp_path) == [tmp_path / "runs" / "real"]


def test_demo_summary_uses_persisted_score_and_status() -> None:
    run_dir = artifacts.ROOT / "demos" / "hr_policy" / "run"
    summary = artifacts.summarize_run(run_dir)
    assert summary["status"] == "completed"
    assert summary["score"] == 0.975
    assert summary["tool_names"] == []
    assert summary["gap_count"] == 0
    assert summary["is_demo"] is True
    assert summary["docs_dir"] == run_dir.parent / "docs"


def test_derive_status_handles_blocked_failed_and_incomplete(tmp_path: Path) -> None:
    events = tmp_path / "events.jsonl"
    events.write_text('{"ts": 0.1, "stage": "start"}\n', encoding="utf-8")
    assert artifacts.derive_status(tmp_path) == "incomplete"

    with events.open("a", encoding="utf-8") as handle:
        handle.write('{"ts": 0.2, "stage": "blocked"}\n')
    assert artifacts.derive_status(tmp_path) == "blocked"

    (tmp_path / "ui_error.txt").write_text("failure", encoding="utf-8")
    assert artifacts.derive_status(tmp_path) == "failed"


def test_artifact_issues_flags_missing_and_malformed_files(tmp_path: Path) -> None:
    events = tmp_path / "events.jsonl"
    events.write_text('{"ts": 0.1, "stage": "done"}\n', encoding="utf-8")
    (tmp_path / "requirements.json").write_text("{bad json", encoding="utf-8")
    issues = artifacts.artifact_issues(tmp_path)
    assert any("invalid requirements.json" in issue for issue in issues)
    assert any("missing agent.json" in issue for issue in issues)
    assert any("missing report.md" in issue for issue in issues)


def test_redaction_never_returns_key_material() -> None:
    value = {
        "config": {"api_key": "secret-value", "model": "mock"},
        "note": "token=abc123 and api_key: xyz",
    }
    cleaned = artifacts.redact(value)
    assert "secret-value" not in json.dumps(cleaned)
    assert "abc123" not in json.dumps(cleaned)
    assert "xyz" not in json.dumps(cleaned)
    assert cleaned["config"]["api_key"] == "***"


def test_overview_metrics_are_derived_only_from_inputs(tmp_path: Path) -> None:
    a = tmp_path / "runs" / "a"
    b = tmp_path / "runs" / "b"
    _write_json(a / "scorecard.json", {"overall": 0.8, "passed": 4, "total": 5})
    (a / "events.jsonl").write_text('{"ts": 1.0, "stage": "done"}\n', encoding="utf-8")
    _write_json(b / "scorecard.json", {"overall": 0.4, "passed": 2, "total": 5})
    (b / "events.jsonl").write_text('{"ts": 2.0, "stage": "blocked"}\n', encoding="utf-8")

    summaries = [artifacts.summarize_run(path, root=tmp_path) for path in (a, b)]
    overview = artifacts.summarize_overview(summaries)
    assert overview["runs"] == 2
    assert overview["statuses"]["completed"] == 1
    assert overview["statuses"]["blocked"] == 1
    assert overview["average_score"] == pytest.approx(0.6)
    assert overview["recent_activity"][0]["stage"] == "blocked"
