# Autoimprove run steps

Check the cases and cost before any live measurement. Measure once, then ask about search only when the user requests it.
The user needs no contract or case manifest.

Both `autoimprove` and `measure` use this guide. In each reference, a rule for an `autoimprove` run also applies to a `measure` run.
For `measure`:

- Before the first preview, ask one question: might the user later compare an edit with this version, or search from this baseline?
  If yes, use the reviewed plan of [step 1](#1-check-the-cases). Also [pin the runner](#compare-two-reviewed-baselines-privately). An installation update can invalidate the baseline.
  If no, use an ordinary baseline, unless a kind declares a probe. Tell the user that an ordinary baseline supports neither follow-up.
  The answer approves no cases and no spending.
- Follow steps 1 to 3. Report quality and token use.
- To compare an edit with the previous version on the same cases, use [Compare two reviewed baselines](#compare-two-reviewed-baselines-privately).
  Compare before you search. You can no longer compare a baseline after a search starts from it.
- For a shorter skill, use [Compare one instruction cut](#compare-one-instruction-cut). After a fix, use [Check named cases](#check-named-cases).
- Never edit the skill, even where step 1 offers a fix. Stop after the report.
- Search only when the user asks. It needs a reviewed baseline and separate approval of the search budget.
  Then continue at step 4 from that baseline.

## 1. Check the cases

Ask for the harness and model only when the user did not name them. Do not ask for keys or tokens.
For two reviewed baselines, [pin the runner](#compare-two-reviewed-baselines-privately) before the first preview. Otherwise use the installed archive.
Put the run directory outside the target and keep it private.
Choose the harness flags once. Pass `"${HARNESS[@]}"` on every run call.

- A built-in adapter: `HARNESS=(--harness claude)` or `HARNESS=(--harness codex)`.
- A role file: `HARNESS=(--harness-config /absolute/path/to/harness.json)`.
- Your own command: `HARNESS=(--harness command --command /absolute/path/to/wrapper)`.
  Repeat `--command` for each argument. For a Python script, use `HARNESS=(--harness command --command=python3 --command=/absolute/path/to/script.py)`.

For a built-in adapter, add any judge model and effort to `HARNESS`, for example `HARNESS+=(--judge-model opus --effort medium)`.
The judge defaults to `MODEL`. Only `claude` takes `--sandbox-read` and `--sandbox-seconds`. A role file sets options per role instead.

Run `mktemp -d` in a separate tool call. Save the path it prints and reuse it for the whole run.
Invoke each `plan` or `run` in its own tool call. Start each call with the assignments below, using the saved values.
Set any other variables the command needs in that call too. A fresh shell does not keep variables from earlier calls.
Keep the archive name visible and the JSON output intact so the journey check can match the result to the command.

```bash
SKILLZ=/absolute/path/to/skillz  # For two reviewed baselines, use the pinned directory.
TARGET=/absolute/path/to/target-skill
MODEL=your-selected-model
HARNESS=(--harness claude)  # Replace with the flags of the selected harness.
SHARED=(--target "$TARGET" --model "$MODEL" "${HARNESS[@]}")
OUT=/absolute/path/printed/by/mktemp
python3 "$SKILLZ/scripts/skillz-experiment.pyz" run "${SHARED[@]}" --out "$OUT"
```

**Reuse reviewed cases** when you have a valid draft. Copy the complete `cases.draft.json` and its `cases.design.json`, if present, to a fresh private `OUT`.
Keep the same kinds and split seed. Keep the criteria, fixtures and family assignments intact. Do not copy run records, results or approvals.
You can use a committed draft or one from a previous private run. Do not edit the target to measure it.
Reuse `REVIEW` only with the same pinned runner. Verify the archive's SHA-256 digest against the private notes for that hash.
Check that the saved preview shows that hash and sets `preview.review_hash_covers` to `true` for every measurement flag.
If both checks pass, use the `run --reviewed-plan` preview to recheck the inputs offline.
Otherwise, repeat the offline `plan --multi-pass` before spending. Use a verified runner and review the new preview.
Use the named-case procedure below for a focused rerun.

Shipped `evals/evals.json` is not a draft. If you have no draft, start from `cases.seed.json` when `cases-missing` names it.
Complete and check the draft. Add criteria to judged cases.
Before you draft, ask the user each open design choice, one at a time. Follow the eval design reference that `SKILL.md` lists.
Give the answers to the fresh agent as constraints. When an answer changes a case later, change the draft before the approval.

**Draft the cases** at the path named by `cases-missing` only if you have no valid draft to reuse:

1. Have a fresh agent draft cases that a plausible generic answer would fail. Give it only the goal, constraints, representative inputs and redacted failures.
   Start without chat history or repository access. Withhold the implementation, existing rubrics and reserved cases.
   If no fresh agent is available within the approved budget, ask for an independent draft or permission to use a fresh session. Do not run a trial.
2. Ask for realistic requests and observable results. Include a pair in which one constraint changes the correct decision.
   Name a plausible wrong result and a check that rejects it without rejecting other valid results.
3. The parent checks the fresh agent's draft and owns it. The skill writer never changes these cases.
   A direct edit of the skill in this workflow also follows `SKILL.md` § Evals first.
   Check the draft against the facts in the stop. Start from `seed_file` when present. Keep seed and regression cases.
   Put variants in one family. Use independent families to check the same rule in each split. Keep reserved cases and evidence away from the optimizer.
   Record the design choices and one plausible wrong answer for each family in `$OUT/cases.design.json`.
4. For a result that code can check, test the delivered files or command in the task sandbox. Give each judged case its criteria.
   Inspect any command before running it. Only a live run tests the skill's instructions.
   Move fixed work into `scripts/` (see the fromargs guidance in `SKILL.md`) and test that code offline.

The offline plan below also reports draft errors and setup warnings. Fix known missing instructions first, with permission.

Use the reviewed plan below for improvement or when a kind declares a probe. It works with tasks, journeys or both.
For a first baseline without probes, use the ordinary full measurement unless the user chooses development only.
For an ordinary baseline, rerun the preparation command with the draft in place, then check the cost.

Review and trust the local graders first. Use the same Bash array for the free plan, approval preview and measurement.
Add any kind, edit mode and split seed to `SHARED` in every call, for example `SHARED+=(--kind journey --edit prose --seed 42)`.
Do not ask for a sign-off on each case. A passing command does not verify a judge.
Do not weaken a criterion or drop a difficult case to get a review hash.

```bash
python3 "$SKILLZ/scripts/skillz-experiment.pyz" plan --multi-pass "${SHARED[@]}" --draft "$OUT/cases.draft.json"
```

If the runner rejects a shared flag or omits `preview.review_hash_covers`, stop before spending. Never drop flags to make the plan pass.
Also stop if any measurement flag is missing from coverage or is not `true`. Use a trusted runner that supports the full plan and repeat the offline review.
Show `preview.development` (two trials per training and validation case) separately from `preview.estimate` (optional search and confirmation).
Neither amount is approved. If `preview.search.status` is not `sized`, show the stop and the minimum candidate count.
A null `smallest_approval` means a larger budget alone cannot fix it under the ceiling.
For journeys, check `preview.nomination` before proposing `--nominate-on` (see Experimental nomination below).
If search does not fit, show the development estimate on its own. Never drop cases, reduce repeats or raise a budget without approval.
Stop if `preview.review_hash` is absent. Resolve the review issues and repeat the offline plan.
Check `preview.measurement` and `preview.review_hash_covers`. After review, set `REVIEW` to `preview.review_hash`. This is not the case hash.
For reuse, save the preview and the pinned archive's SHA-256 digest together in private notes.
The review hash binds the models, harness, role settings, command arguments, effort and sandbox options.
It also binds the cases, split, contract, resolved grader executables and directly invoked absolute Python scripts.
For an inline command with relative paths, use the same working directory for the plan and run.
After a skill-only edit, follow **Reuse reviewed cases** above. An omitted setting is not a wildcard.
On `review-changed`, repeat the offline plan and review it. Never silently substitute a new hash.
A review hash is not a live score, an approval of the cases, or permission to spend. The user approves the whole set once, on `cases-unapproved`.
Relative paths in the command, Python script or executable lookup must stay within the grading workspace.
The review does not bind imports, modules run with `-m`, or other files the grader opens.

**Check prerequisites.** A working adapter does not prove that a required tool works.
An approved kind in `evals/autoimprove.json` can name `task_probe` and `grader_probe`. Each is a nonempty command array.
For example, `"task_probe": ["/usr/bin/python3", "-I", "-c", "import sqlite3; sqlite3.connect(':memory:').close()"]` tests an in-memory database.
Test the operation you need, such as launching a browser, not just finding its package.
Inspect and trust each command before proceeding. Probes require `--reviewed-plan`. Do not add a probe to the target during measurement.

After approval, before any model calls, the runner checks command and capture launchers and runs the probes in the task harness sandbox.
Each probe gets a fresh workspace without cases or answers. A grader probe also gets an empty `output/`. Exit zero means ready.
A failed probe stops the run with `prerequisite-unavailable`. Report an environment problem, not a wrong answer. Never widen sandbox access.

```bash
python3 "$SKILLZ/scripts/skillz-experiment.pyz" run "${SHARED[@]}" --out "$OUT" --reviewed-plan "$REVIEW"
```

## 2. Check the cost

On `cases-unapproved`, check the offline plan warnings. Do not run an untrusted local check.
If setup cannot create the starting state under the chosen harness, fix the case and plan again.
The stop names a review page in `page`. It shows every case, how each one is graded, and the design choices. Its hash is the `case_hash`.
Give the user the path of the page, the full `case_hash`, and the baseline estimate in calls and seconds, all in one message.
Name the representative pair. Include the skill snapshot shown in the question. It identifies the captured skill files and any declared companions.
Case approval does not lock those files. Use `case_hash`, not the snapshot, for `--approve-cases`.
Ask one question to approve the whole set and the call count together. Do not ask about each case.
Ask even for unchanged committed cases. Show the IDs, roles, models and repeats in `trial_plan` and the total call cap.
Explain which cases the run skips. A named check scores only the selected IDs.
For example: “Do you approve these cases at this hash and up to 24 calls for this run?”
If search does not fit, show the cost of measuring training and validation only before asking for approval.
Explain that this measurement cannot produce a patch or confirm improvement.
Wait for clear approval of the scope and budget before spending.
Set `CASE_HASH` to the full hash and `BASELINE_CALLS` to the approved call count.
The CLI still requires both approvals.

## 3. Measure once

Add `--live` only after the approval above. For a reviewed baseline:

```bash
python3 "$SKILLZ/scripts/skillz-experiment.pyz" run "${SHARED[@]}" --out "$OUT" --live \
  --reviewed-plan "$REVIEW" --approve-cases "$CASE_HASH" --approve-budget "$BASELINE_CALLS"
```

For an ordinary baseline only, omit `--reviewed-plan "$REVIEW"`.

If only the hash is approved, `budget-unapproved` shows the same baseline estimate. Do not spend until the user approves it.
The ordinary baseline scores the seed twice on each scored train, validation, and holdout case. A reviewed baseline omits holdout.
The default run prints the baseline summary, writes `$OUT/report.json`, and exits 0.
It runs no search, reflection, holdout gate, or replay. Do not run `export` for a baseline-only run.
Rerunning the default command on a finished baseline prints the saved summary without model calls.
`$OUT/development.json` holds both scores of each training and validation case. It never holds a holdout case.

Report the family means for the measured splits, the two scores for each case, and the reasons for unmet criteria.
Show saturated families, `criteria_flags`, `zero_cases`, and calls, seconds, and tokens by role.
The search checks use both original attempts for each training and validation case. A 0 and a 1 in either order give neither an all-zero warning nor a perfect score.
A regression with those scores is `partial`. Only regressions that score 1 twice stay out of the search check as protected cases. The report means still include them.
Quality search stops if any remaining training or validation family averages 0.90 or higher.
Claim no improvement. Report scores and reasons privately to the user. Do not send holdout cases, scores, or reasons to the optimizer.

Keep three claims separate:

- A valid draft and a matching review hash show that the setup passed its checks. A saved report describes a past run.
- A helper invocation proves only that it ran. Check its exit status and output against the expected result.
- Only a live trial shows what the agent did. Explicit invocation does not test whether the request alone triggers the skill.

Keep the original scores and evidence. Distinguish a wrong deliverable from a failed or skipped check.
If the trace shows a successful check but the handoff omits it, fix the explanation. If the result is unverified, mark it unknown.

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

- `check-evidence`: resolve missing or inconsistent grades or receipts, and each check with the verdict `null`. On `development-unresolved`, check provider charges. Never automatically retry an unanswered attempt.
- `repair-or-search-quality`: classify the failed cases before deciding what to do. This status is not approval to search.
- `development-complete`: report the result. This is not a release verdict.
- `check-task-usage`: missing or zero usage cannot establish savings.
- `review-offload`: check for a deterministic step before seeking a token budget. See **Improve in two passes**.

Search reuses one saved training result per case and both validation results. If the seed wins, no reviewed holdout runs.
Otherwise both versions run on the reserved cases before replay. Never reuse exposed results as independent confirmation.

### Compare two reviewed baselines privately

For example: “Compare these two runs, `/private/before` and `/private/after`. Did my edit cost less? Which cases got worse?”
Use the saved run notes to identify each version. Do not start a run to answer this question.
Use this offline comparison only on two finished, separately approved baselines of the same skill, before search or confirmation.
Use the same reviewed cases, split seed and development attempts for both versions. Never use a named-case recheck, a `need` result or a search run.
Before you pay for either run, set a fault policy. One attempt without a provider response leaves that run incomplete. For example, if a run plans 12 attempts, 11 answers are not enough. Attempt counts vary.
The whole comparison is then unavailable. Check provider charges. Do not retry the attempt or combine results from different runs.
Report the pair as unavailable, or get approval for a fresh pair: new runs of both versions in new directories. Never replace a pair because of its scores.

**Pin the runner before either preview.** An installation update can invalidate the second plan.
At the root of a trusted `paulnsorensen/skillz-that-grillz` clone, `git rev-parse origin/dist` shows the last fetched publication.
Set `DIST` to the full ID of a trusted `dist` commit, not a branch name or a `main` commit.
Set `PIN` to a new absolute path outside installations, targets and run directories.

```bash
set -eo pipefail
mkdir -m 700 "$PIN"
git archive "$DIST" skills/skillz/scripts/skillz-experiment.pyz | tar -x -C "$PIN"
SKILLZ="$PIN/skills/skillz"
sha256sum "$SKILLZ/scripts/skillz-experiment.pyz"
```

Save `DIST`, the absolute `SKILLZ` path and the SHA-256 digest (`SHA256`) in separate private notes.
The digest covers the archive bytes. The `engine_hash` in `run.json` identifies runner sources, not a published build.
Use that same `SKILLZ` for both versions, even after an update.
Before each plan, preview, run and offline comparison, restore `SKILLZ` and `SHA256` from your notes and check:

```bash
printf '%s  %s\n' "$SHA256" "$SKILLZ/scripts/skillz-experiment.pyz" | sha256sum -c --quiet - || exit 1
```

If the check fails, do not run the file. Extract the recorded commit into a fresh directory.
Verify the original digest before using the new path. Never substitute the latest build or a new review hash.
If recovery fails or either the review hash or the case hash changes, stop.
For a fresh pair, repeat the review and get separate case and budget approval for each version.

After the digest passes, check the pinned comparison tool **before either preview**. Use Python 3.11 or newer:

```bash
COMPARE_HELP=$(
  python3 -I "$SKILLZ/scripts/skillz-experiment.pyz" compare --help
) || exit 1
[[ $COMPARE_HELP == *" --base-seed "* && $COMPARE_HELP == *" --candidate-seed "* ]] || exit 1
```

If the tool fails to load or either seed option is missing, report **comparison unavailable**.
Do not preview or spend. Pin a different build only for a fresh pair.

Before the second run, compare both setups. The runner, harness executable, options, model, effort, tools, grader and approved cases must match.
The review hash binds the measurement settings, not the runner archive or harness executable. An executable update can invalidate the comparison.

Keep both original private run directories intact. Use the first authorized measurement of each version, or both runs of an approved fresh pair. Never pick a better retry.
For each measurement, record its `seed_hash` from `run.json` privately with the intended version.
Set `BASE_SEED` and `CANDIDATE_SEED` from those independent notes, not from the directories you are about to compare.
If you cannot verify which skill ran, report **comparison unavailable**.

Use the verified `SKILLZ` path and Python 3.11 or newer. Set `BASE` and `CANDIDATE` to the two absolute run directory paths.

```bash
python3 -I "$SKILLZ/scripts/skillz-experiment.pyz" compare "$BASE" "$CANDIDATE" \
  --base-seed "$BASE_SEED" --candidate-seed "$CANDIDATE_SEED" --json
```

Keep the JSON local. The tool checks each development index against its run, frozen skill, contract and cases.
It compares the frozen dataset and the case approval separately. It also compares the recorded engine, role fingerprints, models, options, grader and preflight evidence.
It does not run the grader or contact a provider. Report any unrecorded tool versions or provider defaults as unverified. Matching records cannot prove they stayed the same.
`comparison-mismatch` names the first differing setting in `data.field`, not its private values.
`comparison-unavailable` means the evidence or seed pins could not be verified. This includes duplicate, reserved, missing or unresolved trials.
Never substitute a report, export or score history.

- Read `total`, then `cases` by the private development key in `development.json`. State each side's trial count and mean score.
- `passed_trials` and `failed_trials` use mandatory checks. `correct` also requires every criterion to be met on that trial.
  Report `improvements` and `regressions` in correctness, even when the means match. Report mandatory changes separately.
- Match the original attempts in `slots`. Training uses search without a repeat and baseline repeat 1. Validation uses search repeats 0 and 1.
  Read `loaded`, `helper_executed` and handoff `decision_counts` separately from graded `delivery`. Null means no evidence.
- Check `usage_trials` against `trials`. `tokens_per_correct` divides task input minus cached input plus output **across all trials** by `correct`.
  It is null with incomplete usage or no correct results. Never substitute judge usage or infer whole-run savings or dollars.
- For each case, report `score_difference` and `task_tokens_difference`. They compare `delta_mean_score` and `delta_mean_task_tokens` (candidate minus base)
  with the larger `score_spread` or `task_tokens_spread` (maximum minus minimum) of the two sides. Null means incomplete usage.
  `no detectable difference` means that the change fits inside that spread. Still report the case's `regressions`.
  Two repeats cannot establish equivalence or a reliable saving.
- The separate top-level `task_tokens` and `latency_seconds` totals use only matched pairs with valid values on both sides. Check `pairs` for each.
- For a journey, latency is elapsed conversation time, including the simulated user's response time. Do not report it as agent work time.

This is development evidence only. It does not confirm an improvement.

### Check a structured handoff

A simulated user can give a decision as one complete turn, for example:

```json
{"decision_id":"review-1","receiver_skill":"cook","selected_ids":["a"],"excluded_ids":["b"]}
```

The object must have exactly these four keys. Use each decision ID once in a journey.
An ID has 1 to 64 ASCII letters, digits, or `.`, `_`, `:`, `-`, and starts with a letter or digit. Do not use a credential-like word such as `key` or `token` in an ID.
Each list holds at most 64 unique IDs. No ID can be in both lists.

The runner checks a completed Claude `Skill` call. Its skill must match, and its `args` must encode that decision.
A wrong recipient, changed scope, early call or duplicate delivery fails. Missing or incomplete evidence is unknown.
The runner ignores a turn in any other form. Then it checks no handoff, and `conformance` can still be `pass`.
To confirm that it checked the handoff, list the results. An attempt without a row had no check:

```bash
jq -c '.outcomes[] | select(.split != "holdout" and .decision_counts) | [.case_id, .repeat // 0, .decision_counts]' "$OUT/run.json"
```

Never treat an assistant's claim as proof of delivery. The judge still checks what the assistant told the user.

Read `journey_scores` in `$OUT/development.json` for each attempt.
`required_progress` is the average of (level − 1) / 3 for the required criteria.
`conformance` is `pass` only with a passing command, every required level at 4, no `null` check and no failed or unresolved decision.
A strict score can be positive without conformance. Neither measure is a release verdict.

## Compare one instruction cut

Use this check for a new skill with exactly three original, approved task cases. Do not copy cases from a study.
Ask the author to confirm that no task was reserved for a holdout and that the proposed cut keeps every safeguard.
Stop if either answer is uncertain. The runner can reject split metadata. It cannot establish past use or judge what is safe to remove.

Keep the last accepted skill in `TARGET`. Stage only a shorter `SKILL.md` at `CUT`, outside the skill and the fresh private `OUT`.
Remove one block of whole instruction lines. Keep the frontmatter and a nonempty body.
The runner checks the recorded `review` approval, task kinds, families, fixtures, assertions and grading.
Use a judge, hybrid or command grader. Keep judged criteria in `evals/grading.json` and probes in the contract.
Use the same trusted archive and harness settings throughout. For a built-in harness, include `--judge-model "$JUDGE"` in `HARNESS`.

```bash
python3 "$SKILLZ/scripts/skillz-experiment.pyz" run --target "$TARGET" --compare-cut "$CUT" --out "$OUT" --model "$MODEL" "${HARNESS[@]}"
```

Show the deletion, the three IDs and graders in `trial_plan`, and the combined `estimate.calls` from `cases-unapproved`.
Both versions run twice per task: 12 task calls, up to 12 judge calls and the listed preflight allowance. Routing and journeys are not scored.
Ask once for the cases and the total cap. If `reviewed_graders` is not null, get separate trust for the exact commands and probes.
Only then repeat the command with `--live --approve-cases "$HASH" --approve-budget "$CALLS"`, using this preview's `case_hash` and exact cap.
Add `--reviewed-plan "$REVIEWED_GRADERS"` only for those trusted executables.

Keep `comparison.json` private. Read each pair in before/cut order. Report lower criteria and regressions even if the means match.
Missing usage is unknown, not zero. These task and judge counts do not establish whole-run savings.
Keep the accepted version if evidence is incomplete or inconclusive. All three tasks are exposed.
This check cannot resume, start search, promote a change or confirm an improvement.

For another cut, first apply only the change the author accepted. Stage the next deletion from that version.
Keep the original cases and grading, use a new `OUT`, and obtain fresh approval. Measure both versions again.
Neither a `need` result nor a previous comparison is a baseline.

## Check named cases

After an approved behavior fix, offer a focused rerun on the affected training or validation IDs. Use `run`, not `rerun`, to measure the edited skill.
Use a separate output directory with a copy of the full case draft and of its `cases.design.json`, if present. Keep the full draft so the split does not change.
Repeat `--case ID` for each case. Keep the harness, models, seed, grading rules and repeats fixed for comparison.
Reuse `--reviewed-plan "$REVIEW"` to check the complete split before scoring only the selected IDs. Unknown IDs and holdout IDs stop before any model call.

```bash
python3 "$SKILLZ/scripts/skillz-experiment.pyz" run "${SHARED[@]}" --out "$CHECK_OUT" \
  --reviewed-plan "$REVIEW" --case first --case second --repeats 4
```

The preview has no model calls. It shows the selected IDs and total call estimate. The default is two attempts per case.
Ask for fresh case and call approval together. The review hash is not approval.
Repeat the selection and repeat count when supplying the preview's `--approve-cases` hash and `--approve-budget` cap.
Add `--live` only after the user approves. After preparation, a resume keeps the frozen IDs and repeat count if you omit those flags.
Use a new directory to change the selection or measure a full baseline.

The run record and report mark this check as partial. It measures only the seed with the normal graders.
It cannot be used for search, the holdout gate, promotion, or a reviewed baseline. It is not a suite baseline.
Report scores and token use beside the prior attempts as a focused rerun, not independent confirmation or a claim of improvement.
To keep the private judge input of each journey attempt, add `--record-evidence` to the `--live` call. Ask for permission first.
The experiments reference lists the attempts that get no file.

## 4. Decide on search

Conformance protects settled behavior. It never starts a search.
Use the suite as a regression gate only after contract approval and one reviewed live baseline.
Protect a case that passes both baseline trials. Report a failing case as a known gap, not a blocker.
Keep the 19 easy-cheese suites regression-only unless the user explicitly requests improvement.
Even then, keep them regression-only unless the preview shows that at least six candidates fit.

Classify each failing case before recommending search. This is operator guidance, not a runner check.

- **Settled but missing rule:** Fix the known instruction with permission. Do not search for it.
- **Broken or ambiguous case:** Fix the setup, expected result, or check. Validate the revised cases before measuring again.
- **Unresolved fix:** The case is sound and the desired behavior is clear, but the fix is not known. Only this label makes a failing case eligible for search.

**Measurement example:** The user asks whether Cheese sends only the agreed sales-file scope to Cook.
The approved baseline passes both trials for one case and misses the scope in another.
Report the protected case and the known gap, then stop without `--search`, a patch, or a claim of improvement.

**Improvement example:** The user asks for a fix to inconsistent scope transfer across several sound cases, and no direct fix is known.
Preview search and check that at least six candidates fit. Start only after separate search budget approval.
Freeze any selected candidate for one independent release decision. Do not use evidence that informed the edit as confirmation.

Before recommending search, review the actual development results for each required decision.
If a rule is known but missing from the skill, fix the instruction first. Do not pay for search to rediscover it.
Keep the same run directory and configuration. When the user requests improvement and search is appropriate, get the `--search` estimate without `--live` or budget approval.
New ordinary searches with no explicit token settings report a default token-phase plan or a reason to skip before search.
The plan needs complete uncached seed task-token counts, a plausible saving within the edit boundary, and room in the search budget.
Prefer a usable fromargs command for fixed steps.
An approved default token search can propose the first command if the skill lacks a usable fromargs command.
The skill must also have no build project or wedge configuration.
The runner builds the command in isolation with its own locked dependencies.
It never widens `--edit prose` or sets up a project during baseline measurement.
If dependency setup for the new project fails, the runner stops without starting a fallback search.
To try a quality-only search, get a new estimate with `--search --objective quality` and obtain fresh search budget approval.
If the frozen edit requires a CLI, start with a new `--edit prose` baseline.
A planned phase needs at least 3% mean uncached task-token savings and no observed average quality loss.
The quality-loss bound is 0.01. Both phases share the approved search budget.
Use `--objective quality` to opt out. It needs a strict quality gain and remains the reviewed default.
`--objective tokens` also accepts a tie that saves at least `min_token_saving` of the task tokens. It needs that threshold in the contract or a flag.
Give the same `--objective` on each `--search` call until approval, or leave it omitted throughout.
Approval freezes the objective and default token policy. A different objective stops a resume.
If the current cap cannot fund the plan, read the objective and policy under `retry`.
Do this before asking for a larger approval.
A same-engine baseline without the opt-in marker remains a quality baseline. A different engine hash requires a new run.

```bash
python3 "$SKILLZ/scripts/skillz-experiment.pyz" run --target "$TARGET" --out "$OUT" --model "$MODEL" "${HARNESS[@]}" --search
```

The ordinary `--search` call applies these checks before spending. A reviewed run also checks development evidence before sizing.

1. On `cases-too-easy`, report the saved baseline and the passing and failing families by train and validation split.
   For a `mixed` suite, advise moving the passing families into their own regression suite. An `all-saturated` suite has no failing families to split off.
   Do not run `export` or claim improvement. The token objectives skip this check.
   Draft harder cases in a new run directory only when the user asks to optimize. Fix a known rule directly, with permission.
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
If the approved patch adds a command, apply the patch and then run `wedge bundle --skill-dir .` in the skill directory.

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

## Diagnose a handoff offline

Use one fixed request and starting state. Record what the user approved and which skill received the handoff.
Record what the sender sent, what the receiver used, and the final result.
A correct final file does not prove the handoff preserved the approved scope.

Compare the original sender and receiver (A0/B0), then change only the sender (A1/B0), then only the receiver (A0/B1).
Use the agreed pair (A1/B1) to check whether both changes are needed.
If only one single change repairs the handoff, attribute the failure to that side in the fixture.
If neither single change works but the pair works, report a joint repair. If both single changes work or the evidence is missing, do not assign a unique owner.

Vary a read-only companion only between separate, staged fixture runs. If the companion owns the failure, report it as outside the edit scope.
Do not make it editable or use a multi-skill candidate. This comparison tests the offline fixture, not live model behavior.

## Experimental nomination for confirmation

Currently, the normal validation rule requires the mean gain to exceed twice its standard error. A gain on one case with every other case flat does not pass it, and no named-case exception exists (#810).
This is a skillz comparison of paired case means, not a separate margin on every case or a GEPA requirement.
For an experiment, name a single required criterion with `--search --nominate-on ID`.
Use the same ID for the same behavior across different scenarios, not for unrelated checks.
Pass the option from the draft check through search approval. Use full validation and `quality` or `journey-progress`.
To keep the private judge inputs of the baseline for your own review, add `--record-evidence` to that call. Ask for permission first.
The option leaves out some inputs. The experiments reference lists them.

In `plan --multi-pass`, `preview.nomination.required_families` counts distinct training and validation families per required ID.
It excludes holdouts. A zero means the ID is not required on that side.
`validation_without_required` counts validation cases without a required journey criterion, including tasks.
`covered_ids` lists IDs that meet the family and validation requirements below, not observed failures or approved targets.
It counts where an exact ID is required, not whether the trials tested the behavior.
An empty list rules out nomination, not ordinary search.
`gaps` gives one reason for each required ID that is in training only (`train-only`), in validation only (`validation-only`),
or in one validation family (`insufficient independent families`).
A validation-only criterion is a suite gap, not a transfer test; use `plan --draft PATH --nominate-on ID` to check before measurement.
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

For the ordinary, unreviewed two-pass procedure, start the second pass in a new directory without `--live`.
Run `mktemp -d` in a separate tool call and save the new path. In the next call, repeat the assignments
from step 1 with `OUT_TOKENS` in place of `OUT`:

```bash
OUT_TOKENS=/absolute/path/printed/by/mktemp
python3 "$SKILLZ/scripts/skillz-experiment.pyz" run --target "$TARGET" --out "$OUT_TOKENS" --model "$MODEL" "${HARNESS[@]}" --search --objective tokens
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
