# Skillz stop codes

Read `code` in the final JSON error on stderr. A run stop can also print `stop` and next-step data on stdout.
Use the message to identify the failed check. If there is no code, use the message alone.
A code does not grant approval. Before any retry that can spend, check recorded calls and provider charges.
Do not assume a missing result means a free attempt. Use only the budget approved for the current stage.
Evidence from a refused or interrupted run does not justify promotion.

## Approval and budget

| Code | Meaning | What to do |
|---|---|---|
| `cases-missing` | No case draft exists. | Write the draft at the reported path. Start with the seed file if the stop provides one. |
| `cases-unapproved` | Case approval is missing or does not match. | Show the review page, the full case hash, and the baseline estimate. Ask for the cases and calls together, even for a reused draft. For `review`, ask again with the page and the hash in the stop. |
| `budget-unapproved` | The plan lacks approval or does not fit the cap. | Show the estimate for this stage. Ask for separate search approval after the baseline. Resize the plan if it cannot fit. |
| `budget-cap-exceeded` | The requested cap is above the ceiling. | Plan within the ceiling. Review and approve the revised plan before spending. |
| `budget-exhausted` | The approved calls or global time ran out. | Do not add spend to this run. Audit charges before approving a new run. |
| `search-underpowered` | The plan cannot fund the minimum number of proposals. | Review the smallest viable estimate if shown and obtain search approval. If no approval fits, try fewer repeats if the run permits it and review and approve the new estimate. If you change frozen inputs, such as cases, start in a new run directory with fresh review and approvals. |
| `gate-budget-exhausted` | Too few approved calls remain for the gate and replay. | Do not treat the winner as confirmed. Start a new run only with fresh approval. |
| `live-required` | The command would make live calls. | Enable live execution only after approval for this stage. |

## Cases and contract

| Code | Meaning | What to do |
|---|---|---|
| `comparison-cases` | The authored suite or grader cannot support this comparison. | Use three approved, unreserved tasks with families and assertions. Keep every grading rule. Do not subset a study. |
| `comparison-cut` | The staged file is not a single instruction cut. | Delete one block of body lines from the current skill. Stage the file outside it. |
| `comparison-check-failed` | A version failed or timed out during a native or helper check. | Inspect the named version and the check. Start fresh only after fixing the cause. |
| `comparison-incomplete` | The paired attempts are incomplete or inconsistent. | Keep the accepted version. Inspect the private evidence and get fresh approval before another comparison. |
| `brief-missing` | A journey has no user brief. | Supply a nonempty brief. |
| `case-criteria-invalid` | A judged case has malformed criteria. | Fix the named entry. Use unique IDs and one requirement per criterion. |
| `case-criteria-missing` | A judged case lacks criteria. | Add measurable criteria before review. |
| `control-prompt-names-skill` | A control prompt calls the measured skill. | Rewrite the prompt as the same task in plain words, with no `/name` and no `$name`. |
| `grading-stale` | A grading row is for another input of its case. | Draft the row again for the reported input hash, and get the user's review. |
| `grading-unreadable` | The grading file is not valid, or it holds criteria for a journey case. | Show the message. Fix the file with the user. |
| `need-requires-skill` | A companion or selected journey check requires another skill. | Use outcome cases for one skill with `need`. Use `measure` or `improve` for handoffs. |
| `case-fixture-missing` | A case refers to a fixture the runner cannot find. | Restore the named fixture or correct the case path. |
| `case-unknown` | The named case is not in the draft. | Check the ID in the development draft before planning again. |
| `case-holdout` | The named case belongs to holdout. | Select a development case. Do not move a reserved case or use its evidence for development. |
| `case-not-scored` | The run options do not score the named case. | Check the selected kinds and choose a scored development case. |
| `cases-invalid` | The draft or a case field is invalid. | Fix the named field and validate the draft. |
| `cases-too-few` | There are not enough scored cases to split. | Add independent scored cases. Review the new split before approval. |
| `cases-too-large` | The cases or their fixtures exceed the input limit. | Reduce the input size without dropping important coverage. |
| `cases-uncovered` | The draft omits an observable from the source cases. | Restore coverage before asking for approval. |
| `evals-unreadable` | The runner cannot load the evals or their fixtures. | Fix the named path or data, then validate again. |
| `evals-missing` | The skill has no evals to review. | Write `evals/evals.json` or `evals/journeys.json`, then build the page. |
| `expected-missing` | A scored case has no expected result. | Add the expected result for that case kind. |
| `expected-invalid` | A case that uses `exact-json` has invalid JSON text in `expected_output`. | Set `expected_output` to valid JSON text for that case. |
| `journey-checks-invalid` | A journey case has invalid checks. | Fix the checks on the named case and validate the draft. |
| `journey-checks-unsupported` | The runner cannot read task steps from this adapter. | Select a task adapter that records steps. Keep the checks intact. |
| `journey-expected-invalid` | The journey's expected result has invalid fields or values. | Fix the named field. Start a new run if the case was already frozen. |
| `contract-audit-unsupported` | The runner does not support audit-graded kinds. | Stop and report the limitation. If you change the grader, review and approve a revised contract before running it. |
| `contract-capture-unsupported` | The adapter cannot show the required capture files to the judge. | Use a judge adapter that supports capture. Keep the output check intact. |
| `contract-checks-invalid` | A journey kind has invalid checks. | Fix the checks on the named kind and validate the contract. |
| `contract-exists` | Scaffolding would overwrite a contract or gate. | Inspect the existing files and revise them deliberately. |
| `contract-family-unknown` | A contract names a family absent from the selected cases. | Reconcile the family names and review the plan again. |
| `contract-gate-editable` | The editable set includes a grading gate. | Keep the gate out of the editable set. |
| `contract-gate-invalid` | The grader gate's path, file, or command is invalid. | Fix the named gate and validate it offline. |
| `contract-harness-phrases` | The contract has missing or invalid harness phrases. | Fix the harness phrase list described in the error. |
| `contract-kinds` | The case kind declaration or selection is invalid or ambiguous. | Fix the declared kinds or name the intended scored kinds. |
| `contract-missing` | No contract exists at a supported location. | Draft a contract for review before measuring. |
| `contract-pillars-removed` | The contract still declares the removed pillars field. | Remove that field and put the criteria on the cases. |
| `contract-rubric-field` | A rubric field is not available to the grader. | Use only fields the grader provides. |
| `contract-statistics-invalid` | A promotion setting is invalid. | Fix the named setting before review. Do not relax it to pass an existing run. |
| `contract-surface` | The declared tool or file surface cannot be applied as written. | Fix the named declaration. Keep the files that configure the surface read-only. |
| `contract-surface-missing` | A declared tool or agent file is missing. | Restore the named file or review the corrected contract. |
| `contract-surface-unsupported` | The adapter cannot enforce the declared surface. | Choose a compatible adapter. Do not drop controls to get a run. |
| `contract-unapproved` | The contract is not approved. | Ask the user to approve it. Do not mark it approved on their behalf. |
| `contract-unreadable` | The contract could not be read or parsed. | Fix the file at the reported location and validate it. |
| `design-invalid` | The file of design choices and wrong answers has a wrong field, or names a family that no case has. | Fix the named field or family. Build the page again, and ask for approval of the new hash. |
| `nomination-coverage` | The scored cases do not cover `--nominate-on`. | Require the named criterion on a training journey and in at least two validation families. Each scored validation case must be a journey with a required criterion. Review the revised draft, or omit `--nominate-on`. |
| `review-changed` | A probe needs review, or the inputs differ from the plan. | Review the cases, contract and commands with `plan --multi-pass`. For a cut, use `review` and the comparison preview instead. Pass only the trusted hash with `--reviewed-plan`. |

## Baseline, search, and confirmation

| Code | Meaning | What to do |
|---|---|---|
| `baseline-contract-rejected` | The original skill fails the frozen contract check. | Fix the skill or contract. Start a new run after review. |
| `baseline-check-timeout` | The original skill's sandbox check timed out twice. | Diagnose the slow check. Resume in the same directory if only a retry is needed. |
| `baseline-faulted` | Some seed evaluations have no score. | Check charges and the message before retrying. Do not repeat unresolved reviewed attempts. |
| `cases-gain-unreachable` | Even the best possible validation gain cannot meet the promotion rule under the recorded assumptions. | Report family headroom and the noise floor. Do not resume, export, or pick a new seed from holdout failures. Review harder or better split validation cases in a new run. |
| `cases-too-easy` | A development family is at the headroom ceiling. | Report the saved baseline and the passing and failing families. For a mixed suite, suggest a separate regression suite for passing families. Do not export, resume, or ask a new question. Only on a new optimization request, review harder cases in a new directory and apply the baseline approval rules. Do not use holdout evidence. |
| `cases-unscorable` | A setup fault left seed repeats unscorable. | Report the affected cases. Fix the setup in a new run. Do not treat the zeros as verdicts. |
| `development-incomplete` | Reviewed development observations are missing or inconsistent. | Inspect the observations before search. Do not fill gaps from another run. |
| `comparison-mismatch` | Two development baselines differ in the setting that `data.field` names. | Do not compare them or edit a record. Measure both versions with the same settings, after fresh approval. |
| `comparison-unavailable` | The evidence or a seed hash of a development baseline could not be verified. | Check both run directories and the seed hashes in your notes. Do not take a hash from the directories or fill missing trials. |
| `development-unresolved` | A reviewed attempt started but has no usable result. | Check provider charges. Do not retry that attempt automatically or reuse it as evidence. |
| `holdout-faulted` | Failed holdout evaluations left no scored pair. | Wait for provider recovery. Check charges and the remaining approval before resuming in the same directory. |
| `proposal-build-failed` | The proposal build crashed. | Fix the reported cause before resuming. If frozen inputs must change, start a new run instead. |
| `proposer-faulted` | The proposer raised an error. | Fix the reported cause before resuming. Do not reuse a failed proposal as evidence. |
| `search-failed` | Every search evaluation failed. | Diagnose the model or harness. Check charges before approving a new run. |
| `search-faulted` | A streak or majority of evaluations failed, or reflection calls repeatedly failed. | Fix the cause or wait for the provider. Resume in the same directory only within the existing approval. |
| `tokens-not-ready` | Reviewed observations do not support a token search. | Meet the behavior requirements on both trials. Record task usage and set a token saving target before requesting token search. |
| `winner-check-timeout` | The winner's sandbox check timed out twice in the gate or replay. | Diagnose the slow check, then resume in the same directory if a retry suffices. Do not claim confirmation yet. |

## Harness and isolation

| Code | Meaning | What to do |
|---|---|---|
| `candidate-name-taken` | The candidate skill name collides with a visible skill. | Resolve the collision before running. Do not evaluate the other skill under this name. |
| `codex-version-unsupported` | The installed Codex version is not supported. | Use a supported version before running. |
| `credential-changed` | Claude login verification or safe restoration failed. | For an interruption, check charges and log in again. Do not resume or reuse its evidence. A completed result with a close warning remains valid for export. |
| `codex-catalog-unavailable` | Codex did not return a readable model catalog. | Check `codex debug models` before retrying. |
| `effort-unsupported` | The selected model does not offer this effort. | Select a supported effort or model before starting a run. |
| `environment-differs` | The harness environment differs from the one checked or recorded. | Restore the matching environment or use a new run. |
| `harness-changed` | The selected harness differs from the recorded one. | Restore the recorded harness or start a new run with fresh approval. |
| `harness-missing` | The runner cannot find the selected harness executable. | Put a supported installation on the path. |
| `harness-required` | No harness was selected. | Select a harness or pass a harness configuration. There is no default. |
| `host-not-ready` | Required host checks failed. | Report and fix each failed check before running. |
| `isolation-failed` | The harness could not verify the isolated surface. | Stop. Fix isolation and use a new directory. Do not reuse interrupted evidence. |
| `isolation-removed` | The configuration asks for a removed isolation option. | Use a supported isolated setup. |
| `journey-unsupported` | The adapter cannot run multi-turn cases. | Choose an adapter that supports journeys. Do not substitute single-turn results. |
| `control-unsupported` | The task adapter cannot run a trial with no skill. | Choose an adapter that the message names. |
| `routing-unsupported` | The task adapter cannot report which skill a prompt started. | Choose an adapter that the message names, or run without the routing probe. |
| `login-missing` | The selected harness lacks a usable login. | Ask the user to log in locally. Do not request credentials in chat. |
| `model-unsupported` | The harness does not support the selected model. | Choose a supported model and review the plan again. |
| `network-isolation-failed` | The sandbox can reach the network or the probe cannot verify that it is blocked. | Repair isolation before running. Do not fall back to unsandboxed execution. |
| `nono-removed` | The configuration asks for the removed nono backend. | Use a supported isolated setup. Start a new run if the backend was frozen. |
| `preflight-leak` | The login preflight found unintended visibility. | Fix the reported isolation problem before any measurement. |
| `preflight-timeout` | A live model call timed out in preflight. | Check charges before retrying. A resume in the same directory repeats preflight. |
| `prerequisite-unavailable` | A task or grader prerequisite failed in the task sandbox. | Check the named tool or probe in the selected environment. Do not score the answer or bypass isolation. |
| `sandbox-read-invalid` | A requested read root is missing or unsafe. | Fix the named root. On resume, restore the safe recorded path or start a new run. |
| `sandbox-unavailable` | The sandbox cannot start. | Fix the reported host prerequisite. Do not run without isolation. |

## Files, builds, and records

| Code | Meaning | What to do |
|---|---|---|
| `build-failed` | A required target or the frozen winner will not build. | Diagnose the build error. Use a new directory if the winner no longer builds. |
| `clock-skew` | The clock is earlier than the recorded start beyond tolerance. | Correct the clock or start a new run. Do not edit the timestamp. |
| `editable-build-file` | The editable list includes a build control or archive. | Remove it from the editable list. Edit eligible source instead. |
| `editable-frozen` | The editable list includes a frozen file. | Remove it from the editable set. |
| `editable-needs-cli` | Prose mode cannot edit the named non-Markdown files. | Remove those files or review an eligible prose and CLI plan. |
| `export-engine-unverified` | The evaluator changed and a matching replay does not verify the patch. | Start a new run. Do not export on the old evidence. |
| `export-into-target` | The export destination is inside the skill. | Choose a separate directory. |
| `export-path-escapes` | A patch path escapes the allowed target. | Do not apply the patch. Diagnose the path and use a safe run. |
| `frozen-file-too-large` | Frozen data exceeds a file or total size limit. | Reduce the input outside the run and plan again. |
| `helper-file-missing` | A declared helper or editable file is absent. | Restore the named file or correct the declaration. |
| `helper-frozen` | The helper cannot be edited in this mode. | Use prose mode if no helper edit is needed. Otherwise use an eligible helper. |
| `helper-missing` | The CLI edit plan has no eligible helper or source. | Add an eligible helper or plan a prose-only edit. |
| `hidden-file` | A candidate path includes a hidden component. | Keep hidden files out of the candidate. |
| `out-inside-target` | The run directory is inside the skill. | Choose a private directory outside the skill. |
| `out-unsafe` | The run directory is unsafe, shared, or not owned by you. | Use a new private directory that you own. |
| `outcome-identity` | The stored case or candidate hash does not match the selection. | Check the run, case, and arm. Use an intact matching record. Do not edit the hashes. |
| `outcome-list` | The run record lacks a list of outcomes. | Use a complete, intact record. Do not add missing outcomes by hand. |
| `outcome-repeat` | A stored repeat is not a nonnegative integer. | Use an intact record. Do not renumber repeats. |
| `outcome-repeat-duplicate` | Two outcomes for the same case and arm have the same repeat number. | Do not pick one or delete a row. Use an unambiguous record. |
| `outcome-repeat-missing` | A validation outcome lacks a repeat number. | Use a complete record. Do not infer the number from row order. |
| `outcome-split` | The stored split differs from the frozen case split. | Check that the outcomes and cases come from the same run. Do not change the split. |
| `partial-run` | A named check or cut comparison cannot act as a suite baseline. | Use a separate reviewed suite run for search or confirmation with explicit approval. Do not export or promote a partial run. |
| `package-too-large` | Candidate text exceeds the package limit. | Reduce candidate content before trying again. |
| `prompt-components-missing` | There is no editable Markdown for search. | Select eligible Markdown for the plan. |
| `reflection-record-exists` | A reflection record already occupies that path. | Preserve it. Check the run state before any retry. |
| `reflection-record-failed` | The reflection record could not be written. | Fix the storage fault. Check the run state and charges before retrying. |
| `replay-git-unavailable` | Git is not available for replay. | Make Git available before retrying. Do not claim replay passed. |
| `reserved-name` | A candidate uses a name reserved by the runner. | Rename or remove the conflicting file before planning again. |
| `run-config-differs` | A setting differs from the frozen run. | Use the original setting or approve a new run. |
| `run-in-progress` | Another process holds the run lock. | Wait for that process. Do not remove the lock or start a duplicate run. |
| `run-directory-in-use` | The directory holds a measurement run or another `need` run. | Give this call its own private directory. |
| `need-run-closed` | The directory holds a `need` run, and `run` cannot continue it. | Give `run` its own private directory. |
| `need-run-incomplete` | The `need` run in the directory did not complete and cannot resume. | Start `need` again in a new private directory. Ask for a new approval before a live run. |
| `need-record-newer` | The kept record of this harness, model, kinds, and case set is newer than the record of this run. | Keep the newer record. Add `--no-keep` to read the result of this run, or run `need` again in a new directory. |
| `need-records-locked` | Another process holds the lock of the kept records. | Wait for that process, then run the same command again. It makes no model call. |
| `need-records-read-only` | The run cannot write the kept records of the skill. | Make the `evals/` directory writable, or add `--no-keep`. No model call ran. |
| `need-records-too-large` | The merged records would exceed 1,000,000 bytes. The kept file did not change. | Ask the user to archive older records. Retry `need` with the same completed run. It makes no model call. |
| `need-records-unreadable` | The kept `need` records of the skill are not valid. | Show the message. Fix the file with the user. Do not delete it. |
| `run-record-tampered` | A record, frozen file, observation, or count failed an integrity check. | Do not edit or reuse the record. Start a new run in a new directory. |
| `run-schema-old` | The record lacks fields the current runner requires. | Use a new run. Do not patch the old record to resume. |
| `run-terminated` | A terminal harness failure already ended the run. | Read the original failure code. Keep the interrupted run for diagnosis only. Check charges before approving a new run. |
| `runtime-ignored` | The `SKILL.md` of the skill or a companion names `scripts/fromargs.pyz`, but Git ignores that file, so a clone lacks it. | Track the file in Git, then plan again. |
| `site-layer-drift` | The recorded source build environment no longer matches. | Start a new run. Do not reuse the stale layer as evidence. |
| `site-layer-failed` | The runner could not prepare a source build environment. | Fix the reported dependency or build setup and plan again. |
| `target-not-built` | The skill or a companion lacks an archive that it runs. | Build the named target, or install the shared runtime, before running. |
| `validation-policy-differs` | The requested validation policy differs from the frozen one. | Use the recorded policy or approve a new run. |
| `wedge-config-invalid` | The target build configuration is invalid or unreadable. | Fix the reported configuration and validate the plan. |
| `wedge-source-unreadable` | The runner cannot read source required by a build target. | Restore the named source and check the build before running. |

## New CLI proposals and command use

| Code | Meaning | What to do |
|---|---|---|
| `new-cli-bad-name` | The proposed module name is invalid or reserved. | Choose a valid, unused name. |
| `new-cli-extra-key` | The proposal has an unexpected key. | Remove the extra key. |
| `new-cli-malformed` | The proposal has an invalid shape or value. | Correct the structure named in the message. |
| `new-cli-missing-key` | The proposal omits a required key. | Supply the missing field. |
| `new-cli-module-size` | The proposed module violates a size limit. | Simplify the module within the limit. |
| `new-cli-name-collision` | The proposed target name already exists. | Pick an unused target name. |
| `new-cli-no-main` | The module has no required entrypoint. | Provide the required top-level `main`. |
| `new-cli-package-collision` | The module or package would collide with an existing source path. | Choose a nonconflicting name. |
| `new-cli-second-target` | The proposal tries to add more than one target. | Keep only one new target. |
| `new-cli-syntax` | The proposed Python does not parse or compile. | Fix the named syntax error before submitting the proposal. |
| `new-cli-unavailable` | This run cannot add a new CLI target. | Use eligible editable inputs. Do not force a target into the frozen plan. |
| `new-cli-undeclared-import` | The proposed module imports an undeclared dependency. | Use the standard library or already declared dependencies. |
| `command-removed` | The CLI no longer accepts that command. | Use the current run and export procedure. |
| `usage` | A command argument or input is invalid. | Correct the named input. Read the command help if needed. |
| `watch-port` | The local watch server could not bind the port. | Select a free local port. This does not require a new evaluation. |

## Notices

These codes report login changes. They are not terminal stops and do not grant approval to repeat a run.

| Code | Meaning | What to do |
|---|---|---|
| `credential-refreshed` | Claude refreshed its login and the runner restored that update. | Report the notice if needed. Do not repeat the run because of it. |
| `credential-rotated` | Another process replaced the Claude login during the run. | Report the notice if needed. Follow the run's actual result. |
