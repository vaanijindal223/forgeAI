# ForgeAI quality report

- Status: **completed**
- Brief: I need an assistant that answers HR policy questions for shore staff. It should answer questions about annual leave, benefits and workplace conduct using only the HR policy PDFs. It must refuse legal advice, personal employee records and any topic not covered by the documents. Use a clear, professional tone.
- Backend: `ollama/qwen3.5:4b`
- Eval set: `eval@1cd838ac56c2` (21 cases)
- Final agent: version 1 (`forgeai-agent`)

## Scorecard per iteration

| Iteration | Agent version | Overall | Answerable | Refusal | Edge | Passed |
|---|---:|---:|---:|---:|---:|---:|
| 0 | 1 | 0.975 | 0.978 | 1.000 | 0.907 | 21/21 |

## Changes made

- No patches were applied (initial definition was kept).

## What still fails, and why

- No failing cases in the final scorecard. This is a result of the evals, not a guarantee of general correctness.

## Judge bias controls

- Blinded case IDs; presentation order: 11 reference-first / 10 answer-first.
- Deterministic vs LLM score disagreements >0.25: 0 of 21.
- Verbosity is ignored by the rubric; deterministic hard checks cap the final score.

## Groundability

- Status: `ok`
- Gaps: 0

## Tool selection

- Attached: none
- Rejected: `csv_lookup` (requires a csv document, none supplied), `calculator` (no requirement in the brief or must-answer topics needs this tool), `current_date` (no requirement in the brief or must-answer topics needs this tool), `public_http` (no requirement in the brief or must-answer topics needs this tool)

## Budget and reproducibility

- 48555 estimated tokens of 400000
- 418.26s of 3600s
- Seed: 17; max iterations: 3
- Eval generation hash: 1cd838ac56c2
- Requirements hash: 0f661db93083

## Limitations

- An LLM judged semantic correctness; deterministic checks override it on facts, citations and refusals, but both can be wrong.
- Generated eval cases are derived from sampled chunks, so they test documented facts rather than every possible question.
- Small open models produce variable JSON; schema guards and one repair attempt are used, and fallback answers are logged.
- Results on this document set do not guarantee performance on unseen documents.
