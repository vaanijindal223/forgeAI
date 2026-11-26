"""Evaluations: scorecards, cases, diagnoses and iterations from real artifacts."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import streamlit as st

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ui.components import theme  # noqa: E402
from ui.components.common import (  # noqa: E402
    empty_state,
    json_viewer,
    metric_row,
    notice_for_issues,
    page_header,
    score_label,
    section,
    status_markdown,
)
from ui.services.artifacts import discover_runs, run_label, summarize_run  # noqa: E402
from ui.services.evaluation import (  # noqa: E402
    failure_counts,
    filter_cases,
    load_bundle,
    score_summary,
)


def _answers_for_case(bundle: dict[str, Any], case_id: str) -> dict | None:
    iterations = sorted(bundle.get("answers", {}))
    if not iterations:
        return None
    for item in bundle["answers"][iterations[-1]]:
        if str(item.get("id")) == case_id:
            result = item.get("result")
            return result if isinstance(result, dict) else None
    return None


def _category_scores(bundle: dict[str, Any]) -> dict[str, float]:
    values = bundle.get("categories") or {}
    return {
        str(name): float(value)
        for name, value in values.items()
        if isinstance(value, (int, float)) and not isinstance(value, bool)
    }


def render() -> None:
    page_header(
        "Evaluations",
        "Scores, cases and diagnoses are read from persisted scorecards and answer logs. "
        "Judge agreement is recorded, but it is not proof of correctness.",
        "QUALITY",
    )

    runs = [summarize_run(path) for path in discover_runs()]
    scored = [run for run in runs if (run["path"] / "scorecard.json").is_file()]
    if not scored:
        empty_state("No runs with a scorecard.json were found.", icon="analytics", key="forge-eval-empty")
        return

    options = {run["key"]: run for run in scored}
    selected_key = st.selectbox(
        "Run",
        options=list(options),
        format_func=lambda key: options[key]["name"],
        key="eval_run_select",
        help="Only runs with a final scorecard are listed.",
    )
    selected = options[selected_key]
    bundle = load_bundle(selected["path"])
    summary = score_summary(bundle)

    theme.section_heading("Score overview", "Final persisted scorecard")
    status_markdown(str(selected["status"]))
    st.caption(
        f"Run label: {run_label(selected['path'])} · "
        f"Agent version: {selected['agent_version'] or 'n/a'}"
    )
    metric_row(
        [
            ("Final score", score_label(summary["overall"])),
            ("Passed", f"{summary['passed']}/{summary['total']}"),
            ("Iterations", str(summary["iterations"])),
            ("Failures", str(summary["failures"])),
        ]
    )
    notice_for_issues(list(selected["issues"]))

    section("Score by category", "Values come from the final scorecard's by_category field.")
    category_scores = _category_scores(bundle)
    if category_scores:
        st.bar_chart(category_scores, alt="Final evaluation score by case category")
        st.caption("Only persisted numeric category scores are shown.")
    else:
        theme.empty_panel("No numeric category scores were recorded in the final scorecard.", "analytics")

    section("Failure categories", "Counts come from the final scorecard's failure records.")
    counts = failure_counts(bundle)
    if counts:
        theme.data_table(
            [{"Category": key, "Count": value} for key, value in counts.items()],
            ("Category", "Count"),
        )
    else:
        theme.empty_panel("No residual failures were recorded in the final scorecard.", "check_circle")

    section("Case explorer", "Filter real cases, then select a row to inspect its evidence.")
    cases = bundle.get("cases", [])
    categories = sorted({str(case["category"]) for case in cases if case.get("category")})
    filters = st.columns([2, 2, 2, 3])
    with filters[0]:
        selected_categories = st.multiselect(
            "Categories",
            categories,
            default=[],
            key="eval_categories",
            help="Leave empty to include all categories.",
        )
    with filters[1]:
        outcome = st.segmented_control(
            "Outcome",
            ["all", "passed", "failed"],
            default="all",
            key="eval_outcome",
        )
    with filters[2]:
        failure_options = ["all", *sorted(counts)]
        failure = st.selectbox("Failure category", failure_options, key="eval_failure")
    with filters[3]:
        search = st.text_input("Search case ID or question", key="eval_search")

    rows = filter_cases(
        cases,
        categories=selected_categories,
        outcome=str(outcome or "all"),
        failure_category=str(failure or "all"),
        search=search,
    )
    st.caption(f"Showing {len(rows)} of {len(cases)} cases")
    if not rows:
        empty_state("No cases match the current filters.", icon="filter_list", key="forge-eval-no-cases")
    else:
        table_rows = [
            {
                "ID": case["id"],
                "Category": case["category"],
                "Outcome": "PASS" if case["passed"] else "FAIL",
                "Score": score_label(case["score"]),
                "Failure": case["failure_category"] or "-",
                "Question": case["question"],
            }
            for case in rows
        ]
        state = st.dataframe(
            table_rows,
            hide_index=True,
            width="stretch",
            selection_mode="single-row",
            on_select="rerun",
            key="eval_case_table",
            alt="Evaluation cases with outcome and score",
        )
        selected_rows = state.selection.rows if hasattr(state, "selection") else []
        index = int(selected_rows[0]) if selected_rows else -1
        if 0 <= index < len(rows):
            case = rows[index]
            theme.section_heading(f"Case {case['id']}", "Persisted runner result and checks")
            theme.html_block(
                theme.status_pill("PASSED" if case["passed"] else "FAILED")
            )
            st.markdown(f"**Question:** {case['question']}")
            st.caption(f"Category: `{case['category']}` · Score: `{score_label(case['score'])}`")
            if case["failure_category"]:
                st.warning(
                    f"{case['failure_category']}: {case['failure_evidence']}",
                    title="Residual failure",
                )

            detail = st.columns([2, 1])
            with detail[0]:
                st.markdown("**Final answer**")
                answer = case.get("answer") or {}
                if isinstance(answer, dict):
                    st.markdown(str(answer.get("answer", "")))
                    st.caption(
                        f"Citations: {answer.get('citations', [])} · "
                        f"Refusal: {answer.get('refusal')}"
                    )
                raw = _answers_for_case(bundle, case["id"])
                json_viewer(raw, "Runner result (real answer log)")
            with detail[1]:
                st.markdown("**Checks**")
                json_viewer(case.get("deterministic") or {}, "Deterministic checks", expanded=True)
                json_viewer(case.get("llm") or {}, "Blind judge checks", expanded=True)
                st.caption(f"Retrieved: {case.get('retrieved_ids', [])}")
                st.caption(f"Expected: {case.get('expected', {})}")
                st.caption(f"Source chunks: {case.get('source_chunk_ids', [])}")
        elif selected_rows:
            st.caption("Previous row selection no longer matches the filtered table.")

    section("Iteration history", "One row per persisted scorecard, in iteration order.")
    if bundle["iterations"]:
        theme.data_table(
            [
                {
                    "Iteration": card.get("iteration"),
                    "Agent version": card.get("agent_version"),
                    "Overall": score_label(card.get("overall")),
                    "Passed": f"{card.get('passed', 0)}/{card.get('total', 0)}",
                }
                for card in bundle["iterations"]
            ],
            ("Iteration", "Agent version", "Overall", "Passed"),
        )
    else:
        theme.empty_panel("This run has no iteration scorecards; the initial definition was kept.", "analytics")

    section("Targeted patches", "Accepted and rejected changes recorded by the critic.")
    if bundle["patches"]:
        theme.data_table(
            [
                {
                    "Iteration": patch.get("iteration"),
                    "Operation": patch.get("op"),
                    "Target": patch.get("target"),
                    "Before": patch.get("score_before"),
                    "After": patch.get("score_after"),
                    "Accepted": bool(patch.get("accepted")),
                    "Reason": patch.get("reason"),
                }
                for patch in bundle["patches"]
            ],
            ("Iteration", "Operation", "Target", "Before", "After", "Accepted", "Reason"),
        )
    else:
        theme.empty_panel("No patches were recorded.", "build")

    section("Budget and judge controls", "Persisted budget totals and judge-disagreement count.")
    budget = bundle.get("budget") or {}
    metric_row(
        [
            ("Tokens", str(budget.get("estimated_tokens", "n/a"))),
            ("Seconds", str(budget.get("elapsed_seconds", "n/a"))),
            ("Exceeded", str(bool(budget.get("exceeded", False)))),
            ("Score disagreements", str(bundle.get("disagreements", 0))),
        ]
    )
    json_viewer(bundle.get("generation_notes"), "Eval generation notes")


if __name__ == "__main__":
    render()
