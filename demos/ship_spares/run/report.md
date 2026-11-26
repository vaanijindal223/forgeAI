# ForgeAI quality report

- Status: **completed**
- Brief: I need an assistant for the ship spares procurement team. It should answer questions about catalogue parts and stock levels from the CSV, compare supplier prices and lead times across the two supplier PDFs, calculate price differences and order totals, and state which parts are currently in stock as of today. It must refuse to invent suppliers or prices that are not in the documents.
- Backend: `ollama/qwen3.5:4b`
- Eval set: `eval@f759339daef4` (21 cases)
- Final agent: version 1 (`forgeai-agent`)

## Scorecard per iteration

| Iteration | Agent version | Overall | Answerable | Refusal | Edge | Passed |
|---|---:|---:|---:|---:|---:|---:|
| 0 | 1 | 0.861 | 0.846 | 1.000 | 0.809 | 21/21 |

## Changes made

- No patches were applied (initial definition was kept).

## What still fails, and why

- No failing cases in the final scorecard. This is a result of the evals, not a guarantee of general correctness.

## Judge bias controls

- Blinded case IDs; presentation order: 11 reference-first / 10 answer-first.
- Deterministic vs LLM score disagreements >0.25: 7 of 21.
- Verbosity is ignored by the rubric; deterministic hard checks cap the final score.

## Groundability

- Status: `ok`
- Gaps: 0

## Tool selection

- Attached: `csv_lookup`, `calculator`, `current_date`
- Rejected: `public_http` (no requirement in the brief or must-answer topics needs this tool)

## Budget and reproducibility

- 72092 estimated tokens of 400000
- 459.14s of 3600s
- Seed: 17; max iterations: 3
- Eval generation hash: f759339daef4
- Requirements hash: 1e2484bca7e5

## Limitations

- An LLM judged semantic correctness; deterministic checks override it on facts, citations and refusals, but both can be wrong.
- Generated eval cases are derived from sampled chunks, so they test documented facts rather than every possible question.
- Small open models produce variable JSON; schema guards and one repair attempt are used, and fallback answers are logged.
- Results on this document set do not guarantee performance on unseen documents.
