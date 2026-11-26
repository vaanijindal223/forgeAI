"""Chat integration using the existing generic agent runner."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from forgeai.config import Config
from forgeai.ingest import BM25Index, chunk_documents, load_documents
from forgeai.llm import build_llm
from forgeai.runner import answer_question

from .artifacts import ROOT, read_json

SUPPORTED_SUFFIXES = {".pdf", ".csv", ".txt", ".md"}


def discover_doc_dirs(root: Path | str | None = None) -> list[Path]:
    """Find document folders that actually contain supported source files."""
    base = Path(root) if root is not None else ROOT
    candidates: set[Path] = set()
    for parent in (base / "demos", base / "runs"):
        if not parent.is_dir():
            continue
        for path in parent.rglob("*"):
            if not path.is_dir() or path.name.startswith("."):
                continue
            try:
                has_docs = any(child.suffix.lower() in SUPPORTED_SUFFIXES for child in path.iterdir() if child.is_file())
            except OSError:
                continue
            if has_docs:
                candidates.add(path.resolve())
    return sorted(candidates, key=lambda path: str(path).lower())


def doc_label(path: Path, root: Path | str | None = None) -> str:
    base = Path(root) if root is not None else ROOT
    try:
        return path.resolve().relative_to(base.resolve()).as_posix()
    except ValueError:
        return str(path)


def load_context(run_dir: Path | str, docs_dir: Path | str) -> dict[str, Any]:
    """Load a real agent definition and build its deterministic retrieval index."""
    path = Path(run_dir)
    agent = read_json(path / "agent.json")
    if not isinstance(agent, dict):
        raise ValueError("No valid agent.json was found in this run")
    requirements = read_json(path / "requirements.json") or {}

    documents = load_documents(Path(docs_dir))
    retrieval = agent.get("retrieval", {}) if isinstance(agent.get("retrieval"), dict) else {}
    chunk_size = int(retrieval.get("chunk_size", 900))
    overlap = int(retrieval.get("chunk_overlap", 120))
    chunks = chunk_documents(documents, chunk_size, overlap)
    index = BM25Index(chunks)
    return {
        "agent": agent,
        "requirements": requirements if isinstance(requirements, dict) else {},
        "documents": documents,
        "chunks": chunks,
        "index": index,
        "run_dir": path,
        "docs_dir": Path(docs_dir),
    }


def ask(
    context: dict[str, Any],
    question: str,
    config: Config,
    *,
    allow_network: bool = False,
) -> dict[str, Any]:
    """Call the existing runner; network tools remain opt-in."""
    prompt = str(question).strip()
    if not prompt:
        raise ValueError("Question is empty")
    llm = build_llm(config)
    return answer_question(
        agent=context["agent"],
        question=prompt,
        index=context["index"],
        llm=llm,
        documents=context["documents"],
        requirements=context.get("requirements"),
        allow_network=allow_network,
    )


def output_contract(agent: dict[str, Any]) -> dict[str, Any]:
    """Return the agent's declared contract without inventing defaults."""
    contract = agent.get("output_contract", {})
    return contract if isinstance(contract, dict) else {}


def approved_tools(agent: dict[str, Any]) -> list[str]:
    tools = agent.get("tools", [])
    if not isinstance(tools, list):
        return []
    return [str(tool.get("name", "")) for tool in tools if isinstance(tool, dict) and tool.get("name")]
