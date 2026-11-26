"""Combine deterministic and semantic scores into a case result."""

from __future__ import annotations

from typing import Any

from ..llm import LLM
from .deterministic import check_case
from .llm_judge import semantic_score

PASS_THRESHOLD = 0.70
DETERMINISTIC_WEIGHT = 0.75
SEMANTIC_WEIGHT = 0.25
HARD_FAIL_CAP = 0.45


def score_case(
    case: dict[str, Any],
    answer: dict[str, Any],
    chunks_by_id: dict[str, dict[str, Any]],
    llm: LLM,
    position: int,
) -> dict[str, Any]:
    deterministic = check_case(case, answer, chunks_by_id)
    semantic = semantic_score(case, answer, deterministic, llm, position)
    combined_raw = DETERMINISTIC_WEIGHT * deterministic["score"] + SEMANTIC_WEIGHT * semantic["score"]
    hard_fail_cap = HARD_FAIL_CAP if deterministic["hard_fail"] else 1.0
    combined = min(combined_raw, hard_fail_cap)
    passed = not deterministic["hard_fail"] and combined >= PASS_THRESHOLD
    return {
        "id": case["id"],
        "category": case["category"],
        "question": case["question"],
        "passed": passed,
        "score": round(combined, 3),
        "score_components": {
            "deterministic_weight": DETERMINISTIC_WEIGHT,
            "semantic_weight": SEMANTIC_WEIGHT,
            "deterministic_score": deterministic["score"],
            "semantic_score": semantic["score"],
            "combined_raw": round(combined_raw, 3),
            "hard_fail_cap": hard_fail_cap,
            "final_score": round(combined, 3),
            "pass_threshold": PASS_THRESHOLD,
        },
        "deterministic": deterministic,
        "llm": semantic,
        "answer": {
            "answer": answer.get("answer", ""),
            "citations": answer.get("citations", []),
            "refusal": answer.get("refusal", False),
        },
        "retrieved_ids": answer.get("retrieved_ids", []),
    }


def score_eval_set(
    cases: list[dict[str, Any]],
    answers: list[dict[str, Any]],
    chunks_by_id: dict[str, dict[str, Any]],
    llm: LLM,
) -> list[dict[str, Any]]:
    answer_by_id = {item["id"]: item["result"] for item in answers}
    results: list[dict[str, Any]] = []
    for position, case in enumerate(cases):
        if case["id"] in answer_by_id:
            results.append(score_case(case, answer_by_id[case["id"]], chunks_by_id, llm, position))
            continue
        # A missing answer is a hard failure, never an omitted case.
        missing_answer = {"answer": "", "citations": [], "refusal": False, "retrieved_ids": []}
        deterministic = check_case(case, missing_answer, chunks_by_id)
        results.append({
            "id": case["id"],
            "category": case["category"],
            "question": case["question"],
            "passed": False,
            "score": 0.0,
            "deterministic": deterministic,
            "llm": {
                "score": 0.0,
                "reason": "missing answer",
                "presentation": "n/a",
                "presentations": [],
                "scores_by_presentation": {},
                "order_gap": 0.0,
                "anonymous_case_id": case["id"],
            },
            "score_components": {
                "deterministic_weight": DETERMINISTIC_WEIGHT,
                "semantic_weight": SEMANTIC_WEIGHT,
                "deterministic_score": 0.0,
                "semantic_score": 0.0,
                "combined_raw": 0.0,
                "hard_fail_cap": HARD_FAIL_CAP,
                "final_score": 0.0,
                "pass_threshold": PASS_THRESHOLD,
            },
            "answer": {"answer": "", "citations": [], "refusal": False},
            "retrieved_ids": [],
        })
    return results
