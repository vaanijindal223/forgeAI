"""Load PDF, CSV and text documents into a uniform structure."""

from __future__ import annotations

import csv
import io
from pathlib import Path
from typing import Any

from pypdf import PdfReader

from ..utils.text import normalize

_SUPPORTED = {".pdf", ".csv", ".txt", ".md"}


def _load_pdf(path: Path) -> str:
    reader = PdfReader(str(path))
    pages = []
    for page in reader.pages:
        pages.append(normalize(page.extract_text() or ""))
    return "\n\n".join(page for page in pages if page)


def _load_csv(path: Path) -> tuple[str, str]:
    """Return a retrieval-friendly rendering and the raw CSV text for tool lookups."""
    raw = path.read_text(encoding="utf-8-sig", errors="replace")
    rows = list(csv.reader(io.StringIO(raw)))
    if not rows:
        return "", raw
    header = rows[0]
    lines = [", ".join(header)]
    for row in rows[1:]:
        values = [f"{name}: {value}" for name, value in zip(header, row) if value]
        lines.append("; ".join(values))
    return "\n".join(lines), raw


def load_documents(folder: str | Path) -> list[dict[str, Any]]:
    """Load every supported document in *folder* with a stable doc_id."""
    root = Path(folder)
    if not root.is_dir():
        raise ValueError(f"Document folder does not exist: {root}")
    paths = sorted(p for p in root.rglob("*") if p.is_file() and p.suffix.lower() in _SUPPORTED)
    if not paths:
        raise ValueError(f"No supported documents found in {root}")
    documents: list[dict[str, Any]] = []
    for index, path in enumerate(paths, start=1):
        suffix = path.suffix.lower()
        raw_csv = ""
        if suffix == ".pdf":
            text = _load_pdf(path)
        elif suffix == ".csv":
            text, raw_csv = _load_csv(path)
        else:
            text = path.read_text(encoding="utf-8", errors="replace")
        documents.append(
            {
                "doc_id": f"D{index}",
                "filename": path.name,
                "kind": suffix.lstrip("."),
                "characters": len(text),
                "text": normalize(text),
                "raw_csv": raw_csv,
            }
        )
    return documents
