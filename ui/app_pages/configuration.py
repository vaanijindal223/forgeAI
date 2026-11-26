"""Configuration: session-only overrides for the real engine config, with no secret display."""

from __future__ import annotations

import sys
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from forgeai.config import load_config  # noqa: E402

from ui.components import theme  # noqa: E402
from ui.components.common import metric_row, page_header, section  # noqa: E402
from ui.services.state import config, credential_status, init_session, update_config  # noqa: E402

_WIDGET_KEYS = (
    "cfg_backend",
    "cfg_model",
    "cfg_ollama_host",
    "cfg_api_base",
    "cfg_timeout",
    "cfg_seed",
    "cfg_max_iterations",
    "cfg_max_questions",
    "cfg_min_eval_cases",
    "cfg_budget_tokens",
    "cfg_budget_seconds",
)
_BACKENDS = ["ollama", "mock", "openai_compat"]


def _config_rows(cfg: object) -> list[dict[str, str]]:
    return [
        {"Field": key, "Value": "configured (hidden)" if key == "api_key" else str(value)}
        for key, value in sorted(vars(cfg).items())
    ]


def render() -> None:
    init_session()
    cfg = config()
    page_header(
        "Configuration",
        "Overrides apply to this browser session only. Nothing is written to .env "
        "and credentials are never rendered.",
        "SETTINGS",
    )

    theme.metric_strip(
        [
            ("Backend", str(cfg.backend).upper()),
            ("Model", cfg.model),
            ("API key", credential_status()),
            ("Overrides", "session only"),
        ],
        accent="primary",
    )
    theme.html_block(
        '<div class="forge-empty">Hard guarantees enforced by the engine: max 5 intake questions, '
        "max 3 iterations, min 20 eval cases.</div>"
    )

    section("Backend and model", "Connection settings passed to the selected engine backend.")
    cols = st.columns([2, 2, 2])
    with cols[0]:
        backend = st.selectbox(
            "Backend",
            _BACKENDS,
            index=_BACKENDS.index(cfg.backend) if cfg.backend in _BACKENDS else 0,
            key="cfg_backend",
            help="Mock is deterministic; OpenAI-compatible calls require a hidden API key.",
        )
        model = st.text_input(
            "Model",
            value=cfg.model,
            key="cfg_model",
            help="Model identifier passed to the selected backend.",
        )
    with cols[1]:
        host = st.text_input(
            "Ollama host",
            value=cfg.ollama_host,
            key="cfg_ollama_host",
            help="Used only when the backend is ollama.",
        )
        api_base = st.text_input(
            "OpenAI-compatible API base",
            value=cfg.api_base,
            key="cfg_api_base",
            help="Used only when the backend is openai_compat.",
        )
    with cols[2]:
        timeout = st.number_input(
            "Timeout (seconds)",
            min_value=1,
            value=int(cfg.timeout),
            key="cfg_timeout",
            help="Per-call timeout for backend requests.",
        )
        seed = st.number_input(
            "Seed",
            min_value=0,
            value=int(cfg.seed),
            key="cfg_seed",
            help="Deterministic seed used by the engine.",
        )

    section("Limits and budget", "Engine ceilings are enforced even if a larger value is entered.")
    limits = st.columns([2, 2, 2])
    with limits[0]:
        max_questions = st.number_input(
            "Max questions (capped at 5)",
            min_value=0,
            max_value=5,
            value=int(cfg.max_questions),
            key="cfg_max_questions",
            help="The engine hard-clamps this value at 5.",
        )
        max_iterations = st.number_input(
            "Max iterations (capped at 3)",
            min_value=0,
            max_value=3,
            value=int(cfg.max_iterations),
            key="cfg_max_iterations",
            help="The engine hard-clamps this value at 3.",
        )
    with limits[1]:
        min_cases = st.number_input(
            "Minimum eval cases (at least 20)",
            min_value=20,
            value=int(cfg.min_eval_cases),
            key="cfg_min_eval_cases",
            help="The engine requires at least 20 evaluation cases.",
        )
        budget_tokens = st.number_input(
            "Token budget",
            min_value=1,
            value=int(cfg.budget_tokens),
            key="cfg_budget_tokens",
            help="Token ceiling recorded in each run's budget artifact.",
        )
    with limits[2]:
        budget_seconds = st.number_input(
            "Time budget (seconds)",
            min_value=1,
            value=int(cfg.budget_seconds),
            key="cfg_budget_seconds",
            help="Time ceiling recorded in each run's budget artifact.",
        )
        st.caption(f"API key: **{credential_status()}**")
        if backend == "openai_compat" and not cfg.api_key:
            st.warning(
                "Set FORGEAI_API_KEY in the environment or .env before building or chatting."
            )

    try:
        updated = update_config(
            backend=str(backend),
            model=str(model),
            ollama_host=str(host),
            api_base=str(api_base),
            timeout=int(timeout),
            seed=int(seed),
            max_questions=int(max_questions),
            max_iterations=int(max_iterations),
            min_eval_cases=int(min_cases),
            budget_tokens=int(budget_tokens),
            budget_seconds=int(budget_seconds),
        )
        st.success("Session configuration updated.", icon=":material/check_circle:")
    except ValueError as exc:
        updated = cfg
        st.error(f"Configuration rejected: {exc}")

    section("Effective session configuration", "The API key is shown only as a presence marker.")
    theme.data_table(
        _config_rows(updated),
        ("Field", "Value"),
    )

    section("Environment defaults", "Loaded from environment / .env at app start. Secrets are omitted.")
    theme.data_table(
        _config_rows(load_config()),
        ("Field", "Value"),
    )

    if st.button(
        "Reset to environment defaults",
        width="stretch",
        icon=":material/restart_alt:",
        key="forge-config-reset",
    ):
        st.session_state["ui_config"] = load_config()
        for key in _WIDGET_KEYS:
            st.session_state.pop(key, None)
        st.rerun()


if __name__ == "__main__":
    render()
