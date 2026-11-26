"""Factory: guided five-step build workflow backed by the unmodified engine API."""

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
    json_viewer,
    metric_row,
    notice_for_issues,
    page_header,
    score_label,
    section,
    step_card,
    status_markdown,
    text_viewer,
)
from ui.components.pipeline import render_pipeline  # noqa: E402
from ui.services.artifacts import ROOT as REPO_ROOT  # noqa: E402
from ui.services.artifacts import summarize_run  # noqa: E402
from ui.services.builder import (  # noqa: E402
    answer_aliases,
    answer_consumption,
    create_workspace,
    execute_build,
    output_dir,
    prepare_intake,
    write_answers,
    write_brief,
    write_uploads,
)
from ui.services.state import config, init_session  # noqa: E402

_KNOWN_STATUSES = {"completed", "blocked", "failed", "incomplete", "unknown"}


def _sync_uploads() -> list[dict]:
    """Keep uploaded bytes in session state so Remove buttons work reliably."""
    init_session()
    uploaded = st.file_uploader(
        "Upload source documents",
        type=["pdf", "csv", "txt", "md"],
        accept_multiple_files=True,
        key="factory_uploader",
        help="PDF, CSV, TXT or MD only. 10 MB per file, 30 MB total.",
    )
    files = list(st.session_state.get("factory_files") or [])
    known = {str(item.get("name", "")) for item in files}
    for item in uploaded or []:
        if item.name in known:
            continue
        data = item.getvalue()
        files.append({"name": item.name, "data": data, "size": len(data)})
    st.session_state["factory_files"] = files
    return files


def _render_files(files: list[dict]) -> None:
    if not files:
        theme.empty_panel("No documents have been added yet.", "folder")
        return
    theme.data_table(
        [{"Document": item["name"], "Size": f"{int(item['size']):,} B"} for item in files],
        ("Document", "Size"),
    )
    for index, item in enumerate(files):
        if st.button(f"Remove {item['name']}", key=f"factory_remove_{index}"):
            current = list(st.session_state.get("factory_files") or [])
            current.pop(index)
            st.session_state["factory_files"] = current
            st.rerun()


def _render_groundability(summary: dict | None) -> None:
    """Show the persisted topic-level guard findings; never infer status here."""
    if not summary or not isinstance(summary.get("requirements"), dict):
        return
    ground = summary["requirements"].get("groundability") or {}
    if not isinstance(ground, dict) or ground.get("status") in {None, "", "pending"}:
        return
    st.markdown("**Groundability findings**")
    if ground.get("blocking_reason"):
        st.caption(str(ground["blocking_reason"]))
    rows: list[dict[str, str]] = []
    for record in ground.get("evidence", []) or []:
        if not isinstance(record, dict):
            continue
        previews = record.get("evidence_previews", []) or []
        preview = str(previews[0].get("excerpt", ""))[:180] if previews and isinstance(previews[0], dict) else ""
        rows.append(
            {
                "Topic": str(record.get("topic", "—")),
                "Coverage": str(record.get("coverage_status", record.get("classification", "unknown"))),
                "Required by": str(record.get("required_by", "unknown")),
                "Blocking": "yes" if record.get("blocking") else "no",
                "Evidence": ", ".join(str(item) for item in record.get("chunk_ids", []) or []) or "none",
                "Reason": str(record.get("reason", "—")),
                "Preview": preview or "no excerpt",
            }
        )
    theme.data_table(
        rows,
        ("Topic", "Coverage", "Required by", "Blocking", "Evidence", "Reason", "Preview"),
        title="Topic coverage",
        caption="Evidence comes from requirements.json written by the guard.",
    )


def _artifact_names(summary: dict | None) -> set[str]:
    if not summary:
        return set()
    return {str(item["name"]) for item in summary.get("artifacts", [])}


def _artifact_status(summary: dict | None) -> str:
    if not summary:
        return "pending"
    status = str(summary.get("status", "unknown")).lower()
    return status if status in _KNOWN_STATUSES else "unknown"


def _result_status(result: dict, summary: dict) -> str:
    """Prefer the status derived from persisted artifacts over the reported one."""
    status = _artifact_status(summary)
    if status != "unknown":
        return status
    reported = str(result.get("status", "unknown")).lower()
    return reported if reported in _KNOWN_STATUSES else "unknown"


def _render_result(result: dict, out_dir: Path, submitted_answers: dict[str, str] | None = None) -> None:
    summary = summarize_run(out_dir)
    status = _result_status(result, summary)

    if status == "completed":
        st.success("Factory run finished.")
    elif status == "blocked":
        st.warning("Factory blocked the brief.")
    elif status == "failed":
        st.error("Factory failed; no score was produced.")
    else:
        st.warning("Factory ended without a terminal artifact status; no success is claimed.")

    theme.section_heading("Run result", "Status is derived from persisted artifacts")
    status_markdown(status)
    metric_row(
        [
            ("Status", status.upper()),
            ("Final score", score_label(result.get("final_score"))),
            ("Agent version", str((result.get("agent") or {}).get("version", "n/a"))),
            ("Scorecards", str(len(result.get("scorecards") or []))),
        ]
    )
    st.caption(f"Artifact directory: `{out_dir}`")
    notice_for_issues(list(summary["issues"]))

    consumption = answer_consumption(summary.get("requirements"), submitted_answers)
    if consumption["submitted"]:
        if consumption["consumed"] == consumption["submitted"]:
            st.caption(
                f"Intake answers consumed: {consumption['consumed']}/{consumption['submitted']}."
            )
        else:
            st.warning(
                f"Intake answers consumed: {consumption['consumed']}/{consumption['submitted']}. "
                "Review requirements.json for the per-answer consumption report and unresolved ambiguities."
            )

    render_pipeline(out_dir, expanded=True)
    if status == "failed":
        section("Failure record")
        text_viewer(out_dir / "ui_error.txt", "ui_error.txt", expanded=True)
    else:
        section("Completion summary from report")
        text_viewer(out_dir / "report.md", "report.md", expanded=False)
    section("Artifacts")
    artifact_table(list(summary["artifacts"]))
    json_viewer(summary["requirements"], "requirements.json")
    json_viewer(summary["agent"], "agent.json")


def render() -> None:
    init_session()
    cfg = config()
    page_header(
        "Agent factory",
        "Submit a brief and real documents. Each step is backed by the existing interviewer and run_factory API.",
        "BUILD",
    )

    theme.metric_strip(
        [
            ("Backend", str(cfg.backend).upper()),
            ("Model", cfg.model),
            ("Max questions", str(cfg.max_questions)),
            ("Session", "real artifacts only"),
        ],
        accent="primary",
    )
    if cfg.backend == "openai_compat" and not cfg.api_key:
        st.warning("Set FORGEAI_API_KEY in the environment or .env before building. The key is never displayed.")
    st.caption("Advance only with real inputs and artifacts; no progress is simulated.")

    stored = st.session_state.get("factory_result")
    summary = summarize_run(Path(stored["out_dir"])) if stored else None
    names = _artifact_names(summary)
    intake = st.session_state.get("factory_intake")
    pending_brief = str(st.session_state.get("factory_brief", "")).strip()
    planned_change = bool(intake) and str(intake.get("brief", "")).strip() != pending_brief

    with step_card("1 · Define agent", "ready" if pending_brief else "pending", "define"):
        brief = st.text_area(
            "Describe the agent, its audience and what it must refuse",
            height=130,
            key="factory_brief",
            placeholder="Answer questions about ... using only the supplied documents. Refuse ...",
        )
        theme.html_block(
            '<div class="forge-empty">Drop PDF, CSV, TXT or MD source documents below. '
            "ForgeAI reads only what you provide.</div>"
        )
        files = _sync_uploads()
        _render_files(files)

    brief_changed = bool(intake) and str(intake.get("brief", "")).strip() != brief.strip()
    ground_status = str((summary or {}).get("groundability", "not recorded"))
    requirements_state = (
        "stale"
        if brief_changed
        else "complete"
        if ground_status == "ok"
        else "blocked"
        if _artifact_status(summary) == "blocked"
        else "ready"
        if intake
        else "pending"
    )

    with step_card("2 · Requirements & groundability", requirements_state, "requirements"):
        st.caption("Questions are produced by the engine's interviewer and capped at five. Answer them before building.")
        _render_groundability(summary)
        prepare_col, _ = st.columns([1, 3])
        if prepare_col.button("Prepare intake", type="primary"):
            try:
                if not brief.strip():
                    raise ValueError("Enter a brief first")
                workspace = create_workspace()
                write_brief(brief, workspace)
                write_uploads(files, workspace)
                prepared = prepare_intake(brief.strip(), workspace / "docs", cfg)
                st.session_state["factory_intake"] = {
                    "workspace": str(workspace),
                    "questions": prepared["questions"],
                    "documents": prepared["documents"],
                    "brief": brief.strip(),
                }
                st.session_state["factory_result"] = None
                st.rerun()
            except Exception as exc:
                st.error(f"Intake preparation failed: {type(exc).__name__}: {exc}")

        if brief_changed:
            st.error("The brief changed after intake preparation. Prepare intake again before building.")
        answers: dict[str, str] = {}
        if intake:
            st.success(
                f"Interviewer returned {len(intake['questions'])} question(s) from "
                f"{intake['documents']} document(s)."
            )
            for question in intake["questions"]:
                qid = str(question["id"])
                answers[qid] = st.text_area(
                    f"{qid}. {question['question']}",
                    key=f"factory_answer_{qid}",
                    height=80,
                )
            if st.checkbox("Leave unanswered (factory infers from brief)", key="factory_infer"):
                answers = {}

    terminal = _artifact_status(summary)
    generation_state = (
        terminal
        if terminal in {"blocked", "failed"}
        else "complete"
        if "agent.json" in names and terminal == "completed"
        else "ready"
        if intake and not brief_changed
        else "pending"
    )

    with step_card("3 · Agent generation", generation_state, "generate"):
        st.caption("run_factory writes the real agent definition and scorecards; the UI does not reimplement stages.")
        build_col, reset_col = st.columns([1, 1])
        if reset_col.button("Reset workspace"):
            for key in ("factory_files", "factory_intake", "factory_result", "factory_uploader"):
                st.session_state.pop(key, None)
            st.rerun()

        if build_col.button(
            "Run factory", type="primary", disabled=not intake or brief_changed
        ):
            out_dir = output_dir(REPO_ROOT)
            try:
                workspace = Path(intake["workspace"])
                brief_path = write_brief(brief, workspace)
                answers_path = write_answers(
                    answer_aliases(intake["questions"], answers),
                    workspace,
                    questions=intake["questions"],
                )
                with st.status("Running the real factory", expanded=True) as progress:
                    progress.update(label="Documents and brief written", state="running")
                    result = execute_build(
                        brief_path=brief_path,
                        docs_dir=workspace / "docs",
                        out_dir=out_dir,
                        config=cfg,
                        answers_path=answers_path,
                    )
                    progress.update(label="Factory artifacts written", state="complete")
                st.session_state["factory_result"] = {
                    "result": result,
                    "out_dir": str(out_dir),
                    "answers": answers,
                }
                st.session_state["playground_run"] = str(out_dir)
                st.rerun()
            except Exception as exc:  # surface truthful failure, never fake success
                failure_dir = Path(out_dir)
                failure_dir.mkdir(parents=True, exist_ok=True)
                (failure_dir / "ui_error.txt").write_text(
                    f"UI build attempt failed\n{type(exc).__name__}: {exc}\n", encoding="utf-8"
                )
                st.session_state["factory_result"] = {
                    "result": {"status": "failed", "error": f"{type(exc).__name__}: {exc}"},
                    "out_dir": str(out_dir),
                    "answers": answers,
                }
                st.rerun()

    evaluation_state = (
        terminal
        if terminal in {"blocked", "failed"}
        else "complete"
        if "scorecard.json" in names and terminal == "completed"
        else "pending"
    )
    with step_card("4 · Evaluation & optimization", evaluation_state, "evaluate"):
        st.caption("Scores, iterations and accepted patches are read from persisted evaluation artifacts.")
        if summary:
            total = summary["total"] if summary["total"] is not None else "n/a"
            passed = summary["passed"] if summary["passed"] is not None else "n/a"
            metric_row(
                [
                    ("Final score", score_label(summary["score"])),
                    ("Passed", f"{passed}/{total}" if total != "n/a" else "n/a"),
                    ("Iterations", str(summary["iterations"])),
                    ("Accepted patches", str(summary["accepted_patches"])),
                ]
            )
        else:
            theme.empty_panel("No evaluation artifacts have been written in this session.", "analytics")

    final_state = (
        terminal
        if terminal in {"blocked", "failed"}
        else "complete"
        if "report.md" in names and terminal == "completed"
        else "pending"
    )
    with step_card("5 · Final results", final_state, "results"):
        if stored:
            _render_result(
                stored["result"],
                Path(stored["out_dir"]),
                stored.get("answers"),
            )
        else:
            theme.empty_panel("No factory result is available in this session.", "description")


if __name__ == "__main__":
    render()
