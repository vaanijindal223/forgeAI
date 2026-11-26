"""Schema guard tests: malformed model output must not leak into artifacts."""

from __future__ import annotations

import json

import pytest

from forgeai.llm.base import LLM, LLMOutputError, LLMResponse, Budget, _extract_json


class _RecordingLLM(LLM):
    def __init__(self, outputs: list[str]) -> None:
        super().__init__(Budget(10_000, 60))
        self.outputs = outputs
        self.calls = 0

    @property
    def name(self) -> str:
        return "recording"

    def raw(self, system, user, temperature=0.0, max_tokens=100, json_mode=False):
        output = self.outputs[min(self.calls, len(self.outputs) - 1)]
        self.calls += 1
        return LLMResponse(text=output)


SCHEMA = {
    "type": "object",
    "required": ["ok"],
    "properties": {"ok": {"type": "boolean"}},
}


def test_extract_json_from_fenced_output():
    assert _extract_json('```json\n{"ok": true}\n```') == {"ok": True}


def test_schema_valid_output_is_returned_directly():
    llm = _RecordingLLM([json.dumps({"ok": True})])
    assert llm.complete("s", "u", schema=SCHEMA) == {"ok": True}
    assert llm.calls == 1


def test_repair_pass_and_safe_default():
    llm = _RecordingLLM(["not json", json.dumps({"ok": "wrong type"})])
    assert llm.complete("s", "u", schema=SCHEMA, default={"ok": False}) == {"ok": False}
    assert llm.calls == 2


def test_missing_default_raises():
    llm = _RecordingLLM(["garbage"])
    with pytest.raises(LLMOutputError):
        llm.complete("s", "u", schema=SCHEMA)
