# ForgeAI assignment compliance checklist

Source: `C:\Users\pc\Downloads\OceanAI_Jr_GenAI_Engineer_Campus_Recruitment_Assignment.pdf` (outside the repository; no assignment document was found inside `C:\Users\pc\forgeai`).

This checklist combines the original assignment's nine mandatory core requirements, its data/assets and stretch goals, and the explicit mandatory capabilities in the correction brief. Status is updated only after verification.

Verification basis at this update: `125 passed` from `python -m pytest -q`; `15 passed` from `python -m pytest -q tests/ui/test_ui_app.py`; `python -m compileall -q forgeai ui scripts tests`; both demo artifact verifiers; v19 mock acceptance artifact verifiers; Northstar/unseen mock v19 at 22/22; unsupported mock v19 correctly blocked with named gaps; exact failed returns-policy inputs now complete via `runs/returns_policy_groundability_fix_v7` and, after the approved server restart, `runs/returns_policy_groundability_fix_v8` with all stages, 22 cases and artifact verifier PASS; fresh Streamlit health check returns HTTP 200 `ok`. The 09:58 UI run that reproduced the old block was traced to a Streamlit process started at 03:41:53, before the 04:04+ fixes; that stale process was stopped and replaced, and the fresh server produces `partial` non-blocking groundability with all refusal topics from the same answers. Prior final real-model acceptance `northstar_ollama_final_v6` with local `qwen3.5:4b` scored `0.941`, passed `24/24` cases (14 answerable / 5 refusal / 5 edge), used no backend fallbacks, preserved `best_agent.json`, and passed the artifact verifier. The final real-model returns-policy rerun `runs/returns_policy_groundability_fix_ollama_v5` scored `0.962` (`26/26`: 16 answerable / 5 refusal / 5 edge), completed every stage, used no backend fallbacks, preserved version 1 as best, passed the artifact verifier, and stayed within budget (`125763/400000`); zero hard failures, with two documented-absence flag mismatches recorded rather than penalised. Earlier real reruns `..._v1`–`..._v4` remain as diagnostic evidence.

## Mandatory core requirements

| # | Requirement | Acceptance detail | Status |
|---|---|---|---|
| 1 | Intake interviewer | Reads brief, inspects document folder, asks at most 5 useful clarifying questions only when information is missing. | VERIFIED |
| 1a | Intake answers | Every clarification answer is normalized and reflected in structured requirement fields; no answer silently discarded; consumption report retained. | VERIFIED |
| 1b | Structured requirements | Scope, audience, tone, must-answer, must-refuse, purpose, refusal/escalation policy and evidence requirements are populated. | VERIFIED |
| 1c | Brief intent | Distinguishes a single-question agent from a reusable domain assistant; does not silently broaden or narrow scope. | VERIFIED |
| 1d | Schema validation | Detects missing audience, empty must-answer for domain assistants, missing refusal policy, duplicate topics, contradictory scope, unused answers, unsupported claims and missing evidence. | VERIFIED |
| 2 | Groundability guard | Flags brief requirements the documents cannot support at the requirements stage. | VERIFIED |
| 2a | Evidence accuracy | Never claims a document supports information it does not contain; distinguishes unsupported topic from supported topic with insufficient retrieval evidence. | VERIFIED |
| 2b | Safe handling | Blocks builds requiring unsupported coverage unless the topic is explicitly classified as refusal; produces transparent evidence/gap report. | VERIFIED |
| 2c | Returns-policy incident | Response-style/malformed fragments are not `must_answer` (without filtering legitimate domain adjectives); topic-centred evidence previews, partial/unsupported distinction and specific blocking reason are persisted. | VERIFIED |
| 2d | UI groundability diagnostics | Factory page renders persisted topic coverage, evidence chunk IDs, previews, reasons and blocking flags without recomputing status. | VERIFIED |
| 3 | Agent generator | Produces complete declarative definition: identity, purpose, system prompt, audience, scope, restrictions, must-answer/refuse, retrieval, chunking, citations, tools, tool restrictions, output contract, refusal policy and formatting. | VERIFIED |
| 4 | Eval generator | Generates at least 20 cases from documents: answerable, refusal, edge cases, expected facts/evidence, difficult/paraphrase/multi-fact/ambiguous/negative cases; prompts committed. | VERIFIED |
| 4a | Eval validation | Validates source documents, chunk IDs, expected facts in evidence, duplicates, contradictory gold answers, category distribution, IDs and schema; deterministic fallback; no manufactured facts. | VERIFIED |
| 5 | Judge | Automated per-case scoring of groundedness, factual correctness, citation correctness, refusal correctness, completeness and output-contract compliance. | VERIFIED |
| 5a | Bias controls | Blinded case IDs, controlled/randomized order, order-swapped judging, position-bias checks, verbosity-neutral scoring, self-preference controls; deterministic checks not hidden by LLM scores. | VERIFIED |
| 6 | Critic–optimizer | Runs evals, classifies every failure, diagnoses root cause, applies targeted fix, reruns same eval set, max 3 iterations, logs every change. | VERIFIED |
| 6a | Acceptance rules | No regression in critical deterministic checks, unsupported claims, refusal correctness or output schema; measurable improvement or documented trade-off; best-known agent preserved. | VERIFIED |
| 7 | Honest reporting | Agent definition, per-iteration scorecard and report with remaining failures and reasons; no fabricated success. | VERIFIED |
| 7a | Detailed report | Run summary, intake, groundability, agent config, eval breakdown, per-failure analysis, optimization history, budget, reproducibility and final limitations. | VERIFIED |
| 8 | Runnable product | Generic chat/runner loads any produced definition and answers with retrieval, citations, refusals, partial support handling, output contract and real tool-call display. | VERIFIED |
| 9 | Two demonstrations | HR Policy Assistant and Ship Spares Assistant run end to end with complete committed artifacts: requirements, definitions, generated evals, iteration logs, scorecards and synthesis prompts. | VERIFIED |

## Data and assets

| Requirement | Acceptance detail | Status |
|---|---|---|
| Unseen brief support | Factory works unattended on briefs and document folders not seen during development. | VERIFIED |
| Real-model acceptance | Northstar brief with local `qwen3.5:4b` produces a complete scored run with preserved best agent and no backend fallbacks. | VERIFIED (0.941, 24/24) |
| Two different demo sets | HR policy PDFs; ship-spares catalogue CSV plus supplier PDFs; synthesis prompts committed. | VERIFIED |
| Tool registry | 3–4 tools: CSV lookup, calculator, keyless public HTTP API, current date; only needed tools attached; no weather tool on HR agent. | VERIFIED |
| Complete artifacts | All requirements documents, agent definitions, generated eval sets, iteration logs and scorecards committed. | VERIFIED |
| Groundability incident rerun | Failed returns-policy inputs complete all stages with 22 cases, `partial` non-blocking groundability and verified artifacts. | VERIFIED (mock v7 and post-restart v8, 0.936; stale-UI regression diagnosed and fixed) |
| Real-model returns-policy rerun | Same inputs with local `qwen3.5:4b`; all stages, 26 cases, 0.962, no fallbacks, best agent preserved. | VERIFIED (0.962, 26/26) |

## Optional stretch goals

| Stretch goal | Acceptance detail | Status |
|---|---|---|
| Prompt tournament | Two or three candidate prompts compared by eval set; comparison in report. | NOT VERIFIED |
| Budget enforcement | Token/latency budget per run with early stopping when an iteration stops paying for itself. | VERIFIED (final run 125763/400000; earlier diagnostic overrun logged) |
| Human checkpoint | Requester approves or edits requirements before generation proceeds. | NOT VERIFIED |
| Factory vs human baseline | Hand-written demo agent compared with factory using evals. | NOT VERIFIED |
| Regression mode | Documents change; old eval set re-run against regenerated agent; report what broke. | NOT VERIFIED |
| UI and hosting | Simple Streamlit/Gradio UI plus free-tier hosting. | VERIFIED (Streamlit Community Cloud at `https://forgeai-arcvka6z2mhbed5bkkkjsh.streamlit.app/`; hosted Factory smoke test completed with 0.981) |

## Evaluation criteria from the correction brief

| Criterion | Acceptance detail | Status |
|---|---|---|
| Evidence-based groundability | Supported / partially supported / unsupported classification backed by cited chunks. | VERIFIED |
| Retrieval supplies relevant evidence | Gold chunks retrieved for known cases; context assembly, deduplication and multi-chunk support improved only with evidence. | VERIFIED |
| Fact extraction and answer quality | Direct, complete, natural answers with actual facts extracted from documents; multi-fact questions answered fully. | VERIFIED |
| Citation validity | Every factual claim cites a retrieved chunk that actually supports it; no invented or irrelevant citations. | VERIFIED |
| Refusal reliability | Unsupported, partially supported, ambiguous, out-of-scope and externally dependent questions handled distinctly; deterministic refusal checks. | VERIFIED |
| Evaluation groundedness | Gold answers derive from source documents; minimum coverage and category distribution enforced. | VERIFIED |
| Optimizer honesty | Targeted patches, real before/after scores, no best-agent regression, max 3 iterations. | VERIFIED |
| Generic runner consistency | Runner behaves like evaluator for both demo and newly generated agents. | VERIFIED |
| Tool governance | Tool schemas, capability requirements, selection justification, execution validation, network gate and call limits preserved. | VERIFIED |
| Security and reliability | Secret redaction, safe ingestion, bounded retries/iterations/budgets, append-only events, schema validation, deterministic mock mode. | VERIFIED |
| Regression safety | Existing demo artifacts and verifier preserved; no historical artifacts altered to inflate scores. | VERIFIED |
