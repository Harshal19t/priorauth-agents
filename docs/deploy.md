# Deploying

Every push to `main` runs the tests, then deploys. Nothing ships unless ruff, mypy, pytest and the offline evals pass. The deploy applies database migrations, publishes the Worker, then checks the live address. The production settings are in `wrangler.prod.jsonc`; the workflow copies that over `wrangler.jsonc` on the build machine, so your local files keep working for development.

## One-time setup

1. **Create the database.** `npx wrangler d1 create priorauth`, then put the `database_id` it prints into `wrangler.prod.jsonc` (replacing `REPLACE_WITH_D1_DATABASE_ID`). The id is not a secret. The deploy refuses to run while the placeholder is still there.
2. **Create the AI Gateway.** In the Cloudflare dashboard open AI, then AI Gateway, and create a gateway named `priorauth` (the same name as `AI_GATEWAY_ID` in `wrangler.prod.jsonc`). It logs every model call and can rate limit them.
3. **Create a deploy token.** In the dashboard, create an API token from the "Edit Cloudflare Workers" template, scoped to your account only. If the first deploy fails with a permission error, the message names the missing permission (D1 edit is the likely one); add it and re-run.
4. **Give GitHub the token.** In the repository: Settings, Secrets and variables, Actions, then add secrets `CLOUDFLARE_API_TOKEN` and `CLOUDFLARE_ACCOUNT_ID`.
5. **Push to `main`.** The first deploy publishes a Worker that answers `/health` and refuses everything else with 503, because no access tokens exist yet. That is the safe state.
6. **Set the two access tokens**, once, from your computer. Make each a long random value and keep both in a password manager. Never paste them into chat or a file in the repository.
   ```powershell
   $b = New-Object byte[] 24; [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($b)
   ($b | ForEach-Object { $_.ToString('x2') }) -join ''     # run twice: one value per token
   npx wrangler secret put CLIENT_TOKEN
   npx wrangler secret put REVIEWER_TOKEN
   ```
   `wrangler secret put` asks you to type or paste the value. The two must differ and be at least 20 characters, or the service stays closed.
7. **Turn on the live check.** Add a repository variable `PROD_URL` (Settings, Secrets and variables, Actions, Variables) with the Worker's address, for example `https://priorauth-agents.<your-subdomain>.workers.dev`. From then on every deploy checks that `/health` answers 200 and that creating a case without a token gets 401.

## What limits the cost

Each new case makes about three model calls. Layers, outermost first:

| Layer | Setting | Stops |
|---|---|---|
| Daily cap, all callers together | `DAILY_CASE_CAP` (200) in `wrangler.prod.jsonc` | A runaway day, even with a valid token |
| Per caller, per minute | 10 creates, 60 other requests (`app.py`) | One caller flooding |
| Request size | 20,000 characters | Huge notes |
| Model free allowance | 10,000 neurons a day across the account | Overspend on the free plan (calls fail, nothing is charged) |
| AI Gateway | Rate limit in the gateway's settings | A second ceiling you can change without a deploy |

At the measured 8B cost (about 36 neurons per case), 200 cases a day is roughly 7,000 neurons: inside the free allowance. Change the cap by editing `DAILY_CASE_CAP` and pushing. The daily counter lives in the database and resets at 00:00 UTC.

## If a deploy goes wrong

- `npx wrangler rollback` returns the Worker to its previous version.
- Migrations only go forward. Write a new migration to undo one. D1 also keeps point-in-time history (`wrangler d1 time-travel`) for restoring data.
- A failed live check fails the workflow after the deploy has happened. Read the log, then roll back or fix forward.

## Not covered here

Custom domain, separate staging environment, and alerts on errors or cost. Observability is next.
