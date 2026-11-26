"""Groundability guard: evidence-based support classification and safe scope narrowing."""

from __future__ import annotations

import re
from typing import Any

from ..ingest import BM25Index
from ..llm import LLM, task_prompt
from ..utils.io import prompt_text
from ..utils.text import (
    content_tokens,
    excerpt,
    is_absence_sentence,
    lexical_overlap,
    normalize,
    sentences,
    topic_coverage,
)

_GUARD_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["results"],
    "properties": {
        "results": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["topic", "supported", "reason", "evidence"],
                "properties": {
                    "topic": {"type": "string"},
                    "supported": {"type": "boolean"},
                    "reason": {"type": "string"},
                    "evidence": {"type": "array", "items": {"type": "string"}},
                },
            },
        }
    },
}

_SUPPORT_THRESHOLD = 0.60
_PARTIAL_THRESHOLD = 0.35
_REFUSAL_CONFLICT_THRESHOLD = 0.55


def _key(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", normalize(text).lower())


def _topic_entries(requirements: dict[str, Any]) -> list[dict[str, str]]:
    entries: list[dict[str, str]] = []
    seen: set[str] = set()
    must_answer = requirements.get("must_answer")
    for item in must_answer if isinstance(must_answer, list) else []:
        if isinstance(item, str):
            topic, hint = item, ""
        elif isinstance(item, dict) and isinstance(item.get("topic"), str):
            topic = item["topic"]
            hint = str(item.get("evidence_hint", ""))
        else:
            continue
        topic = normalize(topic)
        if topic and _key(topic) not in seen:
            seen.add(_key(topic))
            entries.append({"topic": topic, "evidence_hint": hint or "intake"})
    if entries:
        return entries
    for field in ("purpose", "brief"):
        value = normalize(str(requirements.get(field, "")))
        if value and _key(value) not in seen:
            seen.add(_key(value))
            entries.append({"topic": value[:300], "evidence_hint": "derived"})
    for item in requirements.get("scope", {}).get("in_scope", []) or []:
        value = normalize(str(item))
        if value and _key(value) not in seen:
            seen.add(_key(value))
            entries.append({"topic": value[:300], "evidence_hint": "derived"})
    return entries


def _topic_preview(topic: str, passage: str) -> str:
    """Show the auditor the sentences nearest the topic, not just the chunk prefix."""
    parts = sentences(passage)
    if not parts:
        return excerpt(passage, 320)
    ranked: list[tuple[float, int]] = []
    for position, part in enumerate(parts):
        score = topic_coverage(topic, part) + 0.05 * lexical_overlap(topic, part)
        if is_absence_sentence(part):
            score -= 0.5
        ranked.append((score, position))
    best_position = max(ranked, key=lambda item: item[0])[1]
    start = max(0, best_position - 2)
    end = min(len(parts), best_position + 3)
    return excerpt(" ".join(parts[start:end]), 320)


def _evidence_for(topic: str, index: BM25Index) -> list[dict[str, Any]]:
    hits = index.search(topic, top_k=5)
    evidence: list[dict[str, Any]] = []
    for hit in hits:
        passage = hit["text"]
        positive_sentences = [
            sentence for sentence in sentences(passage) if not is_absence_sentence(sentence)
        ]
        evidence.append(
            {
                "chunk_id": hit["id"],
                "doc_id": hit["doc_id"],
                "overlap": round(lexical_overlap(topic, passage), 3),
                "coverage": round(topic_coverage(topic, passage), 3),
                "positive_coverage": round(
                    max((topic_coverage(topic, sentence) for sentence in positive_sentences), default=0.0),
                    3,
                ),
                "excerpt": _topic_preview(topic, passage),
            }
        )
    return evidence


def _classify(
    topic: dict[str, Any], verdict: dict[str, Any], allowed: set[str]
) -> tuple[str, bool, list[str], str]:
    best = max((item.get("positive_coverage", 0.0) for item in topic["evidence"]), default=0.0)
    model_supported = bool(verdict.get("supported", False))
    cited = [str(cid) for cid in verdict.get("evidence", []) if str(cid) in allowed]
    reason = normalize(str(verdict.get("reason", "")))

    if best >= _SUPPORT_THRESHOLD or (model_supported and cited and best >= _PARTIAL_THRESHOLD):
        if not cited:
            cited = [item["chunk_id"] for item in topic["evidence"] if item.get("positive_coverage", 0.0) >= _PARTIAL_THRESHOLD][:3]
        return "supported", True, cited, reason or "direct document evidence found"

    if best >= _PARTIAL_THRESHOLD:
        if not cited:
            cited = [item["chunk_id"] for item in topic["evidence"] if item.get("positive_coverage", 0.0) >= _PARTIAL_THRESHOLD][:3]
        return (
            "insufficient_evidence",
            False,
            cited,
            reason or "related chunks exist but they do not cover the requested fact",
        )

    return "unsupported", False, [], reason or "no adequate document evidence"


def assess_groundability(
    requirements: dict[str, Any], index: BM25Index, llm: LLM
) -> dict[str, Any]:
    """Classify every candidate topic as supported, insufficient or unsupported."""
    entries = _topic_entries(requirements)
    topics: list[dict[str, Any]] = []
    for entry in entries:
        topics.append(
            {
                "topic": entry["topic"],
                "evidence_hint": entry["evidence_hint"],
                "evidence": _evidence_for(entry["topic"], index),
            }
        )

    if topics:
        payload = {
            "topics": [
                {
                    "topic": topic["topic"],
                    "evidence": [
                        {key: item.get(key) for key in ("chunk_id", "doc_id", "overlap", "coverage", "positive_coverage", "excerpt")}
                        for item in topic["evidence"]
                    ],
                }
                for topic in topics
            ]
        }
        user = task_prompt("groundability", payload, prompt_text("groundability_guard"))
        verdicts = llm.complete(
            "You are a strict groundability auditor. Return JSON only.",
            user,
            schema=_GUARD_SCHEMA,
            # Fail closed: without an explicit model verdict, a topic is a gap.
            default={
                "results": [
                    {
                        "topic": topic["topic"],
                        "supported": False,
                        "reason": "no groundability verdict",
                        "evidence": [],
                    }
                    for topic in topics
                ]
            },
            purpose="groundability",
        ).get("results", [])
    else:
        verdicts = []

    verdict_by_key: dict[str, dict[str, Any]] = {}
    for verdict in verdicts:
        if isinstance(verdict, dict):
            verdict_by_key.setdefault(_key(str(verdict.get("topic", ""))), verdict)

    supported: list[dict[str, str]] = []
    gaps: list[dict[str, str]] = []
    evidence_log: list[dict[str, Any]] = []
    for topic in topics:
        verdict = verdict_by_key.get(_key(topic["topic"]), {})
        allowed = {item["chunk_id"] for item in topic["evidence"]}
        classification, is_supported, cited, reason = _classify(topic, verdict, allowed)
        reason = excerpt(reason, 220)
        best_positive = max(
            (item.get("positive_coverage", 0.0) for item in topic["evidence"]), default=0.0
        )
        preview_by_id = {item["chunk_id"]: item["excerpt"] for item in topic["evidence"]}
        evidence_previews = [
            {"chunk_id": chunk_id, "excerpt": preview_by_id[chunk_id]}
            for chunk_id in cited
            if chunk_id in preview_by_id
        ]
        if not evidence_previews:
            evidence_previews = [
                {"chunk_id": item["chunk_id"], "excerpt": item["excerpt"]}
                for item in topic["evidence"][:2]
            ]
        candidate_text = " ".join(item["excerpt"] for item in topic["evidence"][:3])
        missing_aspects = sorted(content_tokens(topic["topic"]) - content_tokens(candidate_text))
        lowered_reason = reason.lower()
        if not is_supported and (
            "ambiguous" in lowered_reason or "unclear" in lowered_reason or "clarif" in lowered_reason
        ):
            coverage_status = "ambiguous"
        elif is_supported:
            coverage_status = "fully_supported"
        elif classification == "insufficient_evidence":
            coverage_status = "partially_supported"
        else:
            coverage_status = "unsupported"
        evidence_log.append(
            {
                "topic": topic["topic"],
                "classification": classification,
                "coverage_status": coverage_status,
                "supported": is_supported,
                "reason": reason,
                "chunk_ids": cited,
                "evidence_source": f"document:{','.join(cited)}" if cited else "none",
                "evidence_previews": evidence_previews,
                "unsupported_aspects": [] if is_supported else missing_aspects,
                "best_overlap": max((item["overlap"] for item in topic["evidence"]), default=0.0),
                "best_coverage": max((item.get("coverage", 0.0) for item in topic["evidence"]), default=0.0),
                "best_positive_coverage": best_positive,
                "required_by": topic["evidence_hint"] if topic["evidence_hint"] in {"brief", "intake"} else "derived",
                "evidence_hint": topic["evidence_hint"],
                "blocking": False,
            }
        )
        if is_supported:
            supported.append({"topic": topic["topic"], "evidence_hint": ", ".join(cited)})
        else:
            gaps.append(
                {
                    "topic": topic["topic"],
                    "reason": reason,
                    "classification": classification,
                    "coverage_status": coverage_status,
                    "chunk_ids": cited,
                    "unsupported_aspects": missing_aspects,
                }
            )

    refusal_checks: list[dict[str, Any]] = []
    must_refuse = requirements.get("must_refuse")
    for item in must_refuse if isinstance(must_refuse, list) else []:
        topic = normalize(str(item.get("topic", "")) if isinstance(item, dict) else item)
        if not topic:
            continue
        evidence = _evidence_for(topic, index)
        best = max((entry["overlap"] for entry in evidence), default=0.0)
        refusal_checks.append(
            {
                "topic": topic,
                "best_overlap": best,
                "appears_supported": best >= _REFUSAL_CONFLICT_THRESHOLD,
                "chunk_ids": [entry["chunk_id"] for entry in evidence[:3]],
            }
        )

    updated = dict(requirements)
    updated["must_answer"] = supported
    updated["must_refuse"] = list(must_refuse) if isinstance(must_refuse, list) else []
    for gap in gaps:
        if gap["classification"] == "unsupported":
            updated["must_refuse"].append(
                {"topic": gap["topic"], "reason": f"groundability gap: {gap['reason']}"}
            )

    core_keys = {_key(topic["topic"]) for topic in topics if topic["evidence_hint"] == "brief"}
    blocked_core = any(
        gap["classification"] == "unsupported" and _key(gap["topic"]) in core_keys for gap in gaps
    )
    refusal_conflicts = [item for item in refusal_checks if item["appears_supported"]]
    if not topics:
        status = "blocked"
        gaps.insert(
            0,
            {
                "topic": "no topics",
                "reason": "no topic could be derived for groundability review",
                "classification": "unsupported",
                "coverage_status": "unsupported",
                "chunk_ids": [],
                "unsupported_aspects": [],
            },
        )
    elif blocked_core or (gaps and not supported):
        status = "blocked"
    elif gaps or refusal_conflicts:
        status = "partial"
    else:
        status = "ok"

    summary = {
        "examined": len(topics),
        "supported": len(supported),
        "insufficient_evidence": sum(1 for gap in gaps if gap["classification"] == "insufficient_evidence"),
        "unsupported": sum(1 for gap in gaps if gap["classification"] == "unsupported"),
        "ambiguous": sum(1 for record in evidence_log if record["coverage_status"] == "ambiguous"),
        "refusal_conflicts": len(refusal_conflicts),
    }
    for record in evidence_log:
        record["blocking"] = status == "blocked" and not record["supported"] and (
            record["required_by"] == "brief" or summary["supported"] == 0
        )
    if status == "blocked":
        named_gaps = [gap["topic"] for gap in gaps if gap["topic"] != "no topics"]
        if named_gaps:
            blocking_reason = (
                f"blocked: {len(named_gaps)} topic gap(s): " + ", ".join(named_gaps[:4])
            )
        else:
            blocking_reason = "blocked: no topic could be derived for groundability review"
    else:
        blocking_reason = ""

    updated["groundability"] = {
        "status": status,
        "blocking_reason": blocking_reason,
        "gaps": gaps,
        "evidence": evidence_log,
        "topics": evidence_log,
        "refusal_checks": refusal_checks,
        "summary": summary,
        "diagnostics": {
            "fully_supported": [record["topic"] for record in evidence_log if record["coverage_status"] == "fully_supported"],
            "partially_supported": [record["topic"] for record in evidence_log if record["coverage_status"] == "partially_supported"],
            "unsupported": [record["topic"] for record in evidence_log if record["coverage_status"] == "unsupported"],
            "ambiguous": [record["topic"] for record in evidence_log if record["coverage_status"] == "ambiguous"],
            "not_required_by_brief": [record["topic"] for record in evidence_log if record["required_by"] != "brief"],
            "blocking": [record["topic"] for record in evidence_log if record["blocking"]],
        },
    }
    return updated
