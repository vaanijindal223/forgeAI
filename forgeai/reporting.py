"""Scorecard and honest final report generation."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from jsonschema import validate

from .utils.hashing import prompt_hash
from .utils.io import project_root, read_json, write_json, write_jsonl, write_text


def _mean(values: list[float]) -> float:
    return round(sum(values) / len(values), 3) if values else 0.0


def build_scorecard(
    iteration: int,
    agent_version: int,
    results: list[dict[str, Any]],
    failures: list[dict[str, str]],
) -> dict[str, Any]:
    by_category = {
        category: _mean([r["score"] for r in results if r["category"] == category])
        for category in ("answerable", "refusal", "edge")
    }
    scorecard = {
        "iteration": iteration,
        "agent_version": agent_version,
        "overall": _mean([float(r["score"]) for r in results]),
        "by_category": by_category,
        "passed": sum(1 for r in results if r["passed"]),
        "total": len(results),
        "cases": results,
        "failures": failures,
    }
    validate(instance=scorecard, schema=read_json(project_root() / "schemas" / "scorecard.schema.json"))
    return scorecard


def write_scorecard(run_dir: str | Path, iteration: int, scorecard: dict[str, Any]) -> Path:
    return write_json(Path(run_dir) / f"scorecard_iteration_{iteration}.json", scorecard)


_RECOMMENDATIONS = {
    "retrieval_miss": "Raise retrieval.top_k or improve chunking; do not patch the answer prompt for missing gold chunks.",
    "missing_context": "Add evidence with a targeted ingestion change or narrow the requirement; avoid answer-only patches.",
    "fact_extraction_failure": "Patch the answer prompt to extract the fact from the already-retrieved gold chunk.",
    "incomplete_answer": "Add an answer-completeness rule and verify every supported sub-question is answered.",
    "hallucination": "Add a citation/evidence rule and reject unsupported sentences.",
    "wrong_refusal": "Distinguish unsupported topics from supported facts; patch refusal or completeness policy accordingly.",
    "refusal_flag_mismatch": "Normalise refusal flags from answer text and tighten the output contract.",
    "citation_failure": "Restrict citations to retrieved evidence and require a citation for factual claims.",
    "parsing_failure": "Tighten the output contract and validate JSON fields/types before judging.",
    "contract_defect": "Tighten the output contract and reject malformed answers.",
    "evaluation_defect": "Fix or remove the invalid eval case; do not patch the agent for a bad gold answer.",
    "tool_defect": "Attach the approved capability gate tool or disable the tool-dependent question.",
    "prompt_defect": "Inspect evidence quality before changing the prompt; generic citation rules are not a diagnosis.",
}


def _bullet_values(values: list[str], limit: int = 12) -> str:
    clean = [str(value) for value in values if str(value).strip()]
    return ", ".join(f"`{value}`" for value in clean[:limit]) or "none"


def _intake_section(requirements: dict[str, Any]) -> list[str]:
    validation = requirements.get("intake_validation", {}) or {}
    lines = [
        "## Intake and requirement projection",
        "",
        f"- Purpose: {requirements.get('purpose', 'n/a')}",
        f"- Brief intent: `{requirements.get('intent', {}).get('intent', 'n/a')}` "
        f"({requirements.get('intent', {}).get('rationale', 'no rationale recorded')})",
        f"- Audience: {requirements.get('audience', 'n/a')}",
        f"- Tone: {requirements.get('tone', 'n/a')}",
        f"- Must-answer topics ({len(requirements.get('must_answer', []))}): "
        + _bullet_values([item.get("topic", "") for item in requirements.get("must_answer", []) if isinstance(item, dict)]),
        f"- Must-refuse topics ({len(requirements.get('must_refuse', []))}): "
        + _bullet_values([item.get("topic", "") for item in requirements.get("must_refuse", []) if isinstance(item, dict)]),
        f"- Escalation: {requirements.get('escalation') or 'none specified'}",
        f"- Submitted requester answers: {validation.get('submitted_answers', 0)}; "
        f"consumed: {validation.get('consumed_answers', 0)}; "
        f"unconsumed: {_bullet_values(validation.get('unconsumed_answers', []))}",
        f"- Intake warnings: {_bullet_values(validation.get('warnings', []))}",
        f"- Blocking projection gaps: {_bullet_values(validation.get('critical_missing', []))}",
        "",
        "### Per-answer consumption",
        "",
        "| ID | Consumed | Fields | Reason |",
        "|---|---|---|---|",
    ]
    for entry in requirements.get("intake_consumption", []) or []:
        if not isinstance(entry, dict):
            continue
        lines.append(
            f"| {entry.get('clarification_id', '?')} | {str(bool(entry.get('consumed'))).lower()} | "
            f"{', '.join(entry.get('fields', [])) or 'none'} | {entry.get('reason', '') or 'consumed'} |"
        )
    if not requirements.get("intake_consumption"):
        lines.append("| none | - | - | No requester answers were supplied. |")
    lines.append("")
    return lines


def _groundability_section(requirements: dict[str, Any]) -> list[str]:
    ground = requirements.get("groundability", {}) or {}
    summary = ground.get("summary", {}) or {}
    diagnostics = ground.get("diagnostics", {}) or {}
    lines = [
        "## Groundability",
        "",
        f"- Status: `{ground.get('status', 'unknown')}`",
        f"- Gaps: {len(ground.get('gaps', []))}",
        f"- Blocking reason: {ground.get('blocking_reason') or 'none'}",
        f"- Examined topics: {summary.get('examined', len(ground.get('evidence', [])))}; "
        f"supported: {summary.get('supported', 0)}; "
        f"insufficient evidence: {summary.get('insufficient_evidence', 0)}; "
        f"unsupported: {summary.get('unsupported', 0)}; "
        f"ambiguous: {summary.get('ambiguous', 0)}; "
        f"refusal conflicts: {summary.get('refusal_conflicts', 0)}",
        "",
        "| Topic | Coverage | Required by | Evidence | Reason |",
        "|---|---|---|---|---|",
    ]
    for record in ground.get("evidence", []):
        if not isinstance(record, dict):
            continue
        previews = record.get("evidence_previews", []) or []
        preview = str(previews[0].get("excerpt", "")) if previews else "no excerpt"
        lines.append(
            f"| {record.get('topic', '?')} | {record.get('coverage_status', 'unknown')} | "
            f"{record.get('required_by', 'unknown')} | "
            f"{_bullet_values(record.get('chunk_ids', []))} — {preview[:160]} | "
            f"{str(record.get('reason', 'no reason'))[:220]} |"
        )
    lines.append("")
    for label in ("fully_supported", "partially_supported", "unsupported", "ambiguous", "not_required_by_brief", "blocking"):
        values = diagnostics.get(label, [])
        lines.append(f"- {label}: {_bullet_values(values) if isinstance(values, list) else 'none'}")
    lines.append("")
    return lines


def _eval_section(eval_set: dict[str, Any], scorecards: list[dict[str, Any]]) -> list[str]:
    cases = eval_set.get("cases", []) or []
    counts: dict[str, int] = {}
    origins: dict[str, int] = {}
    for case in cases:
        category = str(case.get("category", "unknown"))
        counts[category] = counts.get(category, 0) + 1
        origin = str(case.get("origin", "llm"))
        origins[origin] = origins.get(origin, 0) + 1
    notes = eval_set.get("generation_notes", {}) or {}
    final_case_scores = scorecards[-1].get("cases", []) if scorecards else []
    return [
        "## Evaluation set",
        "",
        f"- Eval set: `{eval_set.get('eval_set_id', 'n/a')}` ({len(cases)} cases)",
        f"- Category counts: " + ", ".join(f"{key}={value}" for key, value in sorted(counts.items())),
        f"- Case origins: " + ", ".join(f"{key}={value}" for key, value in sorted(origins.items())),
        f"- Model-generated: {notes.get('llm_cases', 'n/a')}; template fallback: {notes.get('template_fallback_cases', 'n/a')}",
        f"- Rejected cases: {len(notes.get('rejected_cases', []))}",
        f"- Final scored cases: {len(final_case_scores)}; passed: "
        f"{sum(1 for case in final_case_scores if case.get('passed'))}",
        "",
    ]


def _failure_section(scorecard: dict[str, Any], eval_set: dict[str, Any]) -> list[str]:
    lines = ["## What still fails, and why", ""]
    failures = scorecard.get("failures", []) or []
    if not failures:
        lines.append("- No failing cases in the final scorecard. This is a result of the evals, not a guarantee of general correctness.")
        lines.append("")
        return lines
    cases = {case["id"]: case for case in eval_set.get("cases", [])}
    results = {result["id"]: result for result in scorecard.get("cases", [])}
    for failure in failures:
        case_id = str(failure.get("case_id", "?"))
        category = str(failure.get("category", "unknown"))
        case = cases.get(case_id, {})
        result = results.get(case_id, {})
        deterministic = result.get("deterministic", {}) or {}
        answer = result.get("answer", {}) or {}
        lines += [
            f"- `{case_id}` — **{category}**: {failure.get('evidence', 'no evidence recorded')}",
            f"  - Question: {case.get('question', result.get('question', 'n/a'))}",
            f"  - Answer: {answer.get('answer', 'n/a')}",
            f"  - Evidence: citations {_bullet_values(answer.get('citations', []))}; "
            f"gold chunks {_bullet_values(case.get('source_chunk_ids', []))}; "
            f"fact coverage {deterministic.get('fact_coverage', 'n/a')}; "
            f"unsupported sentences {_bullet_values(deterministic.get('unsupported_sentences', []))}",
            f"  - Root cause: `{category}` — {failure.get('evidence', 'no evidence recorded')}",
            f"  - Recommendation: {_RECOMMENDATIONS.get(category, 'Inspect the artifact and repair the specific defect.')}",
        ]
    lines.append("")
    return lines


def _optimization_section(iteration_log: list[dict[str, Any]], current: dict[str, Any]) -> list[str]:
    lines = ["## Changes made", ""]
    if not iteration_log:
        lines.append("- No patches were applied (initial definition was kept).")
    else:
        for record in iteration_log:
            lines += [
                f"- Iteration {record.get('iteration')}: `{record.get('op')}` on `{record.get('target')}` — "
                f"accepted={record.get('accepted')}, score {record.get('score_before', 0):.3f} → "
                f"{record.get('score_after', 0):.3f} (Δ {record.get('score_delta', 0):+.3f}). "
                f"Decision: {record.get('reason', 'n/a')}. "
                f"Addressed: {_bullet_values(record.get('addresses', []))}. Why: {record.get('why', 'n/a')}",
                f"  - Critical checks before/after: {record.get('critical_before', {})} → {record.get('critical_after', {})}",
                f"  - Per-case deltas (worst first): "
                + ", ".join(
                    f"{row.get('case_id')}:{row.get('delta', 0):+.3f}"
                    for row in record.get("per_case_deltas", [])[:8]
                ),
                f"  - Candidate artifacts: `{record.get('candidate_answers', 'n/a')}`, "
                f"`{record.get('candidate_scorecard', 'n/a')}`",
            ]
    lines += [
        "",
        f"- Best-known agent preserved: version {current.get('version', 1)} "
        f"(`{current.get('agent_id', 'n/a')}`); worse candidates were rejected.",
        "",
    ]
    return lines


def _judge_section(scorecards: list[dict[str, Any]]) -> list[str]:
    all_results = [result for card in scorecards for result in card.get("cases", [])]
    both = [result for result in all_results if "order_gap" in result.get("llm", {})]
    order_gaps = [float(result["llm"].get("order_gap", 0.0)) for result in both]
    disagreements = sum(
        1
        for result in all_results
        if abs(float(result.get("llm", {}).get("score", 0)) - float(result.get("deterministic", {}).get("score", 0))) > 0.25
    )
    first_component = (all_results[0].get("score_components", {}) if all_results else {}) or {}
    return [
        "## Judge bias controls",
        "",
        f"- Every scored case was judged in both presentation orders ({len(both)} case judgements).",
        f"- Mean order gap: {_mean(order_gaps):.3f}; maximum: {max(order_gaps) if order_gaps else 0.0:.3f}.",
        f"- Blinded case IDs and no model identity were shown to the semantic judge.",
        f"- Deterministic vs LLM score disagreements >0.25: {disagreements} of {len(all_results)}.",
        "- Verbosity is ignored by the rubric; deterministic hard checks cap the final score.",
        "",
        "## Score formula",
        "",
        f"- {first_component.get('deterministic_weight', 0.75)} × deterministic score "
        f"+ {first_component.get('semantic_weight', 0.25)} × averaged semantic score.",
        "- A deterministic hard failure caps the combined score at 0.45; "
        f"this run's case-level cap was {first_component.get('hard_fail_cap', 1.0)} "
        "(1.0 means no hard failure was recorded); pass threshold is "
        f"{first_component.get('pass_threshold', 0.70)} with no hard failure.",
        "",
    ]


def write_final_report(
    run_dir: str | Path,
    config: Any,
    brief: str,
    requirements: dict[str, Any],
    agent: dict[str, Any],
    eval_set: dict[str, Any],
    scorecards: list[dict[str, Any]],
    iteration_log: list[dict[str, Any]],
    budget_summary: dict[str, Any],
    backend_name: str,
    status: str,
) -> Path:
    """Write report.md: scores, intake, evidence, failures, changes and limitations."""
    run_dir = Path(run_dir)
    final = scorecards[-1] if scorecards else {
        "overall": 0.0, "by_category": {}, "passed": 0, "total": 0, "failures": [], "cases": [],
    }
    lines: list[str] = [
        "# ForgeAI quality report",
        "",
        f"- Status: **{status}**",
        f"- Brief: {brief.strip()[:400]}",
        f"- Backend: `{backend_name}`",
        "",
        "## Scorecard per iteration",
        "",
        "| Iteration | Agent version | Overall | Answerable | Refusal | Edge | Passed |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for card in scorecards:
        cats = card.get("by_category", {})
        lines.append(
            f"| {card['iteration']} | {card['agent_version']} | {card['overall']:.3f} | "
            f"{cats.get('answerable', 0):.3f} | {cats.get('refusal', 0):.3f} | "
            f"{cats.get('edge', 0):.3f} | {card.get('passed', 0)}/{card.get('total', 0)} |"
        )
    lines += ["", f"- Final overall score: {final.get('overall', 0.0):.3f} "
              f"({final.get('passed', 0)}/{final.get('total', 0)} passed).", ""]

    lines += _intake_section(requirements)
    lines += [
        "## Agent configuration",
        "",
        f"- Agent: version {agent.get('version', 1)} (`{agent.get('agent_id', 'n/a')}`)",
        f"- Attached tools: {_bullet_values([tool.get('name', '') for tool in agent.get('tools', []) if isinstance(tool, dict)])}",
        f"- Rejected tools: {_bullet_values([tool.get('name', '') for tool in agent.get('rejected_tools', []) if isinstance(tool, dict)])}",
        f"- Retrieval: top_k={agent.get('retrieval', {}).get('top_k', 'n/a')}, "
        f"chunk_size={agent.get('retrieval', {}).get('chunk_size', 'n/a')}, "
        f"min_score={agent.get('retrieval', {}).get('min_score', 'n/a')}",
        f"- System prompt hash: `{prompt_hash(agent.get('system_prompt', ''))}`",
        f"- Retrieval config hash: `{prompt_hash(agent.get('retrieval', {}))}`",
        f"- Output contract rules: {len(agent.get('output_contract', {}).get('rules', []))}",
        "",
    ]
    lines += _eval_section(eval_set, scorecards)
    lines += _failure_section(final, eval_set)
    lines += _optimization_section(iteration_log, agent)
    lines += _judge_section(scorecards)
    lines += _groundability_section(requirements)
    lines += [
        "## Tool selection",
        "",
        "- Attached: " + (", ".join(f"`{t['name']}`" for t in agent.get("tools", [])) or "none"),
        "- Rejected: "
        + (", ".join(f"`{t['name']}` ({t['reason']})" for t in agent.get("rejected_tools", [])) or "none"),
        "",
        "## Budget and reproducibility",
        "",
        f"- {budget_summary.get('estimated_tokens', 0)} estimated tokens of {budget_summary.get('token_limit', 0)}",
        f"- {budget_summary.get('elapsed_seconds', 0)}s of {budget_summary.get('seconds_limit', 0)}s",
        f"- Seed: {config.seed}; max iterations: {config.max_iterations}; "
        f"max clarifying questions: {config.max_questions}; min eval cases: {config.min_eval_cases}",
        f"- Eval generation hash: `{eval_set.get('generated_by', {}).get('prompt_hash', 'n/a')}`",
        f"- Requirements hash: `{prompt_hash(requirements)}`",
        f"- Best agent artifact: `best_agent.json`; events: `events.jsonl`; answers per iteration: "
        "`answers_iteration_*.jsonl`",
        "",
        "## Limitations",
        "",
        (
            "- Semantic scoring used a deterministic mock overlap proxy (no network model in this run); deterministic checks still control facts, citations and refusals."
            if backend_name.startswith("mock")
            else "- An LLM judged semantic correctness; deterministic checks override it on facts, citations and refusals, but both can be wrong."
        ),
        "- Generated eval cases are derived from sampled chunks, so they test documented facts rather than every possible question.",
        "- Small open models produce variable JSON; schema guards and one repair attempt are used, and fallback answers are logged.",
        "- Results on this document set do not guarantee performance on unseen documents.",
        "- Optimization acceptance is limited to the generated eval set and critical deterministic checks; it is not a proof of general improvement.",
        "",
    ]
    return write_text(run_dir / "report.md", "\n".join(lines))


def write_iteration_log(run_dir: str | Path, records: list[dict[str, Any]]) -> Path:
    return write_jsonl(Path(run_dir) / "iterations.jsonl", records)
