"""Overview: artifact-derived control center for persisted ForgeAI runs."""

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
    page_header,
    score_label,
    status_badge,
)
from ui.components.pipeline import render_pipeline  # noqa: E402
from ui.services.artifacts import discover_runs, summarize_overview, summarize_run  # noqa: E402


def _demo_cards(runs: list[dict]) -> list[dict]:
    cards: list[dict] = []
    for run in runs:
        if not run.get("is_demo"):
            continue
        requirements = run.get("requirements") or {}
        brief = str(requirements.get("brief", "")).strip()
        description = brief[:150] + ("…" if len(brief) > 150 else "") or "Artifact-backed demonstration."
        cards.append(
            {
                "name": run["name"].replace("Demo · ", "").replace(" / run", ""),
                "description": description,
                "score": score_label(run["score"]),
                "cases": run["total"] if run["total"] is not None else "—",
                "tools": run["tool_names"] or ["no tools"],
                "status": run["status"],
                "href": "/demo_mode",
            }
        )
    return cards


def render() -> None:
    page_header(
        "Factory overview",
        "A live control center built only from persisted runs, demos and event logs.",
        "OPERATIONS",
    )
    theme.hero_banner(
        "Welcome to ForgeAI",
        "Turn your ideas into reliable, well-tested AI agents.",
        ["Build", "Evaluate", "Optimize", "Deploy"],
    )

    runs = [summarize_run(path) for path in discover_runs()]
    overview = summarize_overview(runs)
    statuses = overview["statuses"]
    by_key = {run["key"]: run for run in runs}

    theme.kpi_grid(
        [
            ("Total Runs", str(overview["runs"]), "account_tree", "primary", "Discovered run directories"),
            ("Completed", str(statuses.get("completed", 0)), "check_circle", "success", "Terminal completed runs"),
            ("Blocked", str(statuses.get("blocked", 0)), "block", "warning", "Stopped by groundability"),
            ("Failed", str(statuses.get("failed", 0)), "error", "error", "Recorded failure artifacts"),
            ("Average Score", score_label(overview["average_score"]), "trending_up", "violet", "Numeric final scores only"),
            ("Scored Runs", str(overview["scored_runs"]), "analytics", "cyan", "Runs with a scorecard"),
            ("Demo Agents", str(overview["demo_agents"]), "play_arrow", "primary", "Demo runs with agent.json"),
            ("Latest Status", str(overview["latest_status"]).upper(), "schedule", "muted", "Most recently listed run"),
        ]
    )

    activity = []
    for item in overview["recent_activity"]:
        run = by_key.get(item["key"], {})
        activity.append(
            {
                "run": item["run"],
                "stage": item["stage"],
                "status": run.get("status", "unknown"),
                "score": score_label(run.get("score")),
                "elapsed": f"t+{item['ts']:.3f}s",
            }
        )

    left, right = st.columns([3, 2])
    with left:
        theme.activity_panel(activity)
    with right:
        theme.panel(
            "Quick actions",
            "Open a workspace directly from here.",
            theme.action_cards_markup(
                [
                    ("Build a New Agent", "Guided five-step factory", "/factory", "build", True),
                    ("Open Evaluations", "Scorecards, cases and patches", "/evaluations", "analytics", False),
                    ("Open Playground", "Chat with a generated agent", "/playground", "chat", False),
                    ("Browse Run History", "All persisted runs", "/history", "history", False),
                ]
            ),
        )

    theme.section_heading("Demo agents", "Committed demonstrations with artifact-derived results")
    demos = _demo_cards(runs)
    if demos:
        theme.demo_cards(demos)
    else:
        theme.empty_panel("No demo runs were found.", "play_arrow")

    theme.section_heading("Run snapshot", "Inspect a real run's persisted results and event timeline")
    if not runs:
        theme.empty_panel("No runs discovered. Build one in the Factory page.", "folder")
        return
    options = {run["key"]: run for run in runs}
    selected_key = st.selectbox(
        "Select a run",
        options=list(options),
        format_func=lambda key: options[key]["name"],
        key="overview_run_select",
    )
    selected = options[selected_key]
    theme.metric_strip(
        [
            ("Overall", score_label(selected["score"])),
            ("Cases", str(selected["total"] if selected["total"] is not None else "n/a")),
            ("Tools", str(selected["tool_count"])),
            ("Ground gaps", str(selected["gap_count"])),
        ]
    )
    st.markdown(f"**{theme.esc(selected['name'])}**")
    status_badge(str(selected["status"]))
    render_pipeline(selected["path"])
    with st.expander("Artifact inventory", icon=":material/folder:"):
        artifact_table(list(selected["artifacts"]))


if __name__ == "__main__":
    render()
