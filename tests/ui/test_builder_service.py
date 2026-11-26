"""Upload safety and engine-wrapper tests for the Factory page."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from forgeai.config import Config
from ui.services import builder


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


def test_safe_filename_flattens_paths_and_rejects_unsupported_types() -> None:
    assert builder.safe_filename("..\\docs\\My Policy.md") == "My_Policy.md"
    with pytest.raises(builder.UploadError):
        builder.safe_filename("..\\docs\\payload.exe")
    with pytest.raises(builder.UploadError):
        builder.safe_filename("")


def test_write_uploads_enforces_size_type_and_duplicate_rules(tmp_path: Path) -> None:
    workspace = tmp_path
    files = [
        {"name": "policy.txt", "data": b"policy text"},
        {"name": "catalogue.csv", "data": b"id,name\n1,part\n"},
    ]
    written = builder.write_uploads(files, workspace)
    assert [path.name for path in written] == ["policy.txt", "catalogue.csv"]
    assert all(path.parent.name == "docs" for path in written)

    with pytest.raises(builder.UploadError):
        builder.write_uploads([{"name": "script.exe", "data": b"x"}], workspace / "bad1")
    with pytest.raises(builder.UploadError):
        builder.write_uploads([{"name": "empty.txt", "data": b""}], workspace / "bad2")
    with pytest.raises(builder.UploadError):
        builder.write_uploads([{"name": "a.txt", "data": b"x"}, {"name": "a.txt", "data": b"y"}], workspace / "bad3")


def test_write_answers_uses_question_id_mapping(tmp_path: Path) -> None:
    path = builder.write_answers({"Q1": "yes", "Q2": "no"}, tmp_path)
    assert path is not None
    assert json.loads(path.read_text(encoding="utf-8")) == {"Q1": "yes", "Q2": "no"}


def test_output_dir_is_under_runs_and_does_not_exist(tmp_path: Path) -> None:
    target = builder.output_dir(tmp_path)
    assert target.parent == tmp_path / "runs"
    assert not target.exists()


def test_answer_aliases_cover_common_second_call_ids_without_cross_claiming() -> None:
    questions = [
        {"id": "Ask_Audience", "question": "Who is the audience?"},
        {"id": "Tone", "question": "What tone?"},
    ]
    answers = {"Ask_Audience": "Procurement team", "Tone": "Concise"}
    mapping = builder.answer_aliases(questions, answers)
    assert mapping["Ask_Audience"] == "Procurement team"
    assert mapping["Q1"] == "Procurement team"
    assert mapping["Tone"] == "Concise"
    assert mapping["Q2"] == "Concise"
    assert mapping["question_1"] == "Procurement team"


def test_write_answers_persists_the_previewed_question_contract(tmp_path: Path) -> None:
    questions = [
        {"id": "Q1", "question": "Who is the intended audience?"},
        {"id": "Q2", "question": "Which topics should be covered?"},
    ]
    answers = {"Q1": "Employees", "Q2": "Annual leave"}
    path = builder.write_answers(answers, tmp_path, questions)
    assert path is not None
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["questions"] == questions
    assert payload["answers"] == answers


def test_answer_consumption_reports_unmatched_answers_honestly() -> None:
    requirements = {
        "clarifications": [
            {"source": "requester", "answer": "Procurement team"},
            {"source": "inferred", "answer": "Concise"},
        ]
    }
    answers = {"Ask_Audience": "Procurement team", "Tone": "Concise"}
    assert builder.answer_consumption(requirements, answers) == {
        "submitted": 2,
        "consumed": 1,
    }


def test_prepare_intake_calls_real_interviewer_with_mock_backend(tmp_path: Path) -> None:
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "policy.txt").write_text(
        "Annual leave is 25 days. Benefits include health cover. Legal advice is out of scope.",
        encoding="utf-8",
    )
    brief = "Answer questions about annual leave using only the documents. Refuse legal advice."
    prepared = builder.prepare_intake(brief, docs, _config())
    assert prepared["documents"] == 1
    assert 0 < len(prepared["questions"]) <= 5
    assert all(item["id"] and item["question"] for item in prepared["questions"])
