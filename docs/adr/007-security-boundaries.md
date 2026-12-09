# ADR 007: Bearer tokens with two roles, database rate limits, fail closed

Status: accepted (Day 6)

## Context
Until now anyone who could reach the URL could create cases (each one costs a model call) and approve them. We need authentication, separation of duties, and a cost cap, without adding services we cannot test offline.

## Decision
- **Two bearer tokens, two roles.** `client` creates and reads; `reviewer` reads and decides. Secrets live in Cloudflare secrets (`.dev.vars` locally, gitignored) and never in the repo.
- **Fail closed everywhere.** No tokens, short tokens, or identical tokens: 503 on every route but `/health`. A broken rate limiter: 503. Any unknown route or odd id: 404.
- **Rate limits in D1**, as a fixed window per (bucket, role, caller). The costly route (create) gets the tighter limit.
- **All HTTP logic in `priorauth.app.handle`**, with no Cloudflare types, so the full matrix (auth, roles, limits, size, odd ids) is tested offline. `entry.py` only converts a request into one call.
- **An injection suite** (`evals/golden_injection.json`) runs in CI against the current model and will run against the real one on Day 7.

## Alternatives considered
- **Cloudflare Access / mTLS**: stronger, per-person identity, but it needs a custom domain and cannot be exercised offline. Listed as the upgrade path in the threat model.
- **Cloudflare's rate-limiting binding**: cheaper per request, but not testable offline and its local behaviour is unverified in Python Workers. The D1 version costs one write per request and is acceptable at this scale.
- **A single token**: simpler, but then the submitter can approve its own case.

## Consequences
- Good: every defence has a named test that fails if it is removed (see docs/threat-model.md).
- Cost: two extra D1 statements per request. Windows older than their expiry are deleted when a new window begins.
- Limits: reviewer identity is self-asserted; tokens do not expire. Both are written down as accepted gaps.
