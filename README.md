# priorauth-agents

A multi-agent prior-authorization assistant on Cloudflare, written in Python. It reads a referral note, extracts and codes the facts, applies written policy rules, and **waits for a person to approve** before a simulated payer sees anything. If the payer denies a criterion the records show as met, it drafts an appeal letter and checks every claim in it before a person reviews it.

The model reads and writes; **every decision is made by code or by a person.**

**Synthetic data only. Not medical advice. Not a certified or HIPAA-compliant product.**

[![CI](https://github.com/Harshal19t/priorauth-agents/actions/workflows/ci.yml/badge.svg)](https://github.com/Harshal19t/priorauth-agents/actions/workflows/ci.yml)
[![Deploy](https://github.com/Harshal19t/priorauth-agents/actions/workflows/deploy.yml/badge.svg)](https://github.com/Harshal19t/priorauth-agents/actions/workflows/deploy.yml)

Live: https://priorauth-agents.harshal1901.workers.dev/health (every other route needs a token)

## At a glance

| | |
|---|---|
| Runtime | Cloudflare Workers (Python), Workflows for durable steps, D1 (SQLite), Workers AI via AI Gateway |
| Model | Llama 3.3 70B (fp8-fast). We chose 8B first; Cloudflare had retired it, and the step logs showed why within minutes |
| Tests | 404 offline tests, including the Cloudflare layer run against fakes |
| Evals | 34 golden cases: 12 intake, 8 hard paraphrases, 7 appeals, 7 prompt-injection attacks. Both real models: 100%, twice each |
| Safety | Grounding of every extracted fact, strict schemas, fail closed, two-role auth, rate limits, daily cost cap |
| Cost | About $0.0005 per case at list price; a 150-case daily cap stays inside the free model allowance |
| Deploy | GitHub Actions: tests and evals, D1 migrations, deploy, live check |

## How it works

```mermaid
flowchart LR
    N[Referral note] --> I[Intake<br/>model extracts facts]
    I --> G{Grounding<br/>rules confirm each fact}
    G --> C[Coding<br/>CPT looked up,<br/>model picks ICD-10]
    C --> P[Policy rules<br/>in code]
    P --> H{{Person approves<br/>or rejects}}
    H -->|approved| Y[Simulated payer]
    Y -->|approved| Done([PAYER_APPROVED])
    Y -->|denied| A{Grounds to appeal?<br/>code decides}
    A -->|yes| L[Model drafts letter,<br/>code checks every claim]
    A -->|no| X([DENIED_NO_APPEAL])
    L --> D([APPEAL_DRAFTED<br/>for a person to review])
```

Any step that cannot produce a valid, grounded answer after one retry stops the case as FAILED for a person to look at. Full diagrams, the state machine and a map of the code: [docs/architecture.md](docs/architecture.md).

## What the real model taught us

The first real-model runs failed: the model reworded the requested service so the code lookup broke, misread "3 weeks" as 13, obeyed an injected duration, and copied the payer's text into appeal letters. **None of the fixes were prompt wording.** Each one either removed something the code already knew from the model's job, or checked its answer independently of it ("model proposes, rules dispose"). The full list, with before and after numbers: [docs/real-model.md](docs/real-model.md).

The first production run failed too: every case stopped at intake. The step log lines (added that day) named the cause straight away: the 8B model id had been retired on Cloudflare's Workers binding, though the REST API used by the evals still answered. Production now runs the 70B model, which had also scored 100%.

## Try the live API

You need the tokens (they are not published). With them:

```powershell
$c = "<client token>"; $r = "<reviewer token>"; $u = "https://priorauth-agents.harshal1901.workers.dev"
curl.exe -s -X POST "$u/cases" -H "Authorization: Bearer $c" -H "content-type: application/json" --data-binary "@samples/lumbar-approve.json"
curl.exe -s "$u/cases/<case_id>" -H "Authorization: Bearer $c"
curl.exe -s -X POST "$u/cases/<case_id>/decision" -H "Authorization: Bearer $r" -H "content-type: application/json" -d "{\"reviewer\":\"dr-lee\",\"approved\":true}"
curl.exe -s "$u/stats" -H "Authorization: Bearer $r"
```

| Route | Who | What |
|---|---|---|
| `GET /health` | anyone | Liveness |
| `POST /cases` | client | Start a case: `requested_service`, `clinical_notes`, optional `strict_payer` (makes the simulated payer strict so the appeal path runs) |
| `GET /cases/{id}` | client, reviewer | State, extracted data, packet, payer answer, appeal, full audit history |
| `POST /cases/{id}/decision` | reviewer | `reviewer`, `approved` (true or false), optional `note` |
| `GET /stats` | reviewer | Cases by state, today's model calls, tokens and estimated cost, daily cap left |

Or run every check in one go: `powershell -File scripts\e2e.ps1 -BaseUrl <url> -TokensFile .prod.vars`.

## Run it locally

Requires [uv](https://docs.astral.sh/uv/) (Python 3.13) and Node.js.

```powershell
uv sync
uv run pytest                                      # 404 tests
uv run ruff check . ; uv run mypy src
uv run python evals/run_evals.py --min-pass 1.0    # offline evals, as CI runs them
```

Local Worker (offline model, local database). On Windows, run `scripts\vendor-windows.ps1` once first.

```powershell
npm install
powershell -File scripts\make-dev-vars.ps1         # local tokens in .dev.vars
npx wrangler d1 migrations apply priorauth --local
npx wrangler dev
powershell -File scripts\e2e.ps1                   # in a second window
```

Real model: set `CLOUDFLARE_ACCOUNT_ID` and `CLOUDFLARE_API_TOKEN` (Workers AI permission), then `uv run python evals/run_real.py --runs 2`. See [docs/real-model.md](docs/real-model.md).

## Documentation

| | |
|---|---|
| [Architecture](docs/architecture.md) | Diagrams, lifecycle, who decides what, code map |
| [Design review](docs/design-review.md) | The questions a reviewer would ask, answered |
| [Threat model](docs/threat-model.md) | 22 threats, each with its defence and the test that proves it |
| [Real model results](docs/real-model.md) | 8B against 70B, every failure and its fix |
| [Observability and cost](docs/observability.md) | Logs, usage table, `/stats`, cost ceilings |
| [Deploying](docs/deploy.md) | Pipeline, secrets, rollback |
| [Policy rules](docs/adr/policy-rules.md), [appeal rules](docs/appeal-rules.md) | The written rules the code and evals follow |
| [Decisions (ADRs)](docs/adr/) | 001 workflow over agent, 002 validate and fail closed, 003 Python on Workers, 004 evals first, 005 Cloudflare Workflows, 006 code decides appeals, 007 security, 008 real model, 009 model proposes code disposes, 010 deploy and cost, 011 observability |

## Layout

```
src/entry.py          the only file that imports the Cloudflare runtime
src/priorauth/        all logic, plain Python: agents, grounding, policy, workflow, API, store
test/                 pytest, including the Cloudflare layer against fakes
evals/                golden cases, offline and real-model runners, saved results
migrations/           D1 schema (applied by the deploy pipeline)
scripts/              local and production end-to-end checks, token setup
samples/              example requests (synthetic)
docs/                 architecture, ADRs, threat model, results
```
