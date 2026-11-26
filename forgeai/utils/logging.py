"""Append-only run event log."""

from __future__ import annotations

import time
import json
from pathlib import Path
from typing import Any

from .io import ensure_dir


class RunLogger:
    """Append-only JSONL event log (one write per event, no full-file rewrites)."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        ensure_dir(self.path.parent)
        self.events: list[dict[str, Any]] = []
        self.started = time.time()
        self.path.write_text("", encoding="utf-8")

    def log(self, stage: str, **payload: Any) -> None:
        event = {"ts": round(time.time() - self.started, 3), "stage": stage, **payload}
        self.events.append(event)
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(event, ensure_ascii=False, default=str) + "\n")

    def flush(self) -> None:
        return None
