# ADR 011: Structured logs, a usage table and a stats endpoint, with no clinical text

Status: accepted (Day 9)

## Context
After deploying, we could not answer three questions without opening the Cloudflare dashboard and guessing: which cases failed and at which step, what the model is costing per day, and how close we are to the daily cap. The evals measure quality before release; we also need to see behaviour after release.

## Decision
- **One JSON log line per request and per workflow step**, written to stdout and collected by Workers Logs (enabled in `wrangler.prod.jsonc`). Step lines carry the case id, step, resulting state, duration, model calls, failures, tokens and estimated cost.
- **A `model_usage` table** in D1 with one row per model-calling step, so cost is a SQL query and survives log retention.
- **`GET /stats`**, reviewer-only: cases by state, today's and all-time model usage and estimated cost, and the daily cap used and left.
- **No clinical text anywhere in telemetry.** Only ids, routes, states, counts and timings. Tests check that note text never appears in logs or usage rows.
- **Telemetry fails open.** If recording usage fails, the case's result stands and a `telemetry_error` line is logged. Losing a usage row is better than losing a case.
- **One price table** (`usage.PRICES`) shared by the Worker and the eval runner, so the live estimate and the measured eval cost cannot drift apart.

## Alternatives considered
- **Workers Analytics Engine**: built for high-volume metrics, but it is not available offline and adds a query language. At this scale D1 is enough and testable.
- **OpenTelemetry export to a vendor**: better traces, but another account, another secret and nothing a reviewer of this project could open.
- **Logging prompts and answers for debugging**: very useful, but it would put clinical text in logs. The eval runner's `--trace` flag does this on a laptop, with synthetic data, instead.

## Consequences
- One extra D1 write per model step (two or three per case).
- Costs are list-price estimates; the Cloudflare dashboard remains the source of truth for billing.
- No alerting yet: someone has to look. A scheduled check of the same numbers is the next step.
