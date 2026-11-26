"""Playground: chat with a generated agent through the existing runner."""

from __future__ import annotations

import sys
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ui.components import theme  # noqa: E402
from ui.components.common import action_button, empty_state, json_viewer, page_header, section  # noqa: E402
from ui.services.artifacts import discover_runs, summarize_run  # noqa: E402
from ui.services.playground import (  # noqa: E402
    approved_tools,
    ask,
    discover_doc_dirs,
    doc_label,
    load_context,
    output_contract,
)
from ui.services.state import config, init_session  # noqa: E402


@st.cache_resource(show_spinner=False)
def _cached_context(run_dir: str, docs_dir: str) -> dict:
    return load_context(Path(run_dir), Path(docs_dir))


def _evidence_map(context: dict, result: dict) -> dict[str, str]:
    evidence = {chunk["id"]: str(chunk.get("text", "")) for chunk in context["chunks"]}
    for key, value in (result.get("tool_evidence") or {}).items():
        if isinstance(value, dict):
            evidence[str(key)] = str(value.get("text", ""))
    return evidence


def render() -> None:
    init_session()
    cfg = config()
    page_header(
        "Playground",
        "Loads a real agent.json and calls the existing runner. Answers, citations, "
        "tool evidence and refusals come from that call, not from the UI.",
        "RUNTIME",
    )

    runs = [summarize_run(path) for path in discover_runs()]
    agents = [run for run in runs if isinstance(run["agent"], dict)]
    if not agents:
        empty_state("No runs with a valid agent.json were found.", icon="chat", key="forge-play-empty")
        return

    options = {run["key"]: run for run in agents}
    preferred = st.session_state.get("playground_run")
    default_index = list(options).index(preferred) if preferred in options else 0
    selected_key = st.selectbox(
        "Generated agent / run",
        options=list(options),
        index=default_index,
        format_func=lambda key: options[key]["name"],
        key="playground_run_select",
        help="The agent definition is read from the selected run directory.",
    )
    selected = options[selected_key]
    st.session_state["playground_run"] = selected_key

    doc_dirs = discover_doc_dirs()
    doc_options = {str(path): path for path in doc_dirs}
    auto_docs = selected.get("docs_dir")
    if auto_docs and str(auto_docs) in doc_options:
        default_docs = str(auto_docs)
    elif doc_options:
        default_docs = next(iter(doc_options))
    else:
        default_docs = ""
    selected_docs = st.selectbox(
        "Document set used by retrieval",
        options=list(doc_options) or [default_docs],
        index=0 if not default_docs or default_docs not in doc_options else list(doc_options).index(default_docs),
        format_func=lambda value: doc_label(Path(value)) if value else "No document sets found",
        key="playground_docs",
        help="Choose the folder that supplied the agent's source documents.",
    )
    if not selected_docs:
        st.error("No supported document folder was found. Add source documents before chatting.")
        return

    allow_network = st.toggle(
        "Allow network tools",
        value=False,
        key="playground_network",
        help="Off by default. Only affects agents generated with public_http.",
    )
    if allow_network:
        st.warning("Network access is enabled for this session.", icon=":material/public:")
    else:
        theme.html_block(theme.status_pill("NETWORK OFF"))

    agent = selected["agent"]
    contract = output_contract(agent)
    tools = approved_tools(agent)

    theme.section_heading("Loaded agent", "Definition read from agent.json")
    theme.metric_strip(
        [
            ("Agent", selected["name"].replace("Demo · ", "")),
            ("Version", str(agent.get("version", "n/a"))),
            ("Source", selected["backend"]),
            ("Tools", str(len(tools))),
        ],
        accent="cyan",
    )
    info = st.columns([2, 2, 2])
    with info[0]:
        st.markdown("**Output contract**")
        st.caption(f"Format: {contract.get('format', 'not declared')}")
        st.caption(str(contract.get("fields", [])))
    with info[1]:
        st.markdown("**Approved tools**")
        st.caption(", ".join(tools) or "none attached")
    with info[2]:
        st.markdown("**Refusal policy**")
        st.caption(str(agent.get("refusal_policy") or "not declared")[:300])
    with st.expander("Output contract rules", icon=":material/gavel:"):
        rules = contract.get("rules", [])
        if rules:
            for rule in rules:
                st.markdown(f"- {rule}")
        else:
            st.caption("No rules were declared in agent.json.")

    try:
        context = _cached_context(selected_key, selected_docs)
    except Exception as exc:
        st.error(f"Could not load agent context: {type(exc).__name__}: {exc}")
        return

    theme.section_heading("Conversation", "Real runner answers with citations and tool evidence")
    messages = st.session_state.setdefault("playground_messages", [])
    if action_button("Clear conversation", "playground-clear", icon="delete"):
        st.session_state["playground_messages"] = []
        st.rerun()

    for message in messages:
        with st.chat_message("user"):
            st.markdown(message["question"])
        with st.chat_message("assistant"):
            result = message["result"]
            if result.get("refusal"):
                theme.html_block(theme.status_pill("REFUSAL"))
            st.markdown(result.get("answer", ""))
            citations = result.get("citations", [])
            st.caption(f"Citations: {', '.join(citations) if citations else 'none'}")
            evidence = _evidence_map(context, result)
            with st.expander("Citation evidence", icon=":material/fact_check:"):
                if citations:
                    for citation in citations:
                        st.markdown(f"**`{citation}`**")
                        st.caption(
                            evidence.get(citation, "Referenced evidence was not found in this context.")[:1200]
                        )
                else:
                    st.caption("No citations were returned.")
            with st.expander("Retrieval and tool trace", icon=":material/account_tree:"):
                st.caption(f"Retrieved IDs: {result.get('retrieved_ids', [])}")
                json_viewer(result.get("tool_calls", []), "Tool calls")
                for key, value in (result.get("tool_evidence") or {}).items():
                    if not isinstance(value, dict):
                        continue
                    st.markdown(
                        f"**`{key}`** · `{value.get('tool', 'tool')}` · `{value.get('status', 'n/a')}`"
                    )
                    st.caption(str(value.get("text", ""))[:800])

    prompt = st.chat_input("Ask the generated agent a question")
    if prompt:
        if cfg.backend == "openai_compat" and not cfg.api_key:
            st.error("FORGEAI_API_KEY is not configured; the runner cannot call this backend.")
            return
        with st.chat_message("user"):
            st.markdown(prompt)
        try:
            with st.spinner("Retrieving evidence and running the agent..."):
                result = ask(context, prompt, cfg, allow_network=allow_network)
        except Exception as exc:
            st.error(f"Runner failed: {type(exc).__name__}: {exc}")
            return
        with st.chat_message("assistant"):
            if result.get("refusal"):
                theme.html_block(theme.status_pill("REFUSAL"))
            st.markdown(result.get("answer", ""))
            st.caption(f"Citations: {', '.join(result.get('citations', [])) or 'none'}")
        messages.append({"question": prompt, "result": result})
        st.session_state["playground_messages"] = messages
        st.rerun()

    section("Loaded agent definition", "Read directly from agent.json within the selected run.")
    json_viewer(agent, "agent.json")


if __name__ == "__main__":
    render()
