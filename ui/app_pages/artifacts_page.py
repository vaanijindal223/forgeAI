"""Artifact explorer: inspect and download real run files with redaction."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ui.components import theme  # noqa: E402
from ui.components.common import (  # noqa: E402
    download_artifact,
    empty_state,
    metric_row,
    notice_for_issues,
    page_header,
    status_markdown,
)
from ui.services.artifacts import (  # noqa: E402
    discover_runs,
    read_json,
    read_text_safe,
    redact,
    summarize_run,
)


def _preview(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix == ".json":
        payload = read_json(path)
        if payload is None:
            return "Invalid JSON artifact."
        return json.dumps(redact(payload), indent=2, ensure_ascii=False)
    if suffix in {".jsonl", ".md", ".txt"}:
        return read_text_safe(path)
    return "Binary artifact — preview unavailable. Use the download button."


def _file_kind(name: str) -> str:
    suffix = Path(name).suffix.lower().lstrip(".")
    return suffix.upper() if suffix else "FILE"


def render() -> None:
    page_header(
        "Artifact explorer",
        "Browse files written by the factory. Text previews redact credential-like "
        "assignments before display; downloads use the real file bytes.",
        "OPERATIONS",
    )

    runs = [summarize_run(path) for path in discover_runs()]
    if not runs:
        empty_state("No run directories were found.", icon="folder", key="forge-artifact-empty")
        return

    options = {run["key"]: run for run in runs}
    selected_key = st.selectbox(
        "Run",
        options=list(options),
        format_func=lambda key: options[key]["name"],
        key="artifact_run_select",
        help="Only persisted run directories are listed.",
    )
    run = options[selected_key]

    theme.section_heading("Run overview", "Artifact inventory summary")
    status_markdown(str(run["status"]))
    st.caption(f"Path: `{run['path']}`")
    metric_row(
        [
            ("Files", str(len(run["artifacts"]))),
            ("Artifact issues", str(len(run["issues"]))),
            ("Score", "not scored" if run["score"] is None else f"{float(run['score']):.3f}"),
            ("Source", "demo" if run["is_demo"] else "run"),
        ]
    )
    notice_for_issues(list(run["issues"]))

    theme.section_heading("Files", "Select a row to preview and download it")
    if not run["artifacts"]:
        empty_state("No files were found in this run directory.", icon="description", key="forge-artifact-no-files")
        return

    rows = [
        {
            "Type": _file_kind(item["name"]),
            "Artifact": item["name"],
            "Size": f"{int(item['size']):,} B",
            "Modified": str(item["modified"]),
        }
        for item in run["artifacts"]
    ]
    state = st.dataframe(
        rows,
        hide_index=True,
        width="stretch",
        selection_mode="single-row",
        on_select="rerun",
        key="artifact_table",
        alt="Files present in the selected run directory",
    )
    selected_rows = state.selection.rows if hasattr(state, "selection") else []
    index = int(selected_rows[0]) if selected_rows else -1

    if not 0 <= index < len(run["artifacts"]):
        st.caption(
            "Select a file to preview and download it."
            if not selected_rows
            else "Previous row selection no longer matches the available artifacts."
        )
        return

    artifact = run["artifacts"][index]
    theme.section_heading("Selected artifact", "Real file bytes and redacted preview")
    theme.metric_strip(
        [
            ("File", artifact["name"]),
            ("Type", _file_kind(artifact["name"])),
            ("Size", f"{int(artifact['size']):,} B"),
            ("Modified", str(artifact["modified"])),
        ],
        accent="cyan",
    )
    download_artifact(artifact["path"])

    with st.expander("Redacted preview", expanded=True, icon=":material/visibility:"):
        language = "json" if artifact["name"].endswith(".json") else "text"
        st.code(_preview(artifact["path"]), language=language)


if __name__ == "__main__":
    render()
