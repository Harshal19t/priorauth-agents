# 002. Validate every model output and fail closed

Status: Accepted
Date: 2026-11-29

## Context

Model output is text that looks like data. It can be malformed, missing
fields, contain extra fields, or hold plausible but impossible values
(a negative duration, a made-up code format). Downstream steps and the
final packet are used to make decisions about patient care, so a bad
value that slips through is worse than a step that fails visibly.

Python type hints are not enforced at runtime and do not protect against
any of this.

## Decision

Every model response is validated with a Pydantic model using
`model_validate` before any other code touches it. Models forbid unknown
fields (`extra="forbid"`), with bounds on numbers, string lengths and
array sizes. Code formats (for example CPT and ICD-10)
are checked by pattern, then against a lookup table.

If validation fails, the step retries once. If it fails again, the step is
marked failed and the case moves to a human-review state. Invalid data is
never passed on, repaired silently, or guessed. The offline rule-based
model goes through the same validation as a real model.

## Alternatives considered

- Trust `json.loads` and type hints. Rejected: hints are not enforced at
  runtime, so bad data would pass unnoticed.
- Rely on the provider's JSON mode alone. Rejected: it improves syntax but
  does not check ranges, enums or our own business rules, and it varies
  by model.
- Retry until valid. Rejected: unbounded cost and latency, and it can hide
  a prompt that is simply wrong.
- Repair bad output automatically (for example, guess a missing field).
  Rejected: it manufactures clinical facts the note never stated.

## Consequences

Easier: bad output is caught at the step that produced it, failures are
visible in the audit log, and one set of schemas serves tests, evals and
production.

Harder: schemas must be kept in step with prompts, and a strict schema will
reject some outputs a human might accept. The failure rate becomes a metric
to watch.

Revisit if: the validation failure rate is high enough to hurt throughput.
Then tighten prompts or add structured-output features before loosening
the schemas.