"""Declarative agent generation and tool selection."""

from .agent_generator import generate_agent
from .tool_registry import select_tools

__all__ = ["generate_agent", "select_tools"]
