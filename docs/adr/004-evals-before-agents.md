# ADR 004: Write the evals before the agents

- Status: Accepted
- Date: 2026-12-04

## Context

Language-model features fail quietly. A change that fixes one referral can
break three others, and nobody notices without a fixed set of cases to check.
We also want a free, repeatable way to test the pipeline in CI without calling
a paid model.

## Decision

1. Write `docs/policy-rules.md` and 12 golden cases (`evals/golden.json`)
   before writing the Policy step. Each case fixes the expected extracted
   facts, codes and final decision, and several are traps (a pain score that
   looks like a duration, a denied red flag, an x-ray that is only ordered,
   instructions hidden in a note).
2. Score three levels separately: component checks (intake and coding),
   and the outcome (the final decision). Trajectory checks join when the
   Appeal loop exists.
3. Use a rule-based `OfflineLlm` as a deterministic stand-in model. The
   offline pass rate must stay at 100% and is enforced by a test, so CI
   blocks any regression.
4. Save every run to `evals/results/` so later runs against a real model can
   be compared with the offline baseline.

## Consequences

- Good: rule and code changes are checked in seconds, for free, in CI.
- Good: the evals themselves are tested: a deliberately buggy model must make
  specific cases fail (see `test_evals.py`).
- Limit: 12 cases is a small set. A pass is evidence, not proof.
- Limit: `OfflineLlm` was written while looking at these cases, so 100%
  offline shows the plumbing and rules are correct, not that a real model is
  good. The real-model score (Day 7) is the meaningful one, and it should be
  lower.
- Cost: every new service or rule needs new cases before it ships.

## Alternatives considered

- Write the agents first and add tests afterwards: rejected, because cases
  written after the code tend to describe what the code already does.
- Use a real model for every test run: rejected for cost, speed and
  non-repeatable results.
- Use another model to grade answers: deferred. It is useful for free-text
  output later, but our outputs are structured, so exact checks are better.