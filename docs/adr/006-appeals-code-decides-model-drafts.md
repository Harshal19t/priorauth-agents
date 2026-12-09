# ADR 006: Code decides whether to appeal; the model only drafts, and code checks the draft

Status: accepted (Day 5)

## Context
After a human approves submission, a packet goes to the payer. If the payer denies, an appeal letter may help, but a wrong appeal wastes a reviewer's time, and a letter with invented facts in a medical-insurance setting is harmful.

## Decision
- The packet is built by code from validated structured facts. It never contains raw clinical notes, and no model is involved.
- Whether to appeal is decided by code (docs/appeal-rules.md, rules 7-10): appeal only if the payer disputes a criterion that our own records show as met. Otherwise a person gathers more information.
- The model drafts the letter only. Its input is structured facts plus the payer's length-capped free text, which the prompt marks as data.
- Every draft is checked by code before anyone sees it: it must cite the disputed criterion, cite only met criteria, contain no number absent from the packet, and mention no treatment, red flag or procedure absent from the packet. A failed check fails closed (StepError); a person writes the appeal.
- The payer is simulated, with a "strict" mode that disagrees with our policy so that appeals actually occur.
- Evals come first: evals/golden_appeal.json (7 cases). CI requires 100% offline, as for the intake evals. Tests-of-the-tests prove a model that invents facts or cites the wrong criterion fails.

## Consequences
- Good: the riskiest model output (free text) is bounded by deterministic checks, and the decision to appeal is explainable.
- Limits: the check is keyword- and number-based. It stops the failures we listed, not every possible invention (for example an invented date written in words). A real model will be measured against the same cases on Day 7, and we add cases for whatever it gets wrong.
- A person always reviews an appeal before it is sent (rule 13); sending is not built yet.

## Wiring (Day 5, part 2)
- After a person approves submission the case is `APPROVED`, which is no longer the end. The Workflow runs one more step, `payer-and-appeal`, calling `run_post_approval`.
- New states: `PAYER_APPROVED` (finished), `PAYER_DENIED` (transient), `APPEAL_DRAFTED` (a checked letter waits for a person; sending is not built), `DENIED_NO_APPEAL` (a person gathers information). Failure from any unfinished state still leads to `FAILED`. No migration was needed: the state column is plain text.
- The packet and the payer's answer are saved in the case, so a crash between "payer denied" and "appeal drafted" resumes from the saved denial and never asks the payer again.
- `strict_payer` on `POST /cases` configures the simulated payer only, so the appeal path can be exercised end to end. A real payer integration would remove it.
- Known gap: `GET /cases/{id}` returns the drafted letter. It is synthetic data, and the endpoints get authentication on Day 6.
