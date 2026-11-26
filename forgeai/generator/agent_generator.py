"""Generate a schema-valid declarative agent definition."""

from __future__ import annotations

from typing import Any

from ..config import Config
from ..llm import LLM, task_prompt
from jsonschema import validate

from ..utils.hashing import prompt_hash
from ..utils.io import project_root, prompt_text, read_json
from ..utils.text import excerpt
from .tool_registry import TOOLS, select_tools

# The model only drafts these fields; the factory enriches the result with stable IDs,
# tool decisions and retrieval metadata before validating the final agent.
_GENERATION_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["system_prompt", "retrieval", "output_contract", "refusal_policy"],
    "properties": {
        "system_prompt": {"type": "string", "minLength": 40},
        "retrieval": {
            "type": "object",
            "required": ["chunk_size", "chunk_overlap", "top_k", "min_score"],
            "properties": {
                "chunk_size": {"type": "integer", "minimum": 200, "maximum": 4000},
                "chunk_overlap": {"type": "integer", "minimum": 0, "maximum": 800},
                "top_k": {"type": "integer", "minimum": 1, "maximum": 12},
                "min_score": {"type": "number", "minimum": 0, "maximum": 1},
            },
        },
        "tools": {"type": "array"},
        "output_contract": {"type": "object"},
        "refusal_policy": {"type": "string", "minLength": 1},
    },
}


def _grounded_rules(requirements: dict[str, Any]) -> list[str]:
    """Deterministic operating rules derived from the enriched requirements."""
    rules: list[str] = []
    purpose = str(requirements.get("purpose", "")).strip()
    audience = str(requirements.get("audience", "")).strip()
    tone = str(requirements.get("tone", "")).strip()
    if purpose:
        rules.append(f"Purpose: {purpose}")
    if audience:
        rules.append(f"Audience: {audience}. Write for that audience.")
    if tone:
        rules.append(f"Tone: {tone}.")
    topics = [str(item.get("topic", "")).strip() for item in requirements.get("must_answer", []) if isinstance(item, dict)]
    if topics:
        rules.append("Answer every supported sub-question from this topic set: " + "; ".join(topics[:20]) + ".")
    refusals = [str(item.get("topic", "")).strip() for item in requirements.get("must_refuse", []) if isinstance(item, dict)]
    if refusals:
        rules.append(
            "For these prohibited or unsupported topics, state that the supplied documents do not "
            "specify the information and do not answer from general knowledge: "
            + "; ".join(refusals[:20])
            + "."
        )
    response_policy = str(requirements.get("response_policy", "")).strip()
    if response_policy:
        rules.append("Response policy: " + response_policy)
    escalation = str(requirements.get("escalation", "")).strip()
    if escalation:
        rules.append(f"Escalate unresolved situations to {escalation}.")
    rules.extend(
        [
            "Extract the actual fact from the cited excerpt; never substitute a citation for the answer.",
            "If only part of a question is supported, answer the supported part and explicitly identify what cannot be confirmed.",
            "Set refusal=true only when the whole answer is a refusal; set false when supported facts are answered.",
        ]
    )
    return rules


def generate_agent(
    requirements: dict[str, Any],
    documents: list[dict[str, Any]],
    llm: LLM,
    config: Config,
) -> dict[str, Any]:
    """Produce the initial agent definition from validated requirements."""
    tools = select_tools(requirements, documents)
    instructions = prompt_text("agent_generator")
    payload = {
        "requirements": {
            "brief": requirements["brief"],
            "purpose": requirements.get("purpose"),
            "intent": requirements.get("intent"),
            "audience": requirements.get("audience"),
            "tone": requirements.get("tone"),
            "scope": requirements.get("scope"),
            "must_answer": requirements.get("must_answer", []),
            "must_refuse": requirements.get("must_refuse", []),
            "response_policy": requirements.get("response_policy"),
            "refusal_policy": requirements.get("refusal_policy"),
            "escalation": requirements.get("escalation"),
            "evidence_requirements": requirements.get("evidence_requirements"),
            "clarifications": requirements.get("clarifications", []),
            "groundability": requirements.get("groundability", {}).get("summary"),
        },
        "inventory": requirements.get("doc_inventory", []),
        "approved_tools": tools["tools"],
        "rejected_tools": tools["rejected_tools"],
    }
    prompt = task_prompt("agent_spec", payload, instructions)
    generated = llm.complete(
        "You generate declarative agent configurations as strict JSON. Return JSON only.",
        prompt,
        schema=_GENERATION_SCHEMA,
        default={
            "system_prompt": "Answer only from supplied excerpts and cite chunk IDs; refuse unsupported questions.",
            "retrieval": {"chunk_size": 900, "chunk_overlap": 120, "top_k": 2, "min_score": 0.02},
            "output_contract": {
                "format": "json",
                "fields": ["answer", "citations", "refusal", "tool_calls"],
                "rules": ["cite retrieved chunks", "refuse unsupported questions"],
            },
            "refusal_policy": "Refuse when evidence is missing.",
        },
        purpose="agent_spec",
    )

    approved_names = {tool["name"] for tool in tools["tools"]}
    attached = [
        {"name": t["name"], "rationale": t.get("rationale", "approved by capability gate")}
        for t in generated.get("tools", [])
        if t.get("name") in approved_names
    ]
    if not attached and tools["tools"]:
        attached = tools["tools"]
    retrieval = dict(generated.get("retrieval", {}))
    retrieval.setdefault("ranker", "bm25")
    retrieval.setdefault("citation_required", True)
    retrieval["min_score"] = max(0.0, float(retrieval.get("min_score", 0.02)))
    retrieval["top_k"] = max(1, min(12, int(retrieval.get("top_k", 2))))
    # Chunking is pinned to the factory's evaluated index; changing it would
    # invalidate the eval set's chunk-ID grounding and chat citations.
    retrieval["chunk_size"] = 900
    retrieval["chunk_overlap"] = 120

    model_prompt = str(generated.get("system_prompt", "")).strip()
    grounded_rules = _grounded_rules(requirements)
    final_prompt = "\n".join([model_prompt, "Operating rules from verified requirements:"] + grounded_rules)
    output_contract = dict(generated.get("output_contract", {}))
    output_contract.setdefault("format", "json")
    output_contract.setdefault("fields", ["answer", "citations", "refusal", "tool_calls"])
    contract_rules = list(output_contract.get("rules", []))
    for rule in (
        "Set refusal=true only when the whole answer is a refusal.",
        "Every factual claim must cite a retrieved chunk ID.",
        "Answer every supported sub-question and identify unsupported parts explicitly.",
    ):
        if rule not in contract_rules:
            contract_rules.append(rule)
    output_contract["rules"] = contract_rules
    refusal_policy = str(requirements.get("refusal_policy", "")).strip() or str(
        generated.get("refusal_policy", "Refuse when evidence is missing.")
    )

    final_agent = {
        "agent_id": "forgeai-agent",
        "version": 1,
        "requirements_ref": f"requirements@{prompt_hash(requirements)}",
        "system_prompt": final_prompt,
        "retrieval": retrieval,
        "tools": attached,
        "rejected_tools": tools["rejected_tools"],
        "output_contract": output_contract,
        "refusal_policy": refusal_policy,
        "generation": {
            "model": llm.name,
            "prompt_hash": prompt_hash(prompt),
            "seed": config.seed,
            "registry": [tool.name for tool in TOOLS],
            "brief_summary": excerpt(requirements["brief"], 160),
        },
    }
    validate(instance=final_agent, schema=read_json(project_root() / "schemas" / "agent.schema.json"))
    return final_agent
