"""Core LLM interface, budget accounting and the machine-readable task envelope."""

from __future__ import annotations

import json
import re
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

from jsonschema import ValidationError, validate


class LLMOutputError(RuntimeError):
    """Raised when a backend cannot produce schema-valid output within the repair budget."""


class LLMBackendError(RuntimeError):
    """Raised when an LLM transport fails (timeout, connection error, HTTP error)."""


def _backend_fallback(default: Any, exc: LLMBackendError) -> Any:
    """Mark a conservative default as backend-derived so reports stay honest."""
    if isinstance(default, dict):
        value = dict(default)
        value["backend_fallback"] = True
        return value
    return default


@dataclass
class LLMResponse:
    text: str
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass
class Budget:
    """Tracks approximate token and wall-clock spend for a factory run."""

    max_tokens: int
    max_seconds: int
    tokens: int = 0
    started: float = field(default_factory=time.time)

    def account(self, text: str) -> None:
        # ~4 characters per token is a conservative estimate for English prose.
        self.tokens += max(1, len(text or "") // 4)

    @property
    def elapsed(self) -> float:
        return time.time() - self.started

    @property
    def exceeded(self) -> bool:
        return self.tokens >= self.max_tokens or self.elapsed >= self.max_seconds

    def summary(self) -> dict[str, Any]:
        return {
            "estimated_tokens": self.tokens,
            "token_limit": self.max_tokens,
            "elapsed_seconds": round(self.elapsed, 2),
            "seconds_limit": self.max_seconds,
            "exceeded": self.exceeded,
        }


def _extract_json(text: str) -> Any:
    """Extract the first JSON object/array from a model response."""
    cleaned = (text or "").strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.MULTILINE).strip()
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        pass
    starts = [i for i, ch in enumerate(cleaned) if ch in "{["]
    for start in starts:
        opener = cleaned[start]
        closer = "}" if opener == "{" else "]"
        depth, in_string, escaped = 0, False, False
        for pos in range(start, len(cleaned)):
            ch = cleaned[pos]
            if in_string:
                if escaped:
                    escaped = False
                elif ch == "\\":
                    escaped = True
                elif ch == '"':
                    in_string = False
                continue
            if ch == '"':
                in_string = True
            elif ch == opener:
                depth += 1
            elif ch == closer:
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(cleaned[start : pos + 1])
                    except json.JSONDecodeError:
                        break
    raise LLMOutputError("No parseable JSON object or array found in model output")


def task_prompt(task: str, payload: dict[str, Any], instructions: str) -> str:
    """Wrap a prompt in an envelope that both LLMs and the mock backend can parse."""
    body = json.dumps(payload, indent=2, ensure_ascii=False, default=str)
    return f'<TASK type="{task}">\n{body}\n</TASK>\n\n{instructions}'


class LLM(ABC):
    """Abstract backend. All structured calls pass through :meth:`complete`."""

    def __init__(self, budget: Budget | None = None) -> None:
        self.budget = budget or Budget(max_tokens=180_000, max_seconds=1800)

    @property
    @abstractmethod
    def name(self) -> str:
        """Human-readable backend/model identifier recorded in artifacts."""

    @abstractmethod
    def raw(
        self,
        system: str,
        user: str,
        temperature: float = 0.0,
        max_tokens: int = 1200,
        json_mode: bool = False,
    ) -> LLMResponse:
        """Return raw text from the backend."""

    def complete(
        self,
        system: str,
        user: str,
        schema: dict[str, Any] | None = None,
        default: Any = None,
        temperature: float = 0.0,
        max_tokens: int = 1200,
        purpose: str = "",
    ) -> Any:
        """Call the backend and, when a schema is supplied, enforce it with one repair pass."""
        if self.budget.exceeded:
            if schema is not None and default is not None:
                return default
            if schema is None:
                return ""
            raise LLMOutputError("Budget exhausted; no safe fallback available")

        try:
            response = self.raw(system, user, temperature, max_tokens, json_mode=schema is not None)
        except LLMBackendError as exc:
            if schema is not None and default is not None:
                return _backend_fallback(default, exc)
            raise LLMOutputError(f"Backend unavailable ({purpose or 'llm'}): {exc}") from exc
        self.budget.account(system + user + response.text)
        if schema is None:
            return response.text

        error = ""
        try:
            value = _extract_json(response.text)
            validate(instance=value, schema=schema)
            return value
        except (LLMOutputError, ValidationError) as exc:
            error = str(exc)[:600]

        repair_user = (
            "Your previous output failed validation. Return ONLY corrected JSON.\n"
            f"Validation error: {error}\n\nOriginal task:\n{user}"
        )
        try:
            retry = self.raw(system, repair_user, 0.0, max_tokens, json_mode=True)
        except LLMBackendError as exc:
            if default is not None:
                return _backend_fallback(default, exc)
            raise LLMOutputError(f"Backend unavailable during repair ({purpose or 'llm'}): {exc}") from exc
        self.budget.account(repair_user + retry.text)
        try:
            value = _extract_json(retry.text)
            validate(instance=value, schema=schema)
            return value
        except (LLMOutputError, ValidationError) as exc:
            if default is not None:
                return default
            raise LLMOutputError(f"Schema validation failed after repair ({purpose}): {exc}") from exc
