"""Deployment entrypoint for Streamlit Community Cloud.

The engine normally defaults to a local Ollama server at 127.0.0.1:11434, which
is unreachable on a hosted free tier. This entrypoint selects the deterministic
``mock`` backend only when ``FORGEAI_BACKEND`` has not been supplied by the
platform (for example via Streamlit secrets). Existing environment settings and
future secret-backed real-model configuration therefore still win.
"""

from __future__ import annotations

import os

os.environ.setdefault("FORGEAI_BACKEND", "mock")

from ui.app import main  # noqa: E402  (environment default must be set first)


if __name__ == "__main__":
    main()
