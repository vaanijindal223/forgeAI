"""Playground service tests against real agent artifacts and the generic runner."""

from __future__ import annotations

from forgeai.config import Config
from ui.services import artifacts, playground


def _config() -> Config:
    return Config(
        backend="mock",
        model="mock",
        seed=17,
        max_questions=5,
        max_iterations=3,
        min_eval_cases=20,
        budget_tokens=200_000,
        budget_seconds=300,
    )


def test_load_context_uses_real_agent_and_documents() -> None:
    run_dir = artifacts.ROOT / "demos" / "ship_spares" / "run"
    docs = run_dir.parent / "docs"
    context = playground.load_context(run_dir, docs)
    assert context["agent"]["agent_id"]
    assert context["documents"]
    assert context["chunks"]
    assert context["index"].chunks
    assert playground.approved_tools(context["agent"]) == ["csv_lookup", "calculator", "current_date"]
    assert playground.output_contract(context["agent"])["fields"] == [
        "answer",
        "citations",
        "refusal",
        "tool_calls",
    ]


def test_ask_returns_runner_evidence_without_network() -> None:
    run_dir = artifacts.ROOT / "demos" / "hr_policy" / "run"
    context = playground.load_context(run_dir, run_dir.parent / "docs")
    result = playground.ask(context, "What does the policy say about annual leave?", _config())
    assert isinstance(result["answer"], str)
    assert isinstance(result["refusal"], bool)
    assert isinstance(result["citations"], list)
    assert isinstance(result["tool_calls"], list)
    assert all("public_http" != call.get("name") for call in result["tool_calls"])


def test_discover_doc_dirs_finds_demo_documents() -> None:
    dirs = playground.discover_doc_dirs()
    assert artifacts.ROOT / "demos" / "hr_policy" / "docs" in dirs
    assert artifacts.ROOT / "demos" / "ship_spares" / "docs" in dirs
