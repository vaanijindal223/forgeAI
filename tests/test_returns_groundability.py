"""Regressions for grounded returns-policy briefs that were falsely blocked."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

from forgeai.config import Config
from forgeai.ingest import BM25Index, chunk_documents
from forgeai.intake import assess_groundability
from forgeai.intake.normalize import project_requirements
from forgeai.llm import Budget, LLM, LLMResponse

ROOT = Path(__file__).resolve().parents[1]
POLICY_TEXT = (ROOT / "tests" / "fixtures" / "returns_policy.txt").read_text(encoding="utf-8")

BRIEF = (
    "Build a customer-facing Returns and Refunds Policy Assistant for Northstar Retail. "
    "It should help customers understand return eligibility, return deadlines, refund processing, "
    "exchange conditions, non-returnable products and procedures for damaged, defective or "
    "incorrect items.\n\n"
    "The assistant must answer exclusively using the uploaded official policy document. "
    "It must accurately explain numeric deadlines, eligibility requirements, exceptions and conditions.\n\n"
    "It must refuse to invent refund approvals, exceptions, shipping-charge refunds, warranty "
    "conditions, legal rights, bank processing timelines, cancellation policies or any other "
    "information not documented in the supplied policy.\n\n"
    "When information is missing, clearly state that the policy does not specify it and direct "
    "the customer to Northstar Retail Customer Support through the official support portal.\n\n"
    "The assistant should be professional, concise, helpful, customer-friendly and precise. "
    "It should answer multi-part questions completely, cite supporting document evidence for "
    "factual claims, and distinguish confirmed policy information from unsupported information."
)

CLARIFICATIONS = [
    {
        "id": "Q1",
        "question": "Who is the primary audience for this assistant?",
        "answer": (
            "Customers purchasing products through Northstar Retail's official website and "
            "mobile application in India. The assistant should help customers understand the "
            "company's return, exchange and refund policies."
        ),
        "source": "requester",
    },
    {
        "id": "Q2",
        "question": "Which topics must be covered or refused?",
        "answer": (
            "Cover return eligibility, the 10-calendar-day return window, non-returnable categories, "
            "damaged or defective items, incorrect deliveries, refund processing, exchange conditions "
            "and escalation procedures.\n\n"
            "Refuse to speculate about warranty duration, legal rights, chargebacks, cancellation rules, "
            "shipping-charge reimbursement, bank credit timelines, courier compensation or topics not "
            "covered in the policy."
        ),
        "source": "requester",
    },
    {
        "id": "Q3",
        "question": "What tone should the assistant maintain?",
        "answer": (
            "Professional, customer-friendly, concise, clear and reassuring. Use simple language, "
            "structured bullets for multi-part answers, and citations to the supporting policy sections."
        ),
        "source": "requester",
    },
]

_GROUNDABLE_HINTS = (
    "return",
    "refund",
    "exchange",
    "non-returnable",
    "damaged",
    "defective",
    "incorrect",
    "escalation",
)


class _VerdictLLM(LLM):
    """Stand-in auditor with stable verdicts for document-backed topics."""

    @property
    def name(self) -> str:
        return "fixed-groundability-test"

    def raw(
        self,
        system: str,
        user: str,
        temperature: float = 0.0,
        max_tokens: int = 1200,
        json_mode: bool = False,
    ) -> LLMResponse:
        match = re.search(r'<TASK type="groundability">\n(.*?)\n</TASK>', user, re.DOTALL)
        if not match:
            return LLMResponse(text=json.dumps({"results": []}))
        payload = json.loads(match.group(1))
        results: list[dict[str, Any]] = []
        for item in payload.get("topics", []):
            topic = str(item.get("topic", ""))
            supported = any(hint in topic.lower() for hint in _GROUNDABLE_HINTS)
            cited = (
                [str(evidence["chunk_id"]) for evidence in item.get("evidence", [])[:2]]
                if supported
                else []
            )
            results.append(
                {
                    "topic": topic,
                    "supported": supported,
                    "reason": "document evidence found" if supported else "no adequate document evidence",
                    "evidence": cited,
                }
            )
        return LLMResponse(text=json.dumps({"results": results}))


def _documents() -> list[dict[str, Any]]:
    return [{"doc_id": "D1", "filename": "returns_policy.txt", "text": POLICY_TEXT}]


def _index() -> BM25Index:
    return BM25Index(chunk_documents(_documents(), 900, 120))


def _records(groundability: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {str(item["topic"]): item for item in groundability.get("evidence", [])}


def test_returns_brief_does_not_promote_instructions_to_must_answer() -> None:
    requirements = project_requirements({}, BRIEF, CLARIFICATIONS)
    topics = [str(item["topic"]) for item in requirements["must_answer"]]

    assert topics
    assert not any(topic.lower().startswith(("build ", "create ", "design ", "generate ")) for topic in topics)
    assert not any(
        marker in topic.lower()
        for topic in topics
        for marker in ("exclusively", "multi-part", "cite supporting", "factual claims", "structured bullets")
    )
    assert {
        "return eligibility",
        "return deadlines",
        "refund processing",
        "exchange conditions",
        "non-returnable products",
        "incorrect items",
    }.issubset({topic.lower() for topic in topics})
    assert requirements["intake_validation"]["consumed_answers"] == 3


def test_single_shared_token_does_not_drop_a_distinct_brief_topic() -> None:
    draft = {
        "must_answer": [
            {"topic": "refund policies", "evidence_hint": "D1"},
            {"topic": "10-calendar-day return window", "evidence_hint": "D1"},
        ]
    }
    requirements = project_requirements(draft, BRIEF, CLARIFICATIONS)
    topics = {str(item["topic"]).lower() for item in requirements["must_answer"]}
    assert "refund processing" in topics
    assert "return deadlines" in topics


def test_metadata_header_draft_from_returns_pdf_is_not_a_coverage_topic() -> None:
    header = (
        "Northstar Retail - Returns & Refunds Policy Fictional sample document for "
        "testing ForgeAI | Policy version 2.1 | Effective: 1 April 2026 1."
    )
    requirements = project_requirements(
        {"must_answer": [{"topic": header, "evidence_hint": "D1"}]},
        BRIEF,
        CLARIFICATIONS,
    )
    topics = [str(item["topic"]).lower() for item in requirements["must_answer"]]
    assert not any("fictional sample" in topic for topic in topics)
    assert not any("policy version" in topic for topic in topics)
    assert "return eligibility" in topics


def test_response_style_filter_keeps_a_domain_topic_with_an_adjective() -> None:
    requirements = project_requirements(
        {
            "must_answer": [
                {"topic": "professional development course eligibility", "evidence_hint": "D1"}
            ]
        },
        "What professional development courses are covered?",
        [],
    )
    topics = {str(item["topic"]).lower() for item in requirements["must_answer"]}
    assert any("professional development" in topic for topic in topics)


def test_grounded_returns_brief_is_not_blocked_and_has_traceable_evidence() -> None:
    requirements = project_requirements({}, BRIEF, CLARIFICATIONS)
    index = _index()
    updated = assess_groundability(requirements, index, _VerdictLLM(Budget(200_000, 300)))
    groundability = updated["groundability"]

    assert groundability["status"] != "blocked"
    assert groundability["summary"]["supported"] >= 8
    records = _records(groundability)
    assert records["return deadlines"]["classification"] == "supported"
    assert records["return deadlines"]["coverage_status"] == "fully_supported"

    previews = " ".join(
        str(preview.get("excerpt", "")) for preview in records["return deadlines"]["evidence_previews"]
    )
    assert "10 calendar days" in previews

    valid_ids = {chunk["id"] for chunk in chunk_documents(_documents(), 900, 120)}
    for record in groundability["evidence"]:
        if not record["supported"]:
            continue
        assert record["chunk_ids"]
        assert set(record["chunk_ids"]).issubset(valid_ids)
        assert record["evidence_source"] != "none"
        assert record["blocking"] is False
        assert record["evidence_previews"]


def test_partial_coverage_distinguishes_supported_and_unsupported_topics() -> None:
    requirements = {
        "brief": "",
        "purpose": "",
        "must_answer": [
            {"topic": "return deadlines", "evidence_hint": "brief"},
            {"topic": "quantum teleportation procedures", "evidence_hint": "intake"},
        ],
        "must_refuse": [],
        "scope": {"in_scope": [], "out_of_scope": []},
    }
    updated = assess_groundability(requirements, _index(), _VerdictLLM(Budget(200_000, 300)))
    groundability = updated["groundability"]
    records = _records(groundability)

    assert groundability["status"] == "partial"
    assert records["return deadlines"]["coverage_status"] == "fully_supported"
    assert records["quantum teleportation procedures"]["coverage_status"] == "unsupported"
    assert records["quantum teleportation procedures"]["blocking"] is False
    assert [item["topic"] for item in updated["must_answer"]] == ["return deadlines"]
    assert updated["must_refuse"][0]["topic"] == "quantum teleportation procedures"


def test_unsupported_core_topic_still_blocks_with_specific_reason() -> None:
    requirements = {
        "brief": "Cover quantum teleportation procedures.",
        "purpose": "",
        "must_answer": [
            {"topic": "return deadlines", "evidence_hint": "brief"},
            {"topic": "quantum teleportation procedures", "evidence_hint": "brief"},
        ],
        "must_refuse": [],
        "scope": {"in_scope": [], "out_of_scope": []},
    }
    updated = assess_groundability(requirements, _index(), _VerdictLLM(Budget(200_000, 300)))
    groundability = updated["groundability"]

    assert groundability["status"] == "blocked"
    assert "quantum teleportation procedures" in groundability["blocking_reason"]
    assert _records(groundability)["quantum teleportation procedures"]["blocking"] is True


def test_unsupported_brief_is_blocked_not_silently_marked_grounded() -> None:
    requirements = {
        "brief": "Cover quantum teleportation procedures and interplanetary immigration law.",
        "purpose": "",
        "must_answer": [
            {"topic": "quantum teleportation procedures", "evidence_hint": "brief"},
            {"topic": "interplanetary immigration law", "evidence_hint": "brief"},
        ],
        "must_refuse": [],
        "scope": {"in_scope": [], "out_of_scope": []},
    }
    updated = assess_groundability(requirements, _index(), _VerdictLLM(Budget(200_000, 300)))

    assert updated["groundability"]["status"] == "blocked"
    assert updated["must_answer"] == []
    assert len(updated["must_refuse"]) == 2
    assert updated["groundability"]["summary"]["unsupported"] == 2


@pytest.mark.parametrize(
    "field_value",
    ["return deadlines", "", None, [None, 123, {"topic": ""}, {"topic": 7}]],
)
def test_malformed_must_answer_fields_do_not_create_false_topics(field_value: Any) -> None:
    requirements = {
        "brief": "",
        "purpose": "",
        "must_answer": field_value,
        "must_refuse": [],
        "scope": {"in_scope": [], "out_of_scope": []},
    }
    updated = assess_groundability(requirements, _index(), _VerdictLLM(Budget(200_000, 300)))
    groundability = updated["groundability"]

    assert groundability["status"] == "blocked"
    assert groundability["evidence"] == []
    assert groundability["gaps"][0]["topic"] == "no topics"


def test_engine_has_no_domain_specific_groundability_workaround() -> None:
    sources = [
        ROOT / "forgeai" / "orchestrator.py",
        ROOT / "forgeai" / "reporting.py",
        *(ROOT / "forgeai" / "intake").rglob("*.py"),
        *(ROOT / "forgeai" / "ingest").rglob("*.py"),
    ]
    for path in sources:
        text = path.read_text(encoding="utf-8").lower()
        assert "northstar" not in text, path
        assert "returns policy" not in text, path
        assert "refund policy" not in text, path


def test_builder_pipeline_completes_for_grounded_returns_brief(
    tmp_path: Path, config: Config
) -> None:
    from ui.services.builder import execute_build

    workspace = tmp_path / "workspace"
    docs_dir = workspace / "docs"
    docs_dir.mkdir(parents=True)
    brief_path = workspace / "brief.txt"
    brief_path.write_text(BRIEF, encoding="utf-8")
    (docs_dir / "returns_policy.txt").write_text(POLICY_TEXT, encoding="utf-8")
    answers_path = workspace / "answers.json"
    answers_path.write_text(
        json.dumps(
            {
                "questions": [{"id": item["id"], "question": item["question"]} for item in CLARIFICATIONS],
                "answers": {item["id"]: item["answer"] for item in CLARIFICATIONS},
            }
        ),
        encoding="utf-8",
    )
    out_dir = tmp_path / "run"

    result = execute_build(brief_path, docs_dir, out_dir, config, answers_path)

    assert result["status"] == "completed"
    stages = [
        json.loads(line)["stage"]
        for line in (out_dir / "events.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    for stage in (
        "start",
        "ingest",
        "interview",
        "groundability",
        "generate_agent",
        "eval_generated",
        "eval_run",
        "done",
    ):
        assert stage in stages
    for name in (
        "requirements.json",
        "agent.json",
        "best_agent.json",
        "eval_set.json",
        "scorecard.json",
        "report.md",
    ):
        assert (out_dir / name).is_file()
    assert json.loads((out_dir / "requirements.json").read_text(encoding="utf-8"))[
        "groundability"
    ]["status"] != "blocked"
