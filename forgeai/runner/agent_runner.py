"""Load any agent definition and answer questions against a document index."""

from __future__ import annotations

import re
from typing import Any

from ..ingest import BM25Index
from ..llm import LLM, task_prompt
from ..tools import execute_tool, tool_descriptions
from ..utils.io import prompt_text
from ..utils.refusal import is_documented_absence_answer, is_refusal_text
from ..utils.text import excerpt, is_absence_sentence, lexical_overlap, normalize, sentences

_CITATION_ITEM_SCHEMA: dict[str, Any] = {
    "anyOf": [
        {"type": "string"},
        {
            "type": "object",
            "required": ["chunk_id"],
            "properties": {
                "chunk_id": {"type": "string"},
                "content": {"type": "string"},
            },
        },
    ]
}

_BASE_PROPERTIES: dict[str, Any] = {
    "answer": {"type": "string"},
    "citations": {"type": "array", "items": _CITATION_ITEM_SCHEMA},
    # Small models often emit null for booleans; the runner normalises it below.
    "refusal": {"type": ["boolean", "null"]},
    "tool_calls": {
        "type": "array",
        "items": {
            "type": "object",
            "required": ["name", "arguments"],
            "properties": {
                "name": {"type": "string"},
                "arguments": {"type": "object"},
            },
        },
    },
}

_TOOL_PLAN_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["tool_calls"],
    "properties": {"tool_calls": _BASE_PROPERTIES["tool_calls"]},
}


def _answer_schema(agent: dict[str, Any]) -> dict[str, Any]:
    """Build the validation schema from the agent's declared output contract."""
    declared = [str(field) for field in agent.get("output_contract", {}).get("fields", [])]
    properties = dict(_BASE_PROPERTIES)
    for field in declared:
        properties.setdefault(field, {})
    return {
        "type": "object",
        "required": ["answer", "citations", "refusal", "tool_calls"] + [f for f in declared if f not in _BASE_PROPERTIES],
        "properties": properties,
    }


def _citation_ids(raw_citations: Any) -> list[str]:
    """Accept both string IDs and `{chunk_id, content}` citation objects."""
    ids: list[str] = []
    for item in raw_citations or []:
        if isinstance(item, dict):
            value = item.get("chunk_id", item.get("id"))
        else:
            value = item
        if value is not None and str(value).strip():
            ids.append(str(value))
    return ids


_INLINE_ID_RE = re.compile(
    r"(?<![A-Za-z0-9_])([A-Za-z0-9_-]+#[A-Za-z0-9_-]+)(?![A-Za-z0-9_])"
)
_EXPLICIT_EXCLUSION_MARKERS = (
    "explicitly excluded",
    "must not be inferred",
    "must not be assumed",
    "outside the scope",
    "not covered by this policy",
)


def _inline_citation_ids(text: str, allowed_ids: set[str]) -> list[str]:
    """Recover evidence IDs the model wrote inline instead of in `citations`."""
    ids: list[str] = []
    for value in _INLINE_ID_RE.findall(text):
        if value in allowed_ids and value not in ids:
            ids.append(value)
    return ids


def _is_explicit_exclusion_answer(text: str) -> bool:
    """Recognise a refusal that states a topic is excluded or must not be inferred."""
    lowered = normalize(text).lower()
    return any(marker in lowered for marker in _EXPLICIT_EXCLUSION_MARKERS)


def _retrieval_citation_ids(
    answer: str, retrieved: list[dict[str, Any]], tool_evidence: dict[str, Any]
) -> list[str]:
    """Attach only retrieved chunks that support an answer sentence.

    This is a last-resort normalization for models that omit the citation field.
    It does not create evidence: each ID must come from retrieval/tool evidence
    and match the sentence closely enough for the judge's support check.
    """
    candidates = list(retrieved) + [
        {"id": cid, "text": str(item.get("text", ""))}
        for cid, item in tool_evidence.items()
        if isinstance(item, dict)
    ]
    ids: list[str] = []
    for sentence in sentences(answer):
        if not sentence:
            continue
        best_id = ""
        best_score = 0.0
        for candidate in candidates:
            score = lexical_overlap(sentence, str(candidate.get("text", "")))
            if score > best_score:
                best_id, best_score = str(candidate.get("id", "")), score
        if best_id and best_score >= 0.12 and best_id not in ids:
            ids.append(best_id)
    return ids


def answer_question(
    agent: dict[str, Any],
    question: str,
    index: BM25Index,
    llm: LLM,
    documents: list[dict[str, Any]],
    requirements: dict[str, Any] | None = None,
    allow_network: bool = False,
) -> dict[str, Any]:
    """Answer one question using the agent's retrieval configuration and tools."""
    retrieval = agent.get("retrieval", {})
    hits = index.search(
        question,
        top_k=int(retrieval.get("top_k", 3)),
    )
    min_score = float(retrieval.get("min_score", 0.0))
    hits = [hit for hit in hits if hit["score"] >= min_score]
    retrieved = [
        {
            "id": hit["id"],
            "doc_id": hit["doc_id"],
            "score": hit["score"],
            "text": excerpt(hit["text"], 1200),
        }
        for hit in hits
    ]
    system_prompt = agent.get("system_prompt", "Answer from the supplied excerpts only.")
    approved = [tool["name"] for tool in agent.get("tools", [])]
    must_refuse = (requirements or {}).get("must_refuse", [])

    # Phase 1: choose tools before answering so their results can inform the answer.
    # Agents with no tools skip this call entirely.
    plan: dict[str, Any] = {"tool_calls": []}
    if approved:
        plan_payload = {
            "question": question,
            "retrieved": retrieved,
            "tools": tool_descriptions(approved),
            "must_refuse": must_refuse,
        }
        plan = llm.complete(
            system_prompt,
            task_prompt("agent_tool_plan", plan_payload, prompt_text("runner_tool_plan")),
            schema=_TOOL_PLAN_SCHEMA,
            default={"tool_calls": []},
            purpose="agent_tool_plan",
        )
    tool_evidence: dict[str, dict[str, Any]] = {}
    executed_calls: list[dict[str, Any]] = []
    seen: set[str] = set()
    for call in plan.get("tool_calls", [])[:4]:
        name = call.get("name")
        arguments = call.get("arguments", {})
        key = f"{name}:{sorted(arguments.items())}"
        if name not in approved or key in seen:
            continue
        # Network tools stay opt-in: the factory never calls them automatically.
        if name == "public_http" and not allow_network:
            continue
        seen.add(key)
        try:
            observation = execute_tool(name, arguments, documents)
            status = "ok"
        except Exception as exc:  # tool failures must not crash the run
            observation = f"{type(exc).__name__}: {exc}"
            status = "error"
        evidence_id = f"TOOL#{name}:{len(executed_calls) + 1}"
        doc_id = ""
        if name == "csv_lookup" and not observation.startswith("No matching"):
            values = [
                part.split(":", 1)[1].strip()
                for part in re.split(r"[;|]", observation)
                if ":" in part and part.split(":", 1)[1].strip()
            ]
            doc_id = next(
                (
                    doc["doc_id"]
                    for doc in documents
                    if doc.get("kind") == "csv"
                    and any(value in doc.get("raw_csv", doc["text"]) for value in values[:3])
                ),
                "",
            )
        tool_evidence[evidence_id] = {
            "id": evidence_id,
            "doc_id": doc_id,
            "tool": name,
            "text": observation[:1000],
        }
        executed_calls.append({
            "name": name,
            "arguments": arguments,
            "evidence_id": evidence_id,
            "status": status,
        })

    observations = [
        {"id": evidence["id"], "text": evidence["text"]}
        for evidence in tool_evidence.values()
    ]

    # Phase 2: answer with tool observations available as citable evidence.
    payload = {
        "question": question,
        "retrieved": retrieved,
        "tool_observations": observations,
        "tools": tool_descriptions(approved),
        "refusal_policy": agent.get("refusal_policy", ""),
        "output_contract": agent.get("output_contract", {}),
        "must_refuse": must_refuse,
    }
    result = llm.complete(
        system_prompt,
        task_prompt("agent_answer", payload, prompt_text("runner_final_answer")),
        schema=_answer_schema(agent),
        default={
            "answer": "The supplied documents do not contain enough information to answer that.",
            "citations": [],
            "refusal": True,
            "tool_calls": [],
        },
        purpose="agent_answer",
    )

    allowed_ids = {chunk["id"] for chunk in retrieved} | set(tool_evidence)
    answer = str(result.get("answer", ""))
    raw_citations = _citation_ids(result.get("citations", []))
    citations = [cid for cid in raw_citations if cid in allowed_ids]
    citation_source = "structured" if citations else "none"
    if not citations:
        # Some small models place valid evidence IDs inline in the answer body
        # while leaving the structured field empty.  Recover only IDs that are
        # in the retrieved/tool evidence set; the judge still validates them.
        citations = _inline_citation_ids(answer, allowed_ids)
        citation_source = "inline" if citations else "none"
    if not citations:
        citations = _retrieval_citation_ids(answer, retrieved, tool_evidence)
        citation_source = "retrieval_match" if citations else "none"
    refusal_flag = result.get("refusal")
    refusal_text = is_refusal_text(answer)
    documented_absence = is_documented_absence_answer(answer)
    positive_sentences = [part for part in sentences(answer) if not is_absence_sentence(part)]
    explicit_exclusion = _is_explicit_exclusion_answer(answer)
    refusal_source = "model"
    if documented_absence and refusal_flag is False:
        # A grounded statement that a policy or manual omits a topic is an
        # answer, not an inability to answer.
        refusal = False
        refusal_source = "documented_absence"
    elif refusal_flag is None:
        refusal = refusal_text
        refusal_source = "text"
    elif (
        refusal_flag is True
        and not refusal_text
        and positive_sentences
        and not explicit_exclusion
    ):
        # A model may set refusal=true because one sentence reports a documented
        # limitation even though the rest of the answer supplies supported facts.
        # An explicit "excluded / must not be inferred" statement is refusal
        # content, not a supported fact that should cancel the flag.
        refusal = False
        refusal_source = "fact_with_absence_caveat"
    elif refusal_text and refusal_flag is False:
        # Small models sometimes emit a correct refusal sentence with a false flag.
        # The answer text is the authoritative whole-answer signal.
        refusal = True
        refusal_source = "text_override"
    else:
        refusal = bool(refusal_flag)
    return {
        "answer": answer,
        "citations": citations,
        "citation_source": citation_source,
        "refusal": bool(refusal),
        "refusal_source": refusal_source,
        "refusal_flag_mismatch": refusal_source in {"text_override", "fact_with_absence_caveat"},
        "tool_calls": executed_calls,
        "retrieved_ids": [chunk["id"] for chunk in retrieved] + list(tool_evidence),
        "tool_evidence": tool_evidence,
    }


def batch_answer(
    agent: dict[str, Any],
    questions: list[dict[str, Any]],
    index: BM25Index,
    llm: LLM,
    documents: list[dict[str, Any]],
    requirements: dict[str, Any] | None = None,
    allow_network: bool = False,
) -> list[dict[str, Any]]:
    """Answer a list of eval cases and return question/result pairs."""
    return [
        {
            "id": case["id"],
            "question": case["question"],
            "result": answer_question(
                agent, case["question"], index, llm, documents, requirements, allow_network
            ),
        }
        for case in questions
    ]
