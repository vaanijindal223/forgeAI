"""Reusable presentation components for the ForgeAI console.

Business logic stays in ``ui/services``. This module only adapts those read-only
view models to the centralized ForgeAI Midnight design system in ``theme.py``.
"""

from __future__ import annotations

import json
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

import streamlit as st

from . import theme
from ..services.artifacts import read_text_safe, redact

_STATUS_COLORS = {
    "completed": "green",
    "blocked": "orange",
    "failed": "red",
    "incomplete": "yellow",
    "unknown": "gray",
}
_STATE_COLORS = {
    "pending": "gray",
    "ready": "blue",
    "running": "blue",
    "complete": "green",
    "blocked": "orange",
    "failed": "red",
    "stale": "yellow",
}
_EYEBROW_ICONS = {
    "FORGEAI": "bolt",
    "OPERATIONS": "account_tree",
    "BUILD": "build",
    "QUALITY": "analytics",
    "RUNTIME": "chat",
    "SETTINGS": "settings",
    "GUIDED TOUR": "play_arrow",
}
_KPI_ACCENTS = {
    "runs": "primary",
    "completed": "success",
    "blocked": "warning",
    "failed": "error",
    "average score": "violet",
    "scored runs": "cyan",
    "demo agents": "primary",
    "latest status": "muted",
}


def page_header(title: str, subtitle: str = "", eyebrow: str = "FORGEAI") -> None:
    """Render the compact header used by every page."""
    theme.inject_theme()
    label = eyebrow.upper()
    theme.html_block(f'<span class="forge-eyebrow">{theme.esc(label)}</span>')
    st.title(title)
    if subtitle:
        st.caption(subtitle)


def hero(title: str, tagline: str, detail: str = "") -> None:
    """Backward-compatible wrapper around the new hero banner."""
    theme.hero_banner(title, tagline, [part.strip() for part in tagline.split("·") if part.strip()] or [detail])


@contextmanager
def surface(key: str | None = None, elevated: bool = False) -> Iterator[None]:
    """Render an unbordered container; visual chrome is supplied by theme panels."""
    _ = (key, elevated)
    with st.container():
        yield


@contextmanager
def step_card(title: str, state: str, key: str) -> Iterator[None]:
    """Render one workflow step header with a state derived from real artifacts."""
    _ = key
    normalized = str(state).lower()
    try:
        index = int(title.split(" · ", 1)[0])
    except (ValueError, IndexError):
        index = 0
    theme.step_heading(index, title, normalized.upper())
    with st.container():
        yield


def section(title: str, caption: str = "") -> None:
    """Render a compact section heading with optional context."""
    theme.section_heading(title, caption)


def status_color(status: str) -> str:
    """Map a persisted status to a theme-aware badge color."""
    return _STATUS_COLORS.get(str(status).lower(), "blue")


def status_badge(status: str) -> None:
    """Render a persisted run status with the theme pill treatment."""
    theme.html_block(theme.status_pill(status))


def status_markdown(status: str) -> None:
    """Render the same status as an inline badge for compact result headers."""
    normalized = str(status).lower()
    color = _STATUS_COLORS.get(normalized, "blue")
    st.markdown(f":{color}-badge[{normalized.upper()}]")


def score_label(value: Any) -> str:
    """Format a score only when it is a real number."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return f"{float(value):.3f}"
    return "not scored"


def metric_row(metrics: list[tuple[str, str]]) -> None:
    """Render a compact metric strip."""
    theme.metric_strip(metrics)


def kpi_row(items: list[tuple[str, str, str, str | None]]) -> None:
    """Render compact KPI cards with icons and tooltips."""
    expanded = [
        (label, value, icon_name, _KPI_ACCENTS.get(label.lower(), "primary"), help_text)
        for label, value, icon_name, help_text in items
    ]
    theme.kpi_grid(expanded)


def normalize_icon(icon: str | None) -> str | None:
    """Accept a Material name, shortcode, emoji, or ``spinner`` unchanged where valid."""
    if not icon:
        return None
    value = icon.strip()
    if not value:
        return None
    if value.startswith(":") or value == "spinner":
        return value
    return f":material/{value}:"


def action_button(
    label: str,
    key: str,
    *,
    primary: bool = False,
    disabled: bool = False,
    icon: str | None = None,
) -> bool:
    """Render a consistently styled action button."""
    prefix = "forge-primary" if primary else "forge-quiet"
    return st.button(
        label,
        key=f"{prefix}-{key}",
        type="primary" if primary else "secondary",
        icon=normalize_icon(icon),
        disabled=disabled,
        width="stretch",
    )


def navigate_button(page: str, label: str, icon: str, key: str) -> None:
    """Move to another page from an explicit user action."""
    if action_button(label, key, icon=icon):
        st.switch_page(page)


def empty_state(message: str, icon: str = "info", key: str | None = None) -> None:
    """Render a quiet, professional empty state."""
    _ = key
    theme.empty_panel(message, icon)


def json_viewer(payload: Any, label: str = "JSON", expanded: bool = False) -> None:
    """Show redacted JSON in an expander."""
    with st.expander(label, expanded=expanded, icon=":material/code:"):
        if payload is None:
            st.caption("No valid artifact was found.")
        else:
            safe_payload = redact(payload)
            st.code(json.dumps(safe_payload, indent=2, ensure_ascii=False), language="json")


def text_viewer(path: Path | str, label: str, expanded: bool = False) -> None:
    """Show a redacted text artifact in an expander."""
    with st.expander(label, expanded=expanded, icon=":material/description:"):
        text = read_text_safe(path)
        st.code(text if text else "No readable content.", language="markdown")


def download_artifact(path: Path | str, label: str | None = None) -> None:
    """Offer a real artifact as a download."""
    target = Path(path)
    if not target.is_file():
        return
    st.download_button(
        label or target.name,
        data=target.read_bytes(),
        file_name=target.name,
        icon=":material/download:",
        width="stretch",
    )


def artifact_table(artifacts: list[dict[str, Any]]) -> None:
    """Render the artifact inventory as a polished read-only table."""
    if not artifacts:
        empty_state("No artifacts are present in this run directory.", key="forge-empty-artifacts")
        return
    rows = [
        {
            "Artifact": item["name"],
            "Size": f"{int(item['size']):,} B",
            "Modified": str(item["modified"]),
        }
        for item in artifacts
    ]
    theme.data_table(rows, ("Artifact", "Size", "Modified"))


def notice_for_issues(issues: list[str]) -> None:
    """Show artifact problems without hiding them."""
    if issues:
        st.warning(
            "Artifact checks: " + "; ".join(issues),
            icon=":material/report_problem:",
        )
