# priorauth-agents

A multi-agent prior-authorization assistant on Cloudflare Workers, written in Python.
It prepares prior-authorization requests from referral notes and waits for a human to
approve before anything is "submitted" to a simulated payer.

**Synthetic data only. Not medical advice. Not a certified or HIPAA-compliant product.**

## Run it

Requires [uv](https://docs.astral.sh/uv/) and Node.js (for Wrangler).

```
npm install
uv sync
uv run pytest
uv run pywrangler dev
```

Then open `http://localhost:8787/health`.

## Layout

- `src/entry.py`: the only file that imports the Cloudflare runtime
- `src/priorauth/`: pure-Python logic (schemas now; agents, rules and workflow later)
- `test/`: pytest tests
- `evals/`: golden cases and the eval runner (Day 3)
- `migrations/`: D1 database migrations (Day 4)
- `samples/`, `scripts/`: sample referrals and demo scripts
- `.github/workflows/`: CI (lint, types, tests); deploy pipeline comes on Day 6
- `docs/adr/`: architecture decision records

## Evaluation

The pipeline is scored on 12 golden cases in `evals/golden.json`, including
traps such as a pain score that looks like a duration, a denied red flag, and
a prompt-injection attempt. Rules are in `docs/policy-rules.md`.

| Model | Cases passed | Intake + coding | Final decision |
|---|---|---|---|
| Offline rule-based stand-in | 12 / 12 | 100% | 100% |
| Real model (Workers AI) | planned, Day 7 | | |

The offline model was written alongside these cases, so its score checks the
pipeline and rules, not model quality. Run it yourself:

    uv run python evals/run_evals.py

Results are saved to `evals/results/`. Design reasoning: ADR 004.