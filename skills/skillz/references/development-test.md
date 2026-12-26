# Test existing tasks

Start offline for `/skillz test <skill directory>`. Do not run the audit or draft new capability cases.
Use the packaged runner in this skill. Keep reports and evidence private.

```bash
CLI="$SKILLZ/scripts/skillz-experiment.pyz"
python3 "$CLI" test --target "$TARGET"
```

Report four things separately: case validity, grader controls, historical scores and fresh behavior.
`ok` describes the checks performed. `ready` means grading inputs are present, not that the skill passed.
`behavior: not-tested` means no fresh observation. Summarize `finding_groups` once per code with its count and affected IDs.
Use its zero-based `details` indexes into `findings` for individual examples and fixes.

## Reuse reviewed grading

Keep each task's name, family, prompt, files, expected output and assertions in `evals/evals.json`.
An absent contract uses the default task judge. An existing contract must be approved.
Do not create a new study, copy the cases into a draft or ask for new criteria on every run.

For each `missing_criteria` ID, derive the checks once from the **existing** reference.
Show the user the proposed criteria, required flags, prerequisites and proof examples. Get approval before writing them.
Version `evals/grading.json` beside the cases. Key it by the task IDs in `inputs`. Copy the matching digest into `input_hash`.

```json
{
  "version": 1,
  "cases": {
    "export": {
      "input_hash": "<digest from inputs.export>",
      "criteria": [
        {"id": "check.diff", "text": "THE check SHALL reject a corrupted copy.", "must": true},
        {"id": "explain.diff", "text": "THE handoff SHALL identify the defect that the check caught."}
      ]
    }
  },
  "prerequisites": {"runtime": ["python3", "-I", "-c", "import sqlite3; sqlite3.connect(':memory:').close()"]}
}
```

`grading-stale` needs a new review, not an automatic hash update.
The digest covers the expanded task, split, proof references and contract. Editing criteria also changes the measurement approval.
For command-only tasks use an empty `cases` map. Keep both proof trees with the task as described under **Check the grader**.
Explicitly trust executable graders before adding `--check-proofs` to both preview and execution.
These host checks repeat on purpose. A passing control tests the grader, not the skill or the judge.

List required tools in `prerequisites` as up to 16 named argument arrays. Omit it only if no tool is required.
Use a short, non-destructive operation that needs the actual capability. For example, launch and close a browser instead of checking its version.
Review the commands with the user. After approval each runs in a fresh workspace through the task sandbox, not the host or judge.
A successful adapter check says nothing about these tools. A successful probe covers only that environment at that time.
On `task-prerequisite-unavailable`, report the name and cause as an unavailable environment. Do not assign a zero or broaden permissions.
If a tool fails later, preserve the evidence. A report of missing access alone does not prove a broken deliverable.

## Measure only on request

Use a fresh private directory outside the target. Select the user's harness (`codex` or `claude`) and models.
Omit `--judge-model` to share the task model. Add `--check-proofs` only as described above.

```bash
OUT=$(mktemp -d)
python3 "$CLI" test --target "$TARGET" --measure --harness "$HARNESS" \
  --model "$MODEL" --judge-model "$JUDGE" --out "$OUT"
```

Expect `cases-unapproved` (exit 1) with a JSON plan on stdout. No model has run.
Show the actual `scored` IDs, splits, `excluded` IDs and reasons, models, probes, task and judge calls, and total ceiling including preflight.
Only tasks run, twice each. Routing and journey cases do not run. A small suite marked `all-exposed` has no independent holdout.
A full test exposes **all** scored cases, including any held-out split. Do not use reserved confirmation cases for routine testing.
Ask **one** question covering this selection and cost. Without explicit approval, stop.
After approval, repeat the same command with `--live --approve-cases "$APPROVAL_HASH" --approve-budget "$CALLS"`.
Use the exact `approval_hash` and `estimate.calls` from this plan. Never reuse another approval or silently retry a failed test.

Report fresh development scores and actual calls separately from controls. Keep the mixed-split report and traces private.
Never use this run for search, confirmation or release. Only `autoimprove` can design independent cases and seek separate search and confirmation approval.

## Repair from development evidence

For `improve`, use only the private `development.json` projection. Never open a mixed report or pass held-out results to an optimizer.
Read both attempts, component scores, levels and unmet reasons. Keep the original evidence and scores unchanged.
Use these optional criterion ID pairs for **separate observable facts**. A shared suffix links the facts.

- `deliverable.X` at level 1 with `verified.X` at 4: the verified deliverable is wrong. Fix the answer, not just its explanation.
- `check.X` at 1: a check failed or was missing. Restore the check and report any obstacle. This does not prove the output was wrong.
- `explain.X` at 1 with `check.X` at 4: the check succeeded. Repair the handoff, not the check.
- Missing, conflicting or partial evidence is unknown. Do not turn a judge's wording, a grader fault or an unverified export into a confirmed defect.

Show the evidence and affected development IDs with each proposed fix. Get edit approval first.
After the repair, add `--baseline "$OLD_OUT" --case "$ID"` to the measurement preview in a **new** directory.
Repeat `--case` for more affected IDs. Only unchanged task identities in both development sets qualify.
Show only the selected cases. All others are excluded. Label `historical_scores` as history.
Ask for the new selection and call ceiling together. Label the result **focused development rerun**, never an improvement or release claim.

## Inspect a draft offline

In autoimprove, optionally check a draft case before planning a reviewed baseline.
Ask for the draft path and a development case ID or the private directory of a completed baseline.
Never choose a reserved confirmation case. Use the same `--kind` as the planned measurement.

```bash
python3 "$SKILLZ/scripts/skillz-experiment.pyz" test --target "$TARGET" --draft "$DRAFT" --case "$ID" --kind journey
```

A one-case draft is enough. This checks draft structure and proof references, not the full split or suite coverage.
The default does not read proof trees or run a grader. It does not invoke a model.
With a draft contract, use only this single-case check. Report the `contract-unapproved` warning.
Review and approve the contract before using `--check-proofs`, `--baseline`, `--regrade`, or starting a run.
Report missing sides by kind. A successful assessment is not a successful trial.
Check setup before spending. `case-fixture-claude-config` flags a possible shell write to `$HOME/.config`, read-only on Claude Code for Linux.
The check scans direct redirects in `.sh` and `.bash` inputs. It never runs them. Silence does not prove setup works.
Verify the starting files and diff under the intended restrictions. Fix the fixture, not the sandbox.
For a Git fixture, compare `git ls-files --stage` and `git status --porcelain --untracked-files=all` with the intended starting state.
Include the installed skill directories in the rehearsal. A matching diff can still hide extra untracked files.
In a disposable repository at the workspace root, use `.git/info/exclude` for `/.agents/` or `/.claude/` only when the runner owns the entire directory.

## Check the grader

Supply `proof.pass` and `proof.fail` as paths to example directories under the skill.
Only for an explicitly trusted local grader, repeat the command with `--check-proofs`.
This runs the selected grader on the actual case inputs and each supplied example.
The process limits are not a sandbox. Inspect the command first. It can access the host and network.
A complete check needs a pass scoring 1 and a fail scoring 0.
Missing, unsupported or invalid controls fail this check. A judge still has not run.

Review one complete success and a close failure for **each required behavior** before recommending search.
For a handoff, check that the receiver got the right scope. Remove that receipt while keeping the final output correct.
If both examples pass, fix the checker or record the need for human review. Do not call the skill defective.
Correct a known missing instruction directly. Reserve search for a problem whose fix is unknown.

## Compare with a baseline

Replace `--case "$ID"` with `--baseline "$OUT"` to inspect the draft cases in that measurement's training and validation sets.
Use both flags to restrict the check to one of them. Use the full draft for a complete comparison.
The normal comparison reads only `development.json` from that directory. It cannot use older mixed reports.
It keeps the original split. It does not assign a new split or infer that a new ID is safe to test.
If a specific case is absent, check the ID, kind and draft. Do not bypass the split by naming a reserved case separately.

Report the original pair only as history, once per case. No other run may spend it as a credit.
A changed skill, loaded companion or contract invalidates the comparison for all cases.
A changed request, brief, fixture, expected result or family invalidates that case.
Proof-only edits do not change an agent attempt. Check the controls again.
The comparison does not verify the current harness or model. Every current behavior is **not tested**.
Use the original run directory for an unchanged continuation.
A fresh measurement requires separate approval. Never turn this report into a release decision.

## Recalculate a recorded grade

With permission to keep private judge input, add `--record-evidence` to the call that measures the baseline.
It applies only to new training and validation trials on that call. It cannot recover evidence from a finished baseline.
Keep the run directory private. Judge input can include the user conversation, case files and instructions.
Do not upload it or include it in an issue.

Each recorded journey has two slots in `baseline.observations`. A null slot is not replayable.
Only a complete text judgment with a passing command and a recorded environment qualifies.
The private observation binds the original grade and trial times to the case, run, system and environment.
It contains the exact judge input when that fits the size and redaction checks (`judge-input`).
Otherwise it can keep numeric grades without the prompt (`grades-only`). Neither mode asks a model to judge again.

1. Run `test` with both `--case "$ID"` and `--baseline "$OUT"`. Copy one observation hash.
2. Put `{"observation":"HASH"}` in a private JSON file, replacing `HASH`.
   To try different grades, add `"levels"` with **every** criterion ID and an integer from 1 to 4.
3. Repeat the command with `--regrade "$FILE"`, without `--check-proofs`. It verifies that observation against the index.
   The result shows the original score and the recalculation. It changes neither the measurement nor the trial count.
   A recalculation from grades alone cannot tell whether the conversation deserved those grades.

## Check a structured handoff

A simulator can give a decision as one complete user turn, for example:

```json
{"decision_id":"review-1","receiver_skill":"cook","selected_ids":["a"],"excluded_ids":["b"]}
```

The observer checks a completed Claude `Skill` call. Its skill must match and its `args` must encode that decision.
A wrong recipient, changed scope, early call or duplicate delivery fails. Missing or incomplete evidence is unknown.
No structured decision gives no receipt. Never turn an assistant's claim into proof of delivery.
The private record holds the expected and delivered IDs. Regrading reports counts, not message text.
The judge still checks what the assistant told the user.

Read `previous_journey_scores` per attempt. Required progress is the average of (level − 1) / 3 for required criteria.
Conformance needs a passing command, every required level at 4 together and no failed or unresolved observed decision.
A strict score can be positive without conformance. Neither measure is a release verdict.
