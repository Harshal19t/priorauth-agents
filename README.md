# priorauth-agents

A multi-agent prior-authorization assistant on Cloudflare Workers, written in Python.
It prepares prior-authorization requests from referral notes and waits for a human to
approve before anything is "submitted" to a simulated payer.

**Synthetic data only. Not medical advice. Not a certified or HIPAA-compliant product.**

## Status

Work in progress (Day 2 of 14). See `docs/adr/` for the design decisions so far.

| Done | Next |
| --- | --- |
| Worker with `/health`, Pydantic schemas, schema tests | `Llm` interface, offline model, Intake and Coding agents |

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
