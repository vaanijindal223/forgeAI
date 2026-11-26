"""UI-facing wrappers around the existing intake and factory APIs.

Uploaded files are written to an ignored workspace, then the unmodified
``run_factory`` writes the real run artifacts. This module deliberately does
not reimplement any factory stage.
"""

from __future__ import annotations

import json
import re
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

from forgeai.config import Config
from forgeai.ingest import load_documents
from forgeai.intake import interview
from forgeai.llm import build_llm
from forgeai.orchestrator import run_factory
from forgeai.utils.io import ensure_dir, write_json, write_text

from .artifacts import ROOT

SUPPORTED_EXTENSIONS = frozenset({".pdf", ".csv", ".txt", ".md"})
MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_TOTAL_BYTES = 30 * 1024 * 1024
WORKSPACE_ROOT = ROOT / "runs" / ".ui_work"


class UploadError(ValueError):
    """Raised when an uploaded file is unsafe or unsupported."""


def safe_filename(name: str) -> str:
    """Return a flattened, extension-preserving filename safe for disk writes."""
    raw = Path(str(name)).name
    if not raw or raw in {".", ".."}:
        raise UploadError("A filename is required")
    suffix = Path(raw).suffix.lower()
    if suffix not in SUPPORTED_EXTENSIONS:
        raise UploadError(f"Unsupported file type: {suffix or '(none)'}")
    stem = Path(raw).stem
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("._")[:70]
    if not cleaned:
        raise UploadError("Invalid filename")
    return f"{cleaned}{suffix}"


def create_workspace() -> Path:
    """Create an ignored, unique workspace for one UI build attempt."""
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return ensure_dir(WORKSPACE_ROOT / f"{stamp}_{uuid.uuid4().hex[:8]}")


def write_uploads(files: Iterable[dict[str, Any]], workspace: Path) -> list[Path]:
    """Write uploaded documents into *workspace* with strict size/type checks."""
    target_dir = ensure_dir(workspace / "docs")
    written: list[Path] = []
    total = 0
    seen: set[str] = set()

    for item in files:
        filename = safe_filename(item.get("name", ""))
        if filename in seen:
            raise UploadError(f"Duplicate filename: {filename}")
        seen.add(filename)
        data = bytes(item.get("data", b""))
        if not data:
            raise UploadError(f"Empty file: {filename}")
        if len(data) > MAX_FILE_BYTES:
            raise UploadError(f"File exceeds 10 MB: {filename}")
        total += len(data)
        if total > MAX_TOTAL_BYTES:
            raise UploadError("Uploaded documents exceed 30 MB in total")
        path = target_dir / filename
        path.write_bytes(data)
        written.append(path)
    if not written:
        raise UploadError("Upload at least one PDF, CSV, TXT or MD document")
    return written


def write_brief(brief: str, workspace: Path) -> Path:
    """Persist the exact brief text submitted through the UI."""
    text = str(brief).strip()
    if not text:
        raise ValueError("Brief is empty")
    return write_text(workspace / "brief.txt", text)


def write_answers(
    answers: dict[str, str],
    workspace: Path,
    questions: list[dict[str, str]] | None = None,
) -> Path | None:
    """Persist answers with the previewed question contract.

    Including ``questions`` lets ``run_factory`` reuse the exact IDs the
    requester answered instead of relying on a second model call.  A plain
    ``{id: answer}`` mapping is still written when no question contract is
    supplied, preserving compatibility with older callers.
    """
    if not answers:
        return None
    payload: dict[str, Any] = {str(k): str(v) for k, v in answers.items()}
    if questions:
        payload = {
            "questions": [
                {"id": str(item.get("id", "")), "question": str(item.get("question", ""))}
                for item in questions
                if str(item.get("question", "")).strip()
            ],
            "answers": {str(k): str(v) for k, v in answers.items()},
        }
    return write_json(workspace / "answers.json", payload)


def answer_aliases(questions: list[dict[str, str]], answers: dict[str, str]) -> dict[str, str]:
    """Add conservative ID aliases for the factory's second interview call.

    The engine matches answers by the exact IDs produced by its model. Because
    the UI previews intake with a separate real call, IDs can differ; aliases
    cover common forms without allowing one question to claim another's answer.
    """
    mapping: dict[str, str] = {}
    claimed: dict[str, int] = {}
    for position, question in enumerate(questions, start=1):
        qid = str(question.get("id", "")).strip()
        answer = str(answers.get(qid, "")).strip()
        if not answer:
            continue
        aliases = (
            qid,
            qid.upper(),
            qid.lower(),
            str(position),
            f"Q{position}",
            f"q{position}",
            f"question_{position}",
            f"question-{position}",
            f"clarification_{position}",
        )
        for alias in aliases:
            if not alias or (alias in claimed and claimed[alias] != position):
                continue
            claimed[alias] = position
            mapping[alias] = answer
    return mapping


def answer_consumption(requirements: Any, answers: dict[str, str] | None) -> dict[str, int]:
    """Check the persisted requirements to see if submitted answers were used."""
    if isinstance(requirements, dict) and isinstance(requirements.get("intake_validation"), dict):
        validation = requirements["intake_validation"]
        return {
            "submitted": int(validation.get("submitted_answers", 0) or 0),
            "consumed": int(validation.get("consumed_answers", 0) or 0),
        }
    submitted: list[str] = []
    for value in (answers or {}).values():
        text = str(value).strip()
        if text and text not in submitted:
            submitted.append(text)

    clarifications: list[dict[str, Any]] = []
    if isinstance(requirements, dict):
        clarifications = [
            item for item in requirements.get("clarifications", []) if isinstance(item, dict)
        ]
    consumed = 0
    matched: set[int] = set()
    for answer in submitted:
        for index, item in enumerate(clarifications):
            if index in matched:
                continue
            if item.get("source") == "requester" and str(item.get("answer", "")).strip() == answer:
                matched.add(index)
                consumed += 1
                break
    return {"submitted": len(submitted), "consumed": consumed}


def output_dir(root: Path | str = ROOT) -> Path:
    """Choose a fresh run directory that cannot overwrite an existing run."""
    runs_root = ensure_dir(Path(root) / "runs")
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    candidate = runs_root / f"ui_{stamp}_{uuid.uuid4().hex[:6]}"
    if candidate.exists():
        return runs_root / f"ui_{stamp}_{uuid.uuid4().hex[:10]}"
    return candidate


def prepare_intake(brief: str, docs_dir: Path | str, config: Config) -> dict[str, Any]:
    """Call the real interviewer once to surface its capped questions."""
    documents = load_documents(Path(docs_dir))
    if not documents:
        raise ValueError("No readable documents were found")
    llm = build_llm(config)
    requirements = interview(brief, documents, llm, config, None, True)
    questions = [
        {
            "id": str(item.get("id", "")),
            "question": str(item.get("question", "")),
        }
        for item in requirements.get("clarifications", [])
        if isinstance(item, dict) and item.get("question")
    ][:5]
    return {"requirements": requirements, "questions": questions, "documents": len(documents)}


def execute_build(
    brief_path: Path | str,
    docs_dir: Path | str,
    out_dir: Path | str,
    config: Config,
    answers_path: Path | str | None = None,
) -> dict[str, Any]:
    """Execute the existing factory and return its authoritative result."""
    return run_factory(
        brief_path=brief_path,
        docs_dir=docs_dir,
        out_dir=out_dir,
        config=config,
        answers_path=answers_path,
        unattended=True,
    )
