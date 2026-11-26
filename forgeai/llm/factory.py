"""Backend construction from configuration."""

from __future__ import annotations

from ..config import Config
from .base import Budget, LLM
from .mock import MockLLM
from .ollama import OllamaLLM
from .openai_compat import OpenAICompatLLM


def build_llm(config: Config, budget: Budget | None = None) -> LLM:
    if config.backend == "mock":
        return MockLLM(budget)
    if config.backend == "ollama":
        return OllamaLLM(
            host=config.ollama_host,
            model=config.model,
            timeout=config.timeout,
            seed=config.seed,
            budget=budget,
        )
    if config.backend == "openai_compat":
        if not config.api_key:
            raise ValueError("FORGEAI_API_KEY is required for the openai_compat backend")
        return OpenAICompatLLM(
            api_base=config.api_base,
            api_key=config.api_key,
            model=config.model,
            timeout=config.timeout,
            seed=config.seed,
            budget=budget,
        )
    raise ValueError(f"Unknown backend: {config.backend}")
