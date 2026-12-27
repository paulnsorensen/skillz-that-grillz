# No-skill control proof run

A prototype ran the `de-slop` skill against a no-skill control on the real skillz Claude transport on 2026-12-27.
It ran 24 trials in 42 model calls for 4.27 USD at API prices, with no error and no skipped trial.
The result supports the design in [skillz no-skill control decisions](../../decisions/skillz-no-skill-control.md).

- The control arm listed zero skills in 12 of 12 trials. The skill arm loaded the skill in 12 of 12 trials.
- Opus 5.6 is at the ceiling in both arms. The finding is "the cases are too easy", not "no effect".
- Sonnet 5.6 differs in opposite directions in the two families. One case per family gives no interval.
- The skill arm cost 25% more dollars on Opus and 49% more on Sonnet.

## Method

- **Skill:** `de-slop` from paulnsorensen/dotfiles at `260746c8`, 62,742 characters, candidate identity `d8b415b944aa`.
- **Tasks:** the two tasks of the hand-written audit script, copied to `tasks.json`. `tests`: make a weak test file kill 19 mutants of `pricing.py`. `cleanup`: fix 12 checklist items in `orders.py` and keep its tests green.
- **Graders:** `gates/tests.py` and `gates/cleanup.py`, as `command` graders of one contract. Each prints the passed fraction as the score.
- **Skill arm:** `Harness.evaluate(candidate, case)`, the path of every baseline trial.
- **Control arm:** `ClaudeCode.invoke(prompt, None, case)` on the same transport, then the same grader in the same sandbox. The prompt is the trial prompt without the invocation line, the load steps, and the load marker.
- **Harness:** Claude Code 2.1.358 on Linux, bwrap sandbox, subscription login, tools `Bash,Read,Skill,Edit,Write` in both arms, default effort.
- **Order:** the trials of one model run in a seeded random order, two at a time.

## Results

| Model | Task | Arm | Trials | Passed items | Mean USD | Mean task tokens | Mean turns |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Opus 5.6 | cleanup | control | 2 | 24/24 | 0.118 | 11,802 | 6 |
| Opus 5.6 | cleanup | skill | 2 | 24/24 | 0.165 | 17,288 | 9 |
| Opus 5.6 | tests | control | 2 | 38/38 | 0.194 | 17,999 | 5 |
| Opus 5.6 | tests | skill | 2 | 38/38 | 0.226 | 22,321 | 8.5 |
| Sonnet 5.6 | cleanup | control | 4 | 44/48 | 0.068 | 13,046 | 5.5 |
| Sonnet 5.6 | cleanup | skill | 4 | 48/48 | 0.108 | 21,398 | 12.5 |
| Sonnet 5.6 | tests | control | 4 | 76/76 | 0.087 | 16,394 | 4 |
| Sonnet 5.6 | tests | skill | 4 | 69/76 | 0.124 | 22,022 | 13 |

Task tokens are uncached input plus output. Each Sonnet control trial missed the same cleanup item, `swallow-total`.
The hand-run of the same day has the same direction: Sonnet 74/76 plain against 70/76 with the skill on `tests`.

| Model | Arm | USD | Task tokens | Skills listed | `Skill` tool calls | Tool inputs with a `skills/` path | Observed model equals requested |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Opus 5.6 | control | 0.624 | 59,602 | none | 0 | 0 | 4/4 |
| Opus 5.6 | skill | 0.783 | 79,218 | `de-slop` | 0 | 3 to 4 per trial | 4/4 |
| Sonnet 5.6 | control | 0.621 | 117,757 | none | 0 | 0 | 8/8 |
| Sonnet 5.6 | skill | 0.926 | 173,682 | `de-slop` | 0 | 4 to 5 per trial | 8/8 |

The skill arm makes no `Skill` tool call, because the runner loads a skill with `cat`.

## Controls

- **Absence:** the init event of each control call lists no skill, and no control trace has a `Skill` call or a `skills/` path.
- **Presence:** each skill trial has `loaded: true` (the marker matches and the `cat SKILL.md` command ran).
- **Sensitivity:** the unchanged task files score 0 of 19 and 0 of 12 in the real grading sandbox. This check makes no model call.
- **Host skills:** the inventory turned off no host skill; the isolated configuration directory listed none.

## Cost

| Part | Calls | USD |
| --- | --- | --- |
| Trials | 24 | 2.955 |
| Preflight, three runs | 18 | 1.317 |
| Total | 42 | 4.272 |

The budget stated before the run was 8.50 USD. Preflight was 31% of the spend.

## Limits

- One case per family. No interval is possible, so the Sonnet differences are raw counts.
- Claude on Linux only. No Codex call, no journey, no judged kind.
- The prototype reads private modules of `skillz_experiments` and replaces `_transport.parse_events` to read the raw events. It is evidence, not a supported entry point.

## Files

- `noskill_proof.py`: the prototype. `selftest` is free; `run` spends model calls.
- `summarize.py`: prints both tables from `trials.jsonl`. It makes no model call.
- `tasks.json`, `gates/`: the tasks and the two graders.
- `trials.jsonl`: one row per trial.

Run the summary with `python3 -I docs/agents/evidence/no-skill-control/summarize.py`.
Run the free self-test with `uv run --project packages/skillz python docs/agents/evidence/no-skill-control/noskill_proof.py selftest --skill <de-slop copy> --tasks docs/agents/evidence/no-skill-control/tasks.json --work <scratch directory>`.
