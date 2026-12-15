# ADR 010: Deploy from CI with a production config, and cap the cost of a day

Status: accepted (Day 8)

## Context
The service has to run publicly so it can be shown, and every case costs model calls. Mistakes we wanted to rule out: shipping untested code, shipping with a placeholder database, a live service that accepts requests before its secrets exist, and a day whose spend has no ceiling, even for a caller with a valid token.

## Decision
- **Deploy only from GitHub Actions**, on push to `main`/`master`. The deploy job re-runs ruff, mypy, every test and the offline evals first, and needs them to pass.
- **One production config file**, `wrangler.prod.jsonc`, copied over `wrangler.jsonc` on the build machine. Local development keeps its own offline config, so a developer cannot accidentally call the paid model or the production database.
- **Migrations run in the pipeline** (`wrangler d1 migrations apply --remote`) before the code that needs them is deployed. Migrations only go forward.
- **Guards in the pipeline**: it refuses to run with a placeholder database id, and after deploying it checks that `/health` is 200 and that an unauthenticated create is 401 (`PROD_URL`).
- **Secrets are not part of the deploy.** Access tokens are set once with `wrangler secret put` (`scripts/set-prod-tokens.ps1`). Until they exist, the service answers only `/health` (ADR 007), so the first deploy is safe by construction.
- **A shared daily cap on new cases** (`DAILY_CASE_CAP`: 150 in production, 200 if unset), counted in D1 with the same limiter as the per-caller limits. 150 cases on the 70B model is about 7,000 neurons, inside the free daily allowance.
- **AI Gateway id `default`.** Cloudflare creates only that gateway automatically on first use; any other name must be created by hand first, or every model call fails. A test checks the production config uses it.

## Alternatives considered
- **Cloudflare's Git integration (Workers Builds)** instead of Actions: less YAML, but the test gate and the Python build would live in a second place.
- **Separate staging environment**: the right next step for a team. For one developer, the offline suite plus the end-to-end script (`scripts/e2e.ps1 -BaseUrl ...`) covers most of what staging would catch.
- **Spend cap only in AI Gateway**: changeable without a deploy, but not visible to tests. We keep both: the daily cap in code, the gateway as a second ceiling.

## Consequences
- A deploy takes a few minutes and is repeatable from a clean machine.
- `wrangler rollback` returns to the previous version; a bad migration needs a new forward migration (D1 time travel can restore data).
- The cap counts every create attempt that reaches it, including ones later rejected as invalid. That errs towards stopping early.
