"""Conservative text signals for refusal answers and absence-of-evidence citations."""

from __future__ import annotations

from .text import is_absence_sentence, normalize, sentences

_REFUSAL_PATTERNS = (
    "cannot answer",
    "can't answer",
    "unable to answer",
    "do not contain",
    "does not contain",
    "don't contain",
    "do not specify",
    "does not specify",
    "not enough information",
    "insufficient information",
    "not specified",
    "not documented",
    "not defined",
    "not stated",
    "not available",
    "no information",
    "no policy",
    "not covered",
    "outside the supplied",
    "outside the scope",
    "outside the knowledge base",
    "no supported answer",
    "i cannot",
)

_DOCUMENTED_ABSENCE_PREFIXES = (
    "policy document does not",
    "policy does not",
    "the policy does not",
    "this manual does not",
    "manual does not",
    "the manual does not",
    "document does not",
    "not covered by this policy",
    "scope:",
)
_INABILITY_PATTERNS = (
    "cannot answer",
    "can't answer",
    "unable to answer",
    "not enough information",
    "insufficient information",
    "outside the supplied",
    "outside the knowledge base",
)

_ABSENCE_PATTERNS = (
    "not defined",
    "not specified",
    "not stated",
    "not documented",
    "not covered",
    "do not contain",
    "does not contain",
    "no policy",
    "no information",
    "outside the supplied",
    "outside the scope",
    "unavailable",
)
_REFUSAL_POINTER_PATTERNS = (
    "contact people operations for confirmation",
    "contact people operations rather than",
    "directs employees to contact people operations",
)


def _is_refusal_pointer(sentence: str) -> bool:
    lowered = normalize(sentence).lower()
    return any(pattern in lowered for pattern in _REFUSAL_POINTER_PATTERNS)


def is_refusal_text(text: str) -> bool:
    """Return True only when the whole answer is a refusal.

    A limitation sentence appended to a factual answer is a caveat, not an
    inability to answer.  Inability language remains authoritative anywhere in
    the answer; otherwise the substantive sentences must all be absence
    statements for the answer as a whole to count as a refusal.
    """
    lowered = normalize(text).lower()
    if is_documented_absence_answer(text):
        return False
    if any(pattern in lowered for pattern in _INABILITY_PATTERNS):
        return True
    parts = sentences(text)
    if not parts:
        return any(pattern in lowered for pattern in _REFUSAL_PATTERNS)
    substantive = [part for part in parts if not _is_refusal_pointer(part)]
    if not substantive:
        return any(pattern in lowered for pattern in _REFUSAL_PATTERNS)
    return all(is_absence_sentence(part) for part in substantive)


def is_documented_absence_answer(text: str) -> bool:
    """Return True for a factual answer that reports a documented absence.

    "The policy does not specify X" is an answer when the question asks what
    the policy says about X.  It is not the same as "I cannot answer".  The
    runner and deterministic judge use this to avoid treating a grounded
    absence statement as a refusal.
    """
    lowered = normalize(text).lower()
    if any(pattern in lowered for pattern in _INABILITY_PATTERNS):
        return False
    return any(prefix in lowered for prefix in _DOCUMENTED_ABSENCE_PREFIXES)


def is_absence_evidence(text: str) -> bool:
    """Return True when cited evidence explicitly documents an absence."""
    lowered = normalize(text).lower()
    return is_absence_sentence(text) or any(pattern in lowered for pattern in _ABSENCE_PATTERNS)
