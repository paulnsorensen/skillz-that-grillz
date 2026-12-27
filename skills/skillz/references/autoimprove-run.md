# Autoimprove run steps

Check the cases and cost before any live measurement. Measure once, then ask about search only when the user requests it.
The user needs no contract or case manifest.

## 1. Check the cases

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
RUNNER="$SKILLZ/scripts/skillz-experiment.pyz"
python3 "$RUNNER" run --target "$TARGET" --out "$OUT" --model "$MODEL" "${HARNESS[@]}"
```

**Draft the cases** before the first baseline, even when the target ships cases. On `cases-missing`, write the draft at the path in the stop:

1. Have a fresh agent draft cases that a plausible generic answer would fail. Give it only the goal, constraints, representative inputs and redacted failures.
   Start without chat history or repository access. Withhold the implementation, existing rubrics and reserved cases.
   If no fresh agent is available within the approved budget, ask for an independent draft or permission to use a fresh session. Do not run a trial.
2. Ask for realistic requests and observable results. Include a pair in which one constraint changes the correct decision.
   Name a plausible wrong result and a check that rejects it without rejecting other valid results.
3. Check the draft against the facts in the stop. Start from `seed_file` when present. Keep seed and regression cases.
   Put variants in one family. Use independent families to check the same rule in each split. Keep reserved cases and evidence away from the optimizer.
4. For a result that code can check, test the delivered files or command in the task sandbox. Give each judged case its criteria.
   Use trusted passing and failing examples to check graders offline. Inspect any command before running it.
   A plain `validate` checks proofs for the cases in a default run, including journeys.

Optional: use `/skillz test` on a draft case before the offline plan. Fix known missing instructions first, with permission.

For improvement, currently use the reviewed plan below. It works with tasks, journeys or both.
For baseline only, use the ordinary full measurement unless the user chooses development only.
For an ordinary baseline, rerun the preparation command with the draft in place, then check the cost.

Run the reviewed plan only after you review and trust the local graders. Match the run's kinds, edit mode, seed and sizing options.
Each command grader must accept a good example and reject a close failure for each evaluated case.
Check the examples and the expected answer yourself for every `manual_cases` entry. A passing command does not verify a judge.
Do not weaken a criterion or drop a difficult case to get a review hash.

```bash
python3 "$RUNNER" plan --multi-pass --target "$TARGET" --draft "$OUT/cases.draft.json"
```

Show `preview.development` (two trials per training and validation case) separately from `preview.estimate` (optional search and confirmation).
Neither amount is approved. If `preview.search.status` is not `sized`, show the stop and the minimum candidate count.
A null `smallest_approval` means a larger budget alone cannot fix it under the ceiling.
For journeys, check `preview.nomination` before proposing `--nominate-on` (see Experimental nomination below).
If search does not fit, show the development estimate on its own. Never drop cases, reduce repeats or raise a budget without approval.
Stop if `preview.review_hash` is absent. Resolve the review issues and repeat the offline plan.
Set `REVIEW` to that hash after review. Keep it through baseline approval. This is not the case hash.
The review binds the resolved executable and any directly invoked absolute Python script.
Relative paths in the command, Python script, or executable lookup must stay within the proof directory.
The review does not bind imports, modules run with `-m`, or other files the grader opens.

```bash
python3 "$RUNNER" run --target "$TARGET" --out "$OUT" --model "$MODEL" "${HARNESS[@]}" --reviewed-plan "$REVIEW"
```

## 2. Check the cost

On `cases-unapproved`, check the offline plan warnings. Do not run an untrusted local check.
If setup cannot create the starting state under the chosen harness, fix the case and plan again.
Show the representative pair, the case question, the full `case_hash`, and the baseline estimate in calls and seconds.
Include the skill snapshot shown in the question. It identifies the captured skill files and any declared companions.
Case approval does not lock those files. Use `case_hash`, not the snapshot, for `--approve-cases`.
Ask one question to approve those cases and that budget together.
If search does not fit, use that same question to ask whether to measure training and validation only.
Explain that this measurement cannot produce a patch or confirm improvement.
Wait for clear approval of the cases, scope, and budget before spending.
Set `CASE_HASH` to the approved hash and `BASELINE_CALLS` to the approved call count.

## 3. Measure once

Add `--live` only after the combined approval. For a reviewed baseline:

```bash
python3 "$RUNNER" run --target "$TARGET" --out "$OUT" --model "$MODEL" "${HARNESS[@]}" --live \
  --reviewed-plan "$REVIEW" --approve-cases "$CASE_HASH" --approve-budget "$BASELINE_CALLS"
```

For an ordinary baseline only, omit `--reviewed-plan "$REVIEW"`.

If only the hash is approved, `budget-unapproved` shows the same baseline estimate. Do not spend until the user approves it.
The ordinary baseline scores the seed twice on each scored train, validation, and holdout case. A reviewed baseline omits holdout.
The default run prints the baseline summary, writes `$OUT/report.json`, and exits 0.
It runs no search, reflection, holdout gate, or replay. Do not run `export` for a baseline-only run.
Rerunning the default command on a finished baseline prints the saved summary without model calls.
Optional: use `/skillz test` with `$OUT/development.json` to inspect saved development results. It does not measure the draft edit.

Report the family means for the measured splits, the two scores for each case, and the reasons for unmet criteria.
Show saturated families, `criteria_flags`, `zero_cases`, and calls, seconds, and tokens by role.
The search checks use both original attempts for each training and validation case. A 0 and a 1 in either order give neither an all-zero warning nor a perfect score.
A regression with those scores is `partial`. Only regressions that score 1 twice stay out of the search check as protected cases. The report means still include them.
Currently, quality search stops if any remaining training or validation family averages 0.90 or higher. Issue #809 is open on this saturation rule.
Claim no improvement. Report scores and reasons privately to the user. Do not send holdout cases, scores, or reasons to the optimizer.

For a reviewed run, read `passes.trials` and `passes.next`. Check required behavior on each attempt, not the average.
Report both counts in `development_reliability`: `passed_trials` out of `trials`, and `passed_every_trial` out of `cases`.
Give `trials_per_case` (two), `failed_trials`, `incomplete_trials` and `incomplete_cases`. Keep incomplete evidence in the denominators.
If an older `report.json` has no `development_reliability`, tally the stored pairs in `passes.trials`.
Count `pass` out of all attempts and cases with two passes out of all cases.
Count `fail` as a failed trial and `unknown` as an incomplete trial. Count any case with an `unknown` as incomplete.
Use only the stored pairs. Do not rerun the baseline or rewrite the report.
A pass and a failure count as one successful trial but no case passing twice.
For a journey, check the required handoffs and end state on the same attempt. Do not combine successes from different attempts.
These counts describe training and validation only. They do not confirm an improvement.

- `check-evidence`: resolve missing or inconsistent grades or receipts. On `development-unresolved`, check provider charges. Never automatically retry an unanswered attempt.
- `repair-or-search-quality`: inspect the failed cases. Fix a known rule directly or request a quality search for an unknown fix.
- `development-complete`: report the result. This is not a release verdict.
- `check-task-usage`: missing or zero usage cannot establish savings.
- `review-offload`: check for a deterministic step before seeking a token budget. See **Improve in two passes**.

Search reuses one saved training result per case and both validation results. If the seed wins, no reviewed holdout runs.
Otherwise both versions run on the reserved cases before replay. Never reuse exposed results as independent confirmation.

### Compare two reviewed baselines privately

Only use this offline comparison on two reviewed, separately approved and completed development runs, before search or confirmation.
Before you pay for either run, set a fault policy. One attempt without a provider response leaves that run incomplete. For example, if a run plans 12 attempts, 11 answers are not enough. Attempt counts vary.
The whole comparison is then unavailable. Check provider charges. Do not retry the attempt or combine results from different runs.
Report the pair as unavailable, or get approval for a fresh pair: new runs of both versions in new directories. Never replace a pair because of its scores.

Before the second run, verify that the runner archive, harness executable, options, model, grader and approved cases match the first run.
An update to the harness executable alone can make two paid runs impossible to compare.

Keep both original private run directories intact. Use the first authorized measurement of each version, or both runs of an approved fresh pair. Never pick a better retry.
For each measurement, record its `seed_hash` from `run.json` privately with the intended version.
Set `BASE_SEED` and `CANDIDATE_SEED` from those independent notes, not from the directories you are about to compare.
If you cannot verify which skill ran, report **comparison unavailable**.

Use the installed `RUNNER` from step 1 with Python 3.11 or newer. Set `BASE` and `CANDIDATE` to the two absolute directory paths.

```bash
PYTHONPATH="$RUNNER/site-packages" python3 -P -S -m skillz_experiments.run._compare_development \
  "$BASE" "$CANDIDATE" --base-seed "$BASE_SEED" --candidate-seed "$CANDIDATE_SEED"
```

Keep the JSON local. The tool checks each development index against its run, frozen skill, contract and cases.
It requires matching reviewed inputs, grader fingerprints, model, harness and settings. It does not run the grader or contact a provider.
It rejects incompatible, duplicate or reserved observations with **comparison unavailable**. The message does not name the cause. Keep any diagnosis private.
Never substitute a report, export or score history.

- Match `key` to `development.json`. Read both slots: training uses search without a repeat and baseline repeat 1. Validation uses search repeats 0 and 1.
- Read `loaded`, `helper_executed` and handoff `decision_counts` separately from graded `delivery`. False means not confirmed. Null means no evidence, not a skipped step or a success.
- Count a fix or regression only for opposite known verdicts. Equal verdicts count as both passed or both failed. An unresolved pair counts once as unknown.
- A row missing from a finished record counts once as missing. This count is a defensive check. It does not make a partial run usable.
- Read `pairs` separately for uncached task tokens and task latency in seconds. Each total uses only pairs with valid values on both sides. `delta` is candidate minus base. No pairs means unknown totals. Do not infer judge costs or dollars.
- For a journey, latency is elapsed conversation time, including the simulated user's response time. Do not report it as agent work time.

This is development evidence only. It does not change `/skillz test` history checks or confirm an improvement.

## 4. Decide on search

Before recommending search, review a complete example and a close failure for each required decision.
If a rule is known but missing from the skill, fix the instruction first. Do not pay for search to rediscover it.
A passing local proof checks the grader, not the agent.
Keep the same run directory and configuration. When the user requests a patch, get the `--search` estimate without `--live` or budget approval.
`--objective quality` needs a strict gain. It is the default for reviewed runs and for ordinary runs without `min_token_saving`.
`--objective tokens` also accepts a tie that saves at least `min_token_saving` of the task tokens. It needs `min_token_saving` in the contract statistics.
Give the same `--objective` on each `--search` call until the search budget approval. Only that approval records it.
After the approval, a resume keeps the recorded objective. A different `--objective` stops the resume.

```bash
python3 "$RUNNER" run --target "$TARGET" --out "$OUT" --model "$MODEL" "${HARNESS[@]}" --search
```

The ordinary `--search` call applies these checks before spending. A reviewed run also checks development evidence before sizing.

1. On `cases-too-easy`, report the saved baseline. Do not run `export` or claim improvement.
   The token objective skips this check.
   Draft harder cases in a new run directory only when the user asks to optimize. To fix a failing criterion, edit the skill.
2. Currently, the plan must buy at least six candidates. On `search-underpowered`, show `expected_candidates` and each `search_warnings` entry.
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

Set `SEARCH_CALLS` to the approved search call count. Add `--live` only after this separate approval.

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

Currently, the normal validation rule requires the mean gain to exceed twice its standard error. Issue #810 is open on this rule.
This is a skillz comparison of paired case means, not a separate margin on every case or a GEPA requirement.
For an experiment, name a single required criterion with `--search --nominate-on ID`.
Use the same ID for the same behavior across different scenarios, not for unrelated checks.
Pass the option from the draft check through search approval. Use full validation and `quality` or `journey-progress`.
For offline recalculation with `/skillz test`, ask for permission to retain private judge inputs before adding `--record-evidence` to baseline measurement.

In `plan --multi-pass`, `preview.nomination.required_families` counts distinct training and validation families per required ID.
It excludes holdouts. A zero means the ID is not required on that side.
`validation_without_required` counts validation cases without a required journey criterion, including tasks.
`covered_ids` lists IDs that meet the family and validation requirements below, not observed failures or approved targets.
It counts where an exact ID is required, not whether the trials tested the behavior. Issue #811 is open on this distinction.
An empty list rules out nomination, not ordinary search.
`gaps` gives one reason for each required ID that is in training only (`train-only`), in validation only (`validation-only`),
or in one validation family (`insufficient independent families`).
A gap is a count of families, not proof that a behavior is untested. An ID in a gap cannot be used with `--nominate-on`.
A validation case without a required criterion empties `covered_ids` by itself and adds no gap. Then an ID can be absent from both `covered_ids` and `gaps`.

Issue #747 is open on a separate question: how much room to improve the split leaves.
The current `cases-gain-unreachable` stop already blocks a quality search when the best possible validation gain cannot clear the seed noise floor.

- The target must occur in training and at least two validation families. Every validation case must be a journey with required criteria.
- Before search, the baseline must miss the target on both attempts of a case in each of at least two families.
- A repair must fully conform on both attempts of those cases in at least two families. Sibling cases do not count twice.
  Every validation case must keep its ordered strict scores, required grades and number of conforming trials or improve them.
  A missing judgment, a failed command or an unresolved structured handoff cannot justify nomination.
- The comparison records both the normal verdict and the experimental decision against the unchanged baseline.
  Among eligible candidates, the highest strict validation mean wins. An exact tie keeps the earlier candidate.
  This nominates one edit for the usual independent holdout and replay. It does not change release thresholds.

## Improve in two passes

Keep quality and token approvals separate. A reviewed run defaults to quality and rejects `quality-then-tokens`.

1. Meet the required behavior. When a search is needed, use `--objective quality`.
2. If the reviewed baseline meets the requirements twice and records usage, request `--search --objective tokens` in the **same** directory only if no search was approved there. This needs `min_token_saving`.
3. After an approved quality search, check `claims.apply` if there is a patch. Ask for permission and apply the patch only if approved. Then measure the target in a new reviewed directory, even if there was no patch. Use fresh confirmation cases if the earlier ones informed the edit.

For the ordinary, unreviewed two-pass procedure, start the second pass in a new directory without `--live`:

```bash
OUT_TOKENS=$(mktemp -d)
python3 "$RUNNER" run --target "$TARGET" --out "$OUT_TOKENS" --model "$MODEL" "${HARNESS[@]}" --search --objective tokens
```

Use the same baseline and separate search approval steps above. Keep `OUT_TOKENS` and the token objective on those calls.

Do not pass `--edit prose` to the token pass. It permits Markdown edits only.
The token objective skips `cases-too-easy`. Keep the `claims.apply` and user-approval checks for any patch that exists.
Check `preview.edit.resolved` and `preview.editable_files` in the plan. Even `prose+cli` can expose only a package marker.
Before spending, inspect `preview.offload`. Its `sites` point to at most five possible fixed steps in editable Markdown.
These are hints, not measurements. Check the cited lines against the actual commands and development traces.
Check `helper_sources` and `new_cli`. Confirm the implementation is editable or `@new-cli` is available.
If neither is available, reuse a documented command or ask before a separate `/skillz wedge` change. Do not pay for a code search.
Keep decisions and ambiguous selections with the user. Pass explicit IDs to a parser and return only the selected records.
Test the same input twice. Also test an invalid ID and an excluded record. Never drop required evidence.
Compare uncached task tokens and quality on the same completed cases and repeats. Do not count an early stop as a saving.
For an approved Python helper, start with `python3 -I "$SKILLZ/scripts/fromargs.pyz" init "$TARGET/line_counts.py" --limit 20`. Replace the example logic and test it before packaging.
The ordinary runner does not enforce the order. With no `--objective` and `min_token_saving` set, it records `quality-then-tokens`.
Do not use it in this procedure. One `quality-then-tokens` run waits on the A/B follow-up that compares it with the two passes.
