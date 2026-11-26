"""Deterministic text utilities used by retrieval, eval generation and judging."""

from __future__ import annotations

import re
from typing import Iterable

_TOKEN_RE = re.compile(r"[a-z0-9]+")
_SENTENCE_RE = re.compile(r"(?<=[.!?])\s+")

_STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "can", "do", "does", "for",
    "from", "how", "in", "is", "it", "its", "of", "on", "or", "our", "that", "the",
    "their", "there", "this", "to", "was", "we", "what", "when", "where", "which",
    "who", "why", "will", "with", "you", "your",
}


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def tokenize(text: str, drop_stopwords: bool = False) -> list[str]:
    tokens = _TOKEN_RE.findall((text or "").lower())
    if drop_stopwords:
        # Numeric tokens are often the entire fact (prices, stock levels, dates).
        tokens = [t for t in tokens if t not in _STOPWORDS and (len(t) > 2 or t.isdigit())]
    return tokens


def content_tokens(text: str) -> set[str]:
    return set(tokenize(text, drop_stopwords=True))


def sentences(text: str) -> list[str]:
    parts = _SENTENCE_RE.split(normalize(text))
    return [p.strip() for p in parts if len(p.strip()) > 20]


def lexical_overlap(left: str, right: str) -> float:
    """Token F1 between two strings, ignoring stopwords."""
    a, b = content_tokens(left), content_tokens(right)
    if not a or not b:
        return 0.0
    precision = len(a & b) / len(a)
    recall = len(a & b) / len(b)
    return 0.0 if precision + recall == 0 else 2 * precision * recall / (precision + recall)


def topic_coverage(topic: str, evidence: str) -> float:
    """Fraction of a short topic's content tokens found in an evidence passage.

    Token F1 penalizes a short topic for every unrelated token in a long chunk,
    which makes genuinely supported topics look unsupported.  Groundability
    needs containment instead: a topic is covered when the chunk contains the
    topic's substantive terms.
    """
    wanted = content_tokens(topic)
    found = content_tokens(evidence)
    if not wanted or not found:
        return 0.0
    return len(wanted & found) / len(wanted)


_ABSENCE_MARKERS = (
    "does not define",
    "does not specify",
    "does not state",
    "does not explicitly state",
    "do not define",
    "do not specify",
    "do not contain",
    "does not contain",
    "not define",
    "not specify",
    "not explicitly state",
    "not covered",
    "not documented",
    "no evidence",
    "outside scope",
    "outside the scope",
    "must not invent",
    "cannot answer",
    "do not provide",
)


def is_absence_sentence(text: str) -> bool:
    """True when a passage documents a limitation instead of a positive fact."""
    lowered = normalize(text).lower()
    return any(marker in lowered for marker in _ABSENCE_MARKERS)


def keyword_hits(text: str, keywords: Iterable[str]) -> list[str]:
    lowered = (text or "").lower()
    return [kw for kw in keywords if kw.lower() in lowered]


def excerpt(text: str, max_chars: int = 160) -> str:
    clean = normalize(text)
    return clean if len(clean) <= max_chars else clean[: max_chars - 1].rstrip() + "…"
