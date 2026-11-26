"""Real pipeline status from event logs — no invented progress or reasoning."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import streamlit as st

from . import theme
from ..services.artifacts import read_iteration_scorecards, read_jsonl, redact

_STAGE_LABELS = {
    "start": "Start",
    "ingest": "Ingest",
    "interview": "Intake",
    "groundability": "Groundability guard",
    "generate_agent": "Agent generation",
    "eval_generated": "Eval generation",
    "eval_run": "Evaluation",
    "patch": "Targeted patch",
    "stop": "Stop",
    "blocked": "Blocked",
    "done": "Done",
}
_ALLOWED_FIELDS = {
    "start": ("backend", "brief_chars"),
    "ingest": ("documents", "chunks"),
    "interview": ("questions",),
    "groundability": ("status", "gaps"),
    "generate_agent": ("tools", "top_k"),
    "eval_generated": ("cases",),
    "eval_run": ("iteration", "overall", "failures"),
    "patch": ("iteration", "op", "target", "before", "after", "accepted", "reason"),
    "stop": ("reason",),
    "blocked": ("reason",),
    "done": ("final_score", "version"),
}


def _summary(event: dict[str, Any]) -> str:
    stage = str(event.get("stage", ""))
    parts = []
    for field in _ALLOWED_FIELDS.get(stage, ()):
        if field in event:
            value = redact(event[field])
            parts.append(f"`{field}`: {value}")
    return " · ".join(parts) if parts else "Logged event"


def _outcome(event: dict[str, Any]) -> str:
    stage = str(event.get("stage", ""))
    if stage == "blocked":
        return "BLOCKED"
    if stage == "stop":
        return "STOPPED"
    if stage == "patch":
        return "ACCEPTED" if event.get("accepted") else "REJECTED"
    if stage == "done":
        return "COMPLETE"
    return "LOGGED"


def render_pipeline(run_dir: Path | str, expanded: bool = False) -> None:
    """Render logged stages and artifact-backed iteration scores."""
    theme.inject_theme()
    path = Path(run_dir)
    events = redact(read_jsonl(path / "events.jsonl"))
    if not events:
        theme.empty_panel("No events.jsonl was written for this run, so no pipeline status can be shown.", "account_tree")
        return

    rows = [
        {
            "Stage": _STAGE_LABELS.get(str(event.get("stage", "unknown")), str(event.get("stage", "unknown"))),
            "Outcome": _outcome(event),
            "Elapsed": f"t+{float(event.get('ts', 0.0)):.3f}s",
            "Evidence": _summary(event),
        }
        for event in events
    ]
    with st.expander(
        "Pipeline timeline — real event log",
        expanded=expanded,
        icon=":material/account_tree:",
    ):
        st.caption("Only logged stage names, counts and scores are shown. No prompts or model reasoning are exposed.")
        theme.data_table(rows, ("Stage", "Outcome", "Elapsed", "Evidence"))

    scorecards = read_iteration_scorecards(path)
    if scorecards:
        theme.section_heading("Iteration scorecards", "Persisted evaluation artifacts")
        theme.data_table(
            [
                {
                    "Iteration": card.get("iteration"),
                    "Agent version": card.get("agent_version"),
                    "Overall": card.get("overall"),
                    "Passed": f"{card.get('passed', 0)}/{card.get('total', 0)}",
                }
                for card in scorecards
            ],
            ("Iteration", "Agent version", "Overall", "Passed"),
        )
