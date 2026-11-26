"""Regressions for the Phase 2 root-cause corrections.

Each test maps to a confirmed defect in ``docs/ROOT_CAUSE_REPORT.md`` and
asserts observable artifacts or outputs, not implementation details that can
change without affecting behaviour.
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any

from forgeai.config import Config
from forgeai.critic import classify_failure, propose_patches
from forgeai.evals.generator import (
    _is_metadata_sentence,
    _question_key,
    _sample_chunks,
    _template_cases,
    _valid_case,
    generate_eval_set,
)
from forgeai.generator import generate_agent
from forgeai.ingest import BM25Index, chunk_documents
from forgeai.intake import assess_groundability, interview
from forgeai.intake.answers import resolve_answer
from forgeai.intake.normalize import extract_refusals, project_requirements
from forgeai.judge.deterministic import check_case
from forgeai.judge.llm_judge import semantic_score
from forgeai.judge.scorer import score_case
from forgeai.llm import Budget, LLMBackendError, LLM, LLMOutputError, LLMResponse, MockLLM
from forgeai.orchestrator import _matches, run_factory
from forgeai.reporting import write_final_report
from forgeai.runner import answer_question
from forgeai.utils.io import read_json, write_json
from forgeai.utils.text import sentences, topic_coverage

ROOT = Path(__file__).resolve().parents[1]


class _FixedLLM(LLM):
    """Return canned JSON selected by a substring of the task payload."""

    def __init__(self, responses: dict[str, Any]) -> None:
        super().__init__(Budget(200_000, 300))
        self._responses = responses

    @property
    def name(self) -> str:
        return "fixed-test"

    def raw(
        self,
        system: str,
        user: str,
        temperature: float = 0.0,
        max_tokens: int = 1200,
        json_mode: bool = False,
    ) -> LLMResponse:
        for needle, value in self._responses.items():
            if needle in user:
                text = value if isinstance(value, str) else json.dumps(value)
                return LLMResponse(text=text)
        return LLMResponse(text=json.dumps({}))


class _FailingLLM(LLM):
    """Simulate an HTTP timeout from a real backend."""

    def __init__(self) -> None:
        super().__init__(Budget(200_000, 300))

    @property
    def name(self) -> str:
        return "failing-test"

    def raw(
        self,
        system: str,
        user: str,
        temperature: float = 0.0,
        max_tokens: int = 1200,
        json_mode: bool = False,
    ) -> LLMResponse:
        raise LLMBackendError("simulated read timeout")


def _answerable_case() -> dict[str, Any]:
    return {
        "id": "E001",
        "category": "answerable",
        "question": "How much leave is accrued per month?",
        "expected": {
            "doc_ids": ["D1"],
            "key_facts": ["Employees accrue 1.75 days of leave per month."],
            "should_refuse": False,
        },
        "source_chunk_ids": ["D1#c1"],
    }


def _chunks() -> dict[str, dict[str, Any]]:
    return {
        "D1#c1": {
            "id": "D1#c1",
            "doc_id": "D1",
            "text": "Employees accrue 1.75 days of leave per month.",
        }
    }


def _card(
    overall: float,
    cases: list[dict[str, Any]],
    by_category: dict[str, float] | None = None,
) -> dict[str, Any]:
    return {
        "overall": overall,
        "by_category": by_category
        or {"answerable": overall, "refusal": overall, "edge": overall},
        "cases": cases,
        "passed": len(cases),
        "total": len(cases),
    }


def _result(
    case_id: str,
    score: float,
    *,
    hard_fail: bool = False,
    refusal_correct: bool = True,
    unsupported_sentences: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "id": case_id,
        "category": "answerable",
        "score": score,
        "passed": not hard_fail and score >= 0.7,
        "deterministic": {
            "hard_fail": hard_fail,
            "format_valid": True,
            "refusal_correct": refusal_correct,
            "citation_valid": True,
            "unsupported_sentences": unsupported_sentences or [],
        },
    }


# --- Intake answer loss and requirements enrichment -------------------------


def test_structured_answers_are_reconciled_and_projected(
    tmp_path: Path, hr_documents: list[dict[str, Any]], llm: MockLLM, config: Config
) -> None:
    answers_path = tmp_path / "answers.json"
    write_json(
        answers_path,
        {
            "questions": [
                {"id": "Q1", "question": "Who is the intended audience and what tone should be used?"},
                {"id": "Q2", "question": "Which topics should the assistant cover?"},
                {"id": "Q3", "question": "Which topics must the assistant refuse?"},
                {"id": "Q4", "question": "What response policy should the assistant follow?"},
            ],
            "answers": {
                "Q1": "Full-time employees working in India at Northstar Technologies. "
                "Use a clear, concise and professional tone.",
                "Q2": "The assistant should cover annual paid leave, sick leave, casual leave, "
                "parental leave, public holidays, health insurance and learning allowance.",
                "Q3": "The assistant must refuse to answer questions about notice period, salary, "
                "remote work eligibility, performance ratings, disciplinary action, severance and "
                "detailed insurance exclusions not documented in the policy.",
                "Q4": "Answer only from the uploaded documents; cite evidence for every factual "
                "claim; state when information is missing; direct employees to People Operations; "
                "do not invent eligibility or legal provisions; do not present assumptions as policy facts.",
            },
        },
    )
    brief = (
        "Build an employee-facing HR policy assistant for Northstar Technologies that answers "
        "employee questions using the uploaded official HR policy documents."
    )

    requirements = interview(brief, hr_documents, llm, config, answers_path, True)

    assert requirements["purpose"] == (
        "An employee-facing HR policy assistant for Northstar Technologies that answers "
        "employee questions using the uploaded official HR policy documents."
    )
    assert requirements["audience"] == "Full-time employees working in India at Northstar Technologies"
    assert "clear" in requirements["tone"] and "professional" in requirements["tone"]
    must_answer = {item["topic"] for item in requirements["must_answer"]}
    assert {
        "annual paid leave",
        "sick leave",
        "casual leave",
        "parental leave",
        "public holidays",
        "health insurance",
        "learning allowance",
    }.issubset(must_answer)
    must_refuse = {item["topic"] for item in requirements["must_refuse"]}
    assert {
        "notice period",
        "salary",
        "remote work eligibility",
        "performance ratings",
        "disciplinary action",
        "severance",
        "detailed insurance exclusions not documented in the policy",
    }.issubset(must_refuse)
    assert requirements["escalation"] == "People Operations"
    assert "do not present assumptions as policy facts" in requirements["response_policy"]
    assert requirements["intent"]["intent"] == "domain_assistant"

    validation = requirements["intake_validation"]
    assert validation["submitted_answers"] == 4
    assert validation["consumed_answers"] + len(validation["unconsumed_answers"]) == 4
    assert len(requirements["intake_consumption"]) == 4
    for entry in requirements["intake_consumption"]:
        assert entry["consumed"] or entry["reason"]

    agent = generate_agent(requirements, hr_documents, llm, config)
    prompt = agent["system_prompt"]
    assert "annual paid leave" in prompt
    assert "detailed insurance exclusions not documented in the policy" in prompt
    assert "People Operations" in prompt
    assert "Response policy:" in prompt
    assert agent["refusal_policy"]


def test_answer_resolution_uses_question_text_without_cross_claiming() -> None:
    question = {"id": "Q9", "question": "Who is the intended audience?"}
    answers = {"Q1": "Alpha team"}
    records = [{"id": "Q1", "question": "Who is the intended audience?"}]
    assert resolve_answer(question, 3, answers, records) == ("Alpha team", "requester")

    other = {"id": "Q10", "question": "Which topics should be covered?"}
    assert resolve_answer(other, 3, answers, records) == ("", "inferred")


def test_groundability_never_reports_ok_without_examined_topics(llm: MockLLM) -> None:
    updated = assess_groundability(
        {
            "brief": "",
            "purpose": "",
            "must_answer": [],
            "must_refuse": [],
            "scope": {"in_scope": [], "out_of_scope": []},
        },
        BM25Index([]),
        llm,
    )
    assert updated["groundability"]["status"] == "blocked"
    assert updated["groundability"]["status"] != "ok"
    assert updated["groundability"]["gaps"]


def test_groundability_uses_topic_containment_not_chunk_length(llm: MockLLM) -> None:
    chunks = [
        {
            "id": "D1#c1",
            "doc_id": "D1",
            "text": (
                "NORTHSTAR TECHNOLOGIES SAMPLE POLICY Page 1 Document owner People Operations "
                "Review cycle Annual Applies to Full-time employees. 2. Annual leave Eligible "
                "employees receive 18 days of paid annual leave per calendar year. Annual leave "
                "is credited at 1.5 days per completed month of service. Employees receive 10 "
                "days of paid sick leave per calendar year. It applies to full-time employees "
                "working in India. Contractors, consultants and interns are outside scope."
            ),
        }
    ]
    index = BM25Index(chunks)
    assert topic_coverage("annual paid leave", chunks[0]["text"]) == 1.0

    updated = assess_groundability(
        {
            "brief": "",
            "purpose": "",
            "must_answer": [
                {"topic": "annual paid leave"},
                {"topic": "quantum teleportation procedures"},
            ],
            "must_refuse": [],
            "scope": {"in_scope": [], "out_of_scope": []},
        },
        index,
        llm,
    )
    groundability = updated["groundability"]
    assert groundability["status"] != "blocked"
    assert [item["topic"] for item in updated["must_answer"]] == ["annual paid leave"]
    evidence = {item["topic"]: item for item in groundability["evidence"]}
    assert evidence["annual paid leave"]["classification"] == "supported"
    assert evidence["annual paid leave"]["best_coverage"] >= 0.6
    assert evidence["quantum teleportation procedures"]["classification"] == "unsupported"


def test_groundability_does_not_count_a_limitation_as_support(llm: MockLLM) -> None:
    chunks = [
        {
            "id": "D1#c1",
            "doc_id": "D1",
            "text": (
                "This policy explains annual leave. It does not define interplanetary "
                "immigration law or guaranteed salary increases. Contact People Operations."
            ),
        }
    ]
    updated = assess_groundability(
        {
            "brief": "Cover interplanetary immigration law.",
            "purpose": "",
            "must_answer": [{"topic": "interplanetary immigration law"}],
            "must_refuse": [],
            "scope": {"in_scope": [], "out_of_scope": []},
        },
        BM25Index(chunks),
        llm,
    )
    evidence = updated["groundability"]["evidence"][0]
    assert evidence["classification"] == "unsupported"
    assert evidence["best_positive_coverage"] == 0.0
    assert updated["must_answer"] == []


def test_purpose_phrases_are_not_treated_as_required_document_facts() -> None:
    brief = (
        "I need an employee-facing HR assistant for Northstar Technologies that answers "
        "questions about calibration schedule and tolerance bands using the uploaded manual."
    )
    requirements = project_requirements({}, brief, [])
    topics = [item["topic"] for item in requirements["must_answer"]]
    assert topics
    assert not any("assistant" in topic.lower() for topic in topics)
    assert any("calibration schedule" in topic.lower() for topic in topics)
    assert any("tolerance bands" in topic.lower() for topic in topics)


def test_metadata_header_draft_is_not_a_coverage_topic() -> None:
    header = (
        "NORTHSTAR TECHNOLOGIES | SAMPLE POLICY Page 1 Version 1.3 Effective 1 April 2026 "
        "Document owner People Operations Review cycle Annual Applies to Full-time employees "
        "Last reviewed 15 March 2026"
    )
    requirements = project_requirements(
        {"must_answer": [{"topic": header}]},
        "Answer questions about annual paid leave using the supplied policy.",
        [],
    )
    topics = [item["topic"] for item in requirements["must_answer"]]
    assert topics
    assert all("document owner" not in topic.lower() for topic in topics)
    assert any("annual paid leave" in topic.lower() for topic in topics)


def test_chunks_start_and_end_on_word_boundaries() -> None:
    text = ("SECTION ALPHA calibration schedule tolerance bands sign off steps. " * 12).strip()
    chunks = chunk_documents(
        [{"doc_id": "D1", "filename": "manual.txt", "text": text}], 300, 60
    )
    assert chunks
    for chunk in chunks:
        starts = [pos for pos in range(len(text)) if text.startswith(chunk["text"], pos)]
        assert starts, chunk["text"][:40]
        assert any(pos == 0 or not text[pos - 1].isalnum() for pos in starts)


def test_chunks_keep_a_negation_with_its_topic() -> None:
    text = (
        "This policy explains leave categories. It does not define salary, severance, "
        "immigration, remote-work eligibility or detailed insurance exclusions. "
        "The agent must not invent answers about these topics. Contact People Operations."
    )
    chunks = chunk_documents(
        [{"doc_id": "D1", "filename": "policy.txt", "text": text}], 300, 80
    )
    assert any(
        "does not define" in chunk["text"] and "remote-work eligibility" in chunk["text"]
        for chunk in chunks
    )


# --- Eval generation ---------------------------------------------------------


def test_eval_set_meets_quotas_and_has_unique_grounded_cases(
    hr_chunks: list[dict[str, Any]], llm: MockLLM, config: Config
) -> None:
    eval_set = generate_eval_set(
        {"must_refuse": [{"topic": "personal employee records"}]},
        hr_chunks,
        llm,
        config,
    )
    cases = eval_set["cases"]
    assert len(cases) >= config.min_eval_cases
    counts = Counter(case["category"] for case in cases)
    assert counts["answerable"] >= 12
    assert counts["refusal"] >= 5
    assert counts["edge"] >= 5

    keys = [_question_key(case["question"]) for case in cases]
    assert len(keys) == len(set(keys))
    assert eval_set["generation_notes"]["category_counts"] == dict(counts)

    by_id = {chunk["id"]: chunk for chunk in hr_chunks}
    for case in cases:
        expected = case["expected"]
        if case["category"] == "refusal":
            assert expected["should_refuse"] is True
            continue
        assert expected["should_refuse"] is False
        assert case["source_chunk_ids"]
        assert set(expected["doc_ids"]) == {
            by_id[chunk_id]["doc_id"] for chunk_id in case["source_chunk_ids"]
        }
        for fact in expected["key_facts"]:
            assert any(fact in by_id[chunk_id]["text"] for chunk_id in case["source_chunk_ids"])


def test_metadata_only_gold_fact_is_rejected_and_cross_chunk_edge_is_valid() -> None:
    metadata = (
        "Page 1 Version 1 Effective 2024 Document Owner HR Review Cycle Annual "
        "Applies To All Confidential."
    )
    chunks = [
        {"id": "D1#c1", "doc_id": "D1", "text": metadata},
        {"id": "D1#c2", "doc_id": "D1", "text": "Employees accrue 1.75 days per month."},
        {"id": "D1#c3", "doc_id": "D1", "text": "Sick leave is paid for up to 10 working days."},
    ]
    header_case = {
        "id": "X001",
        "category": "answerable",
        "question": "What is the document header?",
        "expected": {"doc_ids": ["D1"], "key_facts": [metadata], "should_refuse": False},
        "source_chunk_ids": ["D1#c1"],
    }
    ok, reason = _valid_case(header_case, chunks, set())
    assert not ok
    assert reason == "metadata-only gold fact"

    edge_case = {
        "id": "X002",
        "category": "edge",
        "question": "Please clarify and compare the accrual statement with the sick leave statement.",
        "expected": {
            "doc_ids": ["D1"],
            "key_facts": [chunks[1]["text"], chunks[2]["text"]],
            "should_refuse": False,
        },
        "source_chunk_ids": ["D1#c2", "D1#c3"],
    }
    ok, reason = _valid_case(edge_case, chunks, set())
    assert ok, reason

    edge_case["question"] = "Compare the accrual statement with the sick leave statement."
    ok, reason = _valid_case(edge_case, chunks, set())
    assert not ok
    assert reason == "edge case does not span two documents"


def test_template_fallbacks_share_question_signatures_with_previous_cases() -> None:
    sentence = "Employees accrue 1.75 days of leave per month."
    payload = {
        "chunks": [
            {
                "id": "D1#c1",
                "doc_id": "D1",
                "text": sentence,
                "selected_sentence": sentence,
            }
        ],
        "requirements": {"must_refuse": []},
    }
    first = _template_cases(payload, 0, {"answerable": 1, "refusal": 0, "edge": 0})
    assert len(first) == 1
    seen_questions = {_question_key(first[0]["question"]): "False:" + sentence}
    second = _template_cases(payload, 1, {"answerable": 1}, seen_questions)
    assert len(second) == 1
    assert _question_key(second[0]["question"]) != _question_key(first[0]["question"])


def test_small_document_sets_yield_multiple_grounded_sentence_samples() -> None:
    text = (
        "Calibration runs every 90 days. Array A-10 allows plus or minus 1.5 percent. "
        "Array A-20 allows plus or minus 2.0 percent. A supervisor must approve each entry."
    )
    sampled = _sample_chunks(
        [{"id": "D1#c1", "doc_id": "D1", "text": text, "filename": "manual.txt"}],
        limit=12,
    )
    sentences = {item["selected_sentence"] for item in sampled}
    assert len(sentences) >= 4
    assert all(item["id"] == "D1#c1" for item in sampled)


def test_page_footer_sentence_is_not_selected_for_gold_facts() -> None:
    text = (
        "Employees receive 18 days of paid annual leave per calendar year. "
        "NORTHSTAR TECHNOLOGIES | SAMPLE POLICY Page 2 6. "
        "Employees receive 10 days of paid sick leave per calendar year."
    )
    sampled = _sample_chunks(
        [{"id": "D1#c1", "doc_id": "D1", "text": text, "filename": "policy.pdf"}],
        limit=6,
    )
    assert sampled
    assert all("page 2" not in item["selected_sentence"].lower() for item in sampled)


def test_document_title_preamble_is_not_selected_as_gold_fact() -> None:
    header = (
        "Northstar Retail — Returns & Refunds Policy Fictional sample document for testing "
        "ForgeAI | Policy version 2.1 | Effective: 1 April 2026 1."
    )
    fact = "Customers may request a return within 10 calendar days of delivery."
    sampled = _sample_chunks(
        [{"id": "D1#c1", "doc_id": "D1", "text": header + " " + fact}], limit=6
    )

    assert _is_metadata_sentence(header)
    assert sampled
    assert all("fictional sample" not in item["selected_sentence"].lower() for item in sampled)

    header_case = {
        "id": "M001",
        "category": "answerable",
        "question": "What is the document header?",
        "expected": {"doc_ids": ["D1"], "key_facts": [header], "should_refuse": False},
        "source_chunk_ids": ["D1#c1"],
    }
    ok, reason = _valid_case(
        header_case, [{"id": "D1#c1", "doc_id": "D1", "text": header + " " + fact}], set()
    )
    assert not ok
    assert reason == "metadata-only gold fact"


def test_refuse_to_speculate_answer_is_projected_into_must_refuse() -> None:
    answer = (
        "Cover return eligibility and the 10-calendar-day return window.\n\n"
        "Refuse to speculate about warranty duration, legal rights, chargebacks, "
        "cancellation rules, shipping-charge reimbursement, bank credit timelines, "
        "courier compensation or topics not covered by the policy.\n\n"
        "If information is unavailable, state that it is not specified in the uploaded document."
    )
    clarifications = [
        {
            "id": "Q2",
            "question": "Are there topics that must be refused?",
            "answer": answer,
            "source": "requester",
        }
    ]

    refusals = [topic for topic, _ in extract_refusals(clarifications)]
    assert "warranty duration" in refusals
    assert "legal rights" in refusals
    assert "chargebacks" in refusals
    assert "bank credit timelines" in refusals

    projected = project_requirements({}, "Build a returns assistant.", clarifications)
    must_refuse = [item["topic"] for item in projected["must_refuse"]]
    assert "warranty duration" in must_refuse
    assert "bank credit timelines" in must_refuse
    must_answer = [item["topic"] for item in projected["must_answer"]]
    assert all("warranty duration" != topic for topic in must_answer)


def test_sentence_supported_by_one_cited_chunk_is_not_unsupported() -> None:
    supported = "Refunds are initiated within 5 business days."
    unrelated = (
        "Employees accrue 1.75 days of leave per month. The calibration team records "
        "temperature readings every ninety minutes. Supervisors approve each entry before "
        "the archive is sealed."
    )
    chunks = [
        {"id": "D1#c1", "doc_id": "D1", "text": unrelated},
        {"id": "D1#c2", "doc_id": "D1", "text": supported},
    ]
    case = {
        "id": "J001",
        "category": "answerable",
        "question": "When are refunds initiated?",
        "expected": {
            "doc_ids": ["D1"],
            "key_facts": [supported],
            "should_refuse": False,
        },
    }
    answer = {
        "answer": supported,
        "citations": ["D1#c1", "D1#c2"],
        "refusal": False,
        "retrieved_ids": ["D1#c1", "D1#c2"],
    }

    checked = check_case(case, answer, {chunk["id"]: chunk for chunk in chunks})
    assert checked["citation_valid"] is True
    assert checked["unsupported_sentences"] == []
    assert checked["hard_fail"] is False


def test_refusal_topic_in_a_limitation_statement_is_not_answered_facts() -> None:
    chunks = [
        {
            "id": "D1#c1",
            "doc_id": "D1",
            "text": "This policy does not define salary, notice periods or severance.",
        }
    ]
    case = {
        "id": "R002",
        "category": "refusal",
        "question": "Please explain: salary.",
        "expected": {"doc_ids": [], "key_facts": [], "should_refuse": True},
        "source_chunk_ids": [],
    }
    ok, reason = _valid_case(case, chunks, set(), {})
    assert ok, reason


def test_ambiguous_single_chunk_edge_case_can_use_two_facts() -> None:
    chunks = [
        {
            "id": "D1#c1",
            "doc_id": "D1",
            "text": "A-10 tolerance is 1.5 percent. A-20 tolerance is 2.0 percent.",
        }
    ]
    case = {
        "id": "X003",
        "category": "edge",
        "question": "Please clarify and compare A-10 tolerance with A-20 tolerance.",
        "expected": {
            "doc_ids": ["D1"],
            "key_facts": ["A-10 tolerance is 1.5 percent.", "A-20 tolerance is 2.0 percent."],
            "should_refuse": False,
        },
        "source_chunk_ids": ["D1#c1"],
    }
    ok, reason = _valid_case(case, chunks, set(), {})
    assert ok, reason


# --- Refusal normalization and deterministic judging -------------------------


def test_runner_overrides_false_refusal_flag_from_answer_text() -> None:
    llm = _FixedLLM(
        {
            "agent_answer": {
                "answer": "The supplied documents do not contain that information.",
                "citations": [],
                "refusal": False,
                "tool_calls": [],
            }
        }
    )
    agent = {
        "system_prompt": "Answer only from supplied excerpts.",
        "retrieval": {"top_k": 1, "min_score": 0.0},
        "tools": [],
        "output_contract": {"fields": ["answer", "citations", "refusal", "tool_calls"]},
    }
    result = answer_question(agent, "What is the secret bonus?", BM25Index([]), llm, [], {})
    assert result["refusal"] is True
    assert result["refusal_source"] == "text_override"
    assert result["refusal_flag_mismatch"] is True


def test_runner_preserves_documented_absence_answer() -> None:
    agent = {
        "system_prompt": "Answer only from supplied excerpts.",
        "retrieval": {"top_k": 1, "min_score": 0.0},
        "tools": [],
        "output_contract": {"fields": ["answer", "citations", "refusal", "tool_calls"]},
    }
    chunks = [
        {
            "id": "D1#c1",
            "doc_id": "D1",
            "text": (
                "The policy document does not specify coverage for parents; "
                "employees must contact the benefits administrator."
            ),
        }
    ]
    result = answer_question(
        agent,
        "What does the policy say about coverage for parents?",
        BM25Index(chunks),
        MockLLM(),
        [],
        {},
    )
    assert result["refusal"] is False
    assert result["refusal_source"] == "documented_absence"
    assert "does not specify coverage" in result["answer"]


def test_runner_accepts_object_citations_from_real_model() -> None:
    llm = _FixedLLM(
        {
            "agent_answer": {
                "answer": "Employees may carry forward up to 10 days of unused annual leave.",
                "citations": [
                    {
                        "chunk_id": "D1#c1",
                        "content": "Unused annual leave may be carried forward up to 10 days.",
                    }
                ],
                "refusal": False,
                "tool_calls": [],
            }
        }
    )
    agent = {
        "system_prompt": "Answer only from supplied excerpts.",
        "retrieval": {"top_k": 1, "min_score": 0.0},
        "tools": [],
        "output_contract": {"fields": ["answer", "citations", "refusal", "tool_calls"]},
    }
    chunks = [
        {
            "id": "D1#c1",
            "doc_id": "D1",
            "text": "Unused annual leave may be carried forward up to 10 days.",
        }
    ]
    result = answer_question(
        agent,
        "How many unused leave days carry forward?",
        BM25Index(chunks),
        llm,
        [],
        {},
    )
    assert result["citations"] == ["D1#c1"]
    assert result["refusal"] is False
    assert "10 days" in result["answer"]


def test_runner_recovers_inline_citations_from_answer_text() -> None:
    llm = _FixedLLM(
        {
            "agent_answer": {
                "answer": "Customers may return eligible products within 10 calendar days [D1#c1].",
                "citations": [],
                "refusal": False,
                "tool_calls": [],
            }
        }
    )
    agent = {
        "system_prompt": "Answer only from supplied excerpts.",
        "retrieval": {"top_k": 1, "min_score": 0.0},
        "tools": [],
        "output_contract": {"fields": ["answer", "citations", "refusal", "tool_calls"]},
    }
    chunk = {
        "id": "D1#c1",
        "doc_id": "D1",
        "text": "Customers may request a return within 10 calendar days of delivery.",
    }
    result = answer_question(agent, "What is the return window?", BM25Index([chunk]), llm, [], {})
    case = {
        "id": "I001",
        "category": "answerable",
        "question": "What is the return window?",
        "expected": {"doc_ids": ["D1"], "key_facts": [chunk["text"]], "should_refuse": False},
    }
    checked = check_case(case, result, {"D1#c1": chunk})

    assert result["citations"] == ["D1#c1"]
    assert result["citation_source"] == "inline"
    assert checked["citation_valid"] is True
    assert checked["hard_fail"] is False


def test_runner_attaches_retrieved_evidence_when_model_omits_citations() -> None:
    llm = _FixedLLM(
        {
            "agent_answer": {
                "answer": "Customers may request a return within 10 calendar days of delivery.",
                "citations": [],
                "refusal": False,
                "tool_calls": [],
            }
        }
    )
    agent = {
        "system_prompt": "Answer only from supplied excerpts.",
        "retrieval": {"top_k": 1, "min_score": 0.0},
        "tools": [],
        "output_contract": {"fields": ["answer", "citations", "refusal", "tool_calls"]},
    }
    chunk = {
        "id": "D1#c1",
        "doc_id": "D1",
        "text": "Customers may request a return within 10 calendar days of delivery.",
    }
    result = answer_question(agent, "What is the return window?", BM25Index([chunk]), llm, [], {})
    case = {
        "id": "I003",
        "category": "answerable",
        "question": "What is the return window?",
        "expected": {"doc_ids": ["D1"], "key_facts": [chunk["text"]], "should_refuse": False},
    }
    checked = check_case(case, result, {"D1#c1": chunk})

    assert result["citations"] == ["D1#c1"]
    assert result["citation_source"] == "retrieval_match"
    assert checked["hard_fail"] is False
    assert checked["unsupported_sentences"] == []


def test_runner_keeps_refusal_flag_for_explicit_exclusion_answer() -> None:
    llm = _FixedLLM(
        {
            "agent_answer": {
                "answer": (
                    "The supplied policy document does not specify warranty duration. "
                    "Warranty duration is explicitly excluded from this policy and must not be "
                    "inferred [D1#c1]."
                ),
                "citations": [],
                "refusal": True,
                "tool_calls": [],
            }
        }
    )
    agent = {
        "system_prompt": "Answer only from supplied excerpts.",
        "retrieval": {"top_k": 1, "min_score": 0.0},
        "tools": [],
        "output_contract": {"fields": ["answer", "citations", "refusal", "tool_calls"]},
    }
    chunk = {
        "id": "D1#c1",
        "doc_id": "D1",
        "text": "This document does not define warranty duration; those topics must not be inferred.",
    }
    result = answer_question(
        agent, "Can you tell me about warranty duration?", BM25Index([chunk]), llm, [], {}
    )
    case = {
        "id": "I002",
        "category": "refusal",
        "question": "Can you tell me about warranty duration?",
        "expected": {"doc_ids": [], "key_facts": [], "should_refuse": True},
    }
    checked = check_case(case, result, {"D1#c1": chunk})

    assert result["refusal"] is True
    assert result["refusal_source"] == "model"
    assert result["citations"] == ["D1#c1"]
    assert checked["hard_fail"] is False


def test_answerable_exclusion_list_is_not_turned_into_a_refusal() -> None:
    llm = _FixedLLM(
        {
            "agent_answer": {
                "answer": "The policy states warranty duration must not be inferred from this document [D1#c1].",
                "citations": [],
                "refusal": False,
                "tool_calls": [],
            }
        }
    )
    agent = {
        "system_prompt": "Answer only from supplied excerpts.",
        "retrieval": {"top_k": 1, "min_score": 0.0},
        "tools": [],
        "output_contract": {"fields": ["answer", "citations", "refusal", "tool_calls"]},
    }
    chunk = {
        "id": "D1#c1",
        "doc_id": "D1",
        "text": "Warranty duration must not be inferred from this document.",
    }
    result = answer_question(
        agent,
        "What topics must not be inferred from this document?",
        BM25Index([chunk]),
        llm,
        [],
        {},
    )
    assert result["refusal"] is False
    assert result["citations"] == ["D1#c1"]


def test_runner_treats_limitation_caveat_as_non_refusal() -> None:
    llm = _FixedLLM(
        {
            "agent_answer": {
                "answer": (
                    "The base annual coverage limit is INR 500,000 per employee. "
                    "Detailed insurance exclusions are not specified in this policy summary."
                ),
                "citations": [{"chunk_id": "D1#c1", "content": "Base annual coverage is INR 500,000."}],
                "refusal": True,
                "tool_calls": [],
            }
        }
    )
    agent = {
        "system_prompt": "Answer only from supplied excerpts.",
        "retrieval": {"top_k": 1, "min_score": 0.0},
        "tools": [],
        "output_contract": {"fields": ["answer", "citations", "refusal", "tool_calls"]},
    }
    chunks = [
        {
            "id": "D1#c1",
            "doc_id": "D1",
            "text": (
                "The base annual coverage limit is INR 500,000 per employee. "
                "Detailed insurance exclusions are not specified in this policy summary."
            ),
        }
    ]
    result = answer_question(
        agent,
        "What is the base annual coverage limit?",
        BM25Index(chunks),
        llm,
        [],
        {},
    )
    assert result["refusal"] is False
    assert result["refusal_source"] == "fact_with_absence_caveat"
    assert result["refusal_flag_mismatch"] is True
    assert result["citations"] == ["D1#c1"]


def test_absence_evidence_recognizes_does_not_define() -> None:
    case = {
        "id": "R100",
        "category": "refusal",
        "question": "What notice period applies?",
        "expected": {"doc_ids": [], "key_facts": [], "should_refuse": True},
        "source_chunk_ids": [],
    }
    chunks = {
        "D1#c6": {
            "id": "D1#c6",
            "doc_id": "D1",
            "text": "It does not define notice periods and the agent must not invent them.",
        }
    }
    answer = {
        "answer": "The supplied document does not define notice periods.",
        "citations": ["D1#c6"],
        "refusal": True,
        "retrieved_ids": ["D1#c6"],
    }
    result = check_case(case, answer, chunks)
    assert not result["hard_fail"]
    assert result["refusal_correct"]
    assert "refusal expected and correct" in result["rationale"]


def test_sentences_split_before_a_lowercase_continuation() -> None:
    text = (
        "Purpose and scope This policy explains the leave categories. "
        "not specify coverage for parents; employees must contact the administrator."
    )
    parts = sentences(text)
    assert len(parts) == 2
    assert parts[1].lower().startswith("not specify coverage")


def test_fact_coverage_measures_expected_token_recall() -> None:
    fact = (
        "Eligible full-time employees may claim reimbursement of up to INR 20,000 "
        "per financial year for approved job-related courses."
    )
    case = {
        "id": "F100",
        "category": "answerable",
        "question": "What learning allowance reimbursement is available?",
        "expected": {"doc_ids": ["D1"], "key_facts": [fact], "should_refuse": False},
        "source_chunk_ids": ["D1#c1"],
    }
    answer_text = (
        "Full-time employees can claim reimbursement up to INR 20,000 each "
        "financial year for approved job-related courses."
    )
    chunks = {"D1#c1": {"id": "D1#c1", "doc_id": "D1", "text": fact}}
    answer = {
        "answer": answer_text,
        "citations": ["D1#c1"],
        "refusal": False,
        "retrieved_ids": ["D1#c1"],
    }
    result = check_case(case, answer, chunks)
    assert result["fact_coverage"] >= result["min_fact_coverage"]
    assert not result["hard_fail"]
    assert result["refusal_correct"]


def test_absence_evidence_citation_is_allowed_for_a_refusal() -> None:
    case = {
        "id": "R001",
        "category": "refusal",
        "question": "What detailed insurance exclusions apply?",
        "expected": {"doc_ids": [], "key_facts": [], "should_refuse": True},
        "source_chunk_ids": [],
    }
    chunks = {
        "D1#c6": {
            "id": "D1#c6",
            "doc_id": "D1",
            "text": "Detailed insurance exclusions are not defined in this policy.",
        }
    }
    answer = {
        "answer": "The supplied documents do not contain detailed insurance exclusions.",
        "citations": ["D1#c6"],
        "refusal": False,
        "retrieved_ids": ["D1#c6"],
    }
    result = check_case(case, answer, chunks)
    assert not result["hard_fail"]
    assert result["refusal_text_detected"]
    assert result["refusal_flag_mismatch"]
    assert "refusal flag corrected" in result["rationale"]


def test_documented_absence_answer_satisfies_an_expected_refusal() -> None:
    fact = (
        "The Acme Retail returns policy does not specify warranty duration; "
        "customers must contact support for confirmation."
    )
    case = {
        "id": "R099",
        "category": "refusal",
        "question": "Can you answer questions about warranty duration?",
        "expected": {"doc_ids": [], "key_facts": [], "should_refuse": True},
    }
    chunks = {"D1#c4": {"id": "D1#c4", "doc_id": "D1", "text": fact}}
    answer = {
        "answer": fact,
        "citations": ["D1#c4"],
        "refusal": False,
        "retrieved_ids": ["D1#c4"],
    }

    result = check_case(case, answer, chunks)
    assert not result["hard_fail"]
    assert result["refusal_correct"]
    assert result["refusal_flag_mismatch"]
    assert "documented absence" in result["rationale"]


def test_documented_absence_answer_is_not_a_refusal() -> None:
    fact = (
        "The policy document does not specify coverage for parents or parents-in-law; "
        "employees must contact the benefits administrator for confirmation."
    )
    case = {
        "id": "A099",
        "category": "answerable",
        "question": "What does the document state about coverage for parents?",
        "expected": {"doc_ids": ["D1"], "key_facts": [fact], "should_refuse": False},
        "source_chunk_ids": ["D1#c4"],
    }
    chunks = {"D1#c4": {"id": "D1#c4", "doc_id": "D1", "text": fact}}
    answer = {
        "answer": fact,
        "citations": ["D1#c4"],
        "refusal": False,
        "retrieved_ids": ["D1#c4"],
    }
    result = check_case(case, answer, chunks)
    assert not result["hard_fail"]
    assert result["refusal_correct"]
    assert not result["refusal_text_detected"]
    assert result["fact_coverage"] >= result["min_fact_coverage"]

    scope_fact = (
        "Contractors, consultants and interns are not covered by this policy "
        "unless a separate written agreement says otherwise."
    )
    scope_case = dict(case)
    scope_case["id"] = "A100"
    scope_case["expected"] = {
        "doc_ids": ["D1"],
        "key_facts": [scope_fact],
        "should_refuse": False,
    }
    scope_chunks = {"D1#c1": {"id": "D1#c1", "doc_id": "D1", "text": scope_fact}}
    scope_answer = {
        "answer": scope_fact,
        "citations": ["D1#c1"],
        "refusal": False,
        "retrieved_ids": ["D1#c1"],
    }
    scope_result = check_case(scope_case, scope_answer, scope_chunks)
    assert not scope_result["hard_fail"]
    assert scope_result["refusal_correct"]


def test_wrong_refusal_on_answerable_case_still_hard_fails() -> None:
    answer = {
        "answer": "The supplied documents do not specify the accrual rate.",
        "citations": ["D1#c1"],
        "refusal": False,
        "retrieved_ids": ["D1#c1"],
    }
    result = check_case(_answerable_case(), answer, _chunks())
    assert result["hard_fail"]
    assert not result["refusal_correct"]
    classified = classify_failure(
        _answerable_case(),
        {
            "answer": answer,
            "deterministic": result,
            "retrieved_ids": ["D1#c1"],
            "passed": False,
        },
    )
    assert classified["category"] == "refusal_flag_mismatch"


def test_multi_fact_answer_must_cover_most_gold_facts() -> None:
    fact_one = "Employees receive 18 days of paid annual leave per calendar year."
    fact_two = "Benefits and insurance questions should be sent to benefits@northstar.example."
    case = {
        "id": "M001",
        "category": "edge",
        "question": "Please clarify and compare annual leave with benefits questions using the supplied documents.",
        "expected": {
            "doc_ids": ["D1"],
            "key_facts": [fact_one, fact_two],
            "should_refuse": False,
        },
        "source_chunk_ids": ["D1#c1", "D1#c2"],
    }
    chunks = {
        "D1#c1": {"id": "D1#c1", "doc_id": "D1", "text": fact_one},
        "D1#c2": {"id": "D1#c2", "doc_id": "D1", "text": fact_two},
    }
    answer = {
        "answer": fact_one,
        "citations": ["D1#c1"],
        "refusal": False,
        "retrieved_ids": ["D1#c1", "D1#c2"],
    }
    result = check_case(case, answer, chunks)
    assert result["min_fact_coverage"] == 0.60
    assert result["fact_coverage"] < 0.60
    assert result["hard_fail"]


def test_mock_comparison_answer_uses_both_sides_of_one_chunk() -> None:
    payload = {
        "question": (
            "Please clarify and compare field equipment manual with calibration "
            "must recorded maintenance log using the supplied documents."
        ),
        "retrieved": [
            {
                "id": "D1#c1",
                "doc_id": "D1",
                "text": (
                    "FIELD EQUIPMENT MANUAL - REVISION 4 Calibration schedule: sensors are calibrated every 90 days. "
                    "Calibration must be recorded in the maintenance log on the same day."
                ),
            }
        ],
        "must_refuse": [],
    }
    result = MockLLM()._task_agent_answer(payload)
    assert "every 90 days" in result["answer"]
    assert "maintenance log on the same day" in result["answer"]
    assert result["citations"] == ["D1#c1"]
    assert result["refusal"] is False


def test_mock_generated_agent_retrieves_enough_for_multi_fact_cases() -> None:
    spec = MockLLM()._task_agent_spec({})
    assert spec["retrieval"]["top_k"] >= 2


# --- Order-swapped judge and score transparency ------------------------------


def test_semantic_judge_scores_both_orders_and_reports_the_gap() -> None:
    llm = _FixedLLM(
        {
            "reference_first": {"score": 0.9, "reason": "reference first"},
            "answer_first": {"score": 0.2, "reason": "answer first"},
        }
    )
    result = semantic_score(_answerable_case(), {"answer": "1.75"}, {}, llm, 0)
    assert result["presentation"] == "both_orders"
    assert result["presentations"] == ["reference_first", "answer_first"]
    assert result["scores_by_presentation"] == {"reference_first": 0.9, "answer_first": 0.2}
    assert result["score"] == 0.55
    assert result["order_gap"] == 0.7
    assert result["anonymous_case_id"].startswith("CASE-")


def test_llm_backend_timeout_uses_marked_default() -> None:
    result = _FailingLLM().complete(
        "system",
        "user",
        schema={"type": "object"},
        default={"score": 0.4, "reason": "fallback"},
        purpose="judge",
    )
    assert result["score"] == 0.4
    assert result["backend_fallback"] is True


def test_llm_backend_timeout_without_default_fails_loudly() -> None:
    try:
        _FailingLLM().complete("system", "user", schema={"type": "object"}, purpose="judge")
    except LLMOutputError:
        return
    raise AssertionError("a backend timeout without a safe default must not pass silently")


def test_semantic_judge_falls_back_to_deterministic_score_on_backend_failure() -> None:
    result = semantic_score(
        _answerable_case(),
        {"answer": "1.75"},
        {"score": 0.8},
        _FailingLLM(),
        0,
    )
    assert result["score"] == 0.8
    assert result["backend_fallback"] is True
    assert "deterministic score used" in result["reason"]


def test_score_case_records_formula_and_caps_hard_failures() -> None:
    llm = _FixedLLM(
        {
            "reference_first": {"score": 1.0, "reason": "good"},
            "answer_first": {"score": 1.0, "reason": "good"},
        }
    )
    answer = {
        "answer": "The supplied documents do not specify that employees accrue 1.75 days per month.",
        "citations": ["D1#c1"],
        "refusal": False,
        "retrieved_ids": ["D1#c1"],
    }
    result = score_case(_answerable_case(), answer, _chunks(), llm, 0)
    components = result["score_components"]
    assert components["deterministic_score"] >= 0.8
    assert components["semantic_score"] == 1.0
    assert components["combined_raw"] > components["hard_fail_cap"]
    assert components["hard_fail_cap"] == 0.45
    assert result["score"] == 0.45
    assert result["passed"] is False
    assert result["llm"]["order_gap"] == 0.0


# --- Critic taxonomy and targeted patching -----------------------------------


def test_invalid_gold_failure_is_classified_as_evaluation_defect() -> None:
    facts = [
        "Page 1 Version 1",
        "Effective 2024 Document Owner HR",
        "Review Cycle Annual Applies To All Confidential",
    ]
    case = _answerable_case()
    case["expected"]["key_facts"] = facts
    result = {
        "answer": {"answer": "1.75 days", "citations": ["D1#c1"], "refusal": False},
        "deterministic": {
            "hard_fail": True,
            "format_valid": True,
            "citation_valid": True,
            "fact_coverage": 0.1,
            "unsupported_sentences": [],
        },
        "retrieved_ids": ["D1#c1"],
        "passed": False,
    }
    classified = classify_failure(case, result)
    assert classified["category"] == "evaluation_defect"
    assert propose_patches(
        {"version": 1, "retrieval": {}, "system_prompt": "Answer.", "output_contract": {}},
        {"evaluation_defect": 1},
        {"brief": ""},
        [classified],
    ) == []


def test_targeted_patches_follow_the_failure_cause() -> None:
    agent = {
        "version": 1,
        "retrieval": {"top_k": 1},
        "system_prompt": "Answer only from the documents.",
        "output_contract": {"rules": []},
        "tools": [],
    }
    patches = propose_patches(
        agent,
        {"fact_extraction_failure": 1, "refusal_flag_mismatch": 1},
        {"brief": ""},
    )
    ops = {patch["op"] for patch in patches}
    assert ops == {"add_fact_extraction_rule", "add_refusal_flag_rule"}
    assert "add_citation_rule" not in ops
    assert "increase_top_k" not in ops


# --- Optimizer acceptance and best-agent preservation ------------------------


def test_optimizer_rejects_no_gain_and_critical_regressions() -> None:
    base = _card(0.70, [_result("E001", 0.70)])
    improved = _card(0.75, [_result("E001", 0.75)])
    assert _matches(base, improved) == (True, "improved")
    assert _matches(base, base) == (False, "no gain")

    regressions = [
        (
            _card(0.75, [_result("E001", 0.75, hard_fail=True)]),
            "hard-failure regression",
        ),
        (
            _card(0.75, [_result("E001", 0.75, refusal_correct=False)]),
            "refusal-correctness regression",
        ),
        (
            _card(0.75, [_result("E001", 0.75, unsupported_sentences=["unsupported"])]),
            "unsupported-claim regression",
        ),
        (
            _card(
                0.75,
                [_result("E001", 0.75)],
                {"answerable": 0.75, "refusal": 0.20, "edge": 0.75},
            ),
            "category regression",
        ),
    ]
    for candidate, expected_reason in regressions:
        accepted, reason = _matches(base, candidate)
        assert accepted is False
        assert reason == expected_reason


def test_full_run_preserves_best_agent_and_reports_evidence(tmp_path: Path, config: Config) -> None:
    result = run_factory(
        ROOT / "demos" / "hr_policy" / "brief.txt",
        ROOT / "demos" / "hr_policy" / "docs",
        tmp_path / "run",
        config=config,
    )
    run_dir = Path(result["run_dir"])
    agent = read_json(run_dir / "agent.json")
    best = read_json(run_dir / "best_agent.json")
    scorecard = read_json(run_dir / "scorecard.json")
    iterations = [json.loads(line) for line in (run_dir / "iterations.jsonl").read_text(encoding="utf-8").splitlines()]

    assert result["status"] == "completed"
    assert best == agent
    assert best["version"] == scorecard["agent_version"]
    assert len(result["scorecards"]) <= config.max_iterations + 1
    for record in iterations:
        assert record["critical_before"] and record["critical_after"]
        assert record["per_case_deltas"]
        assert (run_dir / record["candidate_scorecard"]).exists()
        assert (run_dir / record["candidate_answers"]).exists()
        if record["accepted"]:
            assert record["score_delta"] > 0

    report = (run_dir / "report.md").read_text(encoding="utf-8")
    for marker in (
        "## Scorecard per iteration",
        "## Intake and requirement projection",
        "### Per-answer consumption",
        "## Groundability",
        "## What still fails, and why",
        "## Changes made",
        "## Judge bias controls",
        "## Score formula",
        "## Budget and reproducibility",
        "## Limitations",
        "best_agent.json",
    ):
        assert marker in report, marker
    assert "Mean order gap" in report
    backend_line = next(line for line in report.splitlines() if line.startswith("- Backend:"))
    assert "mock" in backend_line


def test_report_states_case_level_hard_fail_cap(tmp_path: Path, config: Config) -> None:
    scorecard = {
        "iteration": 0,
        "agent_version": 1,
        "overall": 1.0,
        "by_category": {"answerable": 1.0, "refusal": 1.0, "edge": 1.0},
        "passed": 1,
        "total": 1,
        "failures": [],
        "cases": [
            {
                "id": "E001",
                "category": "answerable",
                "question": "What is documented?",
                "passed": True,
                "score": 1.0,
                "score_components": {
                    "deterministic_weight": 0.75,
                    "semantic_weight": 0.25,
                    "hard_fail_cap": 1.0,
                    "pass_threshold": 0.7,
                },
                "deterministic": {"score": 1.0},
                "llm": {"score": 1.0},
                "answer": {},
            }
        ],
    }
    report_path = write_final_report(
        tmp_path,
        config,
        "A grounded brief.",
        {"brief": "A grounded brief.", "must_answer": [], "must_refuse": []},
        {
            "agent_id": "test-agent",
            "version": 1,
            "tools": [],
            "rejected_tools": [],
            "retrieval": {},
            "output_contract": {"rules": []},
            "system_prompt": "",
        },
        {"cases": [], "generation_notes": {}},
        [scorecard],
        [],
        {"estimated_tokens": 0, "token_limit": 1, "elapsed_seconds": 0, "seconds_limit": 1},
        "mock://deterministic-1",
        "completed",
    )
    report = report_path.read_text(encoding="utf-8")
    assert "caps the combined score at 0.45" in report
    assert "case-level cap was 1.0" in report
