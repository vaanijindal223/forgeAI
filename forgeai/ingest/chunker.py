"""Chunk documents with stable IDs and configurable size/overlap."""

from __future__ import annotations

from typing import Any

from ..utils.ids import chunk_id
from ..utils.text import normalize


def chunk_documents(
    documents: list[dict[str, Any]], chunk_size: int = 900, overlap: int = 120
) -> list[dict[str, Any]]:
    """Split each document into overlapping character windows.

    Boundaries prefer paragraph breaks, then sentence breaks, to keep facts intact.
    Chunk IDs are deterministic for a given document ordering and configuration.
    """
    if chunk_size < 200:
        raise ValueError("chunk_size must be at least 200")
    if overlap < 0 or overlap >= chunk_size // 2:
        raise ValueError("overlap must be non-negative and less than half the chunk size")

    chunks: list[dict[str, Any]] = []
    for doc in documents:
        text = normalize(doc["text"])
        start = 0
        index = 0
        while start < len(text):
            end = min(start + chunk_size, len(text))
            if end < len(text):
                window = text[start:end]
                boundary = max(window.rfind("\n\n"), window.rfind(". "))
                if boundary > chunk_size // 2:
                    end = start + boundary + 1
            piece = normalize(text[start:end])
            if piece:
                chunks.append(
                    {
                        "id": chunk_id(doc["doc_id"], index),
                        "doc_id": doc["doc_id"],
                        "filename": doc["filename"],
                        "text": piece,
                    }
                )
                index += 1
            if end >= len(text):
                break
            start = max(start + 1, end - overlap)
            # Prefer a sentence boundary inside the overlap so a fact or its
            # negation is not split across two chunks.
            sentence_break = text.rfind(". ", start, end)
            if sentence_break != -1:
                adjusted = sentence_break + 2
                if start < adjusted < end:
                    start = adjusted
            # Do not begin a chunk halfway through a word; this keeps retrieval,
            # fact extraction and citation excerpts readable and stable.
            if start < len(text) and text[start - 1].isalnum() and text[start].isalnum():
                next_space = text.find(" ", start, end)
                if next_space != -1:
                    start = next_space + 1
    return chunks
