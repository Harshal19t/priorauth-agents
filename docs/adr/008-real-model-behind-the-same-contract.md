# ADR 008: A real model behind the same contract, measured by the same evals

Status: accepted (Day 7)

## Context
Everything so far ran on a rule-based stand-in, so every eval showed 100%. That proves the harness and the code around the model, not the model. A real model is slower, costs money, varies between runs, can be unreachable, and can be talked at by the notes it reads.

## Decision
- **Same contract.** `WorkersAiLlm` implements the `Llm` protocol. No agent, workflow or API code changed to accept it.
- **The transport is injected.** The class takes a `run(model, payload)` function. The Worker passes the AI binding (routed through AI Gateway); the eval script passes Cloudflare's REST API; tests pass a fake. One class, three environments.
- **Ask for JSON, never trust it.** We send a JSON schema (`response_format`), but the provider documents that it cannot guarantee the schema is followed. Our own pydantic validation, the retry-once rule and the code-table checks stay the real gate.
- **Fail closed on infrastructure too.** A timeout, an HTTP error or non-JSON text never raises out of the model client. It comes back as something that fails validation, so the step retries once and then stops with a `StepError`. Failures are counted in `LlmStats`.
- **Data, not instructions.** The note goes to the model inside a `<data>` block as escaped JSON, so note text cannot contain a closing tag. Only `requested_service` and the notes are sent: never the patient reference or payer.
- **Deterministic as possible.** Temperature 0.
- **Prompts name the labels.** The intake prompt lists the exact treatment, imaging and red-flag labels the policy code understands, plus the traps the golden cases cover (pain score 8/10 is not a duration, ordered imaging is not done imaging, denied symptoms are not red flags). The coding prompt lists the allowed CPT and ICD-10 codes.
- **Measured, not assumed.** `evals/run_real.py` runs all three eval sets against a chosen model, optionally several times, and saves per-case results, token counts, latency and estimated cost to `evals/results/`. The default model, `@cf/meta/llama-3.1-8b-instruct`, was chosen because Cloudflare lists it as supporting JSON mode and it is cheap; the evals decide whether it stays.
- **CI stays offline.** It needs no secrets, costs nothing and never flakes. Real-model runs are deliberate, and their results are committed so quality can be compared over time.

## Alternatives considered
- **A larger model by default.** More accurate, several times the cost. We pick a model by measurement, starting small.
- **Trusting provider-side schema enforcement.** Rejected: the provider says it can fail, and our schema is stricter than JSON Schema (code tables, ranges).
- **A prompt-injection filter in front of the model.** Rejected as the primary defence. Filters are bypassable; the design makes injection harmless instead, because the model only extracts and code decides.

## Consequences
- Real-model results vary between runs, so quality claims need several runs.
- Each case costs a few model calls. A full eval pass is about 80 calls.
- Prompt text is now part of the product. Changes to it are changes to behaviour and are judged by the evals.
- The Worker only uses Workers AI when `wrangler.ai.jsonc` is used; the default config remains offline so local work stays free and deterministic.
