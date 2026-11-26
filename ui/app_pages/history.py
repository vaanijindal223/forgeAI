"""Run history: discovered runs with status derived from persisted artifacts."""

from __future__ import annotations

import sys
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ui.components import theme  # noqa: E402
from ui.components.common import (  # noqa: E402
    artifact_table,
    empty_state,
    metric_row,
    notice_for_issues,
    page_header,
    score_label,
    status_markdown,
)
from ui.components.pipeline import render_pipeline  # noqa: E402
from ui.services.artifacts import discover_runs, summarize_run  # noqa: E402

_STATUSES = ["completed", "blocked", "failed", "incomplete", "unknown"]


def render() -> None:
    page_header(
        "Run history",
        "Every row is backed by a run directory. Status, score and counts are derived "
        "from its artifacts and event log.",
        "OPERATIONS",
    )

    runs = [summarize_run(path) for path in discover_runs()]
    if not runs:
        empty_state("No run directories were found.", icon="folder", key="forge-history-empty")
        return

    filters = st.columns([1, 2])
    with filters[0]:
        statuses = st.multiselect(
            "Status",
            _STATUSES,
            default=[],
            key="history_status",
            help="Leave empty to include all statuses.",
        )
    with filters[1]:
        query = st.text_input(
            "Search run name or backend",
            key="history_search",
            help="Matches the artifact-derived run label and recorded backend.",
        ).strip().lower()

    filtered = [
        run
        for run in runs
        if (not statuses or run["status"] in statuses)
        and (not query or query in f"{run['name']} {run['backend']}".lower())
    ]
    filtered.sort(key=lambda run: run["activity"] or run["path"].stat().st_mtime, reverse=True)

    st.caption(f"Showing {len(filtered)} of {len(runs)} runs")
    if not filtered:
        empty_state("No runs match the current filters.", icon="filter_list", key="forge-history-no-match")
        return

    rows = [
        {
            "Run": run["name"],
            "Status": run["status"].upper(),
            "Score": score_label(run["score"]),
            "Cases": run["total"] if run["total"] is not None else "-",
            "Version": run["agent_version"] if run["agent_version"] is not None else "-",
            "Tools": run["tool_count"],
            "Gaps": run["gap_count"],
            "Backend": run["backend"],
            "Source": "demo" if run["is_demo"] else "run",
        }
        for run in filtered
    ]
    state = st.dataframe(
        rows,
        hide_index=True,
        width="stretch",
        selection_mode="single-row",
        on_select="rerun",
        key="history_table",
        alt="Discovered runs with artifact-derived status and score",
    )
    selected_rows = state.selection.rows if hasattr(state, "selection") else []
    index = int(selected_rows[0]) if selected_rows else -1
    if not 0 <= index < len(filtered):
        st.caption(
            "Select a row to inspect its real event log and artifacts."
            if not selected_rows
            else "Previous row selection no longer matches the filtered table."
        )
        return

    run = filtered[index]
    theme.section_heading("Run details", "Artifact-derived summary")
    status_markdown(str(run["status"]))
    st.caption(f"Path: `{run['path']}`")
    metric_row(
        [
            ("Final score", score_label(run["score"])),
            ("Passed", f"{run['passed']}/{run['total']}" if run["total"] is not None else "n/a"),
            ("Budget exceeded", str(run["budget_exceeded"])),
            ("Iterations", str(run["iterations"])),
        ]
    )
    st.markdown(f"**Attached tools:** {', '.join(run['tool_names']) or 'none'}")
    st.markdown(f"**Groundability:** `{run['groundability']}` · gaps: {run['gap_count']}")
    notice_for_issues(list(run["issues"]))

    theme.section_heading("Pipeline", "Only stages written to events.jsonl are shown")
    render_pipeline(run["path"])

    theme.section_heading("Artifacts", f"{len(run['artifacts'])} file(s) present in this run directory")
    artifact_table(list(run["artifacts"]))


if __name__ == "__main__":
    render()
