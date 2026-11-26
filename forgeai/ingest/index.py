"""Small deterministic BM25 index (no external search service)."""

from __future__ import annotations

import math
from collections import Counter
from typing import Any

from ..utils.text import tokenize


class BM25Index:
    """Okapi BM25 over chunk texts with stable ordering for ties."""

    def __init__(self, chunks: list[dict[str, Any]], k1: float = 1.5, b: float = 0.75) -> None:
        self.chunks = chunks
        self.k1, self.b = k1, b
        self.doc_tokens = [tokenize(chunk["text"], drop_stopwords=True) for chunk in chunks]
        self.lengths = [len(tokens) for tokens in self.doc_tokens]
        self.avg_length = (sum(self.lengths) / len(self.lengths)) if self.lengths else 1.0
        self.tfs = [Counter(tokens) for tokens in self.doc_tokens]
        self.df: Counter[str] = Counter()
        for tokens in self.doc_tokens:
            self.df.update(set(tokens))
        self.total = max(1, len(chunks))

    def search(self, query: str, top_k: int = 5) -> list[dict[str, Any]]:
        """Return up to *top_k* ranked chunk dicts with a ``score`` field."""
        terms = tokenize(query, drop_stopwords=True)
        if not terms:
            return []
        scored: list[tuple[float, int]] = []
        for position, (tf, length) in enumerate(zip(self.tfs, self.lengths)):
            score = 0.0
            for term in terms:
                frequency = tf.get(term, 0)
                if not frequency:
                    continue
                idf = math.log(1 + (self.total - self.df[term] + 0.5) / (self.df[term] + 0.5))
                denominator = frequency + self.k1 * (1 - self.b + self.b * length / self.avg_length)
                score += idf * (frequency * (self.k1 + 1)) / denominator
            if score > 0:
                scored.append((score, position))
        scored.sort(key=lambda item: (-item[0], item[1]))
        results = []
        for score, position in scored[:top_k]:
            result = dict(self.chunks[position])
            result["score"] = round(score, 4)
            results.append(result)
        return results
