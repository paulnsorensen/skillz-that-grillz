# Autoimprove run steps

Follow these steps for approvals, execution, and reports. They replace the older run procedure.
The user needs no contract or case manifest.

## Measure the baseline

Ask for the harness and model only when the user did not name them. Do not ask for keys or tokens.
Use the installed archive. Put the run directory outside the target and keep it private.
Set `HARNESS` once to the flags of the selected harness. Pass `"${HARNESS[@]}"` on every run call.

- A built-in adapter: `HARNESS=(--harness claude)` or `HARNESS=(--harness codex)`.
- A role file: `HARNESS=(--harness-config /absolute/path/to/harness.json)`.
- Your own command: `HARNESS=(--harness command --command /absolute/path/to/wrapper)`.

Only the `claude` adapter takes `--effort`, `--sandbox-read`, and `--sandbox-seconds`. Add them to `HARNESS`.
A role file sets them per role instead. The adapter capability table in the harness reference lists what each adapter runs.

```bash
SKILLZ=/absolute/path/to/installed/skillz
TARGET=/absolute/path/to/target-skill
MODEL=your-selected-model
HARNESS=(--harness claude)  # Replace with the flags of the selected harness.
OUT=$(mktemp -d)
python3 "$SKILLZ/scripts/skillz-experiment.pyz" run --target "$TARGET" --out "$OUT" --model "$MODEL" "${HARNESS[@]}" --live
```

On `cases-missing`, follow **Draft the cases** in the experiments reference, including the independent capability cases before the first baseline.
Write the draft at the path in the stop. Rerun the command.
On `cases-unapproved`, review the offline `plan` warnings. Run `plan` only with trusted local checks.
If setup cannot create the starting state under the chosen harness, fix the case and plan again.
Show the case question, full `case_hash`, and baseline estimate in calls and seconds.
Ask one question to approve those cases and that budget together. Wait for the user's answer.
Set `CASE_HASH` to the approved hash and `BASELINE_CALLS` to the approved call count.

```bash
python3 "$SKILLZ/scripts/skillz-experiment.pyz" run --target "$TARGET" --out "$OUT" --model "$MODEL" "${HARNESS[@]}" --live \
  --approve-cases "$CASE_HASH" --approve-budget "$BASELINE_CALLS"
```

If only the hash is approved, `budget-unapproved` shows the same baseline estimate. Do not spend until the user approves it.
The baseline scores the seed twice on each scored train, validation, and holdout case.
The default run prints the baseline summary, writes `$OUT/report.json`, and exits 0.
It runs no search, reflection, holdout gate, or replay. Do not run `export` for a baseline-only run.
Rerunning the default command on a finished baseline prints the saved summary without model calls.
Use `/skillz test` to check a draft edit against `$OUT/development.json` without another measurement.

Report the family means for all three splits, the two scores for each case, and the reasons for unmet criteria.
Show saturated families, `criteria_flags`, `zero_cases`, and calls, seconds, and tokens by role.
Claim no improvement. The report exposes scored cases to its human reader. The automated proposer does not see holdout cases, scores, or reasons.

## Search only on request

Before recommending search, review a complete example and a close failure for each required decision.
If a rule is known but missing from the skill, fix the instruction first. Do not pay for search to rediscover it.
A passing local proof checks the grader, not the agent.
Keep the same run directory and configuration. Use `--search` when the user requests a candidate patch.
Each `--search` call takes an objective. `--objective quality` is the default when the contract sets no `min_token_saving`, and it needs a strict gain.
`--objective tokens` also accepts a tie that saves at least `min_token_saving` of the task tokens. It needs `min_token_saving` in the contract statistics.
Give the same `--objective` on each `--search` call until the search budget approval. Only that approval records it.
After the approval, a resume keeps the recorded objective. A different `--objective` stops the resume.

```bash
python3 "$SKILLZ/scripts/skillz-experiment.pyz" run --target "$TARGET" --out "$OUT" --model "$MODEL" "${HARNESS[@]}" --live --search
```

Each `--search` call applies three checks in this order before it spends a search call.

1. On `cases-too-easy`, report the saved baseline. Do not run `export` or claim improvement.
   The token objective skips this check.
   Draft harder cases in a new run directory only when the user asks to optimize. To fix a failing criterion, edit the skill.
2. On `search-underpowered`, the plan buys fewer than 6 candidates. Show `expected_candidates` and each `search_warnings` entry.
   When `smallest_approval` holds a number, ask the user to approve that budget. Else report `next`: lower `--repeats`, or draft fewer validation and holdout cases in a new run directory.
3. On `budget-unapproved`, show the search estimate and any reflection warnings. Include `estimate.reflection.seconds` when it is present.
   Show `estimate.expected_candidates` and the gate `estimate.reserve`. Show `objective_warning` and each `search_warnings` entry when present.
   Do not add the reflection time to the total estimate. Ask separately for search budget approval.

`search_warnings` lists the conditions that make a search weak. No warning stops the run, and none makes a model call.

- Editable share, token objective only: the editable text is too small to reach `min_token_saving`.
  The warning names the editable tokens (characters / 4), the mean seed task tokens, the ceiling, and `min_token_saving`.
  The saving must come from fewer task steps, not from shorter text.
- Saturated families, token objective only: the headroom verdict is `too-easy`. The warning names each family at or above the ceiling, its split, and its seed mean.
- Case count: the search has fewer than 30 eligible train and validation cases. The GEPA FAQ says "Aim for 30-300 examples".
  To search on more cases, draft them in a new run directory.

Set `SEARCH_CALLS` to the approved search call count.

```bash
python3 "$SKILLZ/scripts/skillz-experiment.pyz" run --target "$TARGET" --out "$OUT" --model "$MODEL" "${HARNESS[@]}" --live --search \
  --approve-budget "$SEARCH_CALLS"
```

You can pass `--search` on a new run. It still asks for the baseline approval first.
The call that measures the baseline cannot also approve search, regardless of the amount.
Only the separate search approval starts the search, gate, and replay.
Run `export` only after phase `complete`. Report the `runner`, `export`, and `improvement` claims with their status and evidence.
Apply a winner only when `claims.apply` is true and the user approves it.

### Optional training signal for journeys

For a quality search, you can request `--search --objective journey-progress` instead.
Pass it from the first draft check through search approval. The runner can then reject an unsuitable split before pricing the baseline.
A scored training journey must have a criterion with `must: true`. A `from: "must:0"` reference alone does not make it required.
It reads the same judgments. It needs no extra grading call, but advancing another candidate costs validation runs.

A required level of 1 or 2 still gives the case zero. Training feedback also shows the required levels and their mean after scaling each as (level − 1) / 3.
If every case score ties, a higher mean on a zero can advance a candidate to validation.
No required level may fall anywhere in the batch. Every case in that tie must be a fully judged journey.
Optional improvements alone do not break ties. Otherwise the usual higher training total wins.
By itself this option does not change validation, winner selection or the final gate.

## Experimental nomination for confirmation

Normally skillz requires the mean validation gain to exceed twice its standard error.
This is a skillz comparison of paired case means, not a separate margin on every case or a GEPA requirement.
For an experiment, name a single required criterion with `--search --nominate-on ID`.
Use the same ID for the same behavior across different scenarios, not for unrelated checks.
Pass the option from the draft check through search approval. Use full validation and `quality` or `journey-progress`.
For offline recalculation with `/skillz test`, ask for permission to retain private judge inputs before adding `--record-evidence` to baseline measurement.

- The target must occur in training and at least two validation families. Every validation case must be a journey with required criteria.
- Before search, the baseline must miss the target on both attempts of a case in each of at least two families.
- A repair must fully conform on both attempts of those cases in at least two families. Sibling cases do not count twice.
  Every validation case must keep its ordered strict scores, required grades and number of conforming trials or improve them.
  A missing judgment, a failed command or an unresolved structured handoff cannot justify nomination.
- The comparison records both the normal verdict and the experimental decision against the unchanged baseline.
  Among eligible candidates, the highest strict validation mean wins. An exact tie keeps the earlier candidate.
  This nominates one edit for the usual independent holdout and replay. It does not change release thresholds.

## Improve in two passes

An improvement has two passes in this order. Each pass has its own baseline, approvals, and budget.

1. Run a quality search as above, with `--objective quality`.
2. When the contract sets `min_token_saving`, run a token search on the result of the first pass.
   Apply the `candidate.patch` that `export` writes for the first pass. Then use a new run directory.

```bash
OUT_TOKENS=$(mktemp -d)
python3 "$SKILLZ/scripts/skillz-experiment.pyz" run --target "$TARGET" --out "$OUT_TOKENS" --model "$MODEL" "${HARNESS[@]}" --live \
  --search --objective tokens
```

Do not pass `--edit prose` to the token pass. It permits Markdown edits only.
When the first pass writes no patch, for example it stops with `cases-too-easy`, start the token pass from the unchanged target in a new run directory.
The token objective skips `cases-too-easy`. Keep the `claims.apply` and user-approval checks for any patch that exists.
Check `preview.edit.resolved` and `preview.editable_files` in the plan. Even `prose+cli` can expose only a package marker.
Before spending, inspect `preview.offload`. Its `sites` point to at most five possible fixed steps in editable Markdown.
These are hints, not measurements. Check the cited lines against the actual commands and development traces.
Check `helper_sources` and `new_cli`. Confirm the implementation is editable or `@new-cli` is available.
If neither is available, reuse a documented command or ask before a separate `/skillz wedge` change. Do not pay for a code search.
Keep decisions and ambiguous selections with the user. Pass explicit IDs to a parser and return only the selected records.
Test the same input twice. Also test an invalid ID and an excluded record. Never drop required evidence.
Compare uncached task tokens and quality on the same completed cases and repeats. Do not count an early stop as a saving.
No code checks the order of the two passes. Follow it in the procedure.
A call with no `--objective` and `min_token_saving` set records `quality-then-tokens`: one run with a quality phase and then a token phase.
Do not use it in this procedure. One `quality-then-tokens` run waits on the A/B follow-up that compares it with the two passes.