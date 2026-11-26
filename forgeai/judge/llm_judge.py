"""Blind, order-swapped LLM semantic scoring to complement deterministic checks."""

from __future__ import annotations

from typing import Any

from ..llm import LLM, task_prompt
from ..utils.ids import short_hash
from ..utils.io import prompt_text
from ..utils.text import excerpt

_LLM_SCORE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["score", "reason"],
    "properties": {
        "score": {"type": "number", "minimum": 0, "maximum": 1},
        "reason": {"type": "string"},
    },
}

_PRESENTATIONS = ("reference_first", "answer_first")


def _score_one(
    case: dict[str, Any],
    answer: dict[str, Any],
    deterministic: dict[str, Any],
    llm: LLM,
    presentation: str,
) -> tuple[float, str]:
    """Score one presentation order with blinded IDs and no deterministic verdict."""
    reference = {
        "kind": "reference_facts",
        "question": case.get("question", ""),
        "expected": case.get("expected", {}),
    }
    candidate = {
        "kind": "candidate_answer",
        "answer": excerpt(str(answer.get("answer", "")), 700),
        "refusal": bool(answer.get("refusal", False)),
    }
    presented = [reference, candidate] if presentation == "reference_first" else [candidate, reference]
    payload = {
        "anonymous_case_id": f"CASE-{short_hash(case.get('id', ''), 6)}",
        "presentation": presentation,
        "items": presented,
    }
    user = task_prompt("judge", payload, prompt_text("judge_rubric"))
    result = llm.complete(
        "You are a blind QA judge. Return JSON only.",
        user,
        schema=_LLM_SCORE_SCHEMA,
        default={
            "score": deterministic.get("score", 0.0),
            "reason": "LLM judge backend unavailable; deterministic score used",
            "backend_fallback": True,
        },
        purpose="judge",
    )
    raw_score = result.get("score")
    score = float(raw_score) if isinstance(raw_score, (int, float)) else float(deterministic.get("score", 0.0))
    reason = str(result.get("reason", "") or "score normalised")
    fallback = bool(result.get("backend_fallback")) or "backend unavailable" in reason.lower()
    return round(score, 3), reason, fallback


def semantic_score(
    case: dict[str, Any],
    answer: dict[str, Any],
    deterministic: dict[str, Any],
    llm: LLM,
    position: int,
) -> dict[str, Any]:
    """Score both presentation orders and average them to control position bias.

    ``position`` is retained for compatibility with existing callers.  A single
    alternating order is no longer enough: the same case is scored in both
    orders so an order gap can be measured and reported.
    """
    scored: list[tuple[float, str, bool]] = []
    for presentation in _PRESENTATIONS:
        scored.append(_score_one(case, answer, deterministic, llm, presentation))

    scores = [score for score, _, _ in scored]
    averaged = round(sum(scores) / len(scores), 3)
    reasons = list(dict.fromkeys(reason for _, reason, _ in scored if reason))
    return {
        "score": averaged,
        "reason": " | ".join(reasons) if reasons else "both presentation orders averaged",
        "presentation": "both_orders",
        "presentations": list(_PRESENTATIONS),
        "scores_by_presentation": {
            presentation: score
            for presentation, (score, _, _) in zip(_PRESENTATIONS, scored)
        },
        "order_gap": round(abs(scores[0] - scores[1]), 3),
        "backend_fallback": any(fallback for _, _, fallback in scored),
        "anonymous_case_id": f"CASE-{short_hash(case.get('id', ''), 6)}",
        "alternating_position": position,
    }
