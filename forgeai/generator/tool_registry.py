"""Four-tool registry with evidence-based selection.

The factory attaches only tools justified by the brief, requirements or document
types. Rejections are recorded so over-attachment is auditable and testable.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    triggers: tuple[str, ...]
    requires_kind: str | None = None


TOOLS: tuple[ToolSpec, ...] = (
    ToolSpec(
        "csv_lookup",
        "Look up a row in a supplied CSV catalogue by part name, ID or column value.",
        ("csv", "catalogue", "catalog", "lookup", "part id", "stock", "inventory", "sku"),
        requires_kind="csv",
    ),
    ToolSpec(
        "calculator",
        "Evaluate a numeric expression such as a price difference or total.",
        ("calculat", "total", "sum", "average", "difference", "cheaper", "cost", "budget", "compare prices"),
    ),
    ToolSpec(
        "current_date",
        "Return today's date for relative-time questions.",
        ("today", "current date", "as of now", "this week", "this month", "relative date", "deadline date"),
    ),
    ToolSpec(
        "public_http",
        "Fetch weather data from a keyless public HTTP API (open-meteo).",
        ("weather", "forecast", "temperature", "rainfall", "humidity"),
    ),
)


def select_tools(requirements: dict[str, Any], documents: list[dict[str, Any]]) -> dict[str, Any]:
    """Return approved and rejected tools with a rationale for each decision."""
    brief = requirements.get("brief", "")
    topics = " ".join(str(item.get("topic", "")) for item in requirements.get("must_answer", []))
    scope = " ".join(requirements.get("scope", {}).get("in_scope", []))
    text = " ".join([brief, topics, scope]).lower()
    # A brief can mention a tool topic only to forbid it; never attach on that basis.
    text = re.sub(r"(?:must|should|will not|do not|never)\s+refuse[^.]*\.?", " ", text)
    kinds = {doc.get("kind") for doc in documents}

    selected: list[dict[str, str]] = []
    rejected: list[dict[str, str]] = []
    for tool in TOOLS:
        hits = [trigger for trigger in tool.triggers if trigger in text]
        if tool.requires_kind and tool.requires_kind not in kinds:
            rejected.append(
                {
                    "name": tool.name,
                    "reason": f"requires a {tool.requires_kind} document, none supplied",
                }
            )
            continue
        if hits:
            selected.append(
                {
                    "name": tool.name,
                    "rationale": "brief or must-answer topics require: " + ", ".join(hits),
                }
            )
        else:
            rejected.append(
                {
                    "name": tool.name,
                    "reason": "no requirement in the brief or must-answer topics needs this tool",
                }
            )
    return {"tools": selected, "rejected_tools": rejected}
