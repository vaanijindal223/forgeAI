"""Headless Streamlit AppTest smoke tests for the frontend."""

from __future__ import annotations

import json
from html import unescape
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from forgeai.config import load_config
from ui.components import theme
from ui.services import builder

PAGES = Path(__file__).resolve().parents[2] / "ui" / "app_pages"


def test_entrypoint_renders_overview() -> None:
    at = AppTest.from_file(str(Path(__file__).resolve().parents[2] / "ui" / "app.py"), default_timeout=60).run()
    assert not at.exception
    assert [item.value for item in at.title] == ["Factory overview"]
    html = "\n".join(str(item.value) for item in at.html)
    assert "Welcome to ForgeAI" in html
    assert html.count('class="forge-kpi"') >= 8


def test_all_pages_render_without_exceptions() -> None:
    for path in sorted(PAGES.glob("*.py")):
        at = AppTest.from_file(str(path), default_timeout=60).run()
        assert not at.exception, f"{path.name}: {at.exception}"
        assert at.title, f"{path.name} rendered no title"


def test_configuration_never_displays_api_key(monkeypatch) -> None:
    secret = "SHOULD_NOT_APPEAR_UI_TEST"
    monkeypatch.setenv("FORGEAI_API_KEY", secret)
    assert load_config().api_key == secret

    at = AppTest.from_file(str(PAGES / "configuration.py"), default_timeout=60).run()
    assert not at.exception
    visible = [item.value for item in at.caption] + [item.value for item in at.markdown]
    assert all(secret not in str(value) for value in visible)
    assert any("configured (hidden)" in str(value) for value in visible)


def test_failed_factory_build_is_not_rendered_as_completed(monkeypatch, tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    failed_run = tmp_path / "failed_run"

    def explode(**kwargs):  # noqa: ANN003, ARG001
        raise RuntimeError("boom")

    monkeypatch.setattr(builder, "execute_build", explode)
    monkeypatch.setattr(builder, "output_dir", lambda root=tmp_path: failed_run)

    at = AppTest.from_file(str(PAGES / "factory.py"), default_timeout=60)
    at.session_state["factory_brief"] = "A brief"
    at.session_state["factory_intake"] = {
        "workspace": str(workspace),
        "questions": [],
        "documents": 1,
        "brief": "A brief",
    }
    at.run()
    assert not at.exception

    [button for button in at.button if button.label == "Run factory"][0].click().run()
    assert not at.exception

    markdown = [str(item.value) for item in at.markdown]
    html = [str(item.value) for item in at.html]
    errors = [str(item.value) for item in at.error]
    successes = [str(item.value) for item in at.success]

    assert any(":red-badge[FAILED]" in item for item in markdown)
    assert any("forge-pill--failed" in item and "FAILED" in item for item in html)
    assert any("Factory failed; no score was produced." in item for item in errors)
    assert not any("Factory run finished." in item for item in successes)
    assert (failed_run / "ui_error.txt").is_file()


@pytest.mark.parametrize(
    ("filename", "key"),
    [
        ("history.py", "history_table"),
        ("evaluations.py", "eval_case_table"),
        ("artifacts_page.py", "artifact_table"),
    ],
)
def test_stale_dataframe_selection_does_not_crash(filename: str, key: str) -> None:
    at = AppTest.from_file(str(PAGES / filename), default_timeout=60)
    at.session_state[key] = {"selection": {"rows": [999], "columns": [], "cells": []}}
    at.run()
    assert not at.exception, f"{filename}: {at.exception}"
    assert not at.error


def test_blocked_factory_build_is_not_rendered_as_completed(tmp_path: Path) -> None:
    blocked_run = tmp_path / "blocked_run"
    blocked_run.mkdir()
    (blocked_run / "requirements.json").write_text("{}", encoding="utf-8")
    (blocked_run / "budget.json").write_text("{}", encoding="utf-8")
    (blocked_run / "report.md").write_text("Blocked by groundability guard.", encoding="utf-8")
    (blocked_run / "events.jsonl").write_text(
        '{"ts": 0.1, "stage": "start"}\n'
        '{"ts": 0.2, "stage": "blocked", "reason": "unsupported topic"}\n',
        encoding="utf-8",
    )

    at = AppTest.from_file(str(PAGES / "factory.py"), default_timeout=60)
    at.session_state["factory_result"] = {
        "result": {"status": "blocked"},
        "out_dir": str(blocked_run),
        "answers": {},
    }
    at.run()

    assert not at.exception
    markdown = [str(item.value) for item in at.markdown]
    warnings = [str(item.value) for item in at.warning]
    successes = [str(item.value) for item in at.success]
    assert any(":orange-badge[BLOCKED]" in item for item in markdown)
    assert any("Factory blocked the brief." in item for item in warnings)
    assert not any("Factory run finished." in item for item in successes)


def test_blocked_factory_shows_topic_level_groundability_evidence(tmp_path: Path) -> None:
    blocked_run = tmp_path / "blocked_groundability"
    blocked_run.mkdir()
    (blocked_run / "requirements.json").write_text(
        json.dumps(
            {
                "groundability": {
                    "status": "blocked",
                    "summary": {"examined": 1, "supported": 0, "unsupported": 1},
                    "blocking_reason": "blocked: 1 unsupported brief topic (quantum teleportation procedures)",
                    "evidence": [
                        {
                            "topic": "quantum teleportation procedures",
                            "classification": "unsupported",
                            "coverage_status": "unsupported",
                            "required_by": "brief",
                            "blocking": True,
                            "chunk_ids": [],
                            "reason": "no adequate document evidence",
                            "evidence_previews": [],
                        }
                    ],
                }
            }
        ),
        encoding="utf-8",
    )
    (blocked_run / "budget.json").write_text("{}", encoding="utf-8")
    (blocked_run / "report.md").write_text("Blocked by groundability guard.", encoding="utf-8")
    (blocked_run / "events.jsonl").write_text(
        '{"ts": 0.1, "stage": "start"}\n'
        '{"ts": 0.2, "stage": "blocked", "reason": "blocked: 1 unsupported brief topic"}\n',
        encoding="utf-8",
    )

    at = AppTest.from_file(str(PAGES / "factory.py"), default_timeout=60)
    at.session_state["factory_result"] = {
        "result": {"status": "blocked"},
        "out_dir": str(blocked_run),
        "answers": {},
    }
    at.run()

    assert not at.exception
    html = "\n".join(str(item.value) for item in at.html)
    markdown = "\n".join(str(item.value) for item in at.markdown)
    assert "Groundability findings" in markdown
    assert "quantum teleportation procedures" in html
    assert "unsupported" in html.lower()


def test_theme_config_locks_the_forgeai_palette() -> None:
    root = Path(__file__).resolve().parents[2]
    config_text = (root / ".streamlit" / "config.toml").read_text(encoding="utf-8")
    expected = {
        "base": "dark",
        "primaryColor": "#2563EB",
        "backgroundColor": "#080F20",
        "secondaryBackgroundColor": "#111D35",
        "textColor": "#F1F5F9",
        "linkColor": "#22B8F0",
        "redColor": "#EF4444",
        "orangeColor": "#F59E0B",
        "greenColor": "#10B981",
        "violetColor": "#8B5CF6",
    }
    for key, value in expected.items():
        assert f'{key} = "{value}"' in config_text


def test_ui_uses_supported_html_and_stable_css_selectors() -> None:
    ui_root = Path(__file__).resolve().parents[2] / "ui"
    sources = [path.read_text(encoding="utf-8") for path in ui_root.rglob("*.py")]
    combined = "\n".join(sources)
    assert "unsafe_allow_html" not in combined
    assert "st.components.v1" not in combined
    assert "use_container_width" not in combined
    assert "st.html" in combined
    css = (ui_root / "forgeai_theme.css").read_text(encoding="utf-8")
    assert "forgeai_theme.css" in combined
    assert "st-emotion-cache" not in combined + css
    assert '[data-testid="stSidebarNavLink"]' in css
    assert 'class="forge-' in combined


def test_action_button_normalizes_material_icon_names() -> None:
    from ui.components.common import normalize_icon

    assert normalize_icon(None) is None
    assert normalize_icon("  ") is None
    assert normalize_icon("delete") == ":material/delete:"
    assert normalize_icon(":material/delete:") == ":material/delete:"
    assert normalize_icon("spinner") == "spinner"


def test_theme_css_file_matches_forgeai_palette() -> None:
    root = Path(__file__).resolve().parents[2]
    css = (root / "ui" / "forgeai_theme.css").read_text(encoding="utf-8")
    for token, value in theme.PALETTE.items():
        assert f"--forge-{token}: {value};" in css, f"missing CSS token: {token}"
    assert "st-emotion-cache" not in css
    assert '[data-testid="stSidebarNavLink"]' in css


def test_entrypoint_shows_product_identity() -> None:
    at = AppTest.from_file(
        str(Path(__file__).resolve().parents[2] / "ui" / "app.py"), default_timeout=60
    ).run()
    assert not at.exception
    html = "\n".join(str(item.value) for item in at.html)
    assert "ForgeAI" in html
    assert "Agent Engineering Platform" in html
    assert "Welcome to ForgeAI" in html
    assert "Turn your ideas into reliable, well-tested AI agents." in html


def test_factory_has_five_guided_steps() -> None:
    at = AppTest.from_file(str(PAGES / "factory.py"), default_timeout=60).run()
    assert not at.exception
    html = unescape("\n".join(str(item.value) for item in at.html))
    expected = (
        "1 · Define agent",
        "2 · Requirements & groundability",
        "3 · Agent generation",
        "4 · Evaluation & optimization",
        "5 · Final results",
    )
    for step in expected:
        assert step in html, f"missing step: {step}"
