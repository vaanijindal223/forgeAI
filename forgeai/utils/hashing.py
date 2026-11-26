"""Prompt/artifact hashing helpers."""

from __future__ import annotations

from typing import Any

from .ids import short_hash


def prompt_hash(payload: Any) -> str:
    """Short stable hash recorded alongside artifacts for reproducibility."""
    return short_hash(payload, length=12)
