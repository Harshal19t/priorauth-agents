# ADR 005: Run cases as a Cloudflare Workflow, with the logic kept outside it

Status: accepted (Day 4)

## Context
A prior-authorization case takes several steps and then waits, possibly for hours, for a human decision. Steps can fail, the platform can restart work, and a reviewer can decide at the same moment the wait times out.

## Decision
- One Cloudflare Workflow (`CaseWorkflow`) per case, with the workflow id equal to the case id. Creating the same id twice fails, which gives us a free guard against duplicates.
- The workflow is thin: step `process` -> wait for the `approval-received` event (24 h) -> step `settle`. All decisions live in plain Python (`priorauth.workflow`) and are tested offline.
- The database (D1) is the source of truth for case state. The workflow's own state is only "where am I in the run". If they ever disagree, D1 wins.
- A reviewer decision is saved to D1 first, then the workflow is woken. Waking is best effort; `settle` re-reads D1, so a missed wake-up only means the case is settled on timeout, never a wrong state.
- `settle` calls `expire_if_waiting`: if a decision already arrived, it changes nothing; otherwise the case expires. This handles the decide-versus-timeout race.
- Writes use optimistic concurrency (`UPDATE ... WHERE state = ?`) with an append-only event table, so two writers can never both win.

## Consequences
- Good: retries are safe (every function resumes from saved state and never repeats a model call); the Cloudflare-specific code is one file.
- Cost: Python Workflows are in beta, and pywrangler does not work on Windows, so packages are vendored by `scripts/vendor-windows.ps1` locally; deploys run on Linux CI.
- Known gaps, scheduled: write endpoints have no authentication yet (Day 6: bearer token); the referral text is passed as workflow params and so retained by the Workflows service (synthetic data only; a real system would pass a reference instead).

## Fallback
If Python Workflows change or break, `run_until_approval` and `expire_if_waiting` can be called from a Worker plus a cron trigger that scans for old `AWAITING_APPROVAL` cases. No logic changes, only the thin layer.