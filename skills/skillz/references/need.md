# Measure the need for a skill

`need` runs each selected case with one skill and with no skill.
The answer is a measurement on these cases. The runner gives no verdict.
Read this file for `need <path>`, and for `add` after its improve pass.

Use cases with outcomes both arms can achieve. Use `measure` or `improve` for handoffs that need companion skills.

In each command, `<need>` is `python3 <this-skill-directory>/scripts/skillz-experiment.pyz need`.
The runner has no default harness. Pass `--harness <name>` to each `<need>` command. `need` accepts `claude` or `codex`.
Name the host that the user measures.

## Steps

### 1. Size the run

Make one run directory `RUN` with `mktemp -d`. Keep it for the whole mode.
Use the model that the user names. With no name, use the model of this session and say so in step 3.

```sh
<need> --target <path> --out RUN --model <model> --harness <name>
```

Run it with no approval. This call makes no model call.
It stops and prints JSON. Read the `stop` or `code` key.

### 2. Draft the missing rows

Do this step for each of these cases:

- The stop is `case-criteria-missing` or `grading-stale`. Its `data.cases` list names each case and its `input_hash`.
- A `skipped` case has the reason `not-applicable`. Its row in the list holds its `input_hash`.

A row of `evals/grading.json` has this shape:

```json
{"version": 1, "cases": {"<case id>": {"input_hash": "<hash>", "criteria": [], "control_prompt": "<text>"}}}
```

- Write `criteria` for a task case. Follow the criteria drafting reference that the `need` mode section of SKILL.md names.
- Write no `criteria` for a journey case.
- Add a `control_prompt` to a case whose request names the skill.
  It is the same task in plain words. It holds no `/name` and no `$name`.

Show the draft rows and get the user's review. Then write the file.
Do step 1 again. A later stop can show a `skipped` case that the first stop did not show.
Stop when the stop is `cases-unapproved` and no `not-applicable` case lacks a `control_prompt`.

### 3. Ask one approval

Show the `question`, the `suite_hash`, and the `estimate` of the stop.
Read `trial_plan` at either approval stop. It lists the cases by ID, the effective grading rules, control prompts,
roles, skill snapshot, arms, repeats and record paths. Routing prompts are separate from the scored cases.
The private `RUN/need.json` keeps this plan. Only the summary goes into the skill. With `--no-keep` the plan has no `kept_record`.
The suite hash covers the selection and grading rules. It does not lock the model, skill files or record paths.
Confirm those choices before spending.
The estimate holds `control_retries`: a control trial that touches a skill runs again one time.
Those calls run only in that event, and the budget must cover them.
The question also names the file that the run writes in the skill.
Ask ONE approval for the suite and the call budget. Do not start a live run before the user approves.
The approval does not lock the skill snapshot.
If the user declines, stop the mode. Report that no measurement ran.

### 4. Run

```sh
<need> --target <path> --out RUN --model <model> --harness <name> --live --approve-cases HASH --approve-budget CALLS
```

`HASH` is the `suite_hash`. `CALLS` is `estimate.calls`.
A complete run writes its `record` object into `evals/need.json`.
The record lists the sorted IDs of the cases that ran in `case_ids`. Skipped cases are not in this list.
It replaces only the record of the same harness, model, kinds, and exact case set, with or without `--routing`.
The model is the observed model, or else the requested model.
Claude reports the observed model. Codex reports none, so a Codex record uses the requested model.
A record never replaces a newer record.
It keeps the other records and the `decision` object. A record with no `routing` keeps the earlier `routing`.
A failed probe does not replace an earlier `measured` or `not-applicable` `routing`.
An earlier measurement keeps its own date, prompt hash, and catalog hash. It is not a new measurement.
Do not write `evals/need.json` by hand.
Add `--no-keep` to each `<need>` command only when the user wants no change in the skill directory.

### 5. Report

Show these items from the output:

- The `report` text.
- The answer and its reason, with the words "on these cases".
- The two cost lines of the report. The arm line covers the task calls of the trials, without `voided` attempts.
  The run line covers every call. Do not give the arm dollars as the price of the run.
  An `unknown` run cost means that some calls reported no cost. Codex reports none.
  A routing trial that starts a tool reports none. Do not estimate the missing part.
  The dollars are an estimate by the host CLI, not a bill.
- The `comparison` with the newest record for another model on the same harness, kinds, and exact case set,
  or that no such record exists. A model change also requires the same suite and skill hashes.
- The path in `kept`.
- The `touched` list of each trial in `trials` with the status `control-contaminated`.
  Each entry names the `tool` and the `input` that touched a skill. The run directory keeps the list in `need.json`.
- The `voided` list of a trial, when it has one. The control touched a skill in its first attempt and ran again one time.
  The score is that of the last attempt.

Tell the user that they can record `keep`, `shorten`, or `retire` in the `decision` object.
Its keys are `choice`, `reason`, and `revisit`.
Only a person writes `decision`. Never write or change it.

Only offer a prompt shortcut if this completed run reports `not-needed` on these cases.
Confirm the result still covers the same skill, case set, harness and model.
Never offer it for `harmful`, an uncertain answer, a preview, a declined run or an old record.
For `harmful`, show which tasks got worse. Do not present a failure as a convenience.

Ask: “Would you still use a short command to avoid typing the full request?”
If the user declines, stop the shortcut work. A yes gives consent to discuss a cut, not to edit, spend or deploy.
Keep `need` read-only apart from its agreed records.
If the user accepts, follow § Mode: improve in `SKILL.md` to propose one cut.

## Kinds and routing

Run the kind `task` alone by default.
Add `--kind <journey kind>` only when the user asks for a journey kind.
Add `--routing` only when the user asks for routing. It probes each `trigger` and `near-miss` prompt.
Keep the same flags on every call of one run.

- `--routing` changes the suite hash. A run with it and a run without it are not comparable as a model change.
  Choose one form for a skill and keep it.
- Only the opening request of a journey reaches the control arm as the reviewed text.
  A journey brief or a simulated user turn that names the skill reaches the control arm unchanged.
  The report cannot detect it.
- `need` rejects a selected journey check that requires another skill. A `before.first` check can still
  offer a skill-free option, such as `said:ready`. Review criteria and gate commands yourself: they must not
  require any skill. The runner does not infer requirements from text or commands.

## Stop codes

| Stop | Fix |
| --- | --- |
| `harness-required` | Add `--harness <name>`. The message lists the supported harnesses. No model call ran. |
| `need-requires-skill` | Use a single-skill contract and grade outcomes both arms can achieve. Use `measure` or `improve` for handoffs. |
| `cases-unapproved` | Ask the approval of step 3. |
| `budget-unapproved` | Pass `estimate.calls`, or more, to `--approve-budget`. |
| `live-required` | Add `--live` after the approval. |
| `case-criteria-missing`, `grading-stale` | Do step 2. |
| `case-criteria-invalid` | Fix the named criterion. Follow the criteria drafting reference. |
| `control-prompt-names-skill` | Remove `/name` and `$name` from the control prompt. |
| `grading-unreadable`, `need-records-unreadable` | Show the message. Fix the file with the user. |
| `need-record-newer` | Show the message. Keep the newer record. Add `--no-keep` to read the result of this `RUN`, or run `need` again in a new `RUN`. |
| `need-records-locked` | Wait for the other keep to end. Then run the same command again. |
| `need-records-read-only` | Make the `evals/` directory writable with the user, or add `--no-keep`. No model call ran. |
| `need-records-too-large` | The kept file did not change. Ask the user to archive older records. Retry `need` with the same completed `RUN`. It makes no model call. |
| `cases-missing` | Do step 2 for each `not-applicable` skip. Move the case files of a `files-under-skills` skip out of `skills/`. Or add cases of the selected kinds. |
| `expected-missing`, `expected-invalid` | Give the case a valid expected value. For `exact-json`, set `expected_output` to JSON text, for example `"null"` for a JSON null. |
| `contract-kinds` | Name a declared kind, or change the contract with the user. |
| `control-unsupported`, `routing-unsupported`, `journey-unsupported` | Choose a `--harness` that the message names. |
| `contract-capture-unsupported` | Use a judge adapter that can show the required capture files. |
| `review-changed` | Fix the selected grader or capture command. The runner resolves executables on the sandbox path `/usr/bin:/bin` and must be able to verify the executable and any external script it runs. |
| `need-run-incomplete`, `run-directory-in-use` | Make a new `RUN` with `mktemp -d`. |
| `out-inside-target` | Make `RUN` outside the skill directory. |

Report any other stop with its message. Do not retry a failed live run without a new approval.

## After add

`add` runs these steps after its improve pass and before its deploy step. That improve pass does not deploy.

1. Check that each task case of `evals/evals.json` has a `family`. `add` wrote it before the user approved the set.
   The family is the behavior that the case tests, in kebab case.
   Cases that test the same behavior share one family.
   If one is missing, write it and get a new approval of the set.
2. Do steps 1 to 5 on the task cases. Step 4 writes the record to `evals/need.json`.
3. Show the report before the deploy step.
4. If the answer is `not-needed` or `harmful`, ask the user whether to deploy.
   Do not decide for the user.
5. If the user declines the approval of step 3, continue to the deploy step.
   Report that no measurement ran.
6. Deploy only the version the user separately approves. Declining a shortcut does not decide deployment.

Done means: `evals/need.json` holds the record of the run, or the report says that no measurement ran.
