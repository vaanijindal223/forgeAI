"""Evaluation views built from real scorecards, cases, answers and iterations."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .artifacts import read_json, read_jsonl


def load_bundle(run_dir: Path | str) -> dict[str, Any]:
    """Load every persisted evaluation artifact for one run."""
    path = Path(run_dir)
    iterations = read_iterations(path)
    final_card = read_json(path / "scorecard.json")
    if isinstance(final_card, dict) and not any(
        card.get("iteration") == final_card.get("iteration") for card in iterations
    ):
        iterations.append(final_card)

    eval_set = read_json(path / "eval_set.json")
    expected_by_id: dict[str, dict[str, Any]] = {}
    if isinstance(eval_set, dict):
        for case in eval_set.get("cases", []):
            if isinstance(case, dict) and case.get("id"):
                expected_by_id[str(case["id"])] = case

    final_cases: list[dict[str, Any]] = []
    if isinstance(final_card, dict):
        final_cases = [case for case in final_card.get("cases", []) if isinstance(case, dict)]

    cases: list[dict[str, Any]] = []
    for case in final_cases:
        case_id = str(case.get("id", ""))
        expected = expected_by_id.get(case_id, {})
        failure = next(
            (
                item
                for item in (final_card.get("failures", []) if isinstance(final_card, dict) else [])
                if isinstance(item, dict) and str(item.get("case_id")) == case_id
            ),
            {},
        )
        cases.append(
            {
                "id": case_id,
                "category": str(case.get("category", "")),
                "question": str(case.get("question", "")),
                "passed": bool(case.get("passed")),
                "score": case.get("score"),
                "answer": case.get("answer", {}),
                "deterministic": case.get("deterministic", {}),
                "llm": case.get("llm", {}),
                "retrieved_ids": case.get("retrieved_ids", []),
                "expected": expected.get("expected", {}),
                "source_chunk_ids": expected.get("source_chunk_ids", []),
                "origin": expected.get("origin", ""),
                "failure_category": str(failure.get("category", "")),
                "failure_evidence": str(failure.get("evidence", "")),
            }
        )

    answers: dict[int, list[dict[str, Any]]] = {}
    for artifact in sorted(path.glob("answers_iteration_*.jsonl")):
        match = artifact.stem.rsplit("_", 1)[-1]
        if match.isdigit():
            answers[int(match)] = read_jsonl(artifact)

    patches = read_jsonl(path / "iterations.jsonl")
    categories = final_card.get("by_category", {}) if isinstance(final_card, dict) else {}
    failures = [
        item for item in (final_card.get("failures", []) if isinstance(final_card, dict) else [])
        if isinstance(item, dict)
    ]
    budget = read_json(path / "budget.json") or {}
    disagreements = 0
    for case in cases:
        deterministic = case.get("deterministic") or {}
        llm = case.get("llm") or {}
        det_score, llm_score = deterministic.get("score"), llm.get("score")
        if isinstance(det_score, (int, float)) and isinstance(llm_score, (int, float)):
            if abs(float(det_score) - float(llm_score)) > 0.25:
                disagreements += 1

    return {
        "path": path,
        "final": final_card if isinstance(final_card, dict) else {},
        "iterations": iterations,
        "cases": cases,
        "answers": answers,
        "patches": patches,
        "failures": failures,
        "categories": categories if isinstance(categories, dict) else {},
        "budget": budget,
        "generation_notes": eval_set.get("generation_notes", {}) if isinstance(eval_set, dict) else {},
        "disagreements": disagreements,
    }


def read_iterations(path: Path | str) -> list[dict[str, Any]]:
    """Return scorecards written for individual iterations."""
    path = Path(path)
    cards: list[tuple[int, dict[str, Any]]] = []
    for artifact in path.glob("scorecard_iteration_*.json"):
        card = read_json(artifact)
        if not isinstance(card, dict):
            continue
        iteration = card.get("iteration", 0)
        if not isinstance(iteration, int):
            continue
        cards.append((iteration, card))
    cards.sort(key=lambda item: item[0])
    return [card for _, card in cards]


def failure_counts(bundle: dict[str, Any]) -> dict[str, int]:
    """Count failure categories from the final scorecard only."""
    counts: dict[str, int] = {}
    for failure in bundle.get("failures", []):
        category = str(failure.get("category", "uncategorized"))
        counts[category] = counts.get(category, 0) + 1
    return dict(sorted(counts.items()))


def filter_cases(
    cases: list[dict[str, Any]],
    *,
    categories: list[str] | None = None,
    outcome: str = "all",
    failure_category: str = "all",
    search: str = "",
) -> list[dict[str, Any]]:
    """Apply the Evaluation Lab filters without mutating source data."""
    selected = set(categories or [])
    needle = search.strip().lower()
    rows: list[dict[str, Any]] = []
    for case in cases:
        if selected and case.get("category") not in selected:
            continue
        if outcome == "passed" and not case.get("passed"):
            continue
        if outcome == "failed" and case.get("passed"):
            continue
        if failure_category != "all" and case.get("failure_category") != failure_category:
            continue
        if needle and needle not in " ".join(
            str(case.get(field, "")) for field in ("id", "question")
        ).lower():
            continue
        rows.append(case)
    return rows


def score_summary(bundle: dict[str, Any]) -> dict[str, Any]:
    """Honest headline metrics from the final scorecard."""
    final = bundle.get("final") or {}
    cases = bundle.get("cases", [])
    passed = sum(1 for case in cases if case.get("passed"))
    total = len(cases)
    return {
        "overall": final.get("overall"),
        "passed": final.get("passed", passed),
        "total": final.get("total", total),
        "pass_rate": passed / total if total else None,
        "iterations": len(bundle.get("iterations", [])),
        "failures": len(bundle.get("failures", [])),
        "accepted_patches": sum(1 for patch in bundle.get("patches", []) if patch.get("accepted") is True),
        "rejected_patches": sum(1 for patch in bundle.get("patches", []) if patch.get("accepted") is False),
    }
