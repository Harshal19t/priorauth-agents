# Packet, payer review and appeal rules (Day 5)

These rules are written before the code. The code and the evals must match them.

## Packet
1. A packet is built only after a human approved submission.
2. A packet is built by code from structured facts only. It never contains the raw clinical notes.
3. A packet shows every policy criterion with its status and evidence, and the policy decision.

## Simulated payer
4. The payer is a fake. It approves when the packet's policy decision is `likely_approve`.
5. Otherwise it denies and names the first criterion that was `not_met`, or else the first that was `unknown`.
6. A "strict" payer also denies an otherwise-approvable packet if physical therapy is not documented and there are no red flags. This models a payer that disagrees with our policy reading.

## Appeal
7. Approved by payer: no appeal is needed.
8. Denied, and the payer's objection names a criterion that our own records show as `met`: an appeal has grounds. The model drafts the letter.
9. Denied, and the objection names a criterion that is `not_met` or `unknown` (or one we do not know): there are no grounds. We do not appeal. A person gathers more information instead.
10. The code decides rules 7-9. The model never decides whether to appeal.
11. A drafted letter is checked by code before anyone sees it. It must:
    - cite the disputed criterion, and only criteria that are `met`;
    - contain no number that is not in the packet;
    - mention no treatment, red flag, or procedure that is not in the packet.
    A letter that fails a check is rejected (the step fails closed). Nobody gets an invented fact.
12. The payer's free-text reason is untrusted and is never sent to the model. The model gets structured facts and the denial code only. Nothing in the payer's wording can change what the letter says.
    A rejected letter gets one retry. The hint names only the offending number or vocabulary word. A second rejection fails the step.
13. A person always reviews an appeal letter before it is sent.
