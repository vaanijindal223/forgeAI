# ForgeAI — The Agent That Builds Agents

ForgeAI turns a one-paragraph brief and a folder of documents into a **working, tested agent**, then judges it, diagnoses failures and applies targeted fixes. It is a factory, not a chatbot: the output is an auditable folder of artifacts (requirements, agent definition, generated eval set, iteration log, scorecards and an honest report).

## Why it is built this way

Every stage runs on a small, imperfect model, so the pipeline treats model output as untrusted:

- JSON schemas + one bounded repair attempt on every structured model call.
- Deterministic BM25 retrieval, refusal checks, citation checks and fact coverage.
- LLM-as-judge is **blind**, **order-swapped** and **length-insensitive**; deterministic hard checks override it.
- Failures are classified into root causes and fixed with allow-listed, targeted patches — never by regenerating the whole agent.
- Every artifact records model, prompt hash, seed and budget usage.

## Layout

```
forgeai/            pipeline package (ingest, intake, generator, evals, runner, judge, critic)
ui/                 Streamlit frontend (pages, components and read-only artifact services)
.streamlit/         dark theme configuration for the frontend
prompts/            committed generation/judge/critic prompts
schemas/            JSON schemas for requirements, agent, eval set, scorecard
forgeai/tools/      CSV lookup, calculator, current date, keyless HTTP weather
scripts/            run_factory.py, run_chat.py, verify_artifacts.py, make_demo_docs.py
tests/              unit + integration tests (deterministic mock backend)
demos/              two full demonstrations with committed artifacts
runs/               ad-hoc run outputs (not required evidence)
```

## Setup

Python 3.11+ is required. Install dependencies:

```powershell
python -m pip install -r requirements.txt
```

Default backend is local Ollama with `qwen3.5:4b`. Start Ollama and pull the model if needed:

```powershell
ollama pull qwen3.5:4b
```

Configuration is read from environment variables (see `.env.example`). Useful overrides:

- `FORGEAI_BACKEND` — `ollama`, `openai_compat` or `mock`
- `FORGEAI_MODEL`, `FORGEAI_OLLAMA_HOST`, `FORGEAI_TIMEOUT`
- `FORGEAI_MAX_ITERATIONS`, `FORGEAI_MAX_QUESTIONS`, `FORGEAI_MIN_EVAL_CASES`
- `FORGEAI_BUDGET_TOKENS`, `FORGEAI_BUDGET_SECONDS`

The `mock` backend is deterministic and needs no server. It is used for tests and for reproducing artifacts offline; the real Ollama adapter uses the same committed prompts.

## Run the factory (unattended)

```powershell
python scripts/run_factory.py `
  --brief demos/hr_policy/brief.txt `
  --docs demos/hr_policy/docs `
  --out runs/new_brief `
  --backend ollama --model qwen3.5:4b
```

For an interactive intake interview, add `--interactive`. To supply answers without prompting, pass `--answers answers.json` mapping question IDs to answers.

## Run the generated agent

```powershell
python scripts/run_chat.py --agent runs/new_brief/agent.json --docs demos/hr_policy/docs
```

The runner loads **any** generated `agent.json`; it uses the agent's own retrieval settings, tool list and output contract. Tools are planned and executed before the final answer, and their results become citable `TOOL#...` evidence. Network access is off by default; add `--allow-network` to explicitly permit the weather tool.

## Streamlit frontend

Start the console from the repository root:

```powershell
python -m streamlit run ui/app.py
```

Open <http://localhost:8501>. Use `--server.port 8502` if 8501 is busy. The app uses the locked **ForgeAI Midnight** theme: palette tokens in `.streamlit/config.toml`, the stylesheet in `ui/forgeai_theme.css`, and reusable HTML renderers in `ui/components/theme.py`. The stylesheet is installed through `st.html(Path)` so it persists across Streamlit navigation. CSS targets Streamlit `data-testid` hooks and ForgeAI-owned `forge-*` classes only; no generated emotion-cache classes are used.

For Streamlit Community Cloud, deploy `streamlit_app.py` from the repository root. That entrypoint defaults to the deterministic `mock` backend so the public free-tier app needs no local Ollama server or API key. The live app is <https://forgeai-arcvka6z2mhbed5bkkkjsh.streamlit.app/>. A browser smoke test of the hosted Factory completed with score `0.981` and 3/3 intake answers consumed. Exact repository, branch, Python version and verification steps are in `docs/DEPLOYMENT.md`.

The sidebar presents **ForgeAI — Agent Engineering Platform** with a compact logo mark and live runtime status. The Overview hero uses the tagline **Build · Evaluate · Optimize · Deploy.** Navigation is split into two sections:

- **Workspace** — `Overview`, `Factory`, `Evaluations`, `Playground`
- **Operations** — `Run history`, `Artifacts`, `Demo center`, `Configuration`

### Factory workflow

1. **Define agent** — enter a brief and upload PDF, CSV, TXT or MD documents (10 MB per file, 30 MB total).
2. **Requirements & groundability** — select **Prepare intake** to call the engine's real interviewer and display its capped questions (at most five), then inspect persisted topic-level coverage, evidence chunk IDs and reasons.
3. **Agent generation** — answer the questions, then select **Run factory**. The UI calls the unmodified `run_factory()` and writes real artifacts to a fresh `runs/ui_...` directory.
4. **Evaluation & optimization** — read the persisted score, iterations and accepted patches. No score is shown unless a scorecard exists.
5. **Final results** — review the status, event-log pipeline, completion report and artifacts. Blocked and failed runs are shown as such; no progress or score is fabricated.

The intake preview is a separate real interview call made through the engine API. The UI persists the exact previewed question IDs and question text with the answers; the factory reuses that question contract instead of generating fresh IDs. Answers are reconciled by ID, alias or question text, projected into structured requirements, and reported per answer in `requirements.json`. Any answer that cannot be projected is retained with an explicit reason rather than silently replaced by an inference.

### Evaluation and Playground workflows

- **Evaluations** reads scorecards, eval cases, answer logs, iteration patches and budget files. Filters cover category, pass/fail outcome, failure category and text search; case details expose deterministic checks, blind-judge scores, citations and retrieved IDs.
- **Playground** loads a real `agent.json`, builds its BM25 index from the selected source documents and calls the existing `answer_question()` runner. It shows citations, tool evidence, refusals and the agent's declared output contract. Network tools stay off unless explicitly enabled.
- **Demo center**, **Run history** and **Artifacts** read only persisted run files. Text previews redact credential-like assignments; the Configuration page shows only whether a key is configured, never its value.

## Verify artifacts

```powershell
python scripts/verify_artifacts.py --run runs/new_brief
python -m pytest -q
```

`python -m pytest -q` runs 125 engine and UI tests covering artifact loading, run selection, uploads, intake reconciliation, groundability, refusal-to-speculate extraction, response-style/malformed-topic rejection without filtering legitimate domain adjectives, topic-centred evidence previews, partial/unsupported distinctions, traceable blocking reasons, negation-aware evidence, multi-fact answer completeness, documented-absence refusals, context-aware documented-absence refusal acceptance, absence-evidence citation checks, caveat-aware refusal normalization, lowercase sentence continuations, paraphrase-tolerant fact coverage, eval validity, metadata-only gold-fact rejection, per-source sentence-support checks, judge bias controls, backend-timeout fallbacks, object/string/inline/retrieval-matched citation normalization, explicit-exclusion refusal preservation, optimizer guards, runner integration, failures and secret protection.

## Pipeline stages

1. **Ingest** — PDF/CSV/TXT/MD → normalised text → stable chunk IDs (`D1#c3`) → BM25 index.
2. **Intake** — at most five clarifying questions; structured requirements with scope, audience, tone, must-answer and must-refuse topics. In unattended mode missing answers are inferred and labelled.
3. **Groundability guard** — each must-answer topic is audited against topic-centred document evidence; supported, partially supported, unsupported, ambiguous and not-required findings are persisted with chunk IDs and reasons. Only unsupported brief-required topics block the build; gaps and diagnostics remain visible in the report and UI.
4. **Agent generation** — system prompt, retrieval parameters, output contract and a tool subset chosen by a deterministic capability gate. Every attached tool has a rationale; every rejected tool has a reason.
5. **Eval generation** — ≥20 cases with answerable/refusal/edge quotas, unique questions, verbatim source-fact grounding, and rejection of metadata-only or contradictory gold facts. Deterministic fallbacks record their origin in `generation_notes`.
6. **Judge** — deterministic checks plus a blind LLM semantic score averaged over both presentation orders per case; the order gap is reported and hard failures cap the final score. Tool calls are planned and executed before the final answer, and their results become citable evidence.
7. **Critic–optimizer** — up to three iterations; failures classified into a granular taxonomy that separates evidence, eval, contract, refusal and tool defects. Targeted patches are accepted only with an overall gain and no regression in hard failures, refusal correctness, citation validity, output format, unsupported claims or any category; `best_agent.json` preserves the best accepted version.
8. **Report** — scorecard per iteration, every patch with before/after scores, residual failures with reasons, tool decisions, budget and limitations.

## Acceptance evidence

- Deterministic mock after the guard correction: `northstar_mock_v19` 0.981 (22/22) and `unseen_mock_v19` 0.982 (22/22); `unsupported_mock_v19` correctly blocked with named gap topics.
- Groundability incident: the exact failed returns-policy inputs now complete via `runs/returns_policy_groundability_fix_v7` and, after the approved Streamlit restart, `runs/returns_policy_groundability_fix_v8`, both with all stages, 22 eval cases and 0.936; guard status is `partial` with 10 supported and 7 insufficient-evidence topics and no blocking topic. Diagnosis is in `docs/GROUNDABILITY_GUARD_INCIDENT.md`.
- Real Ollama (`qwen3.5:4b`): `northstar_ollama_final_v6` 0.941 (24/24; 14 answerable / 5 refusal / 5 edge), no backend fallbacks, artifact verifier PASS, best agent preserved.
- Real-model returns-policy rerun: `runs/returns_policy_groundability_fix_ollama_v5` completed all stages with 26 cases (16 answerable / 5 refusal / 5 edge), final score **0.962 (26/26)**, zero hard failures (two documented-absence flag mismatches recorded, not penalised), no backend fallbacks, best agent preserved, artifact verifier PASS, budget 125763/400000. Earlier partial reruns (`..._v1` through `..._v4`) are retained as diagnostic evidence, not success proof.
- Verification artifacts remain outside the repository in `C:\Users\pc\AppData\Local\Temp\opencode\returns_guard_regression` and `...\forgeai_final_acceptance\runs`; failed attempts are retained as evidence, not success proof.

## Tool registry

| Tool | Attached when |
|---|---|
| `csv_lookup` | a CSV document exists *and* the brief needs lookups/stock/catalogue data |
| `calculator` | the brief needs totals, differences or other arithmetic |
| `current_date` | the brief asks about today / relative dates |
| `public_http` | the brief needs weather or forecast data (keyless open-meteo API, allowlisted host, 8s timeout) |

An HR agent with a weather tool is treated as a factory defect and is covered by a test.

## Demos

- `demos/hr_policy/` — three synthesized HR policy PDFs; expected tool set: none.
- `demos/ship_spares/` — a catalogue CSV plus two supplier PDFs; expected tools: CSV lookup, calculator, current date.

Both folders contain the brief, synthesis prompt reference and complete run artifacts. Documents are synthetic; no real employee, company or supplier data is used.

## Honest limitations

- Eval cases are derived from sampled chunks; they test documented facts, not every possible question.
- LLM judging and deterministic checks can both be wrong; agreement is recorded but is not proof of correctness.
- Small models sometimes emit `null` or contradictory booleans, or malformed JSON; schema repair, refusal-text normalization and fallbacks are logged, and deterministic checks retain final control.
- A high score on one document set does not guarantee performance on unseen documents. The review run is the real test.
- The Streamlit console is a thin frontend: it has no separate model logic and cannot repair a malformed run artifact. For a newly built run, select its source document folder explicitly in Playground if it is not co-located with the run.
- Configuration overrides are session-only; the UI never writes `.env` or displays stored credentials.

## Stretch goals

Not implemented by default; the core nine requirements take priority. Candidate additions: prompt tournament, stricter budget early stopping, human checkpoint before generation, factory-vs-human baseline, regression mode on changed documents, and hosted multi-user deployment.
