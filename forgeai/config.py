"""Runtime configuration for ForgeAI.

Values come from environment variables (optionally a local .env file) and can be
overridden by CLI flags. No secrets are hard-coded.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def _env(name: str, default: str) -> str:
    return os.environ.get(name, default)


def _env_int(name: str, default: int) -> int:
    try:
        return int(_env(name, str(default)))
    except ValueError:
        return default


@dataclass
class Config:
    backend: str = field(default_factory=lambda: _env("FORGEAI_BACKEND", "ollama"))
    model: str = field(default_factory=lambda: _env("FORGEAI_MODEL", "qwen3.5:4b"))
    ollama_host: str = field(
        default_factory=lambda: _env("FORGEAI_OLLAMA_HOST", "http://127.0.0.1:11434")
    )
    api_key: str = field(default_factory=lambda: _env("FORGEAI_API_KEY", ""))
    api_base: str = field(
        default_factory=lambda: _env("FORGEAI_API_BASE", "https://api.openai.com/v1")
    )
    timeout: int = field(default_factory=lambda: _env_int("FORGEAI_TIMEOUT", 120))
    seed: int = field(default_factory=lambda: _env_int("FORGEAI_SEED", 17))
    max_iterations: int = field(default_factory=lambda: _env_int("FORGEAI_MAX_ITERATIONS", 3))
    max_questions: int = field(default_factory=lambda: _env_int("FORGEAI_MAX_QUESTIONS", 5))
    min_eval_cases: int = field(default_factory=lambda: _env_int("FORGEAI_MIN_EVAL_CASES", 20))
    budget_tokens: int = field(default_factory=lambda: _env_int("FORGEAI_BUDGET_TOKENS", 180000))
    budget_seconds: int = field(default_factory=lambda: _env_int("FORGEAI_BUDGET_SECONDS", 1800))

    def __post_init__(self) -> None:
        if self.backend not in {"ollama", "openai_compat", "mock"}:
            raise ValueError(f"Unknown backend: {self.backend}")
        if self.seed < 0 or self.max_iterations < 0 or self.max_questions < 0:
            raise ValueError("Numeric configuration values cannot be negative")
        # Assignment limits are hard guarantees, not tunable knobs.
        self.max_questions = min(self.max_questions, 5)
        self.max_iterations = min(self.max_iterations, 3)
        self.min_eval_cases = max(self.min_eval_cases, 20)
        if self.timeout <= 0 or self.budget_tokens <= 0 or self.budget_seconds <= 0:
            raise ValueError("Timeouts and budgets must be positive")

    def with_overrides(self, **overrides: object) -> "Config":
        data = {k: v for k, v in self.__dict__.items() if v is not None}
        for key, value in overrides.items():
            if value is not None and hasattr(self, key):
                data[key] = value
        return Config(**data)

    @property
    def run_root(self) -> Path:
        return Path(_env("FORGEAI_RUN_ROOT", "runs"))


def load_config() -> Config:
    """Load configuration, including a local .env file when present."""
    try:
        from dotenv import load_dotenv

        load_dotenv(Path.cwd() / ".env", override=False)
    except ImportError:  # python-dotenv is optional
        pass
    return Config()
