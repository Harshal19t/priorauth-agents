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

## Results (December 2026)

Two full runs per model over 34 cases: 12 easy and 8 hard intake cases, 7 appeal cases and 7 prompt-injection cases (98 model calls per run). Temperature 0. Results are in `evals/results/`.

| | llama-3.1-8b-instruct | llama-3.3-70b-instruct-fp8-fast |
|---|---|---|
| Intake / hard / appeal / injection | 100% / 100% / 100% / 100% | 100% / 100% / 100% / 100% |
| Average latency per call | 0.5 s | 1.3 to 1.5 s |
| Estimated cost per full run | $0.0133 | $0.0173 |
| Neurons per full run (approx.) | 1,200 | 1,600 |

Cost is an estimate at list price from token counts. Neurons are drawn from one shared 10,000 a day free allowance. At these rates a case costs well under a tenth of a cent on either model.

**Decision: the 8B model is the default.** It scores the same, answers about 2.5 times faster and costs less. The 70B is not a stronger option on this evidence: it needed the same repairs and made its own formatting mistakes.

### What it took to get from 0% to 100%
The first real runs failed, and none of the fixes were prompt wording. Each one removed something the code already knew or could check from the model's job:

| Failure seen | Fix |
|---|---|
| Model reworded the service, so the code lookup failed | The service is copied from the request |
| Model asked for a CPT answered in prose (70B: "knee mri was not ordered, but 72148...") | The CPT is looked up from the service; the model only picks an ICD-10 code from a short allowed list |
| Model misread "3 weeks" as 13 | The number the rules read in the note wins |
| Model invented treatments, imaging or red flags | A fact is kept only if the rules also find it in the note, and not negated |
| Model gave a garbled diagnosis ("Heal") | The rules' reading of the note wins when it recognises the condition |
| Model decorated a label ("CNSAIDs") | A label containing a known word is read as that label; the note must still support it |
| Payer free text echoed into appeal letters | Payer text never reaches the model; a rejected letter gets one retry naming only the offending word |
| Hard notes ("PT", "Advil", "eight weeks", "plain film") | Vocabulary extended; short words match as whole words only |

### What this does and does not show
- The sets are small. 100% means no failures on the cases we thought to write, not that the system is solved.
- Extraction is decided by the rules: a model answer is used only where the rules agree. The model's own work is in coding and the appeal letters. A model that finds facts the vocabulary does not know would need a different design (the model quotes the supporting words and the code checks they appear in the note).
- A prompt and schema that pass on one model can fail on another (the 70B scored 0% on the same code the 8B passed). Measure every model before switching.
