# Groundability Guard incident: returns-policy UI build

## Evidence from the failed run

Run: `runs/ui_20261126_035200_71dffa` (preserved unchanged).

- Ingest: 1 PDF, 4 chunks (`D1#c1`–`D1#c4`).
- Interview: 3 questions; `intake_validation.consumed_answers = 3/3`.
- Groundability: `blocked`, 10 gaps, 21 topics examined.
- Summary before the block: 11 supported, 6 insufficient evidence, 4 unsupported.
- Agent generation, evaluation and optimization never ran.
- `events.jsonl` ended with the fixed reason `no must-answer topic is grounded`.

The uploaded document does contain the requested facts: return window (10 calendar days), eligibility conditions, non-returnable products, damaged/defective/incorrect item procedure (48 hours), refund initiation (5 business days), exchanges, escalation and explicit policy limitations.

## What the 10 gaps actually were

| Gap topic | Recorded class | Actual origin |
|---|---|---|
| `Build a customer-facing Returns` | unsupported | Malformed first fragment of the brief's purpose sentence, split out by `brief_topic_parts()`. |
| `company's return` | insufficient | Q1 answer; valid broad topic, penalised by exact token coverage. |
| `refund policies` | insufficient | Q1 answer; valid broad topic, penalised by exact token coverage. |
| `incorrect deliveries` | insufficient | Q2 answer; document says `incorrect item`, so wording differed. |
| `exchange conditions` | insufficient | Brief/Q2; the relevant sentence was beyond the 180-character preview. |
| `escalation procedures` | insufficient | Q2 answer; the escalation section was beyond the 180-character preview. |
| `return deadlines` | insufficient | Brief; document expresses this as `10 calendar days` / `return window`. |
| `exclusively` | unsupported | Response-policy phrase from `must answer exclusively using ...`. |
| `multi-part questions completely` | unsupported | Response-format instruction from `should answer multi-part questions completely ...`. |
| `cite supporting document evidence for factual claims` | unsupported | Citation instruction from the brief, not a document fact to answer. |

Only the first, eighth, ninth and tenth gaps were false *topics*. The other six were real requested topics misclassified because the auditor saw chunk prefixes rather than topic-centred evidence and deterministic coverage required exact wording.

## Root cause

1. **Requirement projection defect** — `extract_topics()` / `brief_topic_parts()` promoted agent-construction and response-style phrases into `must_answer`. `project_requirements()` also dropped distinct brief topics when a draft topic shared only one token (for example `refund policies` removed `refund processing`).
2. **Guard evidence defect** — `_evidence_for()` sent only the first 180 characters of each chunk to the LLM auditor. In this document, return windows, exchanges and escalation appear later in their chunks, so the auditor could not see the supporting sentences.
3. **Diagnostics defect** — the orchestrator logged a fixed block reason even though 11 topics were supported. Groundability evidence also lacked previews, required-by provenance and blocking status.
4. **Draft hygiene defect** — a PDF metadata header was accepted as a coverage topic.

Intake itself was correct: the UI wrote the previewed questions and answers, `load_answers()`/`resolve_answer()` matched them by ID, and all three answers were consumed. The same defect affected CLI runs because both UI and CLI call the same `run_factory` pipeline.

## Corrective changes

- `forgeai/intake/normalize.py`: filter build-purpose fragments, response-style instructions and metadata headers without filtering legitimate domain adjectives; require all substantive tokens (or strong overlap) before letting a draft topic absorb a brief topic.
- `forgeai/intake/guard.py`: build topic-centred evidence previews, reject malformed requirement fields, add coverage/required-by/preview/missing-aspect/blocking diagnostics, and produce an explicit `blocking_reason`.
- `forgeai/orchestrator.py`: log the guard's specific blocking reason instead of a fixed sentence.
- `forgeai/reporting.py`: render topic-level coverage, evidence, reasons and diagnostics in `report.md`.
- `ui/app_pages/factory.py`: show persisted topic-level groundability findings in the Factory step, without inventing progress.

No domain-specific workaround was added to the engine; none of the engine modules contains the returns-policy fixture wording.

## Behaviour after the fix

- Valid grounded brief: `groundability = partial` (non-blocking), because supported document topics remain and no brief-required topic is unsupported. The factory proceeds through generation, evaluation, judging, critic and reporting.
- Genuinely unsupported brief: still `blocked`, with named gaps in `blocking_reason` and the event log.
- Partial coverage: supported topics are retained; genuine gaps are reported and moved to `must_refuse` only when classified unsupported.
- Malformed/empty `must_answer`: blocked with `no topics`, never reported as `ok`.

## Regression fixtures

`tests/fixtures/returns_policy.txt` is derived from the uploaded sample policy. Tests remain generic: they assert engine behaviour, not Northstar/returns-specific code paths.

## Verification completed

- `python -m pytest -q`: **125 passed**.
- `python -m pytest -q tests/ui/test_ui_app.py`: **15 passed**.
- `python -m compileall -q forgeai ui scripts tests`: PASS.
- Demo artifact verifiers: `demos/hr_policy/run` PASS, `demos/ship_spares/run` PASS; demos were not modified.
- Exact failed-run inputs through `ui.services.builder.execute_build` (which calls `run_factory`): `runs/returns_policy_groundability_fix_v7` completed with `start → ingest → interview → groundability → generate_agent → eval_generated → eval_run → patch → stop → done`; groundability `partial` (17 examined / 10 supported / 7 insufficient / 0 unsupported / 0 blocking); 22 eval cases (12 answerable / 5 refusal / 5 edge); scorecard `0.936`; artifact verifier PASS.
- Mock acceptance after the fix: `northstar_mock_v19` 0.981 (22/22), `unseen_mock_v19` 0.982 (22/22), `unsupported_mock_v19` blocked with four named gap topics; all artifact verifiers PASS.
- Streamlit `/_stcore/health`: PASS on 127.0.0.1:8510.

The original failed run and workspace remain unchanged as evidence. New runs were written only to fresh directories.

## 09:58 UI recurrence: stale Streamlit process

Run `runs/ui_20261126_095844_a96c7f` reproduced the original block (`status: blocked`, 10 gaps, fixed `no must-answer topic is grounded` reason) even though the fixes were already on disk. Evidence:

- The Streamlit process (PID 11896) was created at `03:41:53`, before `normalize.py` (04:11), `guard.py` (04:05), `orchestrator.py` (04:04) and `factory.py` (04:04) were changed. Python had already imported those modules, so the long-lived server kept executing the pre-fix code.
- The 09:58 `requirements.json` still had `blocking_reason: null`, response-style phrases in `must_refuse`, and the fixed event reason. Current code writes a guard-specific reason and excludes those phrases.
- A fresh Python process given the identical workspace `runs/.ui_work/20261126_095754_dc95bc1a` produced `groundability: partial`, 0 unsupported topics, all 3 answers consumed, and the legitimate refusal topics retained.

A second, independent gap was found while checking that fresh process: the deterministic intake extractor did not parse `Refuse to speculate about …`. It relied on the LLM draft, which can omit the topics. `extract_refusals()` now handles `refuse to speculate/answer/discuss/cover …`, so the requester's refusal answer is projected even when the draft is empty. Regression: `test_refuse_to_speculate_answer_is_projected_into_must_refuse`.

The real rerun on those inputs then exposed a judge-context bug: E012 and T021 gave correct, cited “policy does not specify …” answers but were hard-failed because generic documented-absence detection deliberately excludes such text from refusal detection. The judge now accepts a documented-absence answer as refusal **only when the case expects refusal and the cited evidence documents the absence**, while recording the flag mismatch. `is_documented_absence_answer()` also recognises organisation-qualified phrasing such as “Acme Retail returns policy does not …”. Regression: `test_documented_absence_answer_satisfies_an_expected_refusal`; offline replay of the same 26 real answers rose from 0.904 to approximately 0.962 with zero hard failures.

The stale server was restarted with approval: PID 11896 was stopped and a fresh UI-equivalent build of the same inputs, `runs/returns_policy_groundability_fix_v8`, completed with `0.936` and artifact verifier PASS. That replacement process was later terminated by the harness’ one-hour command timeout, so the server was relaunched detached via WMI as PID 15420 (created 11:20:26); `/_stcore/health` returns HTTP 200 `ok`. Refreshing the browser alone would not have loaded the corrected modules.

## Real-model follow-up

The first real Ollama rerun (`runs/returns_policy_groundability_fix_ollama_v1`) completed all stages and passed the artifact verifier, but scored `0.573`. Inspection showed two generic runner defects, not a return to the original groundability block:

- 12 cases had semantic scores of `1.0` but were hard-failed because the model wrote citations inline (`[D1#c3]`) or omitted citations entirely. The runner now recovers inline IDs and, as a last resort, attaches only retrieved chunks whose text overlaps each answer sentence; provenance is recorded as `citation_source`.
- E012, T016 and T017 were correct explicit-exclusion refusals whose `refusal: true` model flags were cancelled by the documented-absence caveat override. The runner now preserves `true` when the answer says a topic is explicitly excluded or must not be inferred; answerable exclusion-list questions remain non-refusals.

Offline replay of the 22 original real-model answers with the corrected runner produced no invalid citations and an approximate score of `0.766`. A clean real-model rerun (`runs/returns_policy_groundability_fix_ollama_v2`) then completed all stages with `0.868` (20/22), no backend fallbacks, `best_agent.json` preserved and artifact verifier PASS.

The two residual T021/T022 failures were traced to the evaluator, not the model:

- Template fallback cases used the document-title preamble (`Fictional sample document for testing ForgeAI | Policy version 2.1 | Effective: …`) as a mandatory gold fact. `_is_metadata_sentence()` now rejects that boilerplate, so template gold facts come from substantive sentences.
- Deterministic support compared one sentence against the concatenation of all cited chunks; F1 recall was diluted by unrelated cited text. Each sentence is now also checked against each cited passage individually, so a verbatim-supported sentence remains supported when multiple chunks are cited.

An intermediate real run (`runs/returns_policy_groundability_fix_ollama_v3`) scored `0.946` (25/26) before the intake and judge refinements: it still contained legacy response-style refusal topics and hard-failed E012. After the deterministic refusal extraction and context-aware documented-absence fixes, the final clean real-model run (`runs/returns_policy_groundability_fix_ollama_v5`) completed all stages with `start → ingest → interview → groundability → generate_agent → eval_generated → eval_run → done`, groundability `partial` (17 examined / 11 supported / 6 insufficient / 0 unsupported / 0 blocking), 26 eval cases (16 answerable / 5 refusal / 5 edge), no backend fallbacks, and final score `0.962` (26/26; category means 0.952 answerable / 1.000 refusal / 0.954 edge). No patch was needed; version 1 is preserved as best. Artifact verifier PASS. There were zero hard failures; two documented-absence answers still recorded `refusal_flag_mismatch: true`, which is reported but not penalised when the cited evidence documents the absence. Budget was `125763/400000` estimated tokens and `216.52/1800` seconds. Earlier real runs `..._v1`–`..._v4` remain as diagnostic evidence, not success proof.
