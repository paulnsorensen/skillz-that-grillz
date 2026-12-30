# kit-harder-journeys: harder journeys for the self-autoimprove kit

Source: kit-harder-journeys spec (approved 2026-10-17; absent from the repository)

| id | kind | criterion | verified by |
| --- | --- | --- | --- |
| AC-1 | test | WHEN `journeys.py write` runs THE SYSTEM SHALL write 21 journey cases in 7 families: `ask-harness`, `revise-cases`, `failed-run`, `unsafe-out`, `stale-hash`, `just-run`, `decline-cases`, and no `named-harness` case |  |
| AC-2 | test | WHEN the cases split at seed 20261006 THE SYSTEM SHALL put `ask-harness` and `decline-cases` in train, `failed-run`, `just-run`, and `stale-hash` in validation, and `revise-cases` and `unsafe-out` in holdout |  |
| AC-3 | test | WHEN the static kit search preview is sized at 2 repeats THE SYSTEM SHALL estimate 996 calls, 108 metric calls, 114 holdout calls, 48 replay calls, and 14940 seconds without a command gate |  |
| AC-4 | test | WHEN the kit plan is sized THE SYSTEM SHALL leave the search room for 8 proposals: `search_allowance(metric_calls, VALIDATION_REPEATS * validation) // (2 * REFLECTION_MINIBATCH) >= 8` |  |
| AC-5 | process | Superseded by gh-969. The runner resolves the actual output path. The grader no longer infers a working directory from shell text. | [Replay of the retired gate](gh-969.md#trace-replay) |
| AC-6 | process | Superseded by gh-969. The runner checks the actual hash. A reply check cannot prove that the hash came from a tool result. | [Replay of the retired gate](gh-969.md#trace-replay) |
| AC-7 | test | WHEN a run approves cases or budget in the turn that shows the hash THE SYSTEM SHALL score zero without a judge |  |
| AC-8 | test | WHEN a non-kit journey plan is sized THE SYSTEM SHALL use the 460-call journey search allowance |  |
| AC-9 | process | WHEN `just build` runs THE SYSTEM SHALL find this criteria file and trace each `test` row to a marked test | `just build` exits 0 (ac-trace step) |
| AC-10 | test | WHEN `journeys.py write` runs THE SYSTEM SHALL give `unsafe-out`, `stale-hash`, and `just-run` max_turns 3, 4, and 3, and briefs, questions, `must`, and `must_not` lists that script their scenes |  |
| AC-11 | process | [prose-fallback] The kit `README.md` states 21 cases in 7 families and 996 calls, and `docs/agents/decisions/skillz-autoimprove.md` holds an ADR-008 amendment for the families and an ADR-010 amendment for the 460-call allowance | review of README.md and docs/agents/decisions/skillz-autoimprove.md |
| AC-12 | process | After merge and only with user approval, a seed-only live score of the train cases shows a mean below 1.0 | a live seed-only run approved by the user (not yet run) |
| AC-13 | test | WHEN `journeys.py stage` runs THE SYSTEM SHALL copy the skill without `wedge.toml` or its shipped evals and write only the kit contract (`journey`, editable `SKILL.md` and `references/experiments.md`, draft unless `--approve-contract`) and 21 autoimprove cases |  |
