"""Stable reconciliation between previewed intake questions and build-time answers.

The UI interviews the requester once, then ``run_factory`` performs a fresh
interview.  This module makes the answer contract deterministic: the exact
previewed question IDs/questions are persisted with the answers, and the
factory reuses them instead of relying on a second model call to reproduce IDs.
Legacy flat answer maps and common positional aliases remain supported.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from ..utils.io import read_json
from ..utils.text import normalize

_QUESTION_KEY_RE = re.compile(r"[^a-z0-9]+")


def question_key(text: str) -> str:
    """Return a stable, punctuation-insensitive key for a question string."""
    return _QUESTION_KEY_RE.sub("", normalize(text).lower())


def _token_set(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", normalize(text).lower()))


def load_answers(
    answers_path: str | Path | None,
) -> tuple[list[dict[str, str]], dict[str, str], list[dict[str, Any]]]:
    """Load a structured or legacy answers file.

    Returns ``(questions_override, answers, supplied_records)``.  A structured
    file may contain ``questions`` and ``answers``; a legacy file is a flat
    ``{id: answer}`` mapping.
    """
    if not answers_path:
        return [], {}, []
    raw = read_json(answers_path)
    if not isinstance(raw, dict):
        return [], {}, []

    records: list[dict[str, Any]] = []
    if isinstance(raw.get("questions"), list):
        records.extend(item for item in raw["questions"] if isinstance(item, dict))
    elif isinstance(raw.get("clarifications"), list):
        records.extend(item for item in raw["clarifications"] if isinstance(item, dict))

    answers_map: dict[str, str] = {}
    supplied = raw.get("answers", raw)
    if isinstance(supplied, dict):
        answers_map = {
            str(key): str(value)
            for key, value in supplied.items()
            if isinstance(key, (str, int)) and str(value).strip()
        }
    return records, answers_map, records


def resolve_answer(
    question: dict[str, Any],
    position: int,
    answers: dict[str, str],
    supplied_records: list[dict[str, Any]],
) -> tuple[str, str]:
    """Resolve one answer without allowing one question to claim another's answer.

    ``position`` is 1-based.  Returns ``(answer, source)`` where source is
    ``"requester"`` or ``"inferred"``.
    """
    qid = str(question.get("id", "")).strip()
    qtext = normalize(str(question.get("question", "")))

    for key in (qid, qid.upper(), qid.lower()):
        if key and key in answers:
            return answers[key], "requester"

    aliases = (
        str(position),
        f"Q{position}",
        f"q{position}",
        f"question_{position}",
        f"question-{position}",
        f"clarification_{position}",
    )
    lowered = {key.lower(): value for key, value in answers.items()}
    for alias in aliases:
        if alias.lower() in lowered:
            return lowered[alias.lower()], "requester"

    target_key = question_key(qtext)
    if target_key:
        for key, value in answers.items():
            if question_key(key) == target_key:
                return value, "requester"
        for record in supplied_records:
            record_key = question_key(str(record.get("question", "")))
            record_id = str(record.get("id", "")).strip()
            candidates = [value for key, value in answers.items() if record_id and str(key) == record_id]
            if not candidates and record_id:
                candidates = [
                    value for key, value in answers.items() if str(key).lower() == record_id.lower()
                ]
            if record_key and target_key == record_key and candidates:
                return candidates[0], "requester"
            if record_key and candidates:
                target_tokens, record_tokens = _token_set(qtext), _token_set(str(record.get("question", "")))
                union = target_tokens | record_tokens
                if union and len(target_tokens & record_tokens) / len(union) >= 0.85:
                    return candidates[0], "requester"
    return "", "inferred"
