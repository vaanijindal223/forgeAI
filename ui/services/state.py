"""Shared Streamlit session state and UI runtime configuration."""

from __future__ import annotations

from typing import Any

import streamlit as st

from forgeai.config import Config, load_config


def init_session() -> None:
    """Initialise shared state once for every page and AppTest run."""
    defaults: dict[str, Any] = {
        "ui_config": load_config(),
        "factory_files": [],
        "factory_intake": None,
        "factory_result": None,
        "playground_run": None,
        "playground_messages": [],
    }
    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value


def config() -> Config:
    """Return the current UI-owned engine configuration."""
    init_session()
    value = st.session_state.get("ui_config")
    return value if isinstance(value, Config) else load_config()


def update_config(**overrides: Any) -> Config:
    """Apply UI overrides while preserving hidden credentials from the environment."""
    current = config()
    updated = current.with_overrides(**overrides)
    st.session_state["ui_config"] = updated
    return updated


def credential_status() -> str:
    """Report whether a key exists without ever revealing its value."""
    return "configured (hidden)" if bool(config().api_key) else "not configured"
