# 001. Use a deterministic workflow, not an autonomous agent

Status: Accepted
Date: 2026-11-29

## Context

Prior authorization follows steps that are known in advance: intake,
coding, policy check, packet building, human approval. Decisions affect
whether a patient gets care, so they must be auditable and explainable.
The project is built by one developer in 14 days on a free tier, so tests
must run offline, cost nothing and give the same result every time.

## Decision

The system is a fixed pipeline orchestrated by a Cloudflare Workflow.
Models are used inside individual steps only to read free text (intake)
and suggest codes (coding). Code evaluates policy criteria and computes
the final decision. Each step has its own Pydantic-validated input and output.

The one exception is the Appeal step, where the right argument depends on
the denial reason. It may use a bounded loop (draft, check, revise) with
a maximum of 3 iterations.

## Alternatives considered

- A single autonomous agent with tools, deciding its own next step.
  Rejected: harder to test, variable cost and latency, and the decision
  path is not reproducible for audit.
- One large prompt that does everything. Rejected: no per-step evaluation,
  and one failure hides which part went wrong.

## Consequences

Easier: per-step evals, predictable cost, replayable audit trail, offline
tests with a rule-based stand-in for the model.

Harder: a new procedure needs new code and rules, not just a new prompt.
"Multi-agent" here means separate, testable steps, not agents talking
to each other.

Revisit if: the steps needed per case start to vary (for example, gathering
records from several systems), where an agent loop would earn its place.