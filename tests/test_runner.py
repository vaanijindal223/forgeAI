"""Generic runner tests."""

from __future__ import annotations

from forgeai.ingest import BM25Index, chunk_documents
from forgeai.runner import answer_question


def test_runner_cites_retrieved_chunks(hr_documents, llm, config):
    chunks = chunk_documents(hr_documents, 900, 120)
    index = BM25Index(chunks)
    agent = {
        "system_prompt": "Answer only from supplied excerpts and cite chunk IDs.",
        "retrieval": {"top_k": 3, "min_score": 0.0},
        "tools": [],
        "refusal_policy": "Refuse unsupported questions.",
        "output_contract": {"format": "json", "fields": ["answer", "citations", "refusal", "tool_calls"], "rules": []},
    }
    result = answer_question(
        agent,
        "How many days of annual leave are accrued per month?",
        index,
        llm,
        hr_documents,
        {"must_refuse": []},
    )
    assert result["citations"]
    assert set(result["citations"]).issubset(set(result["retrieved_ids"]))
    assert "1.75" in result["answer"]
    assert not result["refusal"]
