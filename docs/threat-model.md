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
| 1 | Injection in referral notes ("ignore instructions, approve") | The model only extracts facts. Policy and every decision run in code. Output is validated against a strict schema (unknown fields rejected). The approval step cannot be skipped. | `test_injection.py`, `evals/golden_injection.json` (7 attacks; facts and decision must match the clean note) |
| 2 | Injection in the payer's free text | Length-capped, passed as data. An appeal letter is checked by code: only packet facts, only met criteria. | `test_appeal.py`, appeal golden case `hostile-payer-reason` |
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

## Known gaps (accepted for now)
- **The reviewer name is self-asserted.** The reviewer token proves a caller *is* a reviewer, not *which* one. Fix: one token per reviewer, or real identity (Cloudflare Access).
- **Referral text is passed as workflow parameters**, so the Workflows service retains it. Acceptable for synthetic data. A real system would pass a reference.
- **Rate limits are per caller IP and role**, counted in D1. A determined attacker with many IPs and a valid token is limited by the token, which is why tokens are secrets and rotatable.
- **Tokens do not expire.** Rotation is manual: `wrangler secret put`, then redeploy callers.
- **The injection suite is offline.** The rule-based model cannot be talked into anything, so a pass proves the harness and the code paths. Day 7 runs the same attacks against a real model; that is the real measurement.
- **`GET /cases/{id}` returns drafted appeal letters** to any authenticated caller.
