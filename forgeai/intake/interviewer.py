"""Brief intake: at most five clarifying questions and a structured requirements file."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..config import Config
from ..llm import LLM, task_prompt
from ..utils.io import prompt_text
from ..utils.text import excerpt, sentences
from .answers import load_answers, resolve_answer
from .normalize import brief_topic as _brief_topic
from .normalize import project_requirements

_QUESTIONS_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["questions"],
    "properties": {
        "questions": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["id", "question"],
                "properties": {"id": {"type": "string"}, "question": {"type": "string"}},
            },
        }
    },
}

_ANSWERS_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["answers"],
    "properties": {
        "answers": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["id", "answer", "source"],
                "properties": {
                    "id": {"type": "string"},
                    "answer": {"type": "string"},
                    "source": {"enum": ["requester", "inferred"]},
                },
            },
        }
    },
}

_DRAFT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["audience", "tone", "in_scope", "out_of_scope", "must_answer", "must_refuse"],
    "properties": {
        "audience": {"type": "string"},
        "tone": {"type": "string"},
        "in_scope": {"type": "array", "items": {"type": "string"}},
        "out_of_scope": {"type": "array", "items": {"type": "string"}},
        "must_answer": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["topic", "evidence_hint"],
                "properties": {"topic": {"type": "string"}, "evidence_hint": {"type": "string"}},
            },
        },
        "must_refuse": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["topic", "reason"],
                "properties": {"topic": {"type": "string"}, "reason": {"type": "string"}},
            },
        },
    },
}


def _inventory(documents: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "doc_id": doc["doc_id"],
            "filename": doc["filename"],
            "kind": doc["kind"],
            "characters": doc["characters"],
        }
        for doc in documents
    ]


def _collect_answers(
    questions: list[dict[str, Any]],
    brief: str,
    llm: LLM,
    config: Config,
    supplied: dict[str, str],
    supplied_records: list[dict[str, Any]],
    unattended: bool,
) -> list[dict[str, Any]]:
    answers: list[dict[str, Any]] = []
    for position, question in enumerate(questions, start=1):
        qid = str(question["id"])
        answer, source = resolve_answer(question, position, supplied, supplied_records)
        if not answer and not unattended:
            answer = input(f"  {qid}. {question['question']}\n  > ").strip()
            source = "requester" if answer else "inferred"
        answers.append({"id": qid, "question": question["question"], "answer": answer, "source": source})

    missing = [a for a in answers if not a["answer"]]
    if missing:
        payload = {"brief": brief, "questions": missing}
        user = task_prompt("infer_answers", payload, "Infer concise answers from the brief. Mark each as inferred.")
        inferred = llm.complete(
            "You infer missing intake answers strictly from the brief.",
            user,
            schema=_ANSWERS_SCHEMA,
            default={"answers": []},
            purpose="infer_answers",
        )
        by_id = {str(item["id"]): str(item["answer"]) for item in inferred.get("answers", [])}
        for answer in missing:
            answer["answer"] = by_id.get(answer["id"], "Not specified; use the documents only.")
    return answers


def interview(
    brief: str,
    documents: list[dict[str, Any]],
    llm: LLM,
    config: Config,
    answers_path: str | Path | None = None,
    unattended: bool = True,
) -> dict[str, Any]:
    """Produce a validated requirements document from a brief and document inventory."""
    inventory = _inventory(documents)
    doc_topics = []
    for doc in documents:
        candidates = sentences(doc["text"])
        if candidates:
            doc_topics.append({"doc_id": doc["doc_id"], "sample": candidates[0]})
    questions_override, supplied, supplied_records = load_answers(answers_path)
    if questions_override:
        # The UI's previewed questions are authoritative: reuse them verbatim so
        # a second model call cannot rename IDs or discard requester answers.
        questions = [
            {
                "id": str(item.get("id", f"Q{position}")),
                "question": str(item.get("question", "")),
            }
            for position, item in enumerate(questions_override, start=1)
            if str(item.get("question", "")).strip()
        ][: config.max_questions]
    else:
        question_prompt = task_prompt(
            "interview_questions",
            {"brief": brief, "inventory": inventory},
            prompt_text("intake_interviewer"),
        )
        questions_result = llm.complete(
            "You are the intake interviewer for an agent factory. Return JSON only.",
            question_prompt,
            schema=_QUESTIONS_SCHEMA,
            default={"questions": []},
            purpose="interview_questions",
        )
        questions = questions_result.get("questions", [])[: config.max_questions]
    if len(questions) > config.max_questions:
        raise AssertionError("Question limit exceeded")

    clarifications = _collect_answers(
        questions, brief, llm, config, supplied, supplied_records, unattended
    )
    draft_prompt = task_prompt(
        "requirements_draft",
        {"brief": brief, "clarifications": clarifications, "inventory": inventory, "doc_topics": doc_topics},
        "Draft the requirements structure. Every must-answer topic should name an evidence hint "
        "pointing at the document folder. Requester answers are authoritative. Return JSON only.",
    )
    draft = llm.complete(
        "You turn a brief and clarifications into structured agent requirements. Return JSON only.",
        draft_prompt,
        schema=_DRAFT_SCHEMA,
        default={
            "audience": "the requester's audience",
            "tone": "clear and professional",
            "in_scope": [excerpt(brief, 200)],
            "out_of_scope": [],
            "must_answer": [],
            "must_refuse": [],
        },
        purpose="requirements_draft",
    )
    projected = project_requirements(draft, brief, clarifications)
    result: dict[str, Any] = {
        "brief": brief,
        "clarifications": clarifications,
        "groundability": {"status": "pending", "gaps": [], "evidence": []},
        "doc_inventory": inventory,
    }
    result.update(projected)
    return result
