"""Regression tests for audit findings: limits, secrets, tools and missing answers."""

from __future__ import annotations

import json

from forgeai.config import Config
from forgeai.critic import apply_patch, classify_failure, propose_patches
from forgeai.ingest import BM25Index, load_documents
from forgeai.judge.scorer import score_eval_set
from forgeai.llm import MockLLM, Budget
from forgeai.orchestrator import _safe_config  # noqa: F401  (import checked below)
from forgeai.orchestrator import run_factory
from forgeai.runner import answer_question

ROOT = __import__("pathlib").Path(__file__).resolve().parents[1]


def test_config_hard_clamps_assignment_limits():
    config = Config(max_questions=99, max_iterations=99, min_eval_cases=1)
    assert config.max_questions == 5
    assert config.max_iterations == 3
    assert config.min_eval_cases == 20


def test_safe_config_redacts_api_key():
    config = Config(api_key="test-placeholder-value", model="m")
    safe = _safe_config(config)
    assert safe["api_key"] == "***"
    assert json.dumps(safe).find("test-placeholder-value") == -1


def test_missing_answer_is_scored_as_failure(llm):
    case = {
        "id": "E001",
        "category": "answerable",
        "question": "What is the leave accrual?",
        "expected": {"doc_ids": ["D1"], "key_facts": ["1.75 days"], "should_refuse": False},
        "source_chunk_ids": ["D1#c1"],
    }
    results = score_eval_set([case], [], {}, llm)
    assert len(results) == 1
    assert results[0]["passed"] is False
    assert results[0]["score"] == 0.0


def test_unsupported_core_brief_blocks_the_run(tmp_path, config):
    brief = tmp_path / "brief.txt"
    brief.write_text(
        "Build an assistant that answers questions about interstellar spacecraft fuel pricing "
        "using only the supplied HR policy documents.",
        encoding="utf-8",
    )
    result = run_factory(
        brief,
        ROOT / "demos" / "hr_policy" / "docs",
        tmp_path / "run",
        config=config,
    )
    assert result["status"] == "blocked"
    requirements = json.loads((tmp_path / "run" / "requirements.json").read_text(encoding="utf-8"))
    assert requirements["groundability"]["status"] == "blocked"


def test_critic_tool_patch_respects_capability_gate():
    agent = {
        "version": 1,
        "retrieval": {"top_k": 1},
        "system_prompt": "Answer.",
        "output_contract": {"rules": []},
        "tools": [],
        "rejected_tools": [],
    }
    documents = [{"doc_id": "D1", "kind": "pdf"}]
    patches = propose_patches(
        agent,
        {"tool_defect": 1},
        {"brief": "Look up stock in a CSV and calculate totals today.", "must_answer": []},
        documents=documents,
    )
    attached = {tool["name"] for patch in patches for tool in patch.get("after", [])}
    assert "csv_lookup" not in attached  # no CSV document, so csv_lookup cannot be attached
    assert {"calculator", "current_date"}.issubset(attached)


def test_chunk_size_patch_is_forbidden():
    agent = {"version": 1, "retrieval": {"chunk_size": 900, "top_k": 1}}
    try:
        apply_patch(agent, {"op": "decrease_chunk_size", "after": 400})
    except ValueError:
        return
    raise AssertionError("chunk-size patch should not be allowed")


def test_tool_ids_do_not_look_like_retrieval_misses():
    case = {
        "id": "E001",
        "category": "answerable",
        "question": "Stock level?",
        "expected": {"doc_ids": ["D1"], "key_facts": ["60"], "should_refuse": False},
        "source_chunk_ids": ["D1#c1"],
    }
    result = {
        "deterministic": {"hard_fail": True, "fact_coverage": 0.0},
        "retrieved_ids": ["D1#c1", "TOOL#csv_lookup:1"],
        "answer": {"refusal": False},
        "passed": False,
    }
    assert classify_failure(case, result)["category"] != "retrieval_miss"


def test_public_http_requires_explicit_operator_permission():
    llm = MockLLM(Budget(20_000, 60))
    documents = []
    from forgeai.ingest import BM25Index

    agent = {
        "system_prompt": "Answer.",
        "retrieval": {"top_k": 1, "min_score": 0.0},
        "tools": [{"name": "public_http", "rationale": "weather"}],
        "output_contract": {"fields": ["answer", "citations", "refusal", "tool_calls"]},
    }
    result = answer_question(
        agent, "What is the weather?", BM25Index([]), llm, documents, {}, allow_network=False
    )
    assert result["tool_calls"] == []


def test_ship_agent_plans_tools_before_answering():
    llm = MockLLM(Budget(200_000, 300))
    documents = load_documents(ROOT / "demos" / "ship_spares" / "docs")
    from forgeai.ingest import chunk_documents

    index = BM25Index(chunk_documents(documents, 900, 120))
    agent = {
        "system_prompt": "Use tools when needed.",
        "retrieval": {"top_k": 2, "min_score": 0.0},
        "tools": [{"name": "csv_lookup", "rationale": "catalogue rows"}],
        "refusal_policy": "Refuse unsupported questions.",
        "output_contract": {"fields": ["answer", "citations", "refusal", "tool_calls"]},
    }
    result = answer_question(agent, "What is the stock level for SP-1004?", index, llm, documents, {})
    assert result["tool_calls"]
    assert result["tool_calls"][0]["name"] == "csv_lookup"
    evidence = result.get("tool_evidence", {})
    assert evidence
    csv_doc_id = next(doc["doc_id"] for doc in documents if doc.get("kind") == "csv")
    assert any(item.get("doc_id") == csv_doc_id for item in evidence.values())
    assert set(result["citations"]).issubset(set(result["retrieved_ids"]))
