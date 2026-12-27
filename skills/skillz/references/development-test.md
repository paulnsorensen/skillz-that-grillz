# Check a development case

Use this procedure for `/skillz test <skill directory>`. Do not start a run, change files or invoke the audit protocol.
In autoimprove, optionally check a draft case before the offline plan for a reviewed baseline.
After a reviewed baseline, you can also inspect its saved development results without measuring again.
Ask for the draft path and a development case ID or the private directory of a completed baseline.
Never choose a reserved confirmation case. Use the same `--kind` as the planned measurement.

```bash
python3 "$SKILLZ/scripts/skillz-experiment.pyz" test --target "$TARGET" --draft "$DRAFT" --case "$ID" --kind journey
```

A one-case draft is enough. This checks draft structure, not the full split or suite coverage.
It does not run a grader or invoke a model. A successful assessment is not a successful trial.
With a draft contract, use only this single-case check. Report the `contract-unapproved` warning.
Review and approve the contract before using `--baseline`, `--regrade`, or starting a run.
Check setup before spending. `case-fixture-claude-config` flags a possible shell write to `$HOME/.config`, read-only on Claude Code for Linux.
The check scans direct redirects in `.sh` and `.bash` inputs. It never runs them. Silence does not prove setup works.
Verify the starting files and diff under the intended restrictions. Fix the fixture, not the sandbox.
For a Git fixture, compare `git ls-files --stage` and `git status --porcelain --untracked-files=all` with the intended starting state.
Include the installed skill directories in the rehearsal. A matching diff can still hide extra untracked files.
In a disposable repository at the workspace root, use `.git/info/exclude` for `/.agents/` or `/.claude/` only when the runner owns the entire directory.

## What to test offline

Write offline tests only for executable code the skill ships in `scripts/`. The Skillz runner is such code.
Move fixed work into a script (see the fromargs guidance in `SKILL.md`) and test the actual command.
Only a live run tests the skill's instructions. Do not write fake transcripts.
Before recommending search, review the saved development results for **each required behavior**.
For a handoff, check that the receiver got the right scope.
If the checker accepts an incorrect result, fix the checker or record the need for human review. Do not call the skill defective.
Correct a known missing instruction directly. Follow `SKILL.md` § Evals first for that edit. Reserve search for a problem whose fix is unknown.

## Compare with a baseline

Replace `--case "$ID"` with `--baseline "$OUT"` to inspect the draft cases in that measurement's training and validation sets.
Use both flags to restrict the check to one of them. Use the full draft for a complete comparison.
The normal comparison reads only `development.json` from that directory. It cannot use older mixed reports.
It keeps the original split. It does not assign a new split or infer that a new ID is safe to test.
If a specific case is absent, check the ID, kind and draft. Do not bypass the split by naming a reserved case separately.

Report the original pair only as history, once per case. No other run may spend it as a credit.
A changed skill, loaded companion or contract invalidates the comparison for all cases.
A changed request, brief, fixture, expected result or family invalidates that case.
The comparison does not verify the current harness or model. Every current behavior is **not tested**.
Use the original run directory for an unchanged continuation.
A fresh measurement requires separate approval. Never turn this report into a release decision.

## Recalculate a recorded grade

With permission to keep private judge input, add `--record-evidence` to the call that measures the baseline.
It applies only to new training and validation trials on that call. It cannot recover evidence from a finished baseline.
Keep the run directory private. Judge input can include the user conversation, case files and instructions.
Do not upload it or include it in an issue.

Each recorded journey has two slots in `baseline.observations`. A null slot is not replayable.
Only a complete text judgment with a passing command, no `null` check, and a recorded environment qualifies.
The private observation binds the original grade and trial times to the case, run, system and environment.
It contains the exact judge input when that fits the size and redaction checks (`judge-input`).
Otherwise it can keep numeric grades without the prompt (`grades-only`). Neither mode asks a model to judge again.

1. Run `test` with both `--case "$ID"` and `--baseline "$OUT"`. Copy one observation hash.
2. Put `{"observation":"HASH"}` in a private JSON file, replacing `HASH`.
   To try different grades, add `"levels"` with **every** criterion ID and an integer from 1 to 4.
3. Repeat the command with `--regrade "$FILE"`. It verifies that observation against the index.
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
