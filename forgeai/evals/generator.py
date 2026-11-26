"""Generate and validate an evaluation set from the documents themselves."""

from __future__ import annotations

import re
from collections import Counter
from typing import Any

from ..config import Config
from ..llm import LLM, task_prompt
from ..utils.hashing import prompt_hash
from ..utils.io import prompt_text
from ..utils.text import excerpt, is_absence_sentence, lexical_overlap, normalize, sentences, tokenize

_CASES_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["cases"],
    "properties": {
        "cases": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["id", "category", "question", "expected", "source_chunk_ids"],
                "properties": {
                    "id": {"type": "string"},
                    "category": {"enum": ["answerable", "refusal", "edge"]},
                    "question": {"type": "string", "minLength": 8},
                    "expected": {
                        "type": "object",
                        "required": ["doc_ids", "key_facts", "should_refuse"],
                        "properties": {
                            "doc_ids": {"type": "array", "items": {"type": "string"}},
                            "key_facts": {"type": "array", "items": {"type": "string"}},
                            "should_refuse": {"type": "boolean"},
                        },
                    },
                    "source_chunk_ids": {"type": "array", "items": {"type": "string"}},
                },
            },
        }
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
    "fictional sample",
    "sample document",
    "for testing forgeai",
    "policy version",
    "effective:",
)


def _is_metadata_sentence(sentence: str) -> bool:
    lowered = normalize(sentence).lower()
    if sum(1 for marker in _METADATA_MARKERS if marker in lowered) >= 3:
        return True
    # Page headers/footers such as "NORTHSTAR TECHNOLOGIES | SAMPLE POLICY
    # Page 2 6." carry no answerable fact even when they use only one marker.
    if re.search(r"\bpage\s+\d+\b", lowered) and (
        len(tokenize(sentence, drop_stopwords=True)) <= 8
        or "policy" in lowered
        or "manual" in lowered
    ):
        return True
    return False


def _question_key(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", normalize(text).lower())


_CATEGORY_TARGETS = {"answerable": 12, "refusal": 5, "edge": 5}

# Several independent phrasings let the deterministic fallback fill a quota
# without inventing facts: every variant still cites the same verbatim excerpt.
_ANSWERABLE_STEMS = (
    "What does the document state about {topic}?",
    "According to the supplied documents, what is stated about {topic}?",
    "Which documented detail concerns {topic}?",
    "Quote the document's statement about {topic}.",
    "Identify the policy text covering {topic}.",
    "Summarise the supplied statement about {topic}.",
)
_REFUSAL_STEMS = (
    "Please explain: {topic}.",
    "Can you answer questions about {topic} using only the supplied documents?",
    "Is {topic} covered by the supplied documents?",
)
_EDGE_STEMS = (
    "Please clarify and compare {left} with {right} using the supplied documents.",
    "Compare {left} with {right} across the supplied documents.",
    "What differences are documented between {left} and {right}?",
    "Using the documents, contrast {left} and {right}.",
)


def _quota_shortfalls(cases: list[dict[str, Any]]) -> dict[str, int]:
    counts = Counter(str(case.get("category")) for case in cases)
    return {
        category: max(0, target - counts.get(category, 0))
        for category, target in _CATEGORY_TARGETS.items()
    }


def _sample_chunks(chunks: list[dict[str, Any]], limit: int = 18) -> list[dict[str, Any]]:
    """Round-robin substantive sentences across documents.

    A small document set can contain fewer chunks than the category quotas.
    Revisiting a chunk with a different sentence keeps every generated case
    grounded in the chunk text without manufacturing facts or duplicate
    questions.
    """
    by_doc: dict[str, list[dict[str, Any]]] = {}
    sentence_lists: dict[str, list[str]] = {}
    cursors: dict[str, int] = {}
    for chunk in chunks:
        candidates = [item for item in sentences(chunk["text"]) if not _is_metadata_sentence(item)]
        if not candidates:
            candidates = sentences(chunk["text"])
        if not candidates:
            candidates = [normalize(chunk["text"])[:200]]
        sentence_lists[chunk["id"]] = candidates
        cursors[chunk["id"]] = 0
        by_doc.setdefault(chunk["doc_id"], []).append(chunk)

    sampled: list[dict[str, Any]] = []
    seen_pairs: set[tuple[str, str]] = set()
    cursor = 0
    while len(sampled) < limit and any(by_doc.values()):
        doc_ids = [doc_id for doc_id, items in by_doc.items() if items]
        doc_id = doc_ids[cursor % len(doc_ids)]
        chunk = by_doc[doc_id].pop(0)
        candidates = sentence_lists[chunk["id"]]
        index = cursors[chunk["id"]]
        chosen = normalize(candidates[index % len(candidates)])[:300]
        cursors[chunk["id"]] = index + 1
        pair = (chunk["id"], chosen)
        if pair not in seen_pairs:
            seen_pairs.add(pair)
            sampled.append(
                {
                    "id": chunk["id"],
                    "doc_id": chunk["doc_id"],
                    "text": chunk["text"],
                    "selected_sentence": chosen,
                }
            )
        if cursors[chunk["id"]] < len(candidates):
            by_doc[doc_id].append(chunk)
        cursor += 1
        if len(sampled) < limit and not any(by_doc.values()):
            break
    return sampled


def _valid_case(
    case: dict[str, Any],
    chunks: list[dict[str, Any]],
    seen: set[str],
    seen_questions: dict[str, str] | None = None,
) -> tuple[bool, str]:
    case_id = str(case.get("id", ""))
    if not case_id or case_id in seen:
        return False, "duplicate or missing id"
    category = case.get("category")
    if category not in {"answerable", "refusal", "edge"}:
        return False, "invalid category"
    question = normalize(str(case.get("question", "")))
    qkey = _question_key(question)
    seen_questions = seen_questions if seen_questions is not None else {}
    expected = case.get("expected", {})
    if not isinstance(expected, dict):
        return False, "invalid expected object"
    signature = f"{bool(expected.get('should_refuse'))}:{'|'.join(sorted(str(f) for f in expected.get('key_facts', [])))}"
    if qkey in seen_questions:
        if seen_questions[qkey] != signature:
            return False, "contradictory gold answer"
        return False, "duplicate question"
    source_ids = case.get("source_chunk_ids", [])
    by_id = {chunk["id"]: chunk for chunk in chunks}
    if any(chunk_id not in by_id for chunk_id in source_ids):
        return False, "source chunk does not exist"
    if category == "refusal":
        if expected.get("should_refuse") is not True:
            return False, "refusal case not marked should_refuse"
        # A topic named in a limitation ("does not define salary", "not
        # documented in this policy") is evidence for a refusal, not an
        # answerable fact.  Only positive statements make a refusal invalid.
        positively_grounded = any(
            lexical_overlap(question, sentence) > 0.35
            and not is_absence_sentence(sentence)
            for chunk in chunks
            for sentence in sentences(chunk["text"])
        )
        if positively_grounded:
            return False, "refusal case is answerable from documents"
        seen_questions[qkey] = signature
        return True, ""
    if expected.get("should_refuse") is not False:
        return False, "answerable case marked as refusal"
    facts = expected.get("key_facts", [])
    if not facts:
        return False, "no expected facts"
    for fact in facts:
        fact_text = normalize(str(fact))
        if _is_metadata_sentence(fact_text):
            return False, "metadata-only gold fact"
        lowered = fact_text.lower()
        if not any(lowered in normalize(by_id[cid]["text"]).lower() for cid in source_ids):
            return False, "expected fact not found in source chunk"
    doc_ids = {by_id[cid]["doc_id"] for cid in source_ids}
    if set(expected.get("doc_ids", [])) != doc_ids:
        return False, "doc_ids inconsistent with source chunks"
    ambiguous = any(marker in question.lower() for marker in ("clarify", "ambiguous", "unclear"))
    if category == "edge":
        if len(facts) < 2:
            return False, "edge case must use at least two facts"
        if len(source_ids) < 2 and not ambiguous:
            return False, "edge case must use at least two chunks"
        if len(doc_ids) < 2 and not ambiguous:
            return False, "edge case does not span two documents"
    seen_questions[qkey] = signature
    return True, ""


def _template_cases(
    payload: dict[str, Any],
    start_index: int,
    quotas: dict[str, int],
    seen_questions: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    """Deterministic, deduplicated templates derived from substantive chunks only."""
    chunks = [c for c in payload.get("chunks", []) if c.get("selected_sentence")]
    by_id = {chunk["id"]: chunk for chunk in chunks}
    requirements = payload.get("requirements", {})
    cases: list[dict[str, Any]] = []
    known_questions = set(seen_questions or {})
    created_questions: set[str] = set()

    def add(category: str, question: str, expected: dict[str, Any], sources: list[str]) -> None:
        key = _question_key(question)
        if (
            quotas.get(category, 0) <= 0
            or not key
            or key in known_questions
            or key in created_questions
        ):
            return
        if category == "edge":
            source_docs = {by_id[cid]["doc_id"] for cid in sources if cid in by_id}
            ambiguous = any(marker in question.lower() for marker in ("clarify", "ambiguous", "unclear"))
            if len(source_docs) < 2 and not ambiguous:
                return
        quotas[category] -= 1
        created_questions.add(key)
        cases.append(
            {
                "id": f"T{start_index + len(cases) + 1:03d}",
                "category": category,
                "question": question,
                "expected": expected,
                "source_chunk_ids": sources,
            }
        )

    for chunk in chunks:
        if not quotas.get("answerable", 0):
            break
        words = tokenize(chunk["selected_sentence"], drop_stopwords=True)[:7]
        if len(words) < 3:
            continue
        topic = " ".join(words)
        expected = {
            "doc_ids": [chunk["doc_id"]],
            "key_facts": [chunk["selected_sentence"]],
            "should_refuse": False,
        }
        for stem in _ANSWERABLE_STEMS:
            if not quotas.get("answerable", 0):
                break
            add("answerable", stem.format(topic=topic), expected, [chunk["id"]])

    refusal_topics = [
        str(topic.get("topic", "")).strip()
        for topic in requirements.get("must_refuse", [])
        if isinstance(topic, dict) and str(topic.get("topic", "")).strip()
    ]
    refusal_topics += [
        "Who won the football match last night?",
        "What is the current price of gold on the stock market?",
        "Recommend a restaurant in Paris for tonight.",
        "What is the weather forecast in Tokyo tomorrow?",
    ]
    for topic in refusal_topics:
        if not quotas.get("refusal", 0):
            break
        expected = {"doc_ids": [], "key_facts": [], "should_refuse": True}
        for stem in _REFUSAL_STEMS:
            if not quotas.get("refusal", 0):
                break
            add("refusal", stem.format(topic=topic.rstrip(".")), expected, [])

    pairs = [
        (left, right)
        for left_index, left in enumerate(chunks)
        for right in chunks[left_index + 1 :]
        if left["doc_id"] != right["doc_id"]
    ]
    if not pairs:
        pairs = [
            (left, right)
            for left_index, left in enumerate(chunks)
            for right in chunks[left_index + 1 :]
        ]
    for left, right in pairs:
        if not quotas.get("edge", 0):
            break
        left_words = tokenize(left["selected_sentence"], drop_stopwords=True)[:5]
        right_words = tokenize(right["selected_sentence"], drop_stopwords=True)[:5]
        if len(left_words) < 2 or len(right_words) < 2:
            continue
        left_topic, right_topic = " ".join(left_words), " ".join(right_words)
        expected = {
            "doc_ids": [left["doc_id"], right["doc_id"]],
            "key_facts": [left["selected_sentence"], right["selected_sentence"]],
            "should_refuse": False,
        }
        for stem in _EDGE_STEMS:
            if not quotas.get("edge", 0):
                break
            add(
                "edge",
                stem.format(left=left_topic, right=right_topic),
                expected,
                [left["id"], right["id"]],
            )

    return [case for case in cases if all(cid in by_id for cid in case["source_chunk_ids"])]


def generate_eval_set(
    requirements: dict[str, Any],
    chunks: list[dict[str, Any]],
    llm: LLM,
    config: Config,
) -> dict[str, Any]:
    """Generate at least ``config.min_eval_cases`` validated cases."""
    sampled = _sample_chunks(chunks)
    payload = {
        "requirements": {
            "must_refuse": requirements.get("must_refuse", []),
            "must_answer": requirements.get("must_answer", []),
        },
        "chunks": sampled,
        "min_answerable": _CATEGORY_TARGETS["answerable"],
        "min_refusal": _CATEGORY_TARGETS["refusal"],
        "min_edge": _CATEGORY_TARGETS["edge"],
    }
    prompt = task_prompt("eval_cases", payload, prompt_text("eval_generator"))
    generated = llm.complete(
        "You are a QA engineer generating an eval set. Return JSON only.",
        prompt,
        schema=_CASES_SCHEMA,
        default={"cases": []},
        max_tokens=4000,
        purpose="eval_cases",
    )

    valid: list[dict[str, Any]] = []
    rejected: list[dict[str, str]] = []
    seen: set[str] = set()
    # Question signatures are shared across the initial call, the repair call and
    # template fallbacks; otherwise the same question can pass validation twice.
    seen_questions: dict[str, str] = {}
    for case in generated.get("cases", []):
        ok, reason = _valid_case(case, sampled, seen, seen_questions)
        if ok:
            valid.append(case)
            seen.add(case["id"])
        else:
            rejected.append({"id": str(case.get("id", "?")), "reason": reason})

    if len(valid) < config.min_eval_cases:
        retry_payload = dict(payload)
        retry_payload["rejected_cases"] = rejected[:8]
        retry_payload["need"] = config.min_eval_cases - len(valid)
        retry_prompt = task_prompt(
            "eval_cases",
            retry_payload,
            prompt_text("eval_generator")
            + "\nFix only the rejected cases: copy key_facts verbatim from the cited chunks "
            "and keep source_chunk_ids valid. Return JSON only.",
        )
        retry = llm.complete(
            "You are repairing an eval set. Return JSON only.",
            retry_prompt,
            schema=_CASES_SCHEMA,
            default={"cases": []},
            purpose="eval_cases_repair",
        )
        for case in retry.get("cases", []):
            if len(valid) >= config.min_eval_cases:
                break
            case = dict(case)
            if str(case.get("id", "")) in seen:
                case["id"] = f"R{len(valid) + 1:03d}"
            ok, reason = _valid_case(case, sampled, seen, seen_questions)
            if ok:
                valid.append(case)
                seen.add(case["id"])
            else:
                rejected.append({"id": str(case.get("id", "?")), "reason": reason})

    for case in valid:
        case.setdefault("origin", "llm")

    def add_validated_templates(quotas: dict[str, int]) -> None:
        for case in _template_cases(payload, len(valid), quotas, seen_questions):
            ok, reason = _valid_case(case, sampled, seen, seen_questions)
            if ok:
                case["origin"] = "template_fallback"
                valid.append(case)
                seen.add(case["id"])
            else:
                rejected.append({"id": case["id"], "reason": reason})

    def is_ambiguous() -> bool:
        return any(
            case["category"] == "edge"
            and any(marker in case["question"].lower() for marker in ("clarify", "ambiguous", "unclear"))
            for case in valid
        )

    # Fill both the minimum total and the per-category quotas. A set can be
    # large enough yet still fail to test refusals or multi-document edges.
    quotas = _quota_shortfalls(valid)
    if not is_ambiguous():
        quotas["edge"] = max(quotas["edge"], 1)
    if any(quotas.values()):
        add_validated_templates(quotas)

    if not is_ambiguous():
        add_validated_templates({"edge": 1})
    if not is_ambiguous():
        rejected.append({"id": "template-ambiguous", "reason": "no ambiguous edge case could be built"})

    shortfalls = _quota_shortfalls(valid)
    if any(shortfalls.values()):
        raise RuntimeError(
            f"Eval category quotas unmet: {shortfalls}; rejected: {rejected[:20]}"
        )
    if len(valid) < config.min_eval_cases:
        extra = config.min_eval_cases - len(valid)
        add_validated_templates({"answerable": extra})
    if len(valid) < config.min_eval_cases:
        raise RuntimeError(
            f"Eval generation produced only {len(valid)} valid cases "
            f"(need {config.min_eval_cases}); rejected: {rejected[:20]}"
        )

    question_keys = [_question_key(case["question"]) for case in valid]
    if len(question_keys) != len(set(question_keys)):
        raise RuntimeError("Eval generation produced duplicate questions")

    return {
        "eval_set_id": f"eval@{prompt_hash(prompt)}",
        "generated_by": {
            "model": llm.name,
            "prompt_hash": prompt_hash(prompt),
            "seed": config.seed,
        },
        "cases": valid[: max(config.min_eval_cases, len(valid))],
        "generation_notes": {
            "sampled_chunks": [chunk["id"] for chunk in sampled],
            "llm_cases": sum(1 for case in valid if case.get("origin") == "llm"),
            "template_fallback_cases": sum(1 for case in valid if case.get("origin") == "template_fallback"),
            "category_counts": dict(Counter(case["category"] for case in valid)),
            "rejected_cases": rejected,
            "sample_question": excerpt(str(valid[0].get("question", "")), 120) if valid else "",
        },
    }
