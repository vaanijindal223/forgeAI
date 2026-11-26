"""End-to-end factory orchestration: one brief in, audited agent out."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from .config import Config, load_config
from .critic import apply_patch, classify_failures, propose_patches
from .evals import generate_eval_set
from .generator import generate_agent
from .ingest import BM25Index, chunk_documents, load_documents
from .intake import assess_groundability, interview
from .judge import score_eval_set
from .llm import Budget, build_llm
from .reporting import (
    build_scorecard,
    write_final_report,
    write_iteration_log,
    write_scorecard,
)
from .runner import batch_answer
from .utils.io import ensure_dir, read_text, write_json, write_jsonl
from .utils.logging import RunLogger


def _safe_config(config: Config) -> dict[str, Any]:
    """Return config metadata suitable for artifact logging (no credentials)."""
    return {
        key: ("***" if key.lower().endswith("api_key") else value)
        for key, value in config.__dict__.items()
    }


def _mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def _critical_metrics(card: dict[str, Any]) -> dict[str, int]:
    """Critical checks that must never regress when a candidate is accepted."""
    cases = card.get("cases", [])
    return {
        "passed": int(card.get("passed", 0)),
        "hard_failures": sum(1 for case in cases if case.get("deterministic", {}).get("hard_fail")),
        "format_invalid": sum(1 for case in cases if not case.get("deterministic", {}).get("format_valid")),
        "refusal_correct": sum(1 for case in cases if case.get("deterministic", {}).get("refusal_correct")),
        "citation_valid": sum(1 for case in cases if case.get("deterministic", {}).get("citation_valid")),
        "unsupported_sentences": sum(
            len(case.get("deterministic", {}).get("unsupported_sentences", [])) for case in cases
        ),
    }


def _per_case_deltas(
    previous: dict[str, Any], candidate: dict[str, Any]
) -> list[dict[str, Any]]:
    before = {case["id"]: float(case.get("score", 0.0)) for case in previous.get("cases", [])}
    after = {case["id"]: float(case.get("score", 0.0)) for case in candidate.get("cases", [])}
    rows = [
        {
            "case_id": case_id,
            "before": round(before.get(case_id, 0.0), 3),
            "after": round(score, 3),
            "delta": round(score - before.get(case_id, 0.0), 3),
        }
        for case_id, score in after.items()
    ]
    return sorted(rows, key=lambda row: row["delta"])


def _matches(previous: dict[str, Any], candidate: dict[str, Any]) -> tuple[bool, str]:
    """Accept a patch only on overall gain with no critical or category regression."""
    if candidate["overall"] <= previous["overall"] + 0.001:
        return False, "no gain"
    before, after = _critical_metrics(previous), _critical_metrics(candidate)
    if after["hard_failures"] > before["hard_failures"]:
        return False, "hard-failure regression"
    if after["format_invalid"] > before["format_invalid"]:
        return False, "output-contract regression"
    if after["refusal_correct"] < before["refusal_correct"]:
        return False, "refusal-correctness regression"
    if after["citation_valid"] < before["citation_valid"]:
        return False, "citation-validity regression"
    if after["unsupported_sentences"] > before["unsupported_sentences"]:
        return False, "unsupported-claim regression"
    if after["passed"] < before["passed"]:
        return False, "passed-case regression"
    regression = any(
        candidate["by_category"].get(category, 0) + 0.10 < previous["by_category"].get(category, 0)
        for category in ("answerable", "refusal", "edge")
    )
    return (not regression), ("category regression" if regression else "improved")


def run_factory(
    brief_path: str | Path,
    docs_dir: str | Path,
    out_dir: str | Path,
    config: Config | None = None,
    answers_path: str | Path | None = None,
    unattended: bool = True,
) -> dict[str, Any]:
    """Run all factory stages and write every artifact into *out_dir*."""
    config = config or load_config()
    run_dir = ensure_dir(Path(out_dir))
    budget = Budget(config.budget_tokens, config.budget_seconds)
    llm = build_llm(config, budget)
    logger = RunLogger(run_dir / "events.jsonl")
    brief = read_text(brief_path).strip()
    if not brief:
        raise ValueError("Brief is empty")

    logger.log("start", backend=llm.name, brief_chars=len(brief), config=_safe_config(config))
    documents = load_documents(docs_dir)
    base_chunks = chunk_documents(documents, chunk_size=900, overlap=120)
    base_index = BM25Index(base_chunks)
    logger.log("ingest", documents=len(documents), chunks=len(base_chunks))

    requirements = interview(brief, documents, llm, config, answers_path, unattended)
    logger.log(
        "interview",
        questions=len(requirements["clarifications"]),
        intent=requirements.get("intent", {}).get("intent"),
        consumed=requirements.get("intake_validation", {}).get("consumed_answers"),
    )
    if requirements.get("intake_validation", {}).get("blocking"):
        write_json(run_dir / "requirements.json", requirements)
        write_json(run_dir / "budget.json", budget.summary())
        write_final_report(
            run_dir,
            config,
            brief,
            requirements,
            {"version": 0, "tools": [], "rejected_tools": []},
            {"eval_set_id": "n/a", "cases": [], "generated_by": {}},
            [],
            [],
            budget.summary(),
            llm.name,
            "blocked: requester answers could not be projected safely",
        )
        logger.log("blocked", reason="intake validation", missing=requirements["intake_validation"]["critical_missing"])
        logger.flush()
        return {"status": "blocked", "run_dir": str(run_dir), "scorecards": []}

    requirements = assess_groundability(requirements, base_index, llm)
    write_json(run_dir / "requirements.json", requirements)
    logger.log("groundability", status=requirements["groundability"]["status"], gaps=len(requirements["groundability"]["gaps"]))

    if requirements["groundability"]["status"] == "blocked":
        write_json(run_dir / "budget.json", budget.summary())
        write_final_report(
            run_dir,
            config,
            brief,
            requirements,
            {"version": 0, "tools": [], "rejected_tools": []},
            {"eval_set_id": "n/a", "cases": [], "generated_by": {}},
            [],
            [],
            budget.summary(),
            llm.name,
            "blocked: documents cannot support the brief",
        )
        block_reason = requirements["groundability"].get("blocking_reason") or (
            "blocked: documents cannot support the brief"
        )
        logger.log("blocked", reason=block_reason)
        return {"status": "blocked", "run_dir": str(run_dir), "scorecards": []}

    agent = generate_agent(requirements, documents, llm, config)
    write_json(run_dir / "agent.json", agent)
    logger.log("generate_agent", tools=[t["name"] for t in agent["tools"]], top_k=agent["retrieval"]["top_k"])

    eval_set = generate_eval_set(requirements, base_chunks, llm, config)
    write_json(run_dir / "eval_set.json", eval_set)
    write_jsonl(run_dir / "eval_cases.jsonl", eval_set["cases"])
    logger.log("eval_generated", cases=len(eval_set["cases"]))

    # Chunking stays fixed across iterations so eval grounding remains valid;
    # only retrieval.top_k and prompt/contract fields are patched.
    chunks = base_chunks
    index = base_index
    chunks_by_id = {chunk["id"]: chunk for chunk in chunks}
    cases = eval_set["cases"]

    scorecards: list[dict[str, Any]] = []
    iteration_log: list[dict[str, Any]] = []
    current = agent
    for iteration in range(config.max_iterations + 1):
        answers = batch_answer(current, cases, index, llm, documents, requirements)
        write_jsonl(run_dir / f"answers_iteration_{iteration}.jsonl", answers)
        results = score_eval_set(cases, answers, chunks_by_id, llm)
        failures, counts = classify_failures(cases, results, llm if iteration == 0 else None)
        scorecard = build_scorecard(iteration, int(current["version"]), results, failures)
        write_scorecard(run_dir, iteration, scorecard)
        scorecards.append(scorecard)
        logger.log(
            "eval_run",
            iteration=iteration,
            overall=scorecard["overall"],
            failures=len(failures),
            categories=counts,
            budget=budget.summary(),
        )
        if not failures or iteration == config.max_iterations or budget.exceeded:
            break

        patches = propose_patches(current, counts, requirements, failures, documents)[:6]
        accepted_any = False
        op_categories = {
            "increase_top_k": {"retrieval_miss", "missing_context"},
            "add_citation_rule": {"hallucination", "citation_failure"},
            "add_refusal_examples": {"wrong_refusal"},
            "add_answer_completeness_rule": {"wrong_refusal", "incomplete_answer"},
            "add_fact_extraction_rule": {"fact_extraction_failure"},
            "add_refusal_flag_rule": {"refusal_flag_mismatch"},
            "tighten_output_contract": {"parsing_failure", "contract_defect"},
            "attach_tool": {"tool_defect"},
        }
        for patch in patches:
            candidate = apply_patch(current, patch)
            candidate_answers = batch_answer(candidate, cases, index, llm, documents, requirements)
            candidate_results = score_eval_set(cases, candidate_answers, chunks_by_id, llm)
            candidate_card = build_scorecard(
                iteration, int(candidate["version"]), candidate_results,
                classify_failures(cases, candidate_results)[0],
            )
            slug = re.sub(r"[^a-z0-9]+", "_", patch["op"]).strip("_")
            write_jsonl(run_dir / f"candidate_iteration_{iteration}_{slug}_answers.jsonl", candidate_answers)
            write_json(run_dir / f"candidate_iteration_{iteration}_{slug}_scorecard.json", candidate_card)
            accepted, reason = _matches(scorecard, candidate_card)
            addressed = [
                failure["case_id"]
                for failure in failures
                if failure.get("category") in op_categories.get(patch["op"], set())
            ]
            deltas = _per_case_deltas(scorecard, candidate_card)
            critical_before, critical_after = _critical_metrics(scorecard), _critical_metrics(candidate_card)
            record = {
                "iteration": iteration,
                "op": patch["op"],
                "target": patch["target"],
                "before": patch["before"],
                "after": patch["after"],
                "why": patch["why"],
                "addresses": addressed[:12],
                "score_before": scorecard["overall"],
                "score_after": candidate_card["overall"],
                "score_delta": round(candidate_card["overall"] - scorecard["overall"], 3),
                "critical_before": critical_before,
                "critical_after": critical_after,
                "per_case_deltas": deltas[:12],
                "candidate_answers": f"candidate_iteration_{iteration}_{slug}_answers.jsonl",
                "candidate_scorecard": f"candidate_iteration_{iteration}_{slug}_scorecard.json",
                "accepted": accepted,
                "reason": reason,
            }
            iteration_log.append(record)
            logger.log("patch", **record)
            if accepted:
                current = candidate
                accepted_any = True
                write_json(run_dir / "agent.json", current)
                break
        if not accepted_any:
            logger.log("stop", reason="no patch improved the score")
            break

    write_iteration_log(run_dir, iteration_log)
    write_json(run_dir / "scorecard.json", scorecards[-1])
    write_json(run_dir / "best_agent.json", current)
    write_json(run_dir / "budget.json", budget.summary())
    write_final_report(
        run_dir,
        config,
        brief,
        requirements,
        current,
        eval_set,
        scorecards,
        iteration_log,
        budget.summary(),
        llm.name,
        "completed",
    )
    logger.log("done", final_score=scorecards[-1]["overall"], version=current["version"])
    logger.flush()
    return {
        "status": "completed",
        "run_dir": str(run_dir),
        "scorecards": scorecards,
        "final_score": scorecards[-1]["overall"],
        "agent": current,
    }
