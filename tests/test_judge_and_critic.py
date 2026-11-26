"""Judge hard checks and targeted patch behaviour."""

from __future__ import annotations

from forgeai.critic import apply_patch, classify_failure, propose_patches
from forgeai.judge.deterministic import check_case

CHUNKS = {"D1#c1": {"id": "D1#c1", "doc_id": "D1", "text": "Employees accrue 1.75 days of leave per month."}}


def _case(category="answerable", should_refuse=False):
    return {
        "id": "E001",
        "category": category,
        "question": "How much leave is accrued per month?",
        "expected": {
            "doc_ids": ["D1"],
            "key_facts": ["Employees accrue 1.75 days of leave per month."],
            "should_refuse": should_refuse,
        },
        "source_chunk_ids": ["D1#c1"],
    }


def test_grounded_answer_passes_deterministic_checks():
    answer = {
        "answer": "Employees accrue 1.75 days of leave per month.",
        "citations": ["D1#c1"],
        "refusal": False,
        "retrieved_ids": ["D1#c1"],
    }
    result = check_case(_case(), answer, CHUNKS)
    assert not result["hard_fail"]
    assert result["score"] > 0.85


def test_numeric_fact_coverage_counts_numbers():
    from forgeai.utils.text import lexical_overlap

    assert lexical_overlap("18.25 dollars", "The unit price is $18.25.") > 0.3
    assert lexical_overlap("stock_on_hand: 18", "The stock level is 18 units.") > 0.3


def test_wrong_refusal_hard_fails():
    answer = {"answer": "42 days.", "citations": [], "refusal": True, "retrieved_ids": []}
    assert check_case(_case(), answer, CHUNKS)["hard_fail"]


def test_missing_citation_hard_fails():
    answer = {
        "answer": "Employees accrue 1.75 days of leave per month.",
        "citations": [],
        "refusal": False,
        "retrieved_ids": ["D1#c1"],
    }
    assert check_case(_case(), answer, CHUNKS)["hard_fail"]


def test_failure_classifier_detects_retrieval_miss():
    case = _case()
    result = {
        "deterministic": {"hard_fail": True, "fact_coverage": 0.0},
        "retrieved_ids": ["D2#c1"],
        "passed": False,
    }
    assert classify_failure(case, result)["category"] == "retrieval_miss"


def test_patch_is_targeted_and_versioned():
    agent = {
        "version": 1,
        "retrieval": {"top_k": 1, "chunk_size": 900},
        "system_prompt": "Answer from the documents.",
        "output_contract": {"rules": []},
        "tools": [],
    }
    patches = propose_patches(agent, {"retrieval_miss": 3}, {"brief": ""})
    assert patches[0]["op"] == "increase_top_k"
    updated = apply_patch(agent, patches[0])
    assert updated["retrieval"]["top_k"] == 3
    assert updated["retrieval"]["chunk_size"] == 900
    assert updated["system_prompt"] == agent["system_prompt"]
    assert updated["version"] == 2
