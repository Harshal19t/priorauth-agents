# Deploying

Live at **https://priorauth-agents.harshal1901.workers.dev** (`/health` is public; everything else needs a token).

Every push to `master` (or `main`) runs the tests, then deploys. Nothing ships unless ruff, mypy, pytest and the offline evals pass. The deploy applies database migrations, publishes the Worker, then checks the live address. Production settings are in `wrangler.prod.jsonc`; the workflow copies that over `wrangler.jsonc` on the build machine, so local development keeps using the offline model and a local database. Reasoning: [ADR 010](adr/010-deploy-and-cost-ceilings.md).

## One-time setup (done)

1. **Database.** `npx wrangler d1 create priorauth`, with its `database_id` in `wrangler.prod.jsonc`. The id is not a secret. The deploy refuses to run while a placeholder is there.
2. **Model gateway.** Nothing to create: production uses the gateway id `default`, which Cloudflare creates on first use. (Any other name must be created by hand first, or every model call fails.)
3. **Deploy token.** A Cloudflare API token from the "Edit Cloudflare Workers" template plus **D1: Edit**, scoped to one account, with an expiry date. Put the expiry in your calendar: deploys fail after it until you make a new one.
4. **GitHub secrets.** Settings, Secrets and variables, Actions: `CLOUDFLARE_API_TOKEN` and `CLOUDFLARE_ACCOUNT_ID`.
5. **workers.dev subdomain** registered in the dashboard (`harshal1901.workers.dev`).

## Turning the live service on (once, from your computer)

The first deploy answers `/health` and refuses everything else with 503, because no access tokens exist yet. That is the safe state. To turn it on:

```powershell
npx wrangler login
powershell -File scripts\set-prod-tokens.ps1
```

The script makes two different random tokens, stores them as Worker secrets (effective immediately, no redeploy) and saves them to `.prod.vars` (gitignored) for the check below. Copy them into a password manager. Never paste them into chat, an issue, or a file that is committed. `-Rotate` replaces both.

Then check the whole flow against production. It creates 3 synthetic cases (about 7 model calls, well inside the free allowance):

```powershell
powershell -File scripts\e2e.ps1 -BaseUrl https://priorauth-agents.harshal1901.workers.dev -TokensFile .prod.vars
```

Finally add a repository **variable** (not a secret) `PROD_URL` = `https://priorauth-agents.harshal1901.workers.dev`. From then on every deploy checks that `/health` is 200 and an unauthenticated create is 401.

## What limits the cost

See [observability.md](observability.md#cost-ceilings-outermost-first) for the full table. In short: a shared daily cap of 200 new cases (`DAILY_CASE_CAP`), 10 creates per minute per caller, a 20,000-character request limit, and the account's free 10,000 neurons a day. Change the cap by editing `wrangler.prod.jsonc` and pushing. It resets at 00:00 UTC.

## Watching it

`GET /stats` with the reviewer token shows cases by state, today's model calls, tokens and estimated cost, and how much of the daily cap is left. Logs are in the dashboard under Workers & Pages, priorauth-agents, Logs. Details: [observability.md](observability.md).

## If a deploy goes wrong

- `npx wrangler rollback` returns the Worker to its previous version.
- Migrations only go forward. Write a new migration to undo one. D1 keeps point-in-time history (`npx wrangler d1 time-travel`) for restoring data.
- A failed live check fails the workflow after the deploy has happened. Read the log, then roll back or fix forward.

## Not covered here

Custom domain, a separate staging environment, and alerts. See the "not covered" list in [observability.md](observability.md).
