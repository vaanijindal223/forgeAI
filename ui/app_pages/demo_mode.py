"""Demo center: guided tours backed by committed demo run artifacts."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any
from urllib.parse import quote

import streamlit as st

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ui.components import theme  # noqa: E402
from ui.components.common import (  # noqa: E402
    empty_state,
    metric_row,
    notice_for_issues,
    page_header,
    score_label,
    status_markdown,
)
from ui.components.pipeline import render_pipeline  # noqa: E402
from ui.services.artifacts import discover_runs, summarize_run  # noqa: E402


def _topics(items: Any, field: str) -> list[str]:
    if not isinstance(items, list):
        return []
    return [
        str(item.get(field, ""))
        for item in items
        if isinstance(item, dict) and str(item.get(field, "")).strip()
    ]


def _short(text: Any, limit: int = 150) -> str:
    value = str(text or "").strip()
    return value[:limit] + ("…" if len(value) > limit else "")


def render() -> None:
    page_header(
        "Demo center",
        "Explore the committed demonstrations. Every score, tool set and eval count "
        "below is read from the demo run artifacts.",
        "GUIDED TOUR",
    )

    demos = [run for run in (summarize_run(path) for path in discover_runs()) if run["is_demo"]]
    if not demos:
        empty_state("No demo runs were found.", icon="play_arrow", key="forge-demo-empty")
        return

    theme.html_block(
        '<div class="forge-empty">These documents are synthetic. Demo results are not a '
        "guarantee of performance on unseen briefs.</div>"
    )
    theme.demo_cards(
        [
            {
                "name": run["name"].replace("Demo · ", "").replace(" / run", ""),
                "description": _short((run.get("requirements") or {}).get("brief", "Artifact-backed demonstration.")),
                "score": score_label(run["score"]),
                "cases": run["total"] if run["total"] is not None else "—",
                "tools": run["tool_names"] or ["no tools"],
                "status": run["status"],
                "href": f"/playground?demo_run={quote(run['key'], safe='')}",
            }
            for run in demos
        ]
    )

    theme.section_heading("Demo detail", "Select a demo to inspect its real artifacts")
    options = {run["key"]: run for run in demos}
    selected_key = st.selectbox(
        "Open a demo",
        options=list(options),
        format_func=lambda key: options[key]["name"],
        key="demo_select",
        help="Each demo has a committed run directory and co-located source documents.",
    )
    run = options[selected_key]
    requirements = run.get("requirements") or {}

    status_markdown(str(run["status"]))
    st.markdown(f"**Brief:** {requirements.get('brief', 'not recorded')}")
    metric_row(
        [
            ("Final score", score_label(run["score"])),
            ("Cases", str(run["total"] if run["total"] is not None else "n/a")),
            ("Tools", str(run["tool_count"])),
            ("Iterations", str(run["iterations"])),
        ]
    )
    st.caption(
        f"Document set: `{run['docs_dir']}`"
        if run["docs_dir"]
        else "No co-located document set was found."
    )
    notice_for_issues(list(run["issues"]))
    if st.button(
        "Open in Playground",
        type="primary",
        icon=":material/chat:",
        key="forge-demo-open-playground",
    ):
        st.session_state["playground_run"] = selected_key
        st.switch_page("app_pages/playground.py")

    theme.section_heading("1 · Brief and scope", "Read from requirements.json in this demo run")
    scope = st.columns(2)
    with scope[0]:
        st.markdown("**Must answer**")
        topics = _topics(requirements.get("must_answer"), "topic")
        if topics:
            for topic in topics:
                st.markdown(f"- {topic}")
        else:
            st.caption("No must-answer topics were recorded.")
        st.markdown(f"**Audience:** {requirements.get('audience', 'not recorded')}")
    with scope[1]:
        st.markdown("**Must refuse**")
        refusals = _topics(requirements.get("must_refuse"), "topic")
        if refusals:
            for topic in refusals:
                st.markdown(f"- {topic}")
        else:
            st.caption("No must-refuse topics were recorded.")
        st.markdown(f"**Tone:** {requirements.get('tone', 'not recorded')}")

    theme.section_heading("2 · Agent and tools", "Attached tools are copied from the generated agent.json")
    agent = run.get("agent") or {}
    tools = agent.get("tools", []) if isinstance(agent, dict) else []
    if isinstance(tools, list) and tools:
        theme.data_table(
            [
                {
                    "Tool": str(tool.get("name", "tool")),
                    "Rationale": _short(tool.get("rationale", "No rationale was recorded."), 220),
                }
                for tool in tools
                if isinstance(tool, dict)
            ],
            ("Tool", "Rationale"),
        )
    else:
        theme.empty_panel("This demo agent has no tools attached.", "build")

    theme.section_heading("3 · Groundability and evaluation", "Guard status and evidence are persisted")
    groundability = requirements.get("groundability") or {}
    if isinstance(groundability, dict):
        st.markdown(f"**Guard status:** `{groundability.get('status', 'not recorded')}`")
        gaps = groundability.get("gaps", [])
        if isinstance(gaps, list) and gaps:
            st.warning(f"{len(gaps)} groundability gap(s) were recorded.", icon=":material/report_problem:")
        else:
            st.caption("No groundability gaps were recorded.")
        evidence = groundability.get("evidence", [])
        if isinstance(evidence, list) and evidence:
            st.caption("Evidence topics:")
            for item in evidence:
                if isinstance(item, dict):
                    st.markdown(f"- {item.get('topic', 'topic not recorded')}")
    st.caption(f"Final score: `{score_label(run['score'])}` · cases: `{run['total'] or 'n/a'}`")

    theme.section_heading("Demo pipeline", "Real event log from the committed run")
    render_pipeline(run["path"])


if __name__ == "__main__":
    render()
