"""Stable, content-derived identifiers for reproducible artifacts."""

from __future__ import annotations

import hashlib
import json
from typing import Any


def short_hash(payload: Any, length: int = 10) -> str:
    if isinstance(payload, str):
        raw = payload
    else:
        raw = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:length]


def chunk_id(doc_id: str, index: int) -> str:
    return f"{doc_id}#c{index + 1}"
