"""Minimal generic chat runner: loads any produced agent definition."""

from __future__ import annotations

from pathlib import Path

from ..config import Config, load_config
from ..ingest import BM25Index, chunk_documents, load_documents
from ..llm import build_llm
from ..utils.io import read_json
from .agent_runner import answer_question


def chat(
    agent_path: str | Path,
    docs_dir: str | Path,
    config: Config | None = None,
    allow_network: bool = False,
) -> None:
    """Interactive CLI chat over a generated agent definition."""
    config = config or load_config()
    agent = read_json(agent_path)
    documents = load_documents(docs_dir)
    chunks = chunk_documents(
        documents,
        chunk_size=int(agent["retrieval"]["chunk_size"]),
        overlap=int(agent["retrieval"]["chunk_overlap"]),
    )
    index = BM25Index(chunks)
    llm = build_llm(config)
    requirements_path = Path(agent_path).with_name("requirements.json")
    requirements = read_json(requirements_path) if requirements_path.exists() else None

    print(f"Loaded {Path(agent_path).name} ({llm.name}). Type 'exit' to quit.")
    while True:
        try:
            question = input("\n> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return
        if question.lower() in {"exit", "quit", ":q"}:
            return
        if not question:
            continue
        result = answer_question(agent, question, index, llm, documents, requirements, allow_network)
        print("\n" + result["answer"])
        if result["citations"]:
            print("Citations: " + ", ".join(result["citations"]))
        if result["refusal"]:
            print("[refused]")
