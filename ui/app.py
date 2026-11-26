"""ForgeAI Streamlit frontend entrypoint.

Run from the repository root:

    streamlit run ui/app.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ui.components import theme  # noqa: E402
from ui.services.state import config, credential_status, init_session  # noqa: E402

PAGES_DIR = Path(__file__).resolve().parent / "app_pages"


def _page(filename: str, title: str, icon: str) -> st.Page:
    return st.Page(str(PAGES_DIR / filename), title=title, icon=f":material/{icon}:")


def main() -> None:
    st.set_page_config(
        page_title="ForgeAI — AI Agent Engineering & Evaluation Platform",
        page_icon=":material/account_tree:",
        layout="wide",
        initial_sidebar_state="expanded",
    )
    theme.inject_theme()
    init_session()
    cfg = config()

    with st.sidebar:
        theme.html_block(
            f"""
            <div class="forge-sidebar-brand">
              <span class="forge-sidebar-mark">{theme.icon('bolt', 21, '#FFFFFF')}</span>
              <span>
                <span class="forge-sidebar-name">ForgeAI</span><br>
                <span class="forge-sidebar-subtitle">Agent Engineering Platform</span>
              </span>
            </div>
            """
        )

    pages = {
        "Workspace": [
            _page("overview.py", "Overview", "home"),
            _page("factory.py", "Factory", "build"),
            _page("evaluations.py", "Evaluations", "analytics"),
            _page("playground.py", "Playground", "chat"),
        ],
        "Operations": [
            _page("history.py", "Run history", "history"),
            _page("artifacts_page.py", "Artifacts", "folder"),
            _page("demo_mode.py", "Demo center", "play_arrow"),
            _page("configuration.py", "Configuration", "settings"),
        ],
    }
    navigation = st.navigation(pages, position="sidebar", expanded=True)

    with st.sidebar:
        theme.html_block(
            f"""
            <div class="forge-runtime">
              <div class="forge-runtime-title">Runtime status</div>
              <div class="forge-runtime-row">
                <span class="forge-runtime-dot"></span>
                <span>{theme.esc(str(cfg.backend).upper())} · {theme.esc(cfg.model)}</span>
              </div>
              <div class="forge-runtime-row">{theme.icon('shield', 12, theme.PALETTE['muted'])} API key: {theme.esc(credential_status())}</div>
            </div>
            """
        )

    navigation.run()


if __name__ == "__main__":
    main()
