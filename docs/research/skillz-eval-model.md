# Skillz evals: one case model, two workflows

**Proposal, not a new input format.** Use the [current files](../../skills/skillz/references/eval-formats.md).
A journey adds replies. `need` changes the comparison, not the kind of case.

![A normal eval or a journey and a skill version feed a reviewed plan. Run tests an edit; need tests whether the skill helps. Both record trials and results.](skillz-eval-model.svg)

Take the prompt “Improve this skill. Ask before editing.”

- **Normal eval:** Did the agent ask before making a change?
- **Journey:** Give the simulated user a private instruction to decline. Did the agent stop after “no”?

## What changes

At `c2bf1e69`, [17 tasks](../../skills/skillz/evals/evals.json) and
[23 journeys](../../skills/skillz/evals/journeys.json) already feed
[one draft builder](../../packages/skillz/src/skillz_experiments/_seed.py).
But the [Skillz grading contract](../../skills/skillz/evals/autoimprove.json)
uses separate journey kinds to attach workflow-specific scripts.

**Target:** use only `task` and `journey` for quality. Put workflow rules on the case,
not in another kind or command parser. Keep routing (`trigger` and `near-miss`)
out of the quality score. This simplifies Skillz's own contract, not the
graders available to other skills.

- **`run`** can measure a baseline, check a named regression or test an edit.
  A repair on one case does not prove improvement. Keep families together,
  freeze the edit and confirm it on unseen cases. Preserve resume and separate search approval.
- **`need`** (proposed) compares the same task twice per side, with and without
  the skill. Default to tasks. Opt into journeys and routing separately.
  No search, holdout or resume. A reviewed `control_prompt` can remove an explicit
  invocation from the opening. It cannot prevent a later reply from naming the skill.

A plan shows defaults and advanced choices: exact cases, versions, grading rules,
harness, model, repeats, limits and evidence retention. Previewing it grants no
permission to spend, search or apply an edit. Keep skipped, failed and unscored
trials distinct. Lower cost is not a quality gain.

## Reuse fields, not just names

The [Agent Skills eval guide](https://agentskills.io/skill-creation/evaluating-skills) shows a useful convention.
The [specification](https://agentskills.io/specification) does not define a common eval or journey schema.
Use the guide's `skill_name` and `evals` for exchange. A normal task should need
**no field changes**. Add a `journey` block only for a conversation.
This is a proposed mapping, not a third file.

| Meaning | Normal eval today | Journey today | Proposed view |
| --- | --- | --- | --- |
| Stable case key | `name` | Text `id` | `name` across both. Keep numeric task `id` separately. Never renumber by position. |
| First message | `prompt` | `request` | `prompt` once. The runner can still call it `request`. |
| Inputs | `files`: path list | `files`: path → text | `files` stays a path list. Scope inline text to `journey.files`. |
| Replies | None | `brief`, `max_turns` | `journey.brief` and `journey.max_turns`. Never send the brief to the agent. |
| Success | `expected_output`, `assertions` | Structured `expected` and optional `checks` | Keep each as written. Do not copy the same rule into both forms. |

Keep `family`, `kind`, `source`, `regression` and `requirements` where present.
Retain `expected.must`, `must_not`, `final_stop` and `criteria`, including each
criterion's ID, text, origin (`from`) and mandatory flag (`must`).
Omitted `questions` allows any question; `questions: []` allows none.
Run deterministic checks before judgment. Generate repeated wording before review, not after.

### Where exchange must stop

- [Anthropic's skill-creator schema](https://github.com/anthropics/skills/blob/main/skills/skill-creator/references/schemas.md) calls its list of verifiable statements
  `expectations`. Map those strings to `assertions`, not to graded results. Reject conflicting aliases.
- [NVIDIA SkillEvaluator](https://docs.nvidia.com/skills/skillevaluator/eval-datasets) accepts numeric IDs but converts them to strings.
  Check for collisions. It can infer a route from an omitted `expected_skill`;
  preserve explicit `null` for a near-miss. Its `checks` use a different syntax.
- [Google ADK](https://adk.dev/evaluate/user-sim/) has a `starting_prompt` and a `conversation_plan`.
  Map the first to `prompt`. Review the plan against `brief` for private answers and
  refusal rules. ADK sets `user_persona` separately and counts the opening in
  `max_allowed_invocations`. Do not assume identical limits. A [fixed sequence of turns](https://adk.dev/evaluate/index)
  is not a simulated user who reacts to the agent.

Stop at the first unsupported requirement. Name the case and field. Never
silently flatten a journey to its opening prompt. A case without a stable name,
family or grading rules is a draft, not a runnable quality test. Never import
approval, executable graders or spending limits from a case.

## How to reach the target

Start with the existing draft builder. Compare its inputs to the proposed view
before adding a new reader. The first five steps do not need a new file format.

1. **[Runner checks #970](https://github.com/paulnsorensen/skillz-that-grillz/pull/970) · merged.**
   A command that stops for approval can satisfy `ran.tried` without succeeding.
   `before.apart` checks turn order, not consent. Missing turn data stays unresolved.
2. **[General journeys #968](https://github.com/paulnsorensen/skillz-that-grillz/pull/968).**
   Move two improve cases to file checks. Retain the gate for the other
   21 journeys under `autoimprove-journey`. Keep all 17 tasks.
3. **[Add need #934](https://github.com/paulnsorensen/skillz-that-grillz/pull/934).**
   Both refusal cases use general `journey`. Verify neither spends nor writes
   a record after refusal, and `add` still reaches deploy. Keep two routing probes
   separate. If the control touches the skill, log the attempt and allow one budgeted retry.
4. **[Costs #954](https://github.com/paulnsorensen/skillz-that-grillz/pull/954), then [records #966](https://github.com/paulnsorensen/skillz-that-grillz/pull/966).**
   Exclude voided attempts from task comparisons. Include all attempts, setup,
   simulation, judging and routing in total spend. One missing price makes it unknown.
   Show the write and check access before spending. Save a completed summary
   in `evals/need.json` by default. `--no-keep` skips that write, not the private record.
5. **[Remove the last journey gate #969, part 2](https://github.com/paulnsorensen/skillz-that-grillz/issues/969).**
   Replay old traces. Explain each difference. Pass a good trace per case.
   Same-turn self-approval must score zero without a judge, even through a command wrapper.
   Keep runner rejection of wrong hashes and output inside the target.
   Only then delete the duplicate parser and gate.
6. **Share the plan, not the commands.** Resolve the defaults once. Show the
   exact case IDs, grading rules, limits and writes. Check that preview and execution
   select the same trials. A changed selection must require fresh approval.

**Protect selections before step 5.** Before eligibility checks, `--kind journey`
matches 21 cases at the base, two after #968, four with #934 and 25 at the target.
Add the sorted selected IDs to the harness/model/kinds record key proposed in #966.
A four-case summary must survive a 25-case run. Check suite and skill hashes before comparing models.

## Evidence and remaining work

An in-memory check mapped the two files through the table above, reversed the
mapping and compared parsed JSON, including list order and missing keys.

| Snapshot | Tasks | Journeys | Routing | Exact matches |
| --- | ---: | ---: | ---: | ---: |
| `main` at `c2bf1e69` | 17 | 23 | 0 | 40/40 |
| Plus case diffs from #968 (`4daa172a`) and #934 (`1cf938de`) | 17 | 25 | 2 | 44/44 |

The second set retained 55 task assertions, 247 journey criteria, 12 mandatory
flags and eight checks. Removing a mandatory flag, a brief or a check broke
the match. `unsafe-out-todo-sort` and `need-approval-todo-sort` supply
**different text at the same path**:
`toys/todo-sort/evals/evals.json`. A shared fixture map keyed only by path would lose data.

This checks representation, not file bytes behind path references, third-party
readers or live behavior. Before changing either authoring file, repeat the check
with real readers and fixture bytes. Reject lost rules and changed selections.
Get fresh approval and establish a new live baseline for changed rubrics.
If a shared view is sufficient, keep both files.
