"""Ollama backend for local small open models."""

from __future__ import annotations

import json
from typing import Any

import requests

from .base import Budget, LLMBackendError, LLM, LLMResponse


class OllamaLLM(LLM):
    def __init__(self, host: str, model: str, timeout: int = 120, seed: int = 0, budget: Budget | None = None) -> None:
        super().__init__(budget)
        self.host = host.rstrip("/")
        self.model = model
        self.timeout = timeout
        self.seed = seed

    @property
    def name(self) -> str:
        return f"ollama/{self.model}"

    def raw(
        self,
        system: str,
        user: str,
        temperature: float = 0.0,
        max_tokens: int = 1200,
        json_mode: bool = False,
    ) -> LLMResponse:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "stream": False,
            # qwen3.x is a thinking model; disabling thinking keeps JSON output usable
            # and prevents the token budget being spent on internal reasoning.
            "think": False,
            "options": {
                "temperature": temperature,
                "num_predict": max_tokens,
                "seed": self.seed,
            },
        }
        if json_mode:
            payload["format"] = "json"
        try:
            response = requests.post(
                f"{self.host}/api/chat", json=payload, timeout=self.timeout
            )
            response.raise_for_status()
            body = response.json()
        except (requests.exceptions.RequestException, ValueError) as exc:
            raise LLMBackendError(f"{self.name}: {exc}") from exc
        message = body.get("message", {}) if isinstance(body, dict) else {}
        return LLMResponse(text=message.get("content", ""), raw=body)
