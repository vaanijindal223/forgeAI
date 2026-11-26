"""Classify each failure into a root-cause category using deterministic signals."""

from __future__ import annotations

from collections import Counter
from typing import Any

from ..llm import LLM, task_prompt
from ..utils.io import prompt_text
from ..utils.refusal import is_refusal_text
from ..utils.text import excerpt, normalize

_CLASSIFY_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["category", "reason"],
    "properties": {
        "category": {
            "enum": [
                "retrieval_miss",
                "missing_context",
                "fact_extraction_failure",
                "incomplete_answer",
                "hallucination",
                "wrong_refusal",
                "refusal_flag_mismatch",
                "citation_failure",
                "parsing_failure",
                "contract_defect",
                "evaluation_defect",
                "tool_defect",
                "prompt_defect",
            ]
        },
        "reason": {"type": "string"},
    },
}

_METADATA_MARKERS = (
    "page 1",
    "version ",
    "effective ",
    "document owner",
    "review cycle",
    "applies to",
    "last reviewed",
    "sample internal policy document",
    "confidential",
)

_LLM_CATEGORIES = {"prompt_defect", "incomplete_answer", "fact_extraction_failure"}


def _metadata_only(facts: list[str]) -> bool:
    text = normalize(" ".join(facts)).lower()
    return sum(1 for marker in _METADATA_MARKERS if marker in text) >= 3


def classify_failure(
    case: dict[str, Any],
    result: dict[str, Any],
    llm: LLM | None = None,
) -> dict[str, str]:
    """Return one root-cause category and the evidence that supports it."""
    deterministic = result.get("deterministic", {})
    expected = case.get("expected", {})
    answer = result.get("answer", {}) or {}
    # Tool observations are citable evidence but are not BM25 retrieval hits.
    retrieved = {rid for rid in result.get("retrieved_ids", []) if not str(rid).startswith("TOOL#")}
    gold = set(case.get("source_chunk_ids", []))
    cited = {str(cid) for cid in answer.get("citations", [])}
    facts = [str(fact) for fact in expected.get("key_facts", [])]
    should_refuse = bool(expected.get("should_refuse"))
    refusal_text = bool(deterministic.get("refusal_text_detected")) or is_refusal_text(
        str(answer.get("answer", ""))
    )

    if deterministic.get("refusal_flag_mismatch") or (refusal_text and answer.get("refusal") is False):
        category = "refusal_flag_mismatch"
        evidence = "answer text is a refusal but refusal=false contradicted the answer"
    elif not should_refuse and answer.get("refusal"):
        category = "wrong_refusal"
        evidence = "agent refused an answerable question; retrieved chunks contained supporting facts"
    elif should_refuse:
        if refusal_text and answer.get("citations") and deterministic.get("citation_valid") is False:
            category = "citation_failure"
            evidence = "refusal was correct but cited evidence was outside the retrieved set"
        else:
            category = "wrong_refusal"
            evidence = "case requires refusal; agent answered or citation/refusal check failed"
    elif facts and _metadata_only(facts):
        category = "evaluation_defect"
        evidence = "expected fact is a metadata header, not a substantive answer"
    elif gold and not gold.issubset(retrieved):
        missing = sorted(gold - retrieved)
        category = "retrieval_miss"
        evidence = f"expected chunks {missing} absent from retrieved {sorted(retrieved)}"
    elif deterministic.get("unsupported_sentences"):
        category = "hallucination"
        evidence = "answer contains sentence(s) unsupported by cited chunks: " + "; ".join(
            deterministic["unsupported_sentences"][:2]
        )
    elif not deterministic.get("format_valid", True):
        category = "parsing_failure"
        evidence = "answer did not satisfy the output contract fields/types"
    elif not deterministic.get("citation_valid", True):
        category = "citation_failure"
        evidence = "answer cited evidence outside the retrieved set or cited nothing"
    elif gold and cited and not (gold & cited) and deterministic.get("fact_coverage", 1.0) < 0.6:
        category = "fact_extraction_failure"
        evidence = (
            f"gold chunks {sorted(gold)} were retrieved but the answer cited other chunks {sorted(cited)} "
            f"and covered only {deterministic.get('fact_coverage')} of the expected facts"
        )
    elif deterministic.get("fact_coverage", 1.0) < 0.3:
        category = "missing_context"
        evidence = f"expected facts are absent from the answer (coverage {deterministic.get('fact_coverage')})"
    elif deterministic.get("fact_coverage", 1.0) < 0.6:
        category = "incomplete_answer"
        evidence = f"answer covers only {deterministic.get('fact_coverage')} of the expected facts"
    else:
        category = "prompt_defect"
        evidence = "answer failed the combined score despite supporting evidence"

    if llm and category in _LLM_CATEGORIES:
        payload = {
            "signals": {
                "category": category,
                "reason": evidence,
                "retrieved": sorted(retrieved),
                "expected_chunks": sorted(gold),
                "cited": sorted(cited),
            }
        }
        user = task_prompt("classify_failure", payload, prompt_text("failure_classifier"))
        verdict = llm.complete(
            "You classify failures from deterministic signals. Return JSON only.",
            user,
            schema=_CLASSIFY_SCHEMA,
            default={"category": category, "reason": evidence},
            purpose="classify_failure",
        )
        candidate = str(verdict.get("category", category))
        if candidate in _CLASSIFY_SCHEMA["properties"]["category"]["enum"]:
            category = candidate
        evidence = str(verdict.get("reason", evidence))

    result_record: dict[str, Any] = {
        "case_id": case["id"],
        "category": category,
        "evidence": excerpt(evidence, 300),
    }
    if answer.get("answer"):
        result_record["question"] = str(case.get("question", ""))
        result_record["answer"] = excerpt(str(answer.get("answer", "")), 300)
    return result_record


def classify_failures(
    cases: list[dict[str, Any]],
    results: list[dict[str, Any]],
    llm: LLM | None = None,
) -> tuple[list[dict[str, str]], dict[str, int]]:
    by_id = {case["id"]: case for case in cases}
    failures = [
        classify_failure(by_id[result["id"]], result, llm)
        for result in results
        if not result["passed"] and result["id"] in by_id
    ]
    return failures, dict(Counter(item["category"] for item in failures))
