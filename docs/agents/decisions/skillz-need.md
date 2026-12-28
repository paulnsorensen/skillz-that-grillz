# skillz need decisions

These records define `need`: a measurement that answers "does this skill beat no skill at all, on these cases, on this model?". They build on the proposed records of `skillz-no-skill-control.md` and on its proof run. Issue #933 tracks the work. Layer 1, the runner, is built; the skill surface, the journey control, and the routing probe are later layers.

## Records

### ADR-001: `need` is a measurement run of its own  [status: accepted]

- **Context:** `skillz-no-skill-control.md` ADR-006 put the control on `test --measure --control absent`. PR #927 removed the `test` command, and PR #895 is not merged. A baseline run needs a case draft, a split, and about 11 cases in 4 families, because those minimums protect a search verdict.
- **Decision:** The CLI gets the command `need`, and the `/skillz` skill gets the mode `need <path>`. A `need` run reads the task cases of `evals/evals.json` and the reviewed criteria of `evals/grading.json`. It uses no case draft, no split, and no size minimum. It edits nothing and never searches: `run` stops with `need-run-closed` on a `need` directory, and `need` stops with `run-directory-in-use` on a `run` directory. A run that did not complete does not resume.
- **Alternatives:** A `--control` flag on `run`: rejected, because a measurement would inherit the split and the minimums. Wait for PR #895: rejected, because the work does not need it. A paid step in `audit`: rejected, because `audit` spends nothing.
- **Consequences:** This record replaces ADR-006 of `skillz-no-skill-control.md`. PR #895 and `need` both read `evals/grading.json`; the row shape stays compatible, and the second one to merge rebases.

### ADR-002: Two arms, and the control gets no part of the skill  [status: accepted]

- **Context:** The proof run showed that the task transport runs with no skill and that the host then lists zero skills. `skillz-no-skill-control.md` ADR-001 gave the control "the same companions", but a companion is a staged skill, and the same record requires an empty listing.
- **Decision:** A `need` run has the arms `skill` and `control`, and no placebo arm. Each arm runs each case 2 times. The control call stages no skill, no companion, no agent, and no MCP server of the contract surface. Its prompt holds no invocation line, no load step, and no load marker. The tools, the sandbox, the case files, and the grader are the same in both arms. The record lists what only the skill arm had (`skill_only`), and the report prints it. Absence has two checks: a listed skill stops the run with `isolation-failed`, on Claude from the init event and on Codex from a skill listing before the call; a trace that holds a `Skill` call or a `skills/` path marks the trial `control-contaminated`.
- **Alternatives:** A placebo skill of equal length: rejected by the owner, because the control already compares the skill with a short plain request. Stage the companions in both arms: rejected, because the control would list skills, and the absence check would lose its meaning.
- **Consequences:** A skill with companions is measured with them against none. A case with a file under a `skills` directory is skipped as `files-under-skills`. The judge of a `need` skill trial does not see the commands that read the staged skill directory. This hides the load step only. The answer text and the output files can still show which arm ran. This record changes the companion line of `skillz-no-skill-control.md` ADR-001.

### ADR-003: A reviewed control prompt replaces a request that names the skill  [status: accepted]

- **Context:** Many task requests call the skill by name (`/de-slop this file`). Without the skill, that request is a different task. `skillz-no-skill-control.md` ADR-001 left such cases out, which removed most cases of some skills.
- **Decision:** A request names the skill when it holds the skill name as a whole word, with or without a leading `/` or `$`. For such a case, the row of the case in `evals/grading.json` holds a `control_prompt`: the same task in plain words, written or approved by a person. The control arm sends it, and the skill arm sends the request unchanged. A case that names the skill and has no `control_prompt` runs in neither arm and is listed as `not-applicable`. A `control_prompt` that holds the command form stops the run with `control-prompt-names-skill`. The runner never writes or rewrites a request.
- **Alternatives:** Remove the command by rule: rejected, because the rest of the request often depends on the skill. One summary line per skill in front of each request: rejected, because it is a small skill and not a control.
- **Consequences:** The control prompt is part of the suite hash, so a changed prompt needs a new approval. A poor rewrite makes the control weaker or stronger; the review at approval is the only guard.

### ADR-004: The runner writes the run directory, and the skill keeps one record per model  [status: accepted]

- **Context:** A run writes nothing into the skill directory. A check on a later model version needs the earlier result.
- **Decision:** The runner writes `need.json` to the run directory. The `/skillz need` mode copies its `record` object into `evals/need.json` in the skill, one record per harness and model key. The model key is the observed model, or the requested model when the adapter reports none. The record holds the harness, the host CLI version, the engine hash, both model names, the judge model, the effort, the suite hash, the skill hash, the date, the family rows, the answer, the skipped cases, the control counts, and the cost. A later run reads `evals/need.json` and compares with the newest record of the same harness and another model key. It calls the difference a model change only when the suite hash and the skill hash are equal. If not, it says that the results are not comparable and names what differs. It also names a different judge model, effort, engine hash, or host CLI version. The built-in judge follows `--model`, so a run on a new model also changes the judge unless both runs pass the same `--judge-model`; the report names that difference and does not hide it.
- **Alternatives:** Local state under XDG: rejected, because the result would not travel with the skill. The runner writes into the skill: rejected, because no run does.
- **Consequences:** The suite hash covers the invocation, the graders, the helper, and the surface of the contract, because the skill hash does not cover the contract file. A contract change then shows as a suite change, not as a model change. With a supplied harness configuration, the record holds the task model, the effort, and the judge model of that configuration. For a suite with a command grader, the suite hash binds the grader files as this machine resolves them. A record from another machine can then show as not comparable. `evals/need.json` can also hold a `decision` object that only a person writes; the runner never reads or writes it.

### ADR-005: Findings per family, and one answer line "on these cases"  [status: accepted]

- **Context:** The proof run had one case per family, so no interval existed, and a single number would have hidden that.
- **Decision:** The unit is the case. The effect of a case is its skill mean minus its control mean. A family of 3 or more cases gets an interval: the mean effect plus and minus 2 standard errors. The finding of a family is the first match of: `unscored` (a control failed; a skill trial that loaded the skill and skipped the contract helper is such a failure, `helper-skipped`; so is a trial of either arm whose grader reached no verdict, `grader-failed`: a gate timeout, invalid gate output, or a failed capture), `skill-better` or `skill-worse` (3 or more cases and the interval excludes zero), `saturated` (both arm means at or above 0.9), `floor` (both 0), `too-few-cases`, `no-difference-detected`. The answer is the first match of: `unclear` (no family, or a family `unscored`), `harmful`, `mixed`, `not-needed` (the control is at the ceiling in every family), `needed`, `unclear`. The answer line always ends "on these cases" and gives a reason. The report also prints the cost of each arm, the spend ratio, and the count of the presence, absence, and grading controls that passed. A cost total of an arm is unknown unless each trial of that arm reports the value.
- **Alternatives:** Facts only, with no answer: rejected by the owner. `not-needed` before `harmful`: rejected, because harm must not hide behind a high control score.
- **Consequences:** `not-needed` cannot separate an easy suite from a capable model; the words "on these cases" and the comparison with an earlier record carry that limit. The runner never writes `keep`, `shorten`, or `retire`.

### ADR-006: `need` reuses the budget and the harness, and adds no export  [status: accepted]

- **Context:** The depth ratchet caps the public surface of the `run` slice at 12 names and of the `evaluation` slice at 9. Both barrels are at the cap. `_cli.py` was at its line ceiling. A `Session` carries the search state of a run.
- **Decision:** `need` is `run.need`, an attribute of the exported `run` callable, and the control trial is `evaluate.control`, as `evaluate.record_evidence` already is. `need` opens no `Session`: it approves a `Budget`, opens a `Harness`, and calls `Harness.evaluate` for the skill arm and the new `Harness.control` for the control arm. Each adapter declares `Capabilities.control`; an adapter without it stops with `control-unsupported`. The three gate-simulation helpers of `_cli.py` moved into the `gate` slice (`simulate.report`, `simulate.figure`), and four names that only tests used left the `gate` barrel.
- **Alternatives:** A new export in each barrel: rejected, because only the owner raises a cap. A new root module for the command: rejected, because the root file list of `slices.toml` is owned by a person.
- **Consequences:** `Session` and `ClaudeCode` get no method. The `gate` public surface falls from 15 to 11, and the `_cli.py` waiver is gone.

### ADR-007: The journey control and the routing probe are later layers  [status: proposed]

- **Context:** The owner asked for a no-skill control of journey cases and for a measurement of routing (does the host start the skill for a prompt). Issue #134 tracks routing.
- **Decision:** `need --kind <journey kind>` runs the journey cases of that kind in both arms; a declared check that names the measured skill leaves the compared score of both arms. `need --routing` sends each `trigger` and `near-miss` prompt 3 times with the measured skill and a stub of each sibling skill staged, stops each trial at the first tool use, and prints its own line. Routing never changes the answer line.
- **Alternatives:** One answer for content and routing: rejected, because the units differ.
- **Consequences:** The stop at the first tool use and the sibling stubs are not proven on a real host. The routing layer starts with one live check.

_Source: issue #933, the spec `skillz-no-skill-control`, `docs/agents/decisions/skillz-no-skill-control.md`, and `docs/agents/evidence/no-skill-control/README.md` · Updated: 2026-12-27_
