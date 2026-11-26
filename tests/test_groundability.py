"""Groundability guard tests."""

from __future__ import annotations

from forgeai.ingest import BM25Index
from forgeai.intake import assess_groundability


def test_supported_topics_are_kept(hr_chunks, llm):
    index = BM25Index(hr_chunks)
    requirements = {
        "must_answer": [
            {"topic": "Employees accrue 1.75 days of annual leave for each completed month of service.", "evidence_hint": "D3"}
        ],
        "must_refuse": [],
    }
    updated = assess_groundability(requirements, index, llm)
    assert updated["groundability"]["status"] == "ok"
    assert len(updated["must_answer"]) == 1
    assert updated["must_refuse"] == []


def test_unsupported_topic_becomes_a_refusal(hr_chunks, llm):
    index = BM25Index(hr_chunks)
    requirements = {
        "must_answer": [
            {"topic": "What is the company policy on interstellar space travel reimbursement?", "evidence_hint": "none"}
        ],
        "must_refuse": [],
    }
    updated = assess_groundability(requirements, index, llm)
    assert updated["groundability"]["status"] == "blocked"
    assert updated["must_answer"] == []
    assert updated["must_refuse"][0]["topic"].startswith("What is the company policy")
    assert "groundability gap" in updated["must_refuse"][0]["reason"]
