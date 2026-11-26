# ForgeAI core-engine correction — Phase 2 root-cause report

Status before implementation: **read-only audit complete**. No engine code was changed during Phase 1/2 except the compliance checklist and this report.

## Evidence base

- Original assignment: `C:\Users\pc\Downloads\OceanAI_Jr_GenAI_Engineer_Campus_Recruitment_Assignment.pdf` (not present inside the repository).
- Failed UI run: `runs\ui_20261126_002054_424110`.
- Failed-run input: `runs\.ui_work\20261126_002008_e21b6fd7\answers.json`.
- Current source: `forgeai/`, `ui/`, `prompts/`, `schemas/`, `tests/`.

---

## Confirmed defects

### 1. Requester answers are matched by exact ID only and can be silently discarded

**Evidence:** `runs\.ui_work\20261126_002008_e21b6fd7\answers.json` contains Q1–Q3 answers under many aliases; `forgeai/intake/interviewer.py:102-110` accepts only an exact ID match, otherwise substitutes `"inferred"`. The UI generates questions in one model call (`ui/services/builder.py:169-184`) and `run_factory` generates them again (`forgeai/orchestrator.py:74`) with no stable question contract. `ui/services/builder.py:100-130` compensates with a fragile alias table.

**Root cause:** The intake contract is non-deterministic across two LLM calls, and the engine has no semantic answer reconciliation.

**Affected modules:** `forgeai/intake/interviewer.py`, `ui/services/builder.py`, `ui/app_pages/factory.py`.

**Assignment requirements affected:** 1 intake interviewer, 7 honest reporting.

**Proposed fix:** Persist the previewed question IDs/questions with the answers, reuse them in the build, and add ID/alias/question-text reconciliation in the engine. Never replace a supplied answer with an inferred one when a reconciliation match exists.

**Regression tests:** exact ID, alias, question-text and no-cross-claim matching; second interview call cannot discard a previewed answer; max-five cap retained.

---

### 2. Clarification answers are not projected into structured requirements

**Evidence:** Failed `requirements.json` contains:

```json
"brief": "How many annual paid leave days are employees entitled to?",
"scope": {"in_scope": ["How many annual paid leave days are employees entitled to?"], "out_of_scope": []},
"audience": "the requester's audience",
"tone": "clear and professional",
"must_answer": [],
"must_refuse": []
```

while `answers.json` contains the full audience, seven must-answer topics, seven prohibited topics, escalation to People Operations and detailed tone instructions. `forgeai/intake/interviewer.py:174-193` only injects clarifications into a prompt and copies the model draft verbatim at lines 218-231.

**Root cause:** No deterministic post-processing maps interview answers to requirement fields; the small model's weak JSON is authoritative.

**Affected modules:** `forgeai/intake/interviewer.py`, `schemas/requirements.schema.json`, downstream generator/evaluator/runner payloads.

**Assignment requirements affected:** 1, 2, 3, 4, 7, 8.

**Proposed fix:** Add deterministic intake normalization/projection: enriched purpose, intent classification, audience, scope, tone, must-answer, must-refuse, response/refusal/escalation/evidence policy, plus a per-answer consumption report with explicit reasons for unconsumed answers. Include clarifications in downstream prompts as supporting context, but make structured fields authoritative.

**Regression tests:** multi-topic answers populate all fields; refusal topics populate `must_refuse`; narrow single-question briefs stay narrow; every requester answer is consumed or explicitly explained; no duplicate topics.

---

### 3. Groundability passes vacuously when `must_answer` is empty

**Evidence:** Failed `requirements.json` has `groundability: {"status":"ok","gaps":[],"evidence":[]}`. `forgeai/intake/guard.py:37-40` builds topics only from `must_answer`; lines 70-71 set `verdicts=[]` and lines 126-135 return `ok`. `_brief_topic()` at `interviewer.py:130-139` only recognizes `about`/`covering` phrasing, so the interrogative brief produced no fallback topic.

**Root cause:** Guard has no independent topic source and no validation that at least one topic was examined.

**Affected modules:** `forgeai/intake/guard.py`, `forgeai/intake/interviewer.py`.

**Assignment requirements affected:** 2.

**Proposed fix:** Derive topics from purpose/scope/brief when `must_answer` is empty; classify each topic as supported, partially supported/insufficient evidence, or unsupported; never report `ok` with zero examined topics; only convert unsupported topics into refusals, and block only when a core ask is unsupported and not refusable.

**Regression tests:** fully supported, partially supported, unsupported, unsupported-as-refusal, conflicting/insufficient evidence, and zero-topic briefs.

---

### 4. E015 was an output-contract/refusal-flag defect, not an evidence failure

**Evidence:** Answer text: “The provided documents do not contain detailed insurance exclusions…”; deterministic `refusal_correct: false`, `hard_fail: true`; LLM judge `1.0`. Retrieved/cited chunks `D1#c6`/`D1#c7` literally state the exclusions are not defined. `forgeai/judge/deterministic.py:60-64` requires the boolean flag and rejects any citation in a refusal case. `forgeai/runner/agent_runner.py:179-182` only normalizes `null`, not a false flag that contradicts refusal text.

**Root cause:** Small-model JSON flag inconsistency plus a judge rule that treats valid absence-evidence citations as a failure.

**Affected modules:** `forgeai/runner/agent_runner.py`, `forgeai/judge/deterministic.py`, `forgeai/critic/classifier.py`.

**Assignment requirements affected:** 5, 6, 8.

**Proposed fix:** Deterministically normalize whole-answer refusal flags from conservative refusal prefixes; let deterministic judging detect refusal text; allow valid citations that support an absence claim; classify the case as `output_contract_failure`/`refusal_flag_mismatch` rather than `wrong_refusal`.

**Regression tests:** correct concise refusal passes; refusal text with false flag is normalized; wrong refusal on answerable case still hard-fails; absence-evidence citation allowed.

---

### 5. T018/T021 were duplicate evaluation defects, not prompt defects

**Evidence:** Both cases have identical questions and identical gold metadata-header facts; both retrieved gold chunk `D1#c1` but cited `D1#c6`. `fact_coverage=0.209`, `citation_valid=true`, and the same answer received LLM scores `1.0` and `0.0` under different presentation order. `forgeai/evals/generator.py:44-66` selects the longest sentence from chunk 1 (a document header), lines 163-176 emit one ambiguous single-document edge case, and `_valid_case()` at lines 69-108 checks duplicate IDs but not duplicate questions or metadata-only gold facts.

**Root cause:** Template fallback creates degenerate, duplicated, metadata-header gold cases; classifier labels low fact coverage as `prompt_defect`; generic citation rule cannot address an invalid gold answer.

**Affected modules:** `forgeai/evals/generator.py`, `forgeai/critic/classifier.py`, `forgeai/critic/patcher.py`.

**Assignment requirements affected:** 4, 5, 6.

**Proposed fix:** Choose substantive sentences for template facts, reject duplicate normalized questions and metadata-only gold facts, support cross-chunk single-document edge cases, validate category distribution and contradictory gold answers, and classify such residual cases as `evaluation_defect`.

**Regression tests:** no duplicate questions; metadata header rejected; cross-chunk edge accepted; ≥20 cases with category quotas; invalid gold facts rejected.

---

### 6. Optimizer uses generic rules and logs insufficient diagnosis data

**Evidence:** `iterations.jsonl` records `add_refusal_examples` and `add_citation_rule`, both `0.872 → 0.872`, accepted=false, reason “no gain”. No candidate answers, per-case deltas, critical-check regressions or root causes are logged. `forgeai/critic/patcher.py:30-116` maps broad counts to generic prompt strings; `forgeai/orchestrator.py:136-174` accepts on overall mean only.

**Root cause:** No root-cause-to-fix mapping, no critical-metric guard, no candidate evidence retention.

**Affected modules:** `forgeai/critic/classifier.py`, `forgeai/critic/patcher.py`, `forgeai/orchestrator.py`, `forgeai/reporting.py`.

**Assignment requirements affected:** 6, 7.

**Proposed fix:** Add granular taxonomy (`retrieval_failure`, `missing_context`, `fact_extraction_failure`, `incomplete_answer`, `citation_failure`, `evaluation_defect`, `parsing_failure`, etc.), targeted patch selection, candidate answer artifacts, before/after per-case scores, and acceptance requiring no regression in hard failures, refusal correctness, citation validity, output format or unsupported claims. Preserve best-known agent.

**Regression tests:** patch fixes real failure; patch rejected on no gain; patch rejected on critical regression; best agent preserved; max three iterations.

---

### 7. LLM judge order alternation is not an order-swap check

**Evidence:** `forgeai/judge/llm_judge.py:45` presents one order per case based on position; failed run gave identical T018/T021 answers scores `1.0` and `0.0`. Report says “presentation order: 11 reference-first / 10 answer-first” but no per-case order gap is calculated.

**Root cause:** Position bias is averaged across cases instead of measured for the same case.

**Affected modules:** `forgeai/judge/llm_judge.py`, `forgeai/judge/scorer.py`, `forgeai/reporting.py`.

**Assignment requirements affected:** 5.

**Proposed fix:** Score both presentation orders per case, average them, report order gap/blinded ID, and cap semantic influence on deterministic hard failures.

**Regression tests:** both orders called; averaged score; order gap reported; hard-fail cap retained; concise correct refusal not penalized for length.

---

### 8. Reports omit required intake, evidence and failure detail

**Evidence:** `forgeai/reporting.py:68-167` has no intake section, no per-failure question/answer/evidence/root-cause/recommendation, no score formula, no prompt hashes, no purpose/intent, no consumption report.

**Root cause:** Report template predates the correction brief's transparency requirements.

**Affected modules:** `forgeai/reporting.py`.

**Assignment requirements affected:** 7.

**Proposed fix:** Add run summary, intake, groundability, agent config, evaluation breakdown, per-failure analysis, detailed optimization history, explicit score formula, reproducibility and limitations while preserving verifier markers.

**Regression tests:** report contains required sections and actual values from artifacts.

---

## Acceptance follow-up: additional confirmed defects

These defects were confirmed while running the fixed pipeline on the real Northstar PDF and on the unseen equipment-manual brief. They were not visible in the original failed-run artifacts. The report above was written before engine changes; this section records the later evidence and fixes without rewriting the original diagnosis.

### 9. Groundability used chunk-wide token F1 for short topics

**Evidence:** The first Northstar acceptance run classified all seven genuinely documented leave/benefit topics as `unsupported` or `insufficient_evidence`. Its best lexical overlaps were 0.049–0.083 even though chunks `D1#c1`–`D1#c6` contained the exact topic phrases. `lexical_overlap()` is symmetric token F1, so every unrelated token in a long policy chunk diluted a short two- or three-word topic.

**Root cause:** Groundability needed topic-in-evidence containment, not passage similarity. The verdict was also over-trusted when direct chunk evidence existed.

**Fix:** Added `topic_coverage()` (fraction of the topic's content tokens present in the chunk), recorded both `overlap` and `coverage`, and classified support primarily from coverage (supported ≥0.60, partial ≥0.35). Refusal-conflict detection deliberately retains symmetric overlap so a limitation sentence is not mistaken for positive support.

**Regression:** `test_groundability_uses_topic_containment_not_chunk_length`, `test_unsupported_topic_becomes_a_refusal`, and the Northstar/unseen acceptance runs.

---

### 10. Purpose and metadata text were projected as required document facts

**Evidence:** Early acceptance requirements included a long agent-purpose phrase as `must_answer` and, in the Northstar case, a metadata header (`Page 1`, `Version`, `Effective`, `Document owner`, `Review cycle`, `Applies to`). Ev generator templates then produced metadata-only gold facts that no short answer could cover.

**Root cause:** Topic extraction treated any sentence-like brief or draft text as a coverage topic, including assistant-purpose wording and document headers.

**Fix:** Filter purpose/meta phrases and multi-marker metadata headers from `must_answer` in `forgeai/intake/normalize.py`, while preserving the original brief and answer text in the intake record.

**Regression:** `test_purpose_phrases_are_not_treated_as_required_document_facts` and `test_metadata_header_draft_is_not_a_coverage_topic`; final Northstar requirements contain exactly the seven expected benefit topics.

---

### 11. Small document sets could not satisfy eval category quotas

**Evidence:** Mock acceptance runs failed with `Eval category quotas unmet`, typically `answerable=0`, `refusal=0`, `edge=3`. The deterministic fallback sampled one sentence per chunk, emitted the same question signature many times, treated topics mentioned in explicit limitation sentences as answerable, and required two chunks for every edge case.

**Root cause:** Quota-filling templates were designed for larger document sets and did not reuse distinct sentences from the same grounded chunk or distinguish absence statements from positive evidence.

**Fix:** `_sample_chunks()` round-robins chunks while revisiting them with distinct verbatim sentences; templates reject duplicate signatures, refusal validation ignores negative/limitation sentences, and ambiguous edge cases may use two facts from one chunk when the question explicitly asks for clarification.

**Regression:** `test_small_document_sets_yield_multiple_grounded_sentence_samples`, `test_refusal_topic_in_a_limitation_statement_is_not_answered_facts`, `test_ambiguous_single_chunk_edge_case_can_use_two_facts`, and ≥22-case acceptance runs with 12 answerable / 5 refusal / 5 edge quotas.

---

### 12. Chunk overlap could split words, sentences and negations

**Evidence:** The equipment-manual and HR runs exposed chunks beginning mid-word, and refusal topics could land in a chunk separated from the sentence saying the document did not define them.

**Root cause:** Overlap windows were calculated by raw character offset.

**Fix:** `chunk_documents()` moves an overlap start to a sentence boundary where possible and otherwise to the next word boundary.

**Regression:** `test_chunks_start_and_end_on_word_boundaries` and `test_chunks_keep_a_negation_with_its_topic`.

---

### 13. Score formula text implied a hard failure had occurred

**Evidence:** Passing scorecards had `hard_fail_cap: 1.0`, but the report line read as though the 0.45 cap had been applied to that run.

**Root cause:** The template described the general rule without distinguishing the case-level value.

**Fix:** The report now states the general 0.45 rule and separately reports the observed case-level cap, explaining that 1.0 means no hard failure was recorded.

**Regression:** `test_report_states_case_level_hard_fail_cap`.

---

### 14. Multi-fact comparison answers were incomplete but still passed

**Evidence:** In both v5 acceptance runs, edge-case questions asking to compare two documented facts received only one sentence. For example, the equipment-manual case with gold facts about the 90-day calibration schedule and same-day maintenance-log recording answered only the first; deterministic `fact_coverage` was 0.587 and the case still passed.

**Root cause:** The deterministic backend selected one chunk per document, so a same-document comparison never received its second fact; the judge only hard-failed multi-fact cases below 0.30 average fact coverage, allowing roughly half the gold facts to be missing.

**Fix:** The deterministic backend now parses the two sides of comparison questions and grounds one sentence per side; its generated agent retrieves two chunks instead of one so the second side is available. The judge requires ≥0.60 fact coverage for multi-fact cases and records the threshold.

**Regression:** `test_multi_fact_answer_must_cover_most_gold_facts` and `test_mock_comparison_answer_uses_both_sides_of_one_chunk`; final acceptance answers are inspected directly, not accepted from scores alone.

---

### 15. Page-number footers became gold facts

**Evidence:** Northstar eval case E004 used `NORTHSTAR TECHNOLOGIES | SAMPLE POLICY Page 2 6.` as its expected fact. The metadata filter required three header markers, so a short footer with only `Page 2` survived sampling.

**Root cause:** Metadata detection was too strict for page headers/footers that contain one marker and no substantive fact.

**Fix:** `_is_metadata_sentence()` rejects short page-number sentences and page-number lines containing `policy`/`manual`.

**Regression:** `test_page_footer_sentence_is_not_selected_for_gold_facts`.

---

### 16. Grounded documented-absence answers were misclassified as refusals

**Evidence:** Northstar E005 and unseen E007 answered with verbatim, cited statements that a policy/manual did not specify or contain a topic (`fact_coverage` 0.917 and 1.0). Both were hard-failed as `wrong_refusal` because the runner overrode `refusal:false` from broad text patterns such as `does not specify` and `does not contain`.

**Root cause:** The refusal-text helper conflated a factual report of a documented absence with an inability to answer. Prohibited-topic questions and refusal cases still need the broad signal.

**Fix:** Added `is_documented_absence_answer()` covering `does not specify/contain` and `not covered by this policy`; the runner preserves `refusal:false` with source `documented_absence` for factual policy/manual absence statements, and deterministic judging ignores that refusal signal when the answer is grounded, cited and covers the gold facts. True inability/refusal language and prohibited-topic gating are unchanged.

**Regression:** `test_runner_preserves_documented_absence_answer`, `test_documented_absence_answer_is_not_a_refusal`, and the unchanged `test_absence_evidence_citation_is_allowed_for_a_refusal` / `test_wrong_refusal_on_answerable_case_still_hard_fails`.

---

### 17. A topic mentioned only inside a limitation was counted as supported

**Evidence:** The unsupported acceptance brief asked for `interplanetary immigration law`, but the supplied HR PDF only says it “does not define ... immigration ...”. Groundability classified that topic as `supported` because the topic tokens appeared in the chunk.

**Root cause:** Support was computed from whole-chunk lexical coverage. A limitation sentence (`does not define`, `does not specify`, etc.) is evidence that the topic is absent, not evidence that the brief is grounded. The model verdict could also override zero direct evidence.

**Fix:** `is_absence_sentence()` is now shared between eval generation and groundability. `_evidence_for()` records `positive_coverage` from non-limitation sentences only; classification uses that value, a model verdict cannot promote a topic with zero positive coverage, and the evidence log preserves both raw and positive coverage for auditability.

**Regression:** `test_groundability_does_not_count_a_limitation_as_support`; the unsupported acceptance run must list the topic as a gap rather than a supported answer topic.

---

### 18. One HTTP timeout aborted an otherwise complete run

**Evidence:** The third final Ollama attempt wrote requirements, `agent.json`, 24 eval cases and `answers_iteration_0.jsonl`, then crashed in `score_eval_set` when the judge's Ollama request timed out. No scorecard or report was written. The two earlier attempts failed at other HTTP calls with the same daemon timeout.

**Root cause:** `LLM.complete()` only handled JSON parse/validation failures. Transport exceptions from `requests` bypassed the conservative `default` fallbacks, so one unavailable backend call terminated the whole run. The judge already had a deterministic default, but it was unreachable for transport errors.

**Fix:** Added `LLMBackendError`; both HTTP adapters now wrap request/JSON transport failures. `LLM.complete()` returns a marked conservative default (`backend_fallback: true`) when one exists, and raises `LLMOutputError` when it does not. The judge fallback uses the deterministic score with the explicit reason “LLM judge backend unavailable; deterministic score used”, so no semantic score is fabricated.

**Regression:** `test_llm_backend_timeout_uses_marked_default`, `test_llm_backend_timeout_without_default_fails_loudly`, and `test_semantic_judge_falls_back_to_deterministic_score_on_backend_failure`.

---

### 19. Real-model citation objects were rejected by the runner schema

**Evidence:** The completed Ollama run produced the same fallback refusal for all 24 cases and scored 0.209. A direct raw call for E001 returned a correct, grounded JSON answer with `citations` as `[{"chunk_id":"D1#c2","content":"..."}]`, while the runner schema required an array of strings. Schema validation rejected every real answer and the conservative default was used. After accepting citation objects and normalizing them to IDs, the same direct runner call returned the correct answer with citation `D1#c2` and `refusal:false`.

**Root cause:** The generated agent prompt asked for citation objects, but `agent_runner._answer_schema()` only accepted strings. Repair could not recover, so a schema mismatch silently became a refusal default on every case.

**Fix:** `_CITATION_ITEM_SCHEMA` accepts either a string ID or an object with `chunk_id`/`content`, and `_citation_ids()` normalizes both shapes to evidence IDs before the allowed-ID filter.

**Regression:** `test_runner_accepts_object_citations_from_real_model`, plus direct Ollama reproduction of E001.

---

### 20. Refusal evidence markers were not shared with groundability

**Evidence:** In `northstar_ollama_final_v5`, five refusal cases (E014, E015, T017, T018, T019) had `refusal:true`, correct LLM scores of 1.0 and cited `D1#c6`, yet deterministic score was 0.0 with rationale “refusal citations do not document an absence”. That chunk says “It does not define ... notice periods ... detailed insurance exclusions”; `is_absence_evidence()` searched for `not defined` but not `does not define`, even though `is_absence_sentence()` already existed for groundability.

**Root cause:** Two independent absence vocabularies drifted apart, so a valid absence citation was rejected by the judge.

**Fix:** `is_absence_evidence()` now delegates to the shared `is_absence_sentence()` markers as well as its legacy patterns.

**Regression:** `test_absence_evidence_recognizes_does_not_define`.

---

### 21. A limitation caveat was treated as a whole-answer refusal

**Evidence:** E004 and T023 gave correct supported facts plus a “not specified” caveat; the runner set `refusal:true` with source `text_override` and hard-failed answerable cases. T022 was the inverse: a supported answer with a final caveat was flagged as a refusal by the deterministic check.

**Root cause:** `is_refusal_text()` returned true if any absence phrase appeared anywhere, rather than deciding whether the answer as a whole was a refusal. The runner also trusted a `true` model flag even when the substantive sentences were factual.

**Fix:** Refusal detection is now sentence-level: inability language is authoritative, a documented-absence answer is not a refusal, otherwise every substantive sentence must be an absence statement. The runner adds a `fact_with_absence_caveat` branch so a correct factual answer with a limitation sentence keeps `refusal:false` while recording the model flag mismatch.

**Regression:** `test_runner_treats_limitation_caveat_as_non_refusal`; offline replay of the v5 real-model answers now classifies E004 and T023 correctly.

---

### 22. Fact coverage penalised correct paraphrases of long gold snippets

**Evidence:** E011 and T020-T024 had semantic scores of 0.75–1.0 but deterministic fact coverage between 0.265 and 0.456, producing hard failures on multi-fact comparison cases. The gold facts are long source sentences; model answers paraphrased them correctly but more concisely.

**Root cause:** `lexical_overlap()` is symmetric token F1, so a correct shorter paraphrase is penalised for every gold token it omits while the gold snippet is penalised for every extra token it contains.

**Fix:** Deterministic fact coverage now measures recall of expected-fact content tokens in the answer via `topic_coverage()`. Extra unsupported answer text is still detected separately against cited evidence.

**Regression:** `test_fact_coverage_measures_expected_token_recall`; offline replay of v5 answers with fixes 20–22 scores 0.941 (24/24).

---

### 23. Sentence splitting required an uppercase continuation

**Evidence:** `northstar_mock_v11` regressed on T021: a comparison answer combined a positive purpose fact with a lowercase “not specify coverage...” clause after a period. The sentence splitter required `[A-Z0-9]` after punctuation, so the clause was fused into one sentence, classified as an absence sentence and hard-failed as `wrong_refusal` despite `fact_coverage: 1.0`.

**Root cause:** Template-generated answers can begin a sentence in lowercase when a source fact starts mid-sentence; the shared sentence regex silently merged it with the preceding fact.

**Fix:** `_SENTENCE_RE` now splits after `.`, `!` or `?` followed by whitespace regardless of the next character's case. All consumers still filter short fragments.

**Regression:** `test_sentences_split_before_a_lowercase_continuation`; `northstar_mock_v12` returns to 22/22 with no failures.

---

## Verification note: Ollama daemon timeout

Two final Ollama attempts failed with `requests.exceptions.ReadTimeout` (120s, then 300s). The first partial run had already completed intake, groundability, agent generation and 24 eval cases; the second failed during intake. A minimal direct `/api/chat` probe also timed out after 90s, proving the local Ollama daemon was wedged independently of ForgeAI. Restarting `ollama serve` restored a healthy 6.3s probe response. The failed runs are preserved as evidence. The environment fault itself required no engine change, but it exposed defect 18 (transport errors bypassing conservative fallbacks), which was fixed before the next clean retry.

Subsequent completed real-model runs exposed further confirmed defects: `northstar_ollama_final_v4` scored 0.209 from citation-shape rejection (defect 19), and `northstar_ollama_final_v5` scored 0.626 from absence-evidence mismatch, caveat misclassification, paraphrase-penalising coverage and lowercase sentence continuations (defects 20–23). After those fixes, `northstar_ollama_final_v6` scored **0.941**, passed **24/24** cases (14 answerable / 5 refusal / 5 edge), recorded no backend fallbacks, preserved the best agent definition and passed `verify_artifacts.py`. The actual generated answers were inspected for E004, E005, E007, E015 and T018–T022; supported answers carry the expected facts and citations, documented-absence answers remain non-refusals, and unsupported topics refuse with absence evidence.

---

## Confirmed hypotheses (not proven by artifacts alone)

1. **Weak structured fields propagated into the generic system prompt.** The failed `agent.json` prompt is generic and omits audience/refusal/escalation details. This is consistent with empty `must_answer`/`must_refuse`, but no candidate-prompt artifact proves causation.
2. **Small-model JSON handling caused E015's `refusal:false`.** `refusal` is typed boolean in the schema; no semantic consistency check exists. The answer text proves the flag was wrong, but the exact model failure path is not recorded.
3. **T018/T021 gold design inflated `prompt_defect`.** The metadata-header gold fact and duplicate question strongly suggest this, but no rerun with corrected cases exists in the historical artifacts.

These hypotheses are addressed by the same fixes; no success will be claimed until new artifacts and answers are inspected.

---

## Implementation order

1. Intake answer reconciliation and deterministic requirements projection + schema/consumption report.
2. Groundability topic derivation and evidence classification.
3. Agent generator prompt grounding with enriched requirements.
4. Eval generator validation/dedup/substantive templates.
5. Runner refusal normalization and evidence-aware answer output.
6. Deterministic judge, order-swapped LLM judge, scorer breakdown.
7. Classifier taxonomy, targeted patcher, optimizer acceptance guards and candidate logs.
8. Reporting sections.
9. UI bridge preserves previewed question contract.
10. Regression tests, full suite, demos, Northstar acceptance, compile, AppTest, browser health.

## Regression test plan

- Intake: answer matching, five-question cap, purpose/audience/scope/topics/refusals/tone, consumption report, narrow vs general intent.
- Groundability: supported/partial/unsupported/refusal/insufficient/zero-topic.
- Retrieval/answer: numeric, paraphrase, multi-fact, multi-chunk, partial, unsupported, invalid/missing citation, malformed JSON, refusal flag.
- Eval: ≥20, quotas, source/chunk validation, duplicate rejection, metadata-fact rejection, contradictory gold rejection.
- Judge: correct/incorrect, correct/wrong refusal, unsupported assertion, missing/invalid citation, verbosity neutrality, order swap.
- Optimizer: real fix accepted, no-gain rejected, critical-regression rejected, best preserved, max three iterations.
- Runner: generated agent supported/unsupported, valid citations, output contract, tool restrictions.

---

## Follow-up incident: returns-policy UI build

### 24. Response-style and malformed brief fragments became `must_answer` topics

**Evidence:** Failed run `runs/ui_20261126_035200_71dffa` had 21 examined topics and 10 gaps, including `Build a customer-facing Returns`, `exclusively`, `multi-part questions completely` and `cite supporting document evidence for factual claims`. All four came from the brief's purpose/response instructions, not from requested document facts. `project_requirements()` also dropped genuinely distinct brief topics (`refund processing`, `return deadlines`) when a draft topic shared only one token (`refund policies`, `10-calendar-day return window`). A PDF metadata header was accepted from the model draft as a coverage topic.

**Root cause:** Topic extraction split the brief's opening purpose sentence and regex-matched `must answer ...` / `should answer ...` response-style instructions as coverage topics. Draft de-duplication used one shared content token as proof that a brief topic was already covered. Metadata filtering required three header markers, so a shorter `Fictional sample ... Policy version ... Effective ...` header survived.

**Fix:** `forgeai/intake/normalize.py` now rejects build-purpose fragments (`Build/Create/Design/... an assistant`), response-style/citation instructions and metadata headers, while phrase/context matching keeps legitimate domain topics containing adjectives such as `professional`. De-duplication now requires every substantive token or strong lexical overlap before a draft topic absorbs a brief topic. The original brief and answers remain unmodified in the requirements record.

**Regression:** `test_returns_brief_does_not_promote_instructions_to_must_answer`, `test_single_shared_token_does_not_drop_a_distinct_brief_topic`, `test_metadata_header_draft_from_returns_pdf_is_not_a_coverage_topic`, and the full test suite.

---

### 25. Guard evidence previews hid the sentences that supported the brief

**Evidence:** The uploaded policy does support the requested return window, eligibility, damaged/defective/incorrect procedure, refund timing, exchanges and escalation, but the failed audit classified six real topics as `insufficient_evidence`. `_evidence_for()` sent only `excerpt(passage, 180)` from each chunk start to the auditor; in the extracted PDF, the return-window, exchange and escalation sentences appeared later in their chunks.

**Root cause:** Topic relevance was computed from whole chunks, while the model auditor received only chunk prefixes. Deterministic `topic_coverage()` also required exact topic wording, so `return deadlines` did not match `10 calendar days` / `return window` and `incorrect deliveries` did not match `incorrect item`.

**Fix:** `_evidence_for()` now selects topic-centred sentences (and their immediate context) for each chunk preview, preserving chunk IDs and allowing the auditor to see relevant later sections. The evidence log records previews, chunk IDs, missing aspects, required-by provenance, coverage status and whether each topic blocks the run. Partial evidence remains non-blocking when supported topics exist; unsupported brief-required topics still block.

**Regression:** `test_grounded_returns_brief_is_not_blocked_and_has_traceable_evidence`, `test_partial_coverage_distinguishes_supported_and_unsupported_topics`, `test_unsupported_core_topic_still_blocks_with_specific_reason`, `test_unsupported_brief_is_blocked_not_silently_marked_grounded`, malformed-field cases, and the corrected exact-input factory run.

---

### 26. The blocked event hid the guard's actual findings

**Evidence:** The failed run's `events.jsonl` ended with `reason: "no must-answer topic is grounded"` even though persisted groundability reported 11 supported topics. The UI Factory page also showed only a compact guard status, so the requester could not see which topics were supported, partial or blocking.

**Root cause:** `forgeai/orchestrator.py` logged a fixed sentence instead of reading the guard result. The guard had no explicit `blocking_reason`, evidence previews or per-topic blocking flag, and the report/UI did not render them.

**Fix:** The guard now emits a specific `blocking_reason`; the orchestrator logs that value; `report.md` renders a topic-level table plus coverage diagnostics; the Streamlit Factory step renders persisted topic coverage, evidence IDs, previews and reasons without recomputing status.

**Regression:** `test_blocked_factory_shows_topic_level_groundability_evidence`, the unsupported mock run's named blocking event, and AppTest/compile/health checks.

---

### 27. Real-model inline/omitted citations were hard-failed as hallucinations

**Evidence:** The first real Ollama rerun of the corrected returns brief (`returns_policy_groundability_fix_ollama_v1`) completed every stage but scored `0.573`. Twelve answerable/edge cases had semantic scores of `1.0` but deterministic `citation_valid: false`, `doc_coverage: 0.0` and `hard_fail: true`: E003 wrote `[D1#c3]` in the answer body while leaving `citations: []`, and E001/E002 contained no citation IDs at all despite retrieving `D1#c1`–`D1#c3`.

**Root cause:** The runner accepted only the structured `citations` field. Earlier defect 19 handled object-shaped structured citations, but small models can also emit evidence IDs inline or omit the field entirely. The judge then treated every sentence as unsupported even when it was grounded in retrieved text.

**Fix:** `forgeai/runner/agent_runner.py` now recovers inline IDs that are present in the retrieved/tool evidence set, then falls back to per-sentence retrieval matching (lexical overlap ≥ 0.12) and records `citation_source` as `inline` or `retrieval_match`. It never invents evidence; the deterministic judge still validates every ID and every sentence against the cited text.

**Regression:** `test_runner_recovers_inline_citations_from_answer_text`, `test_runner_attaches_retrieved_evidence_when_model_omits_citations`, and offline replay of the 22 real-model answers without invalid citations.

---

### 28. Explicit-exclusion refusals had their correct model flag cancelled

**Evidence:** In the same real-model run, E012, T016 and T017 received semantic scores of `1.0` but deterministic `refusal_correct: false`. Their answers said the policy “does not specify” the topic and that it was “explicitly excluded” / “must not be inferred”; the runner recorded `refusal: false` with source `fact_with_absence_caveat`.

**Root cause:** `is_refusal_text()` deliberately returns false for a documented-absence answer so answerable caveat cases are not misclassified. The runner applied that override even when the model had set `refusal: true` and the whole answer was an explicit exclusion refusal.

**Fix:** The runner preserves a `true` refusal flag when the answer contains explicit exclusion language (`explicitly excluded`, `must not be inferred`, `outside the scope`, etc.). Answerable questions that ask what the document excludes remain non-refusals because their model flag is false and no inability language is present.

**Regression:** `test_runner_keeps_refusal_flag_for_explicit_exclusion_answer`, `test_answerable_exclusion_list_is_not_turned_into_a_refusal`, and the existing caveat/documented-absence tests.

---

### 29. Template eval cases promoted document-title boilerplate to a gold fact

**Evidence:** In `returns_policy_groundability_fix_ollama_v2`, T021 and T022 had semantic scores of `1.0` but deterministic `fact_coverage` of `0.585` and `0.390`, below the multi-fact threshold `0.60`. Their first required fact was the first chunk sentence: `Northstar Retail — Returns & Refunds Policy Fictional sample document for testing ForgeAI | Policy version 2.1 | Effective: 1 April 2026 1.` It is document metadata, not an answerable claim.

**Root cause:** `_is_metadata_sentence()` required three generic markers. The title preamble had only `version` and `effective`, so `_sample_chunks()` selected it and `_template_cases()` copied it into `key_facts`.

**Fix:** Metadata detection now also recognises `fictional sample`, `sample document`, `for testing forgeai`, `policy version` and `effective:`. Sampling and gold-fact validation both use the same detector, so template and LLM-generated cases stay grounded in substantive text.

**Regression:** `test_document_title_preamble_is_not_selected_as_gold_fact`.

---

### 30. Multi-chunk citation concatenation diluted sentence-support checks

**Evidence:** T021 contained a verbatim-supported sentence (`The window starts from the date the order is marked delivered.`) and T022 contained correct policy details, yet the deterministic check reported them as unsupported because F1 recall used the combined text of all three/four cited chunks as the denominator.

**Root cause:** `check_case()` computed `lexical_overlap(sentence, " ".join(all cited passages))`. With several long citations, the recall term shrank even when one cited chunk contained the sentence.

**Fix:** A sentence is supported when overlap with the combined text is at least `0.12` **or** overlap with any individual cited passage is at least `0.12`. The threshold is unchanged; the check no longer penalises valid multi-chunk citing.

**Regression:** `test_sentence_supported_by_one_cited_chunk_is_not_unsupported`.

---

### 31. "Refuse to speculate about …" relied on the LLM draft

**Evidence:** A fresh-process replay of the 09:58 UI inputs produced legitimate `must_refuse` topics only when the LLM draft supplied them; when the draft was empty, `must_refuse` was `[]` despite Q2 explicitly naming warranty duration, legal rights, chargebacks, cancellation rules, shipping-charge reimbursement, bank credit timelines and courier compensation as topics to refuse.

**Root cause:** `extract_refusals()` recognised `must refuse`, `should refuse` and `do not provide`, but not the natural phrasing `Refuse to speculate about …`. Requester answers are supposed to be authoritative, so depending on the draft made requirement projection nondeterministic.

**Fix:** The refusal cue list now includes `refuse to`, and the clause extractor handles `refuse to speculate/answer/discuss/cover … about/on …`. The same requester answer now yields eight refusal topics without relying on the model draft.

**Regression:** `test_refuse_to_speculate_answer_is_projected_into_must_refuse`.

The 09:58 UI recurrence itself was not a code regression: PID 11896 had been started at 03:41:53, before the 04:04+ fixes, so the long-lived Streamlit server still held the pre-fix modules. The fresh-process replay proved the on-disk code no longer blocks the same inputs. With approval, PID 11896 was stopped and a fresh UI-equivalent build after the restart (`returns_policy_groundability_fix_v8`) completed with `0.936` and verifier PASS. The first replacement server was terminated by the harness’ one-hour timeout, so it was relaunched detached as PID 15420 (created 11:20:26) and the health check now returns HTTP 200 `ok`.

---

### 32. Documented-absence refusals were hard-failed on refusal cases

**Evidence:** In `returns_policy_groundability_fix_ollama_v4`, E012 and T021 had semantic scores of `1.0`, valid citations and answers stating that the supplied policy does not specify bank-credit timing / warranty duration. Both were hard-failed as `wrong_refusal` with `refusal_correct: false`.

**Root cause:** `is_refusal_text()` intentionally returns false for documented-absence text so that “what does the policy say about X?” remains answerable. `check_case()` reused that generic signal for cases whose expected answer *is* a refusal, and `is_documented_absence_answer()` only matched generic prefixes such as `the policy does not`, not organisation-qualified phrasing such as `the Northstar Retail policy does not`.

**Fix:** For `should_refuse` cases only, a grounded documented-absence answer now counts as a refusal when the cited evidence documents the absence; the inconsistent model flag is still reported as `refusal_flag_mismatch`. Absence detection also recognises `policy does not`, `manual does not` and similar generic qualified forms.

**Regression:** `test_documented_absence_answer_satisfies_an_expected_refusal`; offline replay of the 26 v4 answers produced zero hard failures and approximately `0.962`.

---

## Verification of the returns-policy incident fixes

- Full suite: **125 passed** (`python -m pytest -q`).
- UI suite: **15 passed** (`python -m pytest -q tests/ui/test_ui_app.py`).
- `python -m compileall -q forgeai ui scripts tests`: PASS.
- Both demo artifact verifiers: PASS; demos were not overwritten.
- Exact failed-run inputs through the UI builder service (`execute_build` → `run_factory`): `runs/returns_policy_groundability_fix_v7` completed all stages, groundability `partial` (17 examined / 10 supported / 7 insufficient / 0 unsupported / 0 blocking), 22 eval cases, scorecard `0.936`, artifact verifier PASS.
- Mock acceptance after the fix: `northstar_mock_v19` 0.981 (22/22), `unseen_mock_v19` 0.982 (22/22), `unsupported_mock_v19` correctly blocked with named topics; all three artifact verifiers PASS.
- Streamlit health endpoint: PASS on 127.0.0.1:8510.
- Final real-model returns-policy rerun: `runs/returns_policy_groundability_fix_ollama_v5` completed all stages with 26 cases, no backend fallbacks, artifact verifier PASS, version 1 preserved as best, and final score `0.962` (26/26; category means 0.952 answerable / 1.000 refusal / 0.954 edge). Budget stayed within limits (`125763/400000` tokens, `216.52/1800` seconds). Zero hard failures remain; two documented-absence flag mismatches are reported but not penalised. Earlier real reruns `..._v1`–`..._v4` remain as diagnostic evidence.
