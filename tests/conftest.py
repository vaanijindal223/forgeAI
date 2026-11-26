"""Shared pytest fixtures."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from forgeai.config import Config
from forgeai.ingest import chunk_documents, load_documents
from forgeai.llm import Budget, MockLLM


@pytest.fixture
def config() -> Config:
    return Config(
        backend="mock",
        model="mock",
        seed=17,
        max_iterations=3,
        max_questions=5,
        min_eval_cases=20,
        budget_tokens=200_000,
        budget_seconds=300,
    )


@pytest.fixture
def llm() -> MockLLM:
    return MockLLM(Budget(200_000, 300))


@pytest.fixture
def hr_documents():
    return load_documents(ROOT / "demos" / "hr_policy" / "docs")


@pytest.fixture
def hr_chunks(hr_documents):
    return chunk_documents(hr_documents, 900, 120)
