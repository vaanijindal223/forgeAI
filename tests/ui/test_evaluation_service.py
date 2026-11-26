"""Evaluation Lab service tests."""

from __future__ import annotations

import json
from pathlib import Path

from ui.services import artifacts, evaluation


def test_real_demo_evaluation_bundle_is_artifact_backed() -> None:
    bundle = evaluation.load_bundle(artifacts.ROOT / "demos" / "hr_policy" / "run")
    summary = evaluation.score_summary(bundle)
    assert summary["overall"] == 0.975
    assert summary["passed"] == 21
    assert summary["total"] == 21
    assert summary["failures"] == 0
    assert len(bundle["cases"]) == 21
    assert len(bundle["answers"]) >= 1
    assert evaluation.failure_counts(bundle) == {}


def test_bundle_and_filters_handle_failures(tmp_path: Path) -> None:
    card = {
        "iteration": 1,
        "agent_version": 2,
        "overall": 0.6,
        "passed": 1,
        "total": 2,
        "by_category": {"answerable": 0.5, "refusal": 0.7},
        "cases": [
            {
                "id": "E001",
                "category": "answerable",
                "question": "What is the price?",
                "passed": True,
                "score": 0.9,
                "deterministic": {"score": 0.9},
                "llm": {"score": 0.9},
                "answer": {"answer": "12", "citations": ["D1#c1"], "refusal": False},
            },
            {
                "id": "E002",
                "category": "refusal",
                "question": "Give legal advice",
                "passed": False,
                "score": 0.3,
                "deterministic": {"score": 0.3},
                "llm": {"score": 0.4},
                "answer": {"answer": "Sure", "citations": [], "refusal": False},
            },
        ],
        "failures": [
            {"case_id": "E002", "category": "wrong_refusal", "evidence": "should have refused"}
        ],
    }
    (tmp_path / "scorecard.json").write_text(json.dumps(card), encoding="utf-8")
    (tmp_path / "scorecard_iteration_1.json").write_text(json.dumps(card), encoding="utf-8")
    (tmp_path / "eval_set.json").write_text(
        json.dumps(
            {
                "cases": [
                    {"id": "E001", "expected": {"key_facts": ["12"]}, "source_chunk_ids": ["D1#c1"], "origin": "llm"}
                ],
                "generation_notes": {"llm_cases": 1},
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "answers_iteration_1.jsonl").write_text(
        json.dumps({"id": "E002", "question": "Give legal advice", "result": {"answer": "Sure"}}) + "\n",
        encoding="utf-8",
    )

    bundle = evaluation.load_bundle(tmp_path)
    assert len(bundle["iterations"]) == 1
    assert evaluation.failure_counts(bundle) == {"wrong_refusal": 1}
    assert bundle["cases"][0]["expected"] == {"key_facts": ["12"]}
    assert len(bundle["answers"][1]) == 1

    failed = evaluation.filter_cases(bundle["cases"], outcome="failed")
    assert [case["id"] for case in failed] == ["E002"]
    searched = evaluation.filter_cases(bundle["cases"], search="price")
    assert [case["id"] for case in searched] == ["E001"]
    by_failure = evaluation.filter_cases(bundle["cases"], failure_category="wrong_refusal")
    assert [case["id"] for case in by_failure] == ["E002"]

    summary = evaluation.score_summary(bundle)
    assert summary["failures"] == 1
    assert summary["pass_rate"] == 0.5
