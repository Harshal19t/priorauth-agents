# Design review: questions and answers

The questions a reviewer is likely to ask about this project, answered with what the code and the measurements show. Each answer points at the file, test or ADR that backs it.

## The 30-second version

A prior-authorization assistant on Cloudflare. It reads a synthetic referral note, extracts the facts, codes it, applies written policy rules, and waits for a person to approve before a simulated payer sees it. If the payer denies a criterion our records show as met, it drafts an appeal letter and checks every claim in it. The model is used for reading and writing; every decision is made in code or by a person. It is deployed, tested (404 tests, 34 golden eval cases), and measured on two real models.

## Architecture

**Why a workflow and not an autonomous agent?**
The steps are known in advance and the cost of a wrong action is high. A fixed workflow makes every path testable and every decision auditable; the model never chooses what happens next. ([ADR 001](adr/001-workflow-over-agent.md))

**Why is it called multi-agent, then?**
There are three model-backed roles (intake, coding, appeal drafting), each with its own prompt, schema and checks, coordinated by code rather than by each other. That is the useful part of "multi-agent" without the unpredictability.

**Why Cloudflare Workflows?**
A case waits up to 24 hours for a person. Workflows persist each step's result and can sleep on an event, so a crash or a redeploy resumes the case instead of repeating paid model calls. Each step also checks the saved state first, so it is idempotent even if the platform retries it. ([ADR 005](adr/005-workflow-on-cloudflare.md), `test_workflow.py`)

**How do you test code that runs on Cloudflare?**
Only `src/entry.py` imports the Cloudflare runtime; everything else is plain Python. `test_entry.py` runs the real Worker and Workflow classes against fakes of the runtime, D1 and Workers AI, end to end. ([ADR 003](adr/003-python-on-cloudflare-workers.md))

## The model

**How do you stop the model making things up?**
"Model proposes, rules dispose." Every fact the model extracts is checked against the note by independent rules and kept only if they agree (not negated, not merely ordered). Grounding can only remove facts, never add them. Codes must exist in our tables. Appeal letters may only contain numbers and clinical words from the packet. ([ADR 009](adr/009-model-proposes-code-disposes.md), `grounding.py`, `appeal.py`)

**What happens when the model returns garbage or the API is down?**
The client never raises for model or network faults. A bad answer fails schema validation, the step retries once with a hint that names only the schema error, then stops with a `StepError`, and the case becomes FAILED for a person. ([ADR 002](adr/002-validate-every-model-output.md), `test_workersai.py`)

**How did the real model actually do?**
The first real runs failed in specific ways: the model reworded the service so code lookup broke, misread "3 weeks" as 13, obeyed an injected duration, and echoed the payer's text into letters. None of the fixes were prompt wording. Each one removed something the code already knew from the model's job, or checked its answer independently. After that both Llama 3.1 8B and Llama 3.3 70B scored 100% on all 34 cases, twice each. ([real-model.md](real-model.md))

**Which model, and why?**
I chose Llama 3.1 8B first: same accuracy as the 70B on our evals, about 2.5 times faster per call and cheaper. The first production run then failed every case at intake. The step logs showed the reason within minutes: Cloudflare had retired that 8B id on the Workers binding, even though the REST API the evals used still answered. Production now runs Llama 3.3 70B, the other model that had scored 100% twice, with the daily cap lowered from 200 to 150 to stay inside the free allowance. Lesson: evaluate through the same path production uses, and log provider errors from day one.

**Is 100% believable?**
It means no failures on the 34 cases we wrote, not that the problem is solved. The extraction is also deliberately capped by the rules' vocabulary: a fact the rules cannot read is dropped even if the model was right. The upgrade is to have the model quote the supporting words and check the quote appears in the note.

## Safety and security

**How do you handle prompt injection?**
Three layers: the note is passed as an escaped data block, extracted facts are grounded against the note, and no decision is the model's to make. The payer's free text never reaches the model at all. Seven injection attacks run in CI and against the real models. ([threat-model.md](threat-model.md) rows 1 and 2)

**Can the person who submits a case approve it?**
No. Two bearer tokens with two roles: a client creates and reads, a reviewer decides. A client token on the decision route gets 403. If tokens are missing, short or identical, the service refuses everything but `/health`. ([ADR 007](adr/007-security-boundaries.md))

**Where is patient data stored?**
Raw notes are never stored, only structured fields. Logs and usage rows carry ids and counts only, and tests check that note text never appears in them. Known gap: the referral text is passed as a workflow parameter, so the Workflows service retains it; a real system would pass a reference.

**What would you change for real patient data?**
Per-person identity (Cloudflare Access or SSO) instead of shared tokens, a reference instead of note text in workflow parameters, AI Gateway payload logging off or zero data retention, a BAA with the providers, and a staging environment.

## Operations and cost

**What does it cost to run?**
About $0.0005 per case at list price on the 70B model. A shared daily cap of 150 cases keeps a day inside Cloudflare's free model allowance. Each model step records its calls, tokens and estimated cost, visible on `GET /stats`. ([observability.md](observability.md))

**How do you deploy?**
GitHub Actions re-runs every test and eval, applies D1 migrations, deploys, then checks `/health` and that an unauthenticated create is refused. Secrets are set separately and the service stays closed without them. ([ADR 010](adr/010-deploy-and-cost-ceilings.md))

**How would you know it is broken?**
Step log lines carry `ok: false` for cases that failed closed and `model_failures` for provider trouble; `/stats` shows failures per day. There is no alerting yet; a scheduled check of the same numbers is the next step. ([ADR 011](adr/011-observability-in-the-database.md))

## What I would do next

1. Evidence quotes from the model, to lift the grounding ceiling without losing safety.
2. Per-reviewer identity and an approval UI.
3. Scheduled alerting on failures and cost, plus a daily smoke case through the production path (it would have caught the retired model).
4. A larger, harder eval set written by someone other than the rule author.
