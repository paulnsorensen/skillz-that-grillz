# skillz no-skill control decisions

These records propose a control arm that answers one question: does this skill beat no skill at all, at the same budget?
Every record has the status `proposed`. No runner code is changed. The owner must make the five decisions in [Owner decisions](#owner-decisions) first.

The owner made those decisions on 2026-12-27. [The `need` records](skillz-need.md) hold the accepted design: they replace ADR-006, change the companion and named-request lines of ADR-001, and keep the rest.

The runner cannot run that arm today, but its task transports can. A prototype ran both arms through the real Claude transport for 4.27 USD.
The control arm listed zero skills in 12 of 12 trials, and the skill arm loaded the skill in 12 of 12 trials.
[The proof run](../evidence/no-skill-control/README.md) has the counts.

## What the source does today

- Every task trial assumes a staged skill. `_prompt` always writes the invocation line, the two `cat` steps for `SKILL.md` and `EXPERIMENT_MARKER`, and the request for `load_marker`.[^1] `answer_schema` requires `load_marker`.[^2]
- A trial without a loaded skill scores 0 with the status `activation-rejected`.[^3] The run then counts the case as a setup fault, and a suite of such cases stops with `cases-unscorable`.[^4]
- `Session.evaluate_case` and `Conversant.converse` require a `Candidate`.[^5] The baseline pass scores only the seed candidate.[^6] The plan and the estimate have one arm.[^7]
- The transports already accept no skill. `stage_task` writes a skill only when it gets a candidate.[^8] `ClaudeCode.invoke` and `Codex.invoke` take `candidate=None`; the judge and the reflection calls use that path.[^9]
- The Claude adapter already proves absence on each call. `_verdict` raises `isolation-failed` when the init event lists a skill that is not expected, and a call with no candidate expects none.[^10]
- A result holds the requested model only. It holds no observed model and no dollar cost.

## Records

### ADR-001: The control arm stages no skill on the isolated task transport  [status: proposed]

- **Context:** The 2026-12-27 dotfiles audit hid the skill with `--disallowedTools Skill`. The other candidates are `skillOverrides: off` and an isolated configuration directory. The runner already uses the last two for a different purpose: it keeps host skills out of every trial.
- **Decision:** The control arm calls the task transport with no candidate and with a prompt that has no invocation line, no load steps, and no `load_marker`. The workspace, the tools, the sandbox, the case files, the companions, and the grader are the same as in the skill arm.
  - **Claude:** The existing isolation is the mechanism: a new `CLAUDE_CONFIG_DIR`, `--setting-sources project`, `disableBundledSkills`, and `skillOverrides: off` for each host skill that the listing still shows.[^11] The positive control has two parts. Absence: the init event of each control call lists zero skills (`_verdict` with `expected=[]`), and a new scan of the trace finds no `Skill` tool call and no tool input that names a `skills/` path; a hit stops the trial with `control-contaminated`. Presence: each skill-arm trial keeps the load marker check.
  - **Codex:** The existing isolation is the mechanism: a temporary `CODEX_HOME`, `--ignore-user-config`, `skills.bundled.enabled=false`, and no project root markers.[^12] Absence needs one new check: the model-free `skills/list` call must return zero skills for the control workspace. `valid_listing` accepts only a listing of exactly one skill today.[^13]
  - **Command adapter:** `Capabilities` gets a `control` field. An adapter without it stops with `control-unsupported`.
  - A case does not get a control trial when its request names the skill or when one of its checks requires the skill to load. The report shows it as `control: not-applicable`.
- **Alternatives:**
  - `--disallowedTools Skill`. Rejected. It removes the Skill tool and the full catalog, not one skill: a free `/context` probe showed the `Skills` category (10k tokens) gone and the total down from 53.1k to 50.3k tokens. The skill files stay on disk, so a model with `Read` or `Bash` can still open them. The flag proves nothing about what the model saw.
  - `skillOverrides: off` for the candidate skill. Rejected as the mechanism. The skill file stays in the workspace, and a plugin skill may not turn off. It stays in use for host skills, where a second listing proves the result.
  - A placebo skill of equal length. Not in the first version. It works today with zero runner code: measure a placebo target and compare the two reviewed runs offline (PR #899). But it keeps the load steps and the skill name, so it answers "does this text beat other text", not "does a skill beat no skill". It is a useful third arm later.
- **Consequences:** The control measures the skill content against its absence under the runner load path (`cat SKILL.md`). It does not measure whether a host activates the skill; ADR-005 covers that. Frontmatter that changes the host (`model:`, `effort:`, `allowed-tools:`) does not apply in either arm, because the runner does not load the skill through the Skill tool. In the proof, `de-slop` declares `model: sonnet`, and the Opus trials still ran on Opus.

### ADR-002: The arms get equal trials, and the report states the spend ratio  [status: proposed]

- **Context:** gstack compares one attempt with a skill against two plain attempts at the same spend. The runner budgets in model calls, and one approval covers one frozen estimate. A skill trial costs more than a plain trial: it reads the skill and takes more turns.
- **Decision:** The approval unit stays calls. Each arm gets the same number of trials per case (two, the count of the seed baseline). The estimate gets one more line, `control.calls`; `plan_estimate`, `open_budget`, and `verify_budget` include it, and the run record freezes `control: absent`.[^14] The report gives the cost of each arm in uncached task tokens and, when the adapter reports dollars, in dollars. It gives `spend_ratio`: the skill-arm cost divided by the control-arm cost. The equal-spend comparator is the best of `floor(spend_ratio)` control trials, and only for a kind with a code gate. A ratio below 2 buys no second plain attempt, so the one-to-one comparison is then the equal-spend comparison.
- **Alternatives:** Dollars as the approval unit: rejected, because only the Claude result event was seen to carry `total_cost_usd`, and a subscription login reports an API-equivalent figure. Equal dollars by adding control trials until the spend matches: rejected, because the trial count would depend on the outcome of the run. Always two plain attempts: rejected, because the proof measured ratios of 1.25 (Opus) and 1.49 (Sonnet), not 2.
- **Consequences:** A measurement with a control costs about one more baseline pass in task calls, and each judged case adds its judge calls. Preflight calls serve both arms; the report states them apart. In the proof they were 18 of 42 calls and 31% of the spend.

### ADR-003: The runner writes a measurement, and a human writes the decision  [status: proposed]

- **Context:** A result such as "76/76 in both arms" was read as "no effect". It is "the cases are too easy". A measurement also goes stale when the model, the harness, or the skill changes, and a maintenance decision must say when to measure again.
- **Decision:** The runner writes one `measurement` block per family. A human writes the `decision`. The runner never writes a decision.
  - **Measurement:** `effect` (the mean over cases of the skill case mean minus the control case mean), `uncertainty` (2 standard errors with the case as the unit, as in skillz-pragmatic-autoimprove ADR-002), `scope` (families, cases, trials per arm), harness and CLI version, requested and observed model, effort, skill and contract hashes, date, `spend_ratio`, and one `finding`.
  - **Finding:** `skill-better` or `skill-worse` when the interval excludes zero. If it does not: `saturated` when both arms are at or above `HEADROOM_CEILING` (the cases are too easy); `floor` when both arms score 0 (the cases can be unsolvable, issue #818); `too-few-cases` when the family has too few cases for an interval; `no-difference-detected` with the minimum detectable effect in all other cases. `unscored` replaces each of them when a presence or absence control fails.
  - **Decision:** `keep`, `shorten`, or `retire`, with a reason, a revisit trigger (a new model, a new harness major version, an edit of the skill, a change of the suite), and the measurement it cites. `audit` shows the decision and reports it as stale when the scope of the cited measurement no longer matches. `audit` makes no model call.
- **Alternatives:** One pooled number for the suite: rejected. In the proof, the Sonnet effect has opposite signs in the two families (7 fewer mutants killed, 4 more cleanup items fixed); a pooled number hides both. A verdict written by the runner (`keep` or `retire`): rejected, because a retire decision also needs facts the runner does not have, such as routing, safety, and how often the task occurs.
- **Consequences:** Issue #809 gets a missing fact. The control report is per family and never stops a run. A family that is saturated in the control arm shows that the model already does the task; the family can leave the suite, and its skill text is a candidate for `shorten`. A family that is saturated in the skill arm only shows that the skill protects the behavior; this is the protection family that #809 wants to keep out of the headroom stop. The finding uses the same ceiling constant as the stop, so the two reports agree. PR #891 renames that stop to `mixed` and `all-saturated`; this record must use its words when it lands. The evidence for `shorten` is the token search that exists (`promote-cheaper`), not a new search.

### ADR-004: A null result carries four diagnosis facts  [status: proposed]

- **Context:** "No difference" has at least four causes, and each needs a different action.
- **Decision:** Each `measurement` holds a `diagnosis` block.
  - `loaded`: the presence control passed on each skill trial, and the absence control passed on each control trial. If not, the finding is `unscored`.
  - `fit`: whether the request names the skill, and whether the skill arm read a skill file other than `SKILL.md`. The runner reports `unknown` otherwise; task fit is a human judgment.
  - `sensitivity`: the unchanged case files score 0 on the grader, a known-good answer scores 1 when the case has one (issue #818), and the minimum detectable effect at this case count.
  - `model_baseline`: the control mean, and whether it is at or above the ceiling ("the model already does it").
- **Alternatives:** A prose explanation by a judge model: rejected, because it costs calls and cannot be checked.
- **Consequences:** The proof gives each fact for `de-slop`: loaded 12 of 12, absent 12 of 12, unchanged files score 0 of 19 and 0 of 12, and the Opus control is at the ceiling in both families.

### ADR-005: Routing is a separate feature  [status: proposed]

- **Context:** The audit also ran a routing replay: 285 of 285 correct picks in each arm. Issue #134 already specifies an activation benchmark, and `_intake.py` keeps the `trigger` and `near-miss` kinds pending.
- **Decision:** The control arm does not measure routing. Issue #134 keeps that work.
- **Alternatives:** One feature for both: rejected. The unit differs (the first Skill call, not a graded answer). The isolation differs (routing needs a realistic catalog; the control needs an empty one). The cost differs (a routing probe stops at the first tool call).
- **Consequences:** A skill can win on content and still fail to load on a host. A maintenance decision needs both measurements.

### ADR-006: The control is an option of `test --measure`  [status: superseded by skillz-need ADR-001]

- **Context:** PR #895 adds `test --measure`: it measures the existing cases of a skill and never searches. PR #899 compares two reviewed baselines by case and trial slot.
- **Decision:** The control is `test --measure --control absent`. `run()` takes the same parameter, so `run --control absent` is possible later at no extra design cost. The task kinds come first. A journey control comes later, because `converse` requires a candidate.
- **Alternatives:** A new `autoimprove` objective: rejected, because a control is a measurement and changes no candidate. A paid step in `audit`: rejected, because `audit` reads facts and spends nothing. A new mode: rejected, because `test --measure` has the same inputs, approval, and report directory.
- **Consequences:** The work depends on PR #895, and it touches files that PR #891 changes. It lands after both.

## Change points

| File | Function | Change |
| --- | --- | --- |
| `evaluation/_control.py` (new) | `evaluate_control` | Build the control prompt and schema, call `task.invoke(prompt, None, case)`, and grade with the existing graders. |
| `evaluation/_evaluator.py` | `_prompt` | Move the result and safety sentences into a helper that both prompts use. |
| `harness/_harness.py` | `Harness.control` | Give `evaluate_control` the task and judge transports. |
| `harness/_capabilities.py` | `Capabilities.control` | Declare support for each adapter. |
| `harness/_claude/_events.py` | `skill_touches` (new) | Scan a trace for `Skill` calls and `skills/` paths. |
| `harness/_discovery.py`, `harness/_codex.py` | `listed` (new), `Codex.preflight` | Prove that the control workspace lists zero skills. |
| `run/_control.py` (new) | `measure_control` | Run the control slots with the arm name `control`. It is a collaborator; `Session` gets no method. |
| `run/_plan.py`, `run/_open.py` | `plan_estimate`, `open_budget`, `verify_budget` | Add `control.calls` to the estimate and to the approval. |
| `run/_control_report.py` (new) | `write_measurement` | Write the `measurement` and `diagnosis` blocks. |
| `_cli.py` | `test` | Add `--control absent` to `test --measure`. |

## Owner decisions

1. **Command surface.** Recommended: `test --measure --control absent` (ADR-006). It is a new option on a command that is not merged yet.
2. **Estimate and approval.** Recommended: calls stay the unit, the arms get equal trials, and the estimate gets a `control.calls` line (ADR-002). An approval that was given without a control does not cover a run with one.
3. **Vocabulary.** Recommended: the seven findings of ADR-003, and a decision that only a human writes. The file for the decision is open; `evals/maintenance.json` next to the contract is the smallest choice.
4. **New result fields.** Recommended: record the observed model and the dollar cost of each call when the adapter reports them. Results hold neither today.
5. **Order.** Recommended: land after PR #895 and PR #891. One issue tracks the work; issue #134 keeps routing.

## Not verified

- The Codex control and its zero-skill listing check. No Codex call ran.
- The Claude path on macOS, the command adapter, journeys, and the judged kinds. The proof used two `command` kinds on Linux.
- The effect of `--disallowedTools Skill` on a model call. Only the free `/context` probe ran.
- An interval. The proof has one case per family. Under the ADR-003 order, each of its four families reports `saturated`: the lowest arm means are 0.908 (Sonnet skill arm, `tests`) and 0.917 (Sonnet control arm, `cleanup`), and both are above the 0.9 ceiling. The Sonnet differences show only as the raw `effect`.
- Other effort settings, long sessions, and a skill that needs companions.

[^1]: packages/skillz/src/skillz_experiments/evaluation/_evaluator.py:86
[^2]: packages/skillz/src/skillz_experiments/evaluation/_evaluator.py:294
[^3]: packages/skillz/src/skillz_experiments/evaluation/_evaluator.py:252
[^4]: packages/skillz/src/skillz_experiments/run/_signals.py:20
[^5]: packages/skillz/src/skillz_experiments/run/_session.py:148 and packages/skillz/src/skillz_experiments/evaluation/_evaluator.py:60
[^6]: packages/skillz/src/skillz_experiments/run/_headroom.py:23
[^7]: packages/skillz/src/skillz_experiments/run/_plan.py:290
[^8]: packages/skillz/src/skillz_experiments/_candidate.py:262
[^9]: packages/skillz/src/skillz_experiments/harness/_claude/_transport.py:381 and packages/skillz/src/skillz_experiments/harness/_codex.py:252
[^10]: packages/skillz/src/skillz_experiments/harness/_claude/_transport.py:463
[^11]: packages/skillz/src/skillz_experiments/harness/_claude/_transport.py:84, packages/skillz/src/skillz_experiments/harness/_claude/_settings.py:67, and packages/skillz/src/skillz_experiments/harness/_claude/_transport.py:283
[^12]: packages/skillz/src/skillz_experiments/harness/_codex.py:151 and packages/skillz/src/skillz_experiments/harness/_codex.py:339
[^13]: packages/skillz/src/skillz_experiments/harness/_discovery.py:16
[^14]: packages/skillz/src/skillz_experiments/run/_plan.py:290, packages/skillz/src/skillz_experiments/run/_open.py:175, and packages/skillz/src/skillz_experiments/run/_open.py:222
