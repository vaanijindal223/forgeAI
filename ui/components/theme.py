"""ForgeAI Midnight design system.

Visual tokens live in one place and are injected as stable CSS custom properties.
All selectors use Streamlit's documented ``data-testid`` hooks or ForgeAI-owned
class names; none depend on generated emotion-cache class names.
"""

from __future__ import annotations

import html
from pathlib import Path
from typing import Any, Iterable, Mapping

import streamlit as st

PALETTE = {
    "bg": "#080F20",
    "sidebar": "#0B1730",
    "surface": "#111D35",
    "elevated": "#172744",
    "primary": "#2563EB",
    "cyan": "#22B8F0",
    "violet": "#8B5CF6",
    "success": "#10B981",
    "warning": "#F59E0B",
    "error": "#EF4444",
    "text": "#F1F5F9",
    "muted": "#94A3B8",
    "border": "#223655",
}

_ICON_PATHS = {
    "bolt": '<path d="M13 2 4.5 13H11l-1 9 8.5-11H12z"/>',
    "account_tree": '<path d="M12 3v5M6 8h12M6 8v5m12-5v5M4 13h4v5H4zm8 0h4v5h-4zm4 0h4v5h-4zM3 20h18"/>',
    "check_circle": '<path d="M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18Zm-4 9 3 3 5-6"/>',
    "block": '<circle cx="12" cy="12" r="9"/><path d="m6 6 12 12"/>',
    "error": '<circle cx="12" cy="12" r="9"/><path d="M12 7v6m0 4h.01"/>',
    "trending_up": '<path d="m4 17 6-6 4 4 6-7"/><path d="M15 8h5v5"/>',
    "analytics": '<path d="M4 20V10m5 10V4m5 16v-7m5 7V8"/>',
    "play_arrow": '<path d="m9 6 9 6-9 6z"/>',
    "schedule": '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
    "build": '<path d="M14.7 6.3a4 4 0 0 0-5 5L4 17l3 3 5.7-5.7a4 4 0 0 0 5-5l-3 3-3-3z"/>',
    "chat": '<path d="M21 12a8 8 0 0 1-8 8H7l-4 3 1.2-5.5A8 8 0 1 1 21 12Z"/>',
    "folder": '<path d="M3 6h6l2 2h10v11H3z"/>',
    "settings": '<circle cx="12" cy="12" r="3"/><path d="M12 2v3m0 14v3M4.2 4.2l2.1 2.1m11.4 11.4 2.1 2.1M2 12h3m14 0h3M4.2 19.8l2.1-2.1M17.7 6.3l2.1-2.1"/>',
    "arrow_forward": '<path d="M5 12h14m-5-5 5 5-5 5"/>',
    "shield": '<path d="M12 3 5 6v5c0 5 3 8 7 10 4-2 7-5 7-10V6z"/>',
    "code": '<path d="m9 8-4 4 4 4m6-8 4 4-4 4"/>',
    "description": '<path d="M6 3h9l5 5v13H6z"/><path d="M14 3v6h6M9 13h7M9 17h7"/>',
    "download": '<path d="M12 3v12m-4-4 4 4 4-4M5 20h14"/>',
    "fact_check": '<path d="M9 5H5v14h14v-4M8 12l2 2 4-5"/><circle cx="17" cy="8" r="3"/>',
    "gavel": '<path d="m13 3 8 8-3 3-8-8zM8 8l8 8-3 3-8-8zM4 20h9"/>',
    "search": '<circle cx="11" cy="11" r="7"/><path d="m16 16 5 5"/>',
}

CSS_PATH = Path(__file__).resolve().parents[1] / "forgeai_theme.css"


def inject_theme() -> None:
    """Install the design system once, in Streamlit's persistent style container.

    Passing a CSS ``Path`` makes Streamlit wrap the file in a ``<style>`` tag and
    send it to the event container, which survives ``st.navigation`` changes.
    """
    st.html(CSS_PATH)


def esc(value: Any) -> str:
    """Escape untrusted artifact text before embedding it in HTML."""
    return html.escape(str(value), quote=True)


def icon(name: str, size: int = 18, accent: str | None = None) -> str:
    """Return a compact inline SVG icon from the ForgeAI icon set."""
    path = _ICON_PATHS.get(name, _ICON_PATHS["bolt"])
    color = accent or "currentColor"
    return (
        f'<svg width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" '
        f'stroke="{color}" stroke-width="1.7" stroke-linecap="round" '
        f'stroke-linejoin="round" aria-hidden="true">{path}</svg>'
    )


def html_block(markup: str) -> None:
    """Render managed HTML inside a stable ForgeAI scope."""
    st.html(f'<div class="forge-scope">{markup}</div>')


def section_heading(title: str, caption: str = "") -> None:
    detail = f"<span>{esc(caption)}</span>" if caption else ""
    html_block(f'<div class="forge-section"><h3>{esc(title)}</h3>{detail}</div>')


def status_pill(status: Any) -> str:
    normalized = str(status).lower()
    if normalized == "passed":
        normalized = "passed"
    elif normalized in {"fail", "failed"} and str(status).lower() == "fail":
        normalized = "failedstate"
    css = normalized if normalized in {
        "completed", "blocked", "failed", "incomplete", "passed", "failedstate"
    } else "pending"
    return f'<span class="forge-pill forge-pill--{css}">{esc(str(status).upper())}</span>'


def hero_banner(title: str, subtitle: str, steps: Iterable[str]) -> None:
    chips = "".join(f'<span class="forge-chip">{esc(step)}</span>' for step in steps)
    visual = """
    <svg viewBox="0 0 320 180" role="presentation">
      <path class="forge-hero-line" d="M58 88 132 48M58 88l74 82M132 48l78 40M132 130l78-42M210 88l56-38M210 88l56 42"/>
      <circle class="forge-hero-dot" cx="58" cy="88" r="4"/>
      <circle class="forge-hero-node" cx="132" cy="48" r="21"/>
      <circle class="forge-hero-node" cx="132" cy="130" r="21"/>
      <circle class="forge-hero-node forge-hero-node--violet" cx="210" cy="88" r="24"/>
      <circle class="forge-hero-node" cx="266" cy="50" r="16"/>
      <circle class="forge-hero-node" cx="266" cy="130" r="16"/>
      <text class="forge-hero-label" x="122" y="52">BRIEF</text>
      <text class="forge-hero-label" x="119" y="134">DOCS</text>
      <text class="forge-hero-label" x="196" y="92">AGENT</text>
      <text class="forge-hero-label" x="256" y="54">EVAL</text>
      <text class="forge-hero-label" x="254" y="134">DEPLOY</text>
    </svg>
    """
    html_block(
        f"""
        <section class="forge-hero">
          <div class="forge-hero-glow forge-hero-glow--blue"></div>
          <div class="forge-hero-glow forge-hero-glow--violet"></div>
          <div class="forge-hero-copy">
            <span class="forge-eyebrow">ForgeAI · Agent Engineering Platform</span>
            <h2>{esc(title)}</h2>
            <p>{esc(subtitle)}</p>
            <div class="forge-hero-steps">{chips}</div>
          </div>
          <div class="forge-hero-visual">{visual}</div>
        </section>
        """
    )


def kpi_grid(items: Iterable[tuple[str, Any, str, str, str | None]]) -> None:
    """Render a compact KPI grid. Items are label, value, icon, accent, detail."""
    cards: list[str] = []
    for label, value, icon_name, accent, detail in items:
        color = PALETTE.get(accent, PALETTE["primary"])
        info = f'<div class="forge-kpi-detail">{esc(detail)}</div>' if detail else ""
        cards.append(
            f"""
            <div class="forge-kpi" style="--accent:{color}">
              <div class="forge-kpi-head">
                <span class="forge-kpi-label">{esc(label)}</span>
                <span class="forge-kpi-icon">{icon(icon_name, 18, color)}</span>
              </div>
              <div class="forge-kpi-value">{esc(value)}</div>
              {info}
            </div>
            """
        )
    html_block(f'<div class="forge-kpi-grid">{"".join(cards)}</div>')


def data_table(
    rows: Iterable[Mapping[str, Any]],
    columns: Iterable[str],
    title: str = "",
    caption: str = "",
) -> None:
    """Render a read-only table with the ForgeAI Midnight treatment."""
    column_names = list(columns)
    headers = "".join(f"<th>{esc(column)}</th>" for column in column_names)
    body_rows: list[str] = []
    for row in rows:
        body_rows.append(
            "<tr>" + "".join(f"<td>{esc(row.get(column, '—'))}</td>" for column in column_names) + "</tr>"
        )
    table = (
        f'<table class="forge-table"><thead><tr>{headers}</tr></thead><tbody>'
        + ("".join(body_rows) if body_rows else f'<tr><td colspan="{len(column_names)}">No rows recorded.</td></tr>')
        + "</tbody></table>"
    )
    if title or caption:
        panel(title or "Details", caption, table)
    else:
        html_block(table)


def metric_strip(items: Iterable[tuple[str, Any]], accent: str = "primary") -> None:
    cards = "".join(
        f'<div class="forge-metric"><div class="forge-metric-label">{esc(label)}</div>'
        f'<div class="forge-metric-value">{esc(value)}</div></div>'
        for label, value in items
    )
    html_block(f'<div class="forge-metric-strip" style="--accent:{PALETTE.get(accent, PALETTE["primary"])}">{cards}</div>')


def panel(title: str, caption: str = "", body: str = "") -> None:
    caption_html = f'<span class="forge-panel-caption">{esc(caption)}</span>' if caption else ""
    html_block(
        f'<section class="forge-panel"><div class="forge-panel-head">'
        f'<span class="forge-panel-title">{esc(title)}</span>{caption_html}</div>{body}</section>'
    )


def activity_panel(rows: Iterable[Mapping[str, Any]]) -> None:
    body_rows: list[str] = []
    for row in rows:
        body_rows.append(
            "<tr>"
            f'<td title="{esc(row.get("run", ""))}">{esc(row.get("run", "—"))}</td>'
            f"<td>{esc(row.get('stage', '—'))}</td>"
            f"<td>{status_pill(row.get('status', 'unknown'))}</td>"
            f"<td>{esc(row.get('score', '—'))}</td>"
            f"<td>{esc(row.get('elapsed', '—'))}</td>"
            "</tr>"
        )
    table = (
        '<table class="forge-table"><thead><tr>'
        "<th>Run</th><th>Stage</th><th>Status</th><th>Score</th><th>Elapsed</th>"
        "</tr></thead><tbody>"
        + ("".join(body_rows) if body_rows else '<tr><td colspan="5">No events recorded.</td></tr>')
        + "</tbody></table>"
    )
    panel("Recent activity", "Latest real events across discovered runs", table)


def action_cards_markup(items: Iterable[tuple[str, str, str, str, bool]]) -> str:
    """Return navigation-card markup. Items are label, detail, href, icon, primary."""
    cards: list[str] = []
    for label, detail, href, icon_name, primary in items:
        style = " forge-action--primary" if primary else ""
        cards.append(
            f'<a class="forge-action{style}" href="{esc(href)}">'
            f'<span><span class="forge-action-label">{esc(label)}</span>'
            f'<span class="forge-action-detail">{esc(detail)}</span></span>'
            f'<span class="forge-action-icon">{icon(icon_name or "arrow_forward", 18)}</span></a>'
        )
    return f'<div class="forge-action-grid">{"".join(cards)}</div>'


def action_cards(items: Iterable[tuple[str, str, str, str, bool]]) -> None:
    """Render navigation cards."""
    html_block(action_cards_markup(items))


def demo_cards_markup(items: Iterable[Mapping[str, Any]]) -> str:
    cards: list[str] = []
    for item in items:
        tools = item.get("tools") or []
        tool_label = ", ".join(str(tool) for tool in tools) if tools else "no tools"
        cards.append(
            """
            <article class="forge-demo-card">
              <div class="forge-demo-head">
                <span class="forge-demo-name">{name}</span>
                <span class="forge-demo-score">{score}</span>
              </div>
              <p class="forge-demo-desc">{description}</p>
              <div class="forge-demo-meta">
                <span>{cases} cases</span><span>{tools}</span><span>{status}</span>
              </div>
              <a class="forge-demo-link" href="{href}">Explore demo {arrow}</a>
            </article>
            """.format(
                name=esc(item.get("name", "Demo agent")),
                score=esc(item.get("score", "not scored")),
                description=esc(item.get("description", "Artifact-backed demonstration.")),
                cases=esc(item.get("cases", "—")),
                tools=esc(tool_label),
                status=esc(str(item.get("status", "unknown")).upper()),
                href=esc(item.get("href", "/demo_mode")),
                arrow=icon("arrow_forward", 14, PALETTE["cyan"]),
            )
        )
    return f'<div class="forge-demo-grid">{"".join(cards)}</div>'


def demo_cards(items: Iterable[Mapping[str, Any]]) -> None:
    html_block(demo_cards_markup(items))


def step_heading(index: int, title: str, state: str, accent: str = "primary") -> None:
    color = PALETTE.get(accent, PALETTE["primary"])
    html_block(
        f'<div class="forge-step"><div class="forge-step-head">'
        f'<span class="forge-step-title"><span class="forge-step-index" style="--accent:{color}">{index}</span>{esc(title)}</span>'
        f"{status_pill(state)}</div></div>"
    )


def empty_panel(message: str, icon_name: str = "info") -> None:
    html_block(f'<div class="forge-empty">{icon(icon_name, 20, PALETTE["muted"])}<div>{esc(message)}</div></div>')
