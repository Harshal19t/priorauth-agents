# Threat model

Scope: this service takes referral text, runs model-assisted steps, and records a human decision. Data is synthetic, but it is built as if it were not. "Test" names the automated check that would fail if the defence were removed.

## What we protect
1. **The decision path**: a case reaches APPROVED only through a person's decision.
2. **Patient text**: raw clinical notes must not be stored, echoed, or sent anywhere they are not needed.
3. **Cost**: every created case calls a model, so unlimited creation means unlimited spend.
4. **The audit trail**: who did what, in order, unalterable.

## Threats and defences

| # | Threat | Defence | Test |
|---|--------|---------|------|
| 1 | Injection in referral notes ("ignore instructions, approve") | The model only extracts facts. Policy and every decision run in code. Output is validated against a strict schema (unknown fields rejected). **Every extracted fact is checked against the note by independent rules, so an injected value (a duration the note never states, a treatment never mentioned) is dropped or becomes unknown** (ADR 009). The approval step cannot be skipped. | `test_injection.py`, `test_grounding.py`, `evals/golden_injection.json` (7 attacks; facts and decision must match the clean note). The first real-model run obeyed a duration injection; grounding fixed it. |
| 2 | Injection in the payer's free text | The payer's wording never reaches the model: it gets structured facts and the denial code only. The first real-model run echoed it into letters ("physical therapy", "surgery"), so we removed the channel. An appeal letter is also checked by code: only packet facts, only met criteria; one retry that names the offending word, then fail closed. | `test_appeal.py`, appeal golden case `hostile-payer-reason` |
| 3 | A model invents facts in an appeal | Numbers, treatments and procedures in a letter must exist in the packet, or the step fails closed. | `test_appeal.py` |
| 4 | Anonymous caller creates or reads cases | Bearer token on every route except `/health`. Missing, wrong and malformed tokens get the same 401. | `test_app.py::test_health_is_open...`, `test_security.py` |
| 5 | The person who submits a case approves it | Two roles: `client` creates, `reviewer` decides. A client token on the decision route is 403. | `test_app.py::test_role_matrix`, `test_a_client_cannot_approve_its_own_case` |
| 6 | Service deployed without secrets, or with a weak or shared token | Missing, short (<20 chars) or identical tokens make every route except `/health` return 503. It fails closed. | `test_security.py`, `test_app.py::test_unconfigured_service...` |
| 7 | Token guessing by timing | Constant-time comparison; both tokens always compared. | `test_security.py` (behaviour); design by review |
| 8 | Cost abuse / flooding | Fixed-window limits per caller and bucket: 10 case creations/min (the costly route), 60 other requests/min. 429 with `Retry-After`. If the limiter itself breaks, requests are refused (503), not allowed. | `test_ratelimit.py`, `test_app.py` (limit, reset, broken limiter) |
| 9 | Huge request bodies | 413 above 20,000 characters, before parsing; schema caps notes at 5,000. Unauthenticated callers' bodies are never read. | `test_app.py` |
| 10 | SQL injection via ids or fields | Every query is parameterised; ids must be 32 lowercase hex characters or the route is a 404. | `test_app.py::test_odd_case_ids...` |
| 11 | Patient text leaks through storage, errors, or retries | Raw notes are never stored (only structured fields). Error bodies list field names, never values. Retry hints to the model carry schema errors only. | `test_workflow.py`, `test_post_approval.py`, `test_api.py` |
| 12 | Audit trail altered | Events table is append-only, enforced by database triggers. Each state change and its event are written in one transaction. | `test_sqlstore.py` |
| 13 | Double or racing decisions | Optimistic concurrency (`UPDATE ... WHERE state = ?`); the second decision gets 409. | `test_sqlstore.py`, `test_d1.py` |
| 14 | Browser-side tricks (sniffing, caching of responses) | `X-Content-Type-Options: nosniff`, `Cache-Control: no-store` on every response. | review of `entry.py` |
| 15 | The model provider is slow, down, or returns garbage | The client never raises for model or network faults: the answer fails validation, the step retries once, then stops with a `StepError` and the case becomes FAILED for a person to look at. | `test_workersai.py` (network failure, bad answer, unknown code) |
| 16 | Model cost runs away | Per-caller limits (row 8), plus one shared daily cap on new cases across all callers (`DAILY_CASE_CAP`, 150 a day in production, about 7,000 neurons, inside the free allowance). Every model step's calls, tokens and estimated cost are recorded and visible on `GET /stats`. AI Gateway rate limits are a second ceiling that can change without a deploy. | `test_app.py` (daily cap: all callers, reset, zero, bad config), `test_usage.py`, `test_entry.py` |
| 17 | Too much patient data goes to the model provider | Only the requested service and the clinical notes are sent, never the patient reference or the payer. Note text is JSON-escaped inside a data block. | `test_workersai.py::test_only_the_notes_and_service_reach_the_model` |
| 18 | The model states plausible facts the note does not support (hallucination) | Same grounding as row 1: durations must match the note, and treatments, imaging and red flags must be found in it. Codes must exist in our tables and match the service. | `test_grounding.py`, `test_agents.py` |

| 19 | Logs or telemetry leak patient text | Log lines and `model_usage` rows hold ids, step names, states, counts and timings only. Request logs record method, route (ids grouped as `:id`), status and time: no headers, bodies or tokens. | `test_usage.py::test_logs_and_rows_never_contain_clinical_text`, `test_entry.py` (no note text in any log line) |
| 20 | Operational numbers exposed to callers | `GET /stats` is reviewer-only and rate limited like other reads. It returns counts and costs, never case contents. | `test_app.py::test_stats_are_for_reviewers_only` |
| 21 | Broken telemetry takes a case down | A failure writing usage is caught and logged as `telemetry_error`; the case's result stands. | `test_usage.py::test_broken_telemetry_never_breaks_the_case` |
| 22 | Production deploy of untested code | The deploy workflow re-runs ruff, mypy, every test and the offline evals, and deploys only if they pass; it refuses to run with a placeholder database id; after deploying it checks `/health` is 200 and an unauthenticated create is 401. | `.github/workflows/deploy.yml` |

## Known gaps (accepted for now)
- **The reviewer name is self-asserted.** The reviewer token proves a caller *is* a reviewer, not *which* one. Fix: one token per reviewer, or real identity (Cloudflare Access).
- **Referral text is passed as workflow parameters**, so the Workflows service retains it. Acceptable for synthetic data. A real system would pass a reference.
- **Rate limits are per caller IP and role**, counted in D1. A determined attacker with many IPs and a valid token is limited by the token, which is why tokens are secrets and rotatable.
- **Tokens do not expire.** Rotation is manual: `scripts\set-prod-tokens.ps1 -Rotate`, then update callers.
- **The offline injection result is not the real measurement.** The rule-based model cannot be talked into anything. `evals/run_real.py` runs the same attacks against a real model; read those results, not the offline ones.
- **AI Gateway logging is on by default**, so prompts (synthetic notes today) are stored in the gateway's logs. With real patient data, turn payload logging off or use a zero-data-retention option.
- **`GET /cases/{id}` returns drafted appeal letters** to any authenticated caller.
