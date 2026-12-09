# Using a real model

The default setup runs an offline stand-in model: free, instant and deterministic. To measure or use a real one (Workers AI):

## Measure it (from your computer, over Cloudflare's REST API)
```powershell
$env:CLOUDFLARE_ACCOUNT_ID = "your-account-id"
$env:CLOUDFLARE_API_TOKEN  = "a token with the Workers AI permission"
uv run python evals/run_real.py --runs 2
```
It runs all three eval sets (extraction and policy, appeals, prompt injection), prints every failing case with the checks that failed, and saves per-case results, token counts, latency and estimated cost to `evals/results/<model>.json`. Real models vary between runs, so use `--runs 2` or more. Use `--limit 3` for a cheap smoke test, and `--model @cf/...` to compare models. Tokens are read from the environment only and are never written to a file.

## Run the Worker on it
```powershell
npx wrangler login          # once
npx wrangler dev -c wrangler.ai.jsonc
```
`wrangler.ai.jsonc` adds the Workers AI binding and sets `LLM_MODE` to `workers-ai`. Calls go through AI Gateway (`AI_GATEWAY_ID`, default `default`), which logs requests and tokens. Workers AI runs on your Cloudflare account even in local development; the free plan includes 10,000 neurons per day.

Design and trade-offs: [ADR 008](adr/008-real-model-behind-the-same-contract.md). Risks: [threat model](threat-model.md) rows 15 to 17.
