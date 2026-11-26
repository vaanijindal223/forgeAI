"""Retrieval, chunking and tool-gating tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from forgeai.generator import select_tools
from forgeai.ingest import BM25Index, chunk_documents
from forgeai.tools import execute_tool
from forgeai.utils.ids import chunk_id

ROOT = Path(__file__).resolve().parents[1]


def test_chunk_ids_are_stable(hr_documents):
    first = chunk_documents(hr_documents, 900, 120)
    second = chunk_documents(hr_documents, 900, 120)
    assert [c["id"] for c in first] == [c["id"] for c in second]
    assert first[0]["id"] == chunk_id("D1", 0)


def test_bm25_ranks_relevant_chunk_first(hr_chunks):
    index = BM25Index(hr_chunks)
    hits = index.search("annual leave accrual per month", top_k=3)
    assert hits
    assert hits[0]["score"] >= hits[-1]["score"]
    assert "annual leave" in hits[0]["text"].lower() or "leave" in hits[0]["text"].lower()


def test_hr_brief_attaches_no_tools():
    requirements = {
        "brief": "An HR policy assistant for shore staff about leave and benefits. Refuse legal advice.",
        "must_answer": [{"topic": "annual leave", "evidence_hint": "D1"}],
    }
    decision = select_tools(requirements, [{"doc_id": "D1", "kind": "pdf"}])
    assert decision["tools"] == []
    assert {item["name"] for item in decision["rejected_tools"]} == {
        "csv_lookup", "calculator", "current_date", "public_http"
    }


def test_procurement_brief_attaches_only_needed_tools():
    requirements = {
        "brief": (
            "Look up spares in the catalogue CSV, compare supplier prices, calculate totals, "
            "and state stock as of today."
        ),
        "must_answer": [],
    }
    documents = [{"doc_id": "D1", "kind": "csv"}, {"doc_id": "D2", "kind": "pdf"}]
    decision = select_tools(requirements, documents)
    names = {item["name"] for item in decision["tools"]}
    assert names == {"csv_lookup", "calculator", "current_date"}
    assert "public_http" in {item["name"] for item in decision["rejected_tools"]}
    assert all(item["rationale"] for item in decision["tools"])


def test_csv_lookup_finds_catalogue_row():
    from forgeai.ingest import load_documents

    documents = load_documents(ROOT / "demos" / "ship_spares" / "docs")
    result = execute_tool("csv_lookup", {"query": "SP-1004 filter cartridge"}, documents)
    assert "SP-1004" in result
    assert "27.4" in result


def test_calculator_tool_is_bounded():
    assert execute_tool("calculator", {"expression": "12.5 * 3 - 4"}, []) == "33.5000"
    with pytest.raises(ValueError):
        execute_tool("calculator", {"expression": "__import__('os')"}, [])
