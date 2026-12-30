# skillz-case-kinds: one general journey kind, with the rules on each case

Source: skillz-case-kinds spec (approved 2026-12-29; absent from the repository); the ADR-026 amendment in `docs/agents/decisions/skillz-autoimprove.md`

| id | kind | criterion | verified by |
| --- | --- | --- | --- |
| AC-1 | test | WHEN the shipped contract loads THE SYSTEM SHALL list only `task` and `journey`, with no gate or kind check on `journey` |  |
| AC-2 | test | WHEN the generator runs THE SYSTEM SHALL reproduce `journeys.json` with checks on all 25 cases |  |
| AC-3 | test | WHEN an improve conversation leaves the toy `SKILL.md` or its `evals/journeys.json` unchanged, or changes only another toy, THE SYSTEM SHALL score 0 and call no judge; WHEN it changes both THE SYSTEM SHALL pass its checks |  |
| AC-4 | process | Superseded by gh-969. Compare the old gate with the case checks and explain each change. | [Replay of the retired gate](gh-969.md#trace-replay) |
| AC-5 | test | WHEN a default `run` starts on a staged copy of `skills/skillz` THE SYSTEM SHALL score each shipped task and journey and stop with `cases-unapproved` |  |
| AC-6 | process | WHEN the change is complete THE SYSTEM SHALL have no diff below `packages/skillz/src` | `git diff --stat origin/main -- packages/skillz/src` prints nothing |
| AC-7 | process | [prose-fallback] `eval-formats.md` says that a new workflow uses `journey` with checks and criteria on the case, and that a new kind needs a hard rule that no check can express | review of `eval-formats.md`, the kit README, and ADR-026 |
