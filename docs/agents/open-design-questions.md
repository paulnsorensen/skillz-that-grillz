# Open design questions

This page separates open design questions from policy the owner has settled. A settled policy does not mean the runner enforces it.

## Open

- #747: What should the runner do when the family split leaves no headroom in training and validation?

## Settled policy

[ADR-060](decisions/skillz-autoimprove.md#adr-060-separate-journey-conformance-from-improvement--status-accepted-item-6-superseded-by-adr-062) records the decisions below. A separate implementation or guide change does not reopen them.

- #822 and #817: Regression does not start search. Improvement requires an explicit request, and only a failure with an unresolved fix may enter search. A frozen edit needs independent confirmation.
- #749 is closed. Keep multi-turn support in core. Remaining work is #874 (saved-run comparison) and #875 (cheaper search). Ask only for the call count when the case files are committed and the contract is approved. Prefer a check that code can run when it can score the same behavior as a judge.
- #860: Keep `/skillz` user-only. The decision is to provide a separate implicitly loadable skill for audit and test only; that skill is not implemented here.
- #810: Pilot declared-target nomination for confirmation only. The final promotion rule does not change.
- #809: Keep the saturation stop and name passing and failing families in the report. The reporting change is separate.
- #811: Required criterion IDs declare the decision. Validation-only coverage is a gap, and the plan refuses a nomination without coverage. Keep the split unchanged.

The measured facts behind each question are in the issue of the same number.
