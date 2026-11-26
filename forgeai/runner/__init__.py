"""Generic runner for any generated agent definition."""

from .agent_runner import answer_question, batch_answer
from .cli import chat

__all__ = ["answer_question", "batch_answer", "chat"]
