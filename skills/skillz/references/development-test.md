# Check a development case

Use this procedure for `/skillz test <skill directory>`. Do not start a run, change files or invoke the audit protocol.
In autoimprove, optionally check a draft case before the offline plan for a reviewed baseline.
After a reviewed baseline, you can also inspect its saved development results without measuring again.
Ask for the draft path and a development case ID or the private directory of a completed baseline.
Never choose a reserved confirmation case. Use the same `--kind` as the planned measurement.

```bash
python3 "$SKILLZ/scripts/skillz-experiment.pyz" test --target "$TARGET" --draft "$DRAFT" --case "$ID" --kind journey
```

A one-case draft is enough. This checks draft structure and proof references, not the full split or suite coverage.
The default does not read proof trees or run a grader. It does not invoke a model.
With a draft contract, use only this single-case check. Report the `contract-unapproved` warning.
Review and approve the contract before using `--check-proofs`, `--baseline`, `--regrade`, or starting a run.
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

## Explain the result to the author

Give the case ID, selected `kind` and `controls`. Report the `missing` sides by kind, even when `ok` is true.
Say whether you checked only references or ran the trusted grader. Name the sides it actually scored. Give one next step.

| `controls` | What the check shows | Next step |
| --- | --- | --- |
| `not-checked` | The check inspected references only. | Review the examples and command before requesting a trusted check. |
| `incomplete` | At least one reference is missing. With `--check-proofs`, the grader scores any supplied side. | Add the missing `pass` or `fail` example. |
| `unsupported` | The selected grader has no command to score examples. | Review the examples by hand. |
| `error` | A proof check failed, possibly before scoring. | Inspect the reported reference, fixture, command or score. |
| `checked` | The grader verified this pair: `pass` scored 1 and `fail` scored 0. | Review which requirements the pair covers. |

For each proof finding, cite its `file`, `pointer`, `data.side` and `data.reference` when present.
Report `data.expected` and `data.observed` for a score mismatch. The scores alone reveal neither the cause nor a helper's exit status.

> `swapped` (`task`, `error`): The grader scored both examples from `cases.draft.json`.
> `/2/proof/pass` (`evals/proofs/bad`): expected 1, observed 0.
> `/2/proof/fail` (`evals/proofs/good`): expected 0, observed 1.
> Cause unknown. Check the example paths and the grader's rule. Agent behavior: `not-tested`. Live calls: 0.

Explain `live_calls: 0` and `behavior: not-tested`: this check ran neither an agent trial nor a judge.
For a recorded attempt, separate these questions. Mark missing evidence **unknown**, not skipped or successful.

- **Discovery:** Did the agent select the skill or did someone invoke it explicitly? Explicit invocation does not test discovery.
- **Process:** Which instructions did the agent follow? A helper marker shows only that the helper ran.
- **Result:** Which requirements did the delivered work meet? Cite the output or recorded grades for each claim.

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
