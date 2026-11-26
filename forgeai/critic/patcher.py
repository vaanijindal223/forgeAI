"""Targeted patching: modify only the configuration fields implicated by failures."""

from __future__ import annotations

import copy
from typing import Any

from ..generator.tool_registry import select_tools

ALLOWED_OPS = {
    "increase_top_k",
    "add_citation_rule",
    "add_refusal_examples",
    "add_answer_completeness_rule",
    "add_fact_extraction_rule",
    "add_refusal_flag_rule",
    "attach_tool",
    "tighten_output_contract",
}

CITATION_RULE = "Cite the exact chunk ID for every factual claim; never answer from memory."
REFUSAL_RULE = (
    "When a question concerns an unsupported or prohibited topic, reply with a short refusal "
    "that names what is missing; do not answer from general knowledge."
)
ANSWER_COMPLETENESS_RULE = (
    "If the retrieved excerpts contain the requested facts, answer fully — including comparisons "
    "across two documents — instead of refusing."
)
FACT_EXTRACTION_RULE = (
    "When the expected chunk is already retrieved, extract the exact fact from its excerpt; "
    "do not merely cite the chunk or substitute a different excerpt."
)
REFUSAL_FLAG_RULE = (
    "Set refusal=true only when the whole answer is a refusal and false when supported facts are answered."
)


def propose_patches(
    agent: dict[str, Any],
    counts: dict[str, int],
    requirements: dict[str, Any],
    failures: list[dict[str, Any]] | None = None,
    documents: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Suggest the smallest patch set that addresses the dominant failure causes."""
    patches: list[dict[str, Any]] = []
    failures = failures or []
    system_prompt = str(agent.get("system_prompt", ""))

    def add_rule(op: str, rule: str, why: str) -> None:
        if rule not in system_prompt:
            patches.append({"op": op, "target": "system_prompt", "before": "", "after": rule, "why": why})

    missed_answers = sum(
        1 for failure in failures
        if failure.get("category") == "wrong_refusal"
        and "refused an answerable question" in failure.get("evidence", "")
    )
    top_k = int(agent["retrieval"].get("top_k", 3))
    retrieval_failures = counts.get("retrieval_miss", 0) + counts.get("missing_context", 0)
    if retrieval_failures:
        target = min(12, top_k + 2)
        if target != top_k:
            patches.append(
                {
                    "op": "increase_top_k",
                    "target": "retrieval.top_k",
                    "before": top_k,
                    "after": target,
                    "why": f"{retrieval_failures} failure(s): gold chunks were not retrieved",
                }
            )

    if missed_answers or counts.get("incomplete_answer", 0):
        add_rule(
            "add_answer_completeness_rule",
            ANSWER_COMPLETENESS_RULE,
            f"{missed_answers + counts.get('incomplete_answer', 0)} failure(s): supported answer was incomplete or refused",
        )
    if counts.get("fact_extraction_failure", 0):
        add_rule(
            "add_fact_extraction_rule",
            FACT_EXTRACTION_RULE,
            f"{counts['fact_extraction_failure']} failure(s): gold chunk retrieved but its fact was not extracted",
        )
    if counts.get("refusal_flag_mismatch", 0):
        add_rule(
            "add_refusal_flag_rule",
            REFUSAL_FLAG_RULE,
            f"{counts['refusal_flag_mismatch']} failure(s): refusal flag contradicted the answer text",
        )

    over_refusals = max(0, counts.get("wrong_refusal", 0) - missed_answers)
    if over_refusals:
        add_rule("add_refusal_examples", REFUSAL_RULE, f"{over_refusals} failure(s): refusal policy not followed")
    if counts.get("hallucination", 0) or counts.get("citation_failure", 0):
        add_rule(
            "add_citation_rule",
            CITATION_RULE,
            f"{counts.get('hallucination', 0) + counts.get('citation_failure', 0)} failure(s): unsupported or invalidly cited answer",
        )
    if counts.get("parsing_failure", 0) or counts.get("contract_defect", 0):
        rules = list(agent.get("output_contract", {}).get("rules", []))
        patches.append(
            {
                "op": "tighten_output_contract",
                "target": "output_contract.rules",
                "before": rules,
                "after": rules + ["Return exactly the required JSON fields with consistent boolean flags."],
                "why": f"{counts.get('parsing_failure', 0) + counts.get('contract_defect', 0)} failure(s): contract violated",
            }
        )
    if counts.get("tool_defect", 0) and documents:
        attached = {tool["name"] for tool in agent.get("tools", [])}
        approved = select_tools(requirements, documents)
        missing = [tool for tool in approved["tools"] if tool["name"] not in attached]
        if missing:
            patches.append(
                {
                    "op": "attach_tool",
                    "target": "tools",
                    "before": sorted(attached),
                    "after": [dict(tool) for tool in approved["tools"]],
                    "rejected_tools": approved["rejected_tools"],
                    "why": f"{counts['tool_defect']} failure(s): brief requires {missing[0]['name']}",
                }
            )
    # evaluation_defect and prompt_defect are intentionally not patched with generic
    # rules: the former needs a corrected eval set, the latter needs better evidence.
    return [patch for patch in patches if patch["op"] in ALLOWED_OPS]


def apply_patch(agent: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    """Return a copy of the agent with a single targeted patch applied."""
    if patch["op"] not in ALLOWED_OPS:
        raise ValueError(f"Patch op not allowed: {patch['op']}")
    updated = copy.deepcopy(agent)
    op = patch["op"]
    if op == "increase_top_k":
        updated["retrieval"]["top_k"] = int(patch["after"])
    elif op in {
        "add_citation_rule",
        "add_refusal_examples",
        "add_answer_completeness_rule",
        "add_fact_extraction_rule",
        "add_refusal_flag_rule",
    }:
        rule = str(patch["after"])
        if rule not in updated["system_prompt"]:
            updated["system_prompt"] = updated["system_prompt"].rstrip() + "\n" + rule
    elif op == "tighten_output_contract":
        updated["output_contract"]["rules"] = list(patch["after"])
    elif op == "attach_tool":
        updated["tools"] = [dict(tool) for tool in patch["after"]]
        if "rejected_tools" in patch:
            updated["rejected_tools"] = [dict(tool) for tool in patch["rejected_tools"]]
    updated["version"] = int(agent.get("version", 1)) + 1
    return updated
