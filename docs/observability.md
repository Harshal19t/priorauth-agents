# Observability and cost

Three things answer "what is it doing and what is it costing": structured logs, a usage row per model step, and `GET /stats`. None of them contain clinical text.

## 1. Structured logs (Workers Logs)

`observability` is enabled in `wrangler.prod.jsonc`, so everything the Worker prints is kept and searchable in the Cloudflare dashboard (Workers & Pages, priorauth-agents, Logs). Every line is one JSON object.

A request line, one per HTTP request:

```json
{"kind": "request", "method": "POST", "route": "/cases/:id/decision", "status": 200, "ms": 41}
```

A step line, one per workflow step:

```json
{"kind": "step", "case_id": "9f2c...", "step": "process", "state": "AWAITING_APPROVAL", "ok": true,
 "ms": 1830, "model": "@cf/meta/llama-3.3-70b-instruct-fp8-fast", "model_calls": 2, "model_failures": 0,
 "input_tokens": 812, "output_tokens": 96, "est_cost_usd": 0.000308}
```

Useful filters in the dashboard: `kind = "step" AND ok = false` (cases that failed closed), `model_failures > 0` (provider trouble), `kind = "request" AND status >= 500`, and `kind = "telemetry_error"`.

Rules: ids, routes, states, counts and timings only. No headers, bodies, tokens, notes, letters or model answers. Tests enforce this (`test_usage.py`, `test_entry.py`).

## 2. Usage rows (D1 table `model_usage`)

Each workflow step that called the model writes one row: case id, step, model, calls, failures, tokens in and out, time spent waiting for the model, timestamp and UTC day. This turns cost into a query:

```powershell
npx wrangler d1 execute priorauth --remote --command "SELECT day, SUM(calls) calls, SUM(input_tokens) tin, SUM(output_tokens) tout FROM model_usage GROUP BY day ORDER BY day DESC LIMIT 7"
```

If writing a row fails, the case carries on and a `telemetry_error` line is logged. Telemetry never breaks a case.

## 3. `GET /stats` (reviewer token only)

```json
{
  "day": "2026-12-15",
  "cases_by_state": {"AWAITING_APPROVAL": 2, "APPEAL_DRAFTED": 1, "PAYER_APPROVED": 4},
  "daily_case_cap": 200,
  "daily_cap_used": 7,
  "daily_cap_left": 193,
  "model_today": {"calls": 17, "failures": 0, "input_tokens": 6900, "output_tokens": 950,
                  "avg_latency_ms": 520, "est_cost_usd": 0.00273, "by_model": ["..."]},
  "model_all_time": {"...": "same shape"}
}
```

## Cost ceilings, outermost first

| Layer | Setting | What it stops |
|---|---|---|
| Daily cap, all callers together | `DAILY_CASE_CAP` (150 in production) | A runaway day, even with a valid token |
| Per caller, per minute | 10 creates, 60 other requests | One caller flooding |
| Request size | 20,000 characters; notes 5,000 | Huge inputs (cost scales with tokens) |
| Workers AI free allowance | 10,000 neurons a day, per account | On the free plan, calls fail instead of charging |
| AI Gateway | Rate limiting in the gateway settings | A second ceiling you can change without a deploy |

Measured cost on the 70B model: about 46 neurons and roughly $0.0005 at list price per case (the retired 8B model was about 36). 150 cases a day is about 7,000 neurons, inside the free allowance. Prices live in one table, `usage.PRICES`, shared by the Worker and the eval runner.

## What is not covered

- **Alerts.** Nothing pages anyone. The next step would be a scheduled Worker that reads `/stats` numbers from D1 and posts to a chat webhook when failures or cost cross a threshold.
- **Traces across services.** Request and step lines share the case id, which is enough to follow one case. OpenTelemetry export would be the upgrade.
- **Exact billing.** Costs are list-price estimates from token counts. The Cloudflare dashboard (Workers AI usage, AI Gateway analytics) is the source of truth.
