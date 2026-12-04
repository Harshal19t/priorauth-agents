# Policy rules (synthetic, simplified)

These rules are written in our own words for a teaching project with a
simulated payer. They are NOT a real insurer's policy and must never be
used for real coverage decisions. Thresholds are inspired by common public
imaging guidelines; check them before claiming clinical accuracy.

## Criteria

| Service | CPT | Criterion id | Met when | Not met when | Unknown when |
|---|---|---|---|---|---|
| Lumbar MRI | 72148 | `duration` | symptoms last 6 weeks or more | fewer than 6 weeks | duration not stated (null) |
| Lumbar MRI | 72148 | `conservative_treatment` | at least one prior treatment documented | none documented | never |
| Knee MRI | 73721 | `duration` | symptoms last 4 weeks or more | fewer than 4 weeks | duration not stated (null) |
| Knee MRI | 73721 | `conservative_treatment` | at least one prior treatment documented | none documented | never |
| Knee MRI | 73721 | `xray_first` | a completed x-ray is documented | no completed x-ray (ordered or pending does not count) | never |

Prior treatments we recognise: physical therapy, NSAIDs, chiropractic care,
steroid injection.

## Decision (computed by code, never by the model)

1. Any red flag present -> `likely_approve` (urgent: skip the other criteria).
2. Otherwise, any criterion `not_met` -> `likely_deny`.
3. Otherwise, any criterion `unknown` -> `needs_more_info`.
4. Otherwise -> `likely_approve`.

## Design choices (explain these in interviews)

- Duration is the only criterion that can be `unknown`, because the schema
  keeps "not stated" (null) separate from a real number. Lists that are empty
  mean "nothing documented", which counts as not met.
- A deny comes before needs_more_info: if one thing is clearly failed, asking
  for more information on another does not change the outcome.
- Red flags are checked first and they only ever move a case toward approval.
- Any CPT code with no rules here is out of scope and must fail closed.