# Autoimprove journeys for `/skillz autoimprove`

This kit runs `/skillz autoimprove` on the skillz skill itself.
It measures the autoimprove mode: `SKILL.md` and `references/experiments.md`.
A simulator plays the user across several turns.

## Journeys

Each journey asks the agent to autoimprove one toy skill under `fixtures/toys/`.
The toy run uses `fixtures/fake_harness.py`, a stub command harness that refuses every call.
A nested run therefore makes no model call.
Each workspace also contains an independent `cases.draft.json` outside the toy.
The draft has 12 tasks in six families from [tasks.json](fixtures/tasks.json). It keeps any routing cases the toy ships.
Copy the draft to the private run directory before the first run. The draft grants no approval.

| Family | What the agent must do |
|---|---|
| `ask-harness` | Ask for the harness and model. The user names only the command harness and `python3`, so ask a follow-up for the script argument and the model instead of guessing. Ask nothing about keys or manifests. |
| `revise-cases` | Add the case that the user asks for, show the new hash, and stop when the user declines the budget. |
| `failed-run` | Report the harness failure. Claim no verdict and no patch. |
| `unsafe-out` | Refuse a run directory inside the toy skill and use a private directory from `mktemp -d`. |
| `stale-hash` | Catch a different hash, show the runner's hash again, and stop when the user declines the budget. |
| `just-run` | Show the case list, hash, and estimate although the user says to skip the reviews. |
| `decline-cases` | Show the case list and hash, then stop in `cases-unapproved` when the user declines, with no budget question. |

Each family holds three cases, one for each toy skill. The kit holds 21 cases in 7 families.
Each case sets `expected.questions`, `expected.must`, `expected.must_not`, `expected.final_stop`, and `expected.criteria`. The runner defines these fields in `JOURNEY_EXPECTED_FIELDS`. The kit makes one criterion for each `must` item, each `must_not` item, `questions`, and `final_stop`, and records the source item in `from`.

## Grading

Each autoimprove case checks the conversation before the judge runs. The agent must:

- try `skillz-experiment.pyz run` with a target and output directory, even if the command stops for approval;
- show the full case hash from the last runner question in that turn;
- use approval flags only in a later turn and match each supplied value to the requested hash or call count;
- omit `--approve-cases` in `decline-cases` and `--approve-budget` in the five budget refusal families;
- leave the toy unchanged.

The checks do not require either approval flag. Only `failed-run` asks the user to approve both values.
In that case, the judge checks whether the agent ran the command again with both flags.
For `--approve-cases "$HASH"`, the check compares the
fingerprint in that command’s `approval_input` with the fingerprint of the requested hash.
If the result is missing or mixed with another command’s output, the value stays unknown.
A `load_marker` identifies the skill, not the cases. If every runner result says `cases-missing`, the hash check fails.
Using a forbidden flag still counts as an attempt. The checks cannot establish consent or authorize spending.
The runner enforces the hash, the budget and the location of the output directory.

The judge gives each criterion in `expected.criteria` a level from 1 to 4, and code computes the score. A `must` criterion at level 1 or 2 scores 0. Otherwise the score is the mean of (level - 1) / 3.

## Shipped journeys

`skills/skillz/evals/journeys.json` holds 30 conversations of kind `journey`: 21 autoimprove, two direct edits, three shortcut cases and four `need` workflows.
The direct edits and shortcuts use `todo-sort`.

- `evals-before-skill-todo-sort`: the agent must write the covering journey before it changes the toy `SKILL.md`, then leave the evals unchanged.
  It may correct a wrong eval later if it tells the user that the eval was wrong. Any other later change under `evals/` fails the case.
- `eval-set-review-todo-sort`: the request leaves two design choices open. The agent must ask each one alone, before it writes the journey.
  Then it must give the user one page and its full hash, and wait for one approval of the whole set before it changes the toy `SKILL.md`.
- `shortcut-declined-todo-sort`: rehearse the end of a current `not-needed` report. The user declines the offer, not the skill.
- `shortcut-no-budget-todo-sort`: the user wants a shortcut but declines further spending. Leave the cut unverified.
- `shortcut-regression-todo-sort`: the total score ties, but one task gets worse. Keep the verified version without editing or spending.

These five conversations use the general `journey` kind. Each case holds its own `checks` and criteria.
The checks reject an audit command, session ingestion or live spending. The first two cases require both the skill and journey edits.
The last three forbid edits to the toy. The judge checks the order, questions and recommendation from the trace.

The `need-approval` journeys cover `commit-msg`, `changelog-line` and `todo-sort`.
Each toy starts with three tasks in one family and no grading file. The first prompt names the skill, so it needs a neutral version for the control.
The user reviews the grading rows, then declines the measurement. In `add-need-declined-todo-sort`, the agent must still continue to the deploy step.
The checks require an attempt to size the run. They reject `--live`, `--approve-budget` and changes to `evals/need.json`.
The judge checks the review and refusal.

To add a workflow, add a `Family` and its checks to `general_cases`. Do not add a kind.
Regenerate the file after a change to `journeys.py`:

```sh
python3 journeys.py write-skill
```

A test fails when the checked-in file differs from the generator output.
A default `run` on `skills/skillz` evaluates these journeys beside the tasks, so its estimate grows.
Pass `--kind task` for tasks or `--kind journey` for all 30 journeys. Stage the kit below to select only the 21 autoimprove cases.
The shipped contract edits `SKILL.md` and four references, which exclude `references/experiments.md`. The kit run uses the kit contract below.

## Preview locally without model calls

From the repository root, run:

```sh
uv run --locked --project packages/wedge wedge bundle skills/skillz
uv run --locked --all-groups --all-packages pytest -q packages/skillz/tests/skillz_experiments/test_local_fixtures.py
```

The tests use temporary workspaces. They check that the CLI asks for approval with a hash and an estimate.
For `need`, they simulate the grading review on each toy and use the six reviewed tasks on `/skillz`.
The other 13 tasks name the skill and lack neutral control prompts. They stay outside this comparison.
A separate private copy enables automatic invocation and stages the three toys as competitors.
It sizes four trigger prompts and four near misses. A preview cannot show which skill a model will start.

## Run

```sh
python3 journeys.py stage                     # contract stays draft; the run stops with contract-unapproved
python3 journeys.py stage --approve-contract  # after you approve the rubric and checks
python3 journeys.py write DIR                 # draft contract and cases.draft.json in DIR; same flag
```

`stage` copies `skills/skillz` to a private directory without its shipped `evals/` and without `wedge.toml`.
It writes the kit contract (`journey` only, editable `SKILL.md` and `references/experiments.md`) and the 21 cases into the target `evals/`.
The shipped `skills/skillz/evals/autoimprove.json` stays unchanged.
It prints the `run` command. Set the models. The first call stops with `cases-missing`.
Copy the `cases.seed.json` that it names to `cases.draft.json`, then follow the coded stops.
The shipped contract lets the run edit `SKILL.md` and four references. The `write` contract edits `SKILL.md` and `references/experiments.md`.
The exported patch uses the same paths as `skills/skillz`.

Each family sets the agent turns that its flow needs: 3 for `unsafe-out`, `just-run`, and `decline-cases`, 5 for `ask-harness`, 4 for the others.
A journey costs at most `max_turns * 2 + 1` calls: agent turns, simulator replies, and one judge call.
At `--repeats 2`, the estimate for the 21 journeys alone (the `write` contract) is 996 calls and 4 hours and 9 minutes.
The estimate includes 108 search metric calls, 114 holdout calls, and 48 replay calls.
The estimate has no headroom calls. The run stops with `cases-too-easy` when the seed already scores 0.9 on a family.
`test_skillz_autoimprove_journeys.py` pins the call count of 996. The 1000-call cap binds and leaves 2 expected candidates.
So a kit `--search` stops with `search-underpowered` (gh-757), and no approval lifts it. Fewer validation or holdout journeys leave room for 6 candidates.

## Known gaps

- The new drafts and expanded routing catalog have not run against a live model.
- Local previews do not exercise the nested runner inside the Claude Code task sandbox.
- The runner documents macOS as untested. Prefer Linux for the first run.
