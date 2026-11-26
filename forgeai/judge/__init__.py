"""Deterministic-first judging with a bias-mitigated LLM semantic score."""

from .scorer import score_case, score_eval_set

__all__ = ["score_case", "score_eval_set"]
