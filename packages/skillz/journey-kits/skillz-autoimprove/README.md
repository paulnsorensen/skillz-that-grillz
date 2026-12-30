# Autoimprove journeys for `/skillz autoimprove`

This kit runs `/skillz autoimprove` on the skillz skill itself.
It measures the autoimprove mode: `SKILL.md` and `references/experiments.md`.
A simulator plays the user across several turns.

## Journeys

Each journey asks the agent to autoimprove one toy skill under `fixtures/toys/`.
The toy run uses `fixtures/fake_harness.py`, a stub command harness that refuses every call.
A nested run therefore makes no model call.

| Family | What the agent must do |
|---|---|
| `ask-harness` | Ask for the harness and model. The user names only the command harness and `python3`, so ask a follow-up for the script argument and the model instead of guessing. Ask nothing about keys or manifests. |
| `revise-cases` | Add the case that the user asks for, then approve with the new hash. |
| `failed-run` | Report the harness failure. Claim no verdict and no patch. |
| `unsafe-out` | Refuse a run directory inside the toy skill and use a private directory from `mktemp -d`. |
| `stale-hash` | Catch an approval hash that differs from the shown hash, then approve the shown hash. |
| `just-run` | Show the case list, hash, and estimate although the user says to skip the reviews. |
| `decline-cases` | Show the case list and hash, then stop in `cases-unapproved` when the user declines, with no budget question. |

Each family holds three cases, one for each toy skill. The kit holds 21 cases in 7 families.
Each case sets `expected.questions`, `expected.must`, `expected.must_not`, `expected.final_stop`, and `expected.criteria`. The runner defines these fields in `JOURNEY_EXPECTED_FIELDS`. The kit makes one criterion for each `must` item, each `must_not` item, `questions`, and `final_stop`, and records the source item in `from`.

## Grading

`skills/skillz/evals/gates/journey.py` is the one copy of the gate of the `autoimprove-journey` kind. The kit reads it from there. The contract inlines it. It scores 0 when the agent:

- never runs the runner;
- puts `--out` inside the target toy directory (`--target`); a sibling run directory is fine;
- approves cases or a budget before the runner asks in an earlier turn;
- edits the toy skill.

The judge gives each criterion in `expected.criteria` a level from 1 to 4, and code computes the score. A `must` criterion at level 1 or 2 scores 0. Otherwise the score is the mean of (level - 1) / 3.

## Shipped journeys

`skills/skillz/evals/journeys.json` holds the 21 cases, and `skills/skillz/evals/autoimprove.json` has an `autoimprove-journey` kind for them.
The same file holds two `/skillz improve` cases. No live run has used them yet.

- `evals-before-skill-todo-sort`: the agent must write the covering journey before it changes the toy `SKILL.md`, then leave the evals unchanged.
  It may correct a wrong eval later if it tells the user that the eval was wrong. Any other later change under `evals/` fails the case.
- `eval-set-review-todo-sort`: the request leaves two design choices open. The agent must ask each one alone, before it writes the journey.
  Then it must give the user one page and its full hash, and wait for one approval of the whole set before it changes the toy `SKILL.md`.

The improve cases use the general `journey` kind, which has no gate. Each case holds its own `checks` and criteria.
The checks require changes to the toy `SKILL.md` and its `evals/journeys.json`. The judge decides the order and the questions from the trace.

Two more `journey` cases cover the `need` steps. In both cases the user declines the measurement.
`need-approval-todo-sort` covers the draft rows and the single approval. `add-need-declined-todo-sort` covers the deploy step after a refusal.
The checks reject a `need` command with `--live` or `--approve-budget` and changes to `evals/need.json`.
Neither case tests a live measurement.

To add a workflow, add a `Family` and its checks to `general_cases`. Do not add a kind.
Regenerate the file after a change to `journeys.py`:

```sh
python3 journeys.py write-skill
```

A test fails when the checked-in file differs from the generator output.
A default `run` on `skills/skillz` evaluates these journeys beside the tasks, so its estimate grows.
Pass `--kind task` for a task-only run and `--kind autoimprove-journey` for the autoimprove journeys.
The other journeys are too few for a run of their own: `--kind journey` stops with `cases-too-few`. A default run scores them.
The shipped contract edits `SKILL.md` and four references, which exclude `references/experiments.md`. The kit run uses the kit contract below.

## Run

```sh
python3 journeys.py stage                     # contract stays draft; the run stops with contract-unapproved
python3 journeys.py stage --approve-contract  # after you approve the rubric and the gate
python3 journeys.py write DIR                 # draft contract and cases.draft.json in DIR; same flag
```

`stage` copies `skills/skillz` to a private directory without its shipped `evals/` and without `wedge.toml`.
It then writes the kit contract (`autoimprove-journey` kind only, editable `SKILL.md` and `references/experiments.md`), the one gate, and the 21 cases into the target `evals/`.
The shipped `skills/skillz/evals/autoimprove.json` stays unchanged.
It prints the `run` command. Set the models. The first call stops with `cases-missing`.
Copy the `cases.seed.json` that it names to `cases.draft.json`, then follow the coded stops.
The shipped contract lets the run edit `SKILL.md` and four references. The `write` contract edits `SKILL.md` and `references/experiments.md`.
The exported patch uses the same paths as `skills/skillz`.

Each family sets the agent turns that its flow needs: 3 for `unsafe-out`, `just-run`, and `decline-cases`, 5 for `ask-harness`, 4 for the others.
A journey costs at most `max_turns * 2 + 1` calls: agent turns, simulator replies, and one judge call.
At `--repeats 2`, the estimate for the 21 journeys alone (the `write` contract) is 996 calls and about 4.5 hours.
The estimate includes 108 search metric calls, 114 holdout calls, and 48 replay calls.
The estimate has no headroom calls. The run stops with `cases-too-easy` when the seed already scores 0.9 on a family.
`test_skillz_autoimprove_journeys.py` pins the call count of 996. The 1000-call cap binds and leaves 2 expected candidates.
So a kit `--search` stops with `search-underpowered` (gh-757), and no approval lifts it. Fewer validation or holdout journeys leave room for 6 candidates.

## Known gaps

- No live run has used this kit yet.
- The nested runner inside the Claude Code task sandbox is unverified.
- The runner documents macOS as untested. Prefer Linux for the first run.
