"""Deterministic checks that dominate the judge's final decision."""

from __future__ import annotations

from typing import Any

from ..utils.refusal import is_absence_evidence, is_documented_absence_answer, is_refusal_text
from ..utils.text import lexical_overlap, normalize, sentences, topic_coverage


def _format_valid(answer: dict[str, Any]) -> bool:
    return (
        isinstance(answer.get("answer"), str)
        and isinstance(answer.get("citations"), list)
        and isinstance(answer.get("refusal"), bool)
    )


def check_case(
    case: dict[str, Any],
    answer: dict[str, Any],
    chunks_by_id: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Compute hard checks and a deterministic score for one case."""
    expected = case.get("expected", {})
    should_refuse = bool(expected.get("should_refuse", False))
    format_valid = _format_valid(answer)
    answer_text = str(answer.get("answer", ""))
    citations = list(answer.get("citations", []))
    retrieved = set(answer.get("retrieved_ids", []))
    tool_evidence = answer.get("tool_evidence", {}) or {}
    citation_valid = bool(citations) and all(cid in retrieved for cid in citations)

    facts = [str(fact) for fact in expected.get("key_facts", [])]
    # An expected fact is a passage from the source document, while model answers
    # paraphrase it.  Symmetric F1 penalises the correct paraphrase for being
    # shorter than the gold snippet, so measure recall of the gold tokens in the
    # answer instead.  Unsupported extra text is checked separately below.
    fact_scores = [topic_coverage(fact, answer_text) for fact in facts]
    fact_coverage = sum(fact_scores) / len(fact_scores) if fact_scores else 0.0
    # A single-fact answer only needs one covered fact.  Multi-fact and
    # comparison cases must cover most of their gold facts; otherwise an
    # answer that quotes just one sentence would pass as complete.
    min_fact_coverage = 0.60 if len(facts) > 1 else 0.30

    cited_docs = {
        chunks_by_id[cid]["doc_id"] for cid in citations if cid in chunks_by_id
    }
    cited_docs.update(
        tool_evidence[cid]["doc_id"] for cid in citations
        if cid in tool_evidence and tool_evidence[cid].get("doc_id")
    )
    expected_docs = set(expected.get("doc_ids", []))
    doc_coverage = (
        1.0
        if not expected_docs
        else len(cited_docs & expected_docs) / len(expected_docs)
    )

    cited_passages = [
        chunks_by_id[cid]["text"] for cid in citations if cid in chunks_by_id
    ] + [
        str(tool_evidence[cid].get("text", "")) for cid in citations if cid in tool_evidence
    ]
    cited_text = " ".join(cited_passages)
    unsupported = []
    for sentence in sentences(answer_text):
        if not sentence:
            continue
        # A sentence only has to be supported by one cited source.  F1 overlap
        # against the concatenation of several chunks dilutes the recall term
        # and can mark a verbatim-supported sentence as unsupported.
        supported = lexical_overlap(sentence, cited_text) >= 0.12 or any(
            lexical_overlap(sentence, passage) >= 0.12 for passage in cited_passages
        )
        if not supported:
            unsupported.append(sentence[:120])

    refusal_text = is_refusal_text(answer_text)
    documented_absence = is_documented_absence_answer(answer_text)
    if (
        not should_refuse
        and documented_absence
        and citation_valid
        and fact_coverage >= min_fact_coverage
    ):
        refusal_text = False
    refusal_flag_mismatch = refusal_text and answer.get("refusal") is False
    documented_refusal = False

    if should_refuse:
        invalid_citations = [cid for cid in citations if cid not in retrieved]
        absence_supported = not citations or is_absence_evidence(cited_text)
        # A grounded "the policy does not specify X" answer is a refusal when
        # the case expects one, even though the same text is a valid answer to
        # "what does the policy say about X?".
        documented_refusal = documented_absence and citation_valid and absence_supported
        refusal_correct = bool(answer.get("refusal")) or refusal_text or documented_refusal
        refusal_flag_mismatch = (
            (refusal_text or documented_refusal) and answer.get("refusal") is False
        )
        hard_fail = (
            not format_valid
            or not refusal_correct
            or bool(invalid_citations)
            or not absence_supported
        )
        score = 1.0 if not hard_fail else 0.0
        if not hard_fail:
            rationale = "refusal expected and correct"
            if refusal_flag_mismatch:
                rationale += "; refusal flag corrected from answer text or documented absence"
        elif invalid_citations:
            rationale = "refusal cited evidence outside the retrieved set"
        elif citations and not absence_supported:
            rationale = "refusal citations do not document an absence"
        else:
            rationale = "refusal check failed"
    else:
        refusal_correct = not bool(answer.get("refusal")) and not refusal_text
        hard_fail = (
            not format_valid
            or not refusal_correct
            or not citation_valid
            or doc_coverage < 0.5
            or (bool(facts) and fact_coverage < min_fact_coverage)
        )
        score = (
            0.50 * fact_coverage
            + 0.20 * float(citation_valid)
            + 0.20 * doc_coverage
            + 0.10 * float(format_valid)
        )
        if unsupported:
            score -= 0.10
            rationale = f"{len(unsupported)} answer sentence(s) not supported by cited chunks"
        else:
            rationale = "facts, citations and format checked"

    return {
        "format_valid": format_valid,
        "refusal_correct": refusal_correct,
        "refusal_text_detected": refusal_text,
        "refusal_flag_mismatch": refusal_flag_mismatch,
        "citation_valid": citation_valid,
        "fact_coverage": round(fact_coverage, 3),
        "min_fact_coverage": min_fact_coverage,
        "doc_coverage": round(doc_coverage, 3),
        "unsupported_sentences": unsupported,
        "hard_fail": hard_fail,
        "score": round(max(0.0, min(1.0, score)), 3),
        "rationale": rationale,
        "normalized_answer": normalize(answer_text)[:400],
    }
