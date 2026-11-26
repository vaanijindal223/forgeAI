#!/usr/bin/env python3
"""Generic chat runner for any generated agent definition."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from forgeai.config import load_config
from forgeai.runner import chat


def main() -> int:
    parser = argparse.ArgumentParser(description="Chat with a generated ForgeAI agent")
    parser.add_argument("--agent", required=True, help="Path to agent.json")
    parser.add_argument("--docs", required=True, help="Document folder used by the agent")
    parser.add_argument("--backend", choices=["ollama", "openai_compat", "mock"])
    parser.add_argument("--model")
    parser.add_argument(
        "--allow-network",
        action="store_true",
        help="Explicitly permit the public_http weather tool (off by default)",
    )
    args = parser.parse_args()
    config = load_config().with_overrides(backend=args.backend, model=args.model)
    chat(args.agent, args.docs, config, allow_network=args.allow_network)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
