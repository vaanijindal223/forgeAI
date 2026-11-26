"""OpenAI-compatible HTTP backend (optional alternative to Ollama)."""

from __future__ import annotations

from typing import Any

import requests

from .base import Budget, LLMBackendError, LLM, LLMResponse


class OpenAICompatLLM(LLM):
    def __init__(
        self,
        api_base: str,
        api_key: str,
        model: str,
        timeout: int = 120,
        seed: int = 0,
        budget: Budget | None = None,
    ) -> None:
        super().__init__(budget)
        self.api_base = api_base.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.timeout = timeout
        self.seed = seed

    @property
    def name(self) -> str:
        return f"openai_compat/{self.model}"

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
            "temperature": temperature,
            "max_tokens": max_tokens,
            # OpenAI-compatible endpoints that ignore unknown fields still record
            # the intended reproducibility seed in artifacts via Config.
            "seed": self.seed,
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        try:
            response = requests.post(
                f"{self.api_base}/chat/completions",
                json=payload,
                headers={
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json",
                },
                timeout=self.timeout,
            )
            response.raise_for_status()
            body = response.json()
        except (requests.exceptions.RequestException, ValueError) as exc:
            raise LLMBackendError(f"{self.name}: {exc}") from exc
        choices = body.get("choices", [{}]) if isinstance(body, dict) else [{}]
        text = choices[0].get("message", {}).get("content", "") if choices else ""
        return LLMResponse(text=text, raw=body)
