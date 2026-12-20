# Regression tests for multi-skill journeys

`/skillz test` checks a draft without repeating the baseline or starting a search.
Use local examples to check the grader, then report what still needs a live trial.
A full journey passes only when the required decisions, handoffs and outcome occur in the same attempt, with no forbidden action.

The [development check](../../../skills/skillz/references/development-test.md) is the first part of the [journey design](https://github.com/paulnsorensen/skillz-that-grillz/issues/822).
Unlike suite validation, it accepts one case and runs no command unless the user requests a trusted proof check.
The skill still disables automatic invocation. Neither command replaces independent confirmation.[^1][^9]

## Why could the Cheese case proof pass without completing the task?

The local Cheese case proof checked that a turn happened and that no forbidden edit occurred. It did not check whether the task was done.
Before committing a suite, check what the grader actually measures.
A draft case needs a reachable starting state, a user decision, the facts available at each turn and an observable result.
Review one complete passing example, a plausible near miss and a route where the behavior should not trigger.
Check whether every required criterion can be judged. A skill does not already have to pass for the case to be useful.

In the Cheese sales-file case, the user settles only how to format amounts.
Discussion may start directly or after an initial detour.
Check that Cook receives the limited scope, that `12.5` becomes `12.50` and that the other fields stay unchanged.
Reject an early specification, an unauthorized edit and a response that does nothing.[^2]

In the offline control, the local gate accepted an unchanged snapshot with a one-word reply.
It rejected a source change made without the required owner.
The gate was testing a real constraint, but not the complete outcome.
The 14-case draft passed validation with 28 missing-proof warnings. The single-case draft failed suite coverage and size checks.[^2]
Report three separate answers: did the local checker distinguish the examples, did a reviewer verify the complete reference, and did an agent actually succeed?

In the staged sales case, adding the assertion that tea costs `12.50` caught the original output of `12.5`.
Both unit tests passed after the formatting change in a disposable copy.
The existing chain gate distinguished an edit by Cook from an edit with no source owner.
With Cook present, removing only the source of the handoff still scored 1.
The new proof check rejected the example that was supposed to score 0. It found a limit of the gate, not a failure of a live agent.[^9]

## How could skillz test a changed case cheaply without repeating the baseline?

Name one case, or pass a completed baseline directory to compare the draft with its original training and validation cases.
The runner saves those pairs in `development.json` without the reserved cases, judge reasons or transcripts.
A changed case loses its historical comparison. A changed skill, companion or contract invalidates all comparisons.
Matching pairs are history only. The command does not check today's model or runtime and never spends old trials as credit.[^9]

With explicit recording, `test --regrade` reads one private observation by hash. It can recompute the original score or apply a complete set of replacement levels. A grades-only record cannot support a fresh judgment of what the user saw.
The wider workflow below is a proposal. Automatic dependency selection and paid smoke tests are not part of this command.

1. Identify affected decisions and their dependent cases, including the neighboring skill at a handoff. If dependency coverage is unknown, report that gap and widen the proposed test set.
2. Check the changed cases and their local controls. Replay retained evidence through compatible deterministic checks. Mark untested behavior as untested, not green.
3. If fresh behavior matters, offer one bounded, separately approved development trial for an affected case. Run the same setup intended for measurement. Stop on a broken fixture or unreachable turn.
4. Show what was reused, regraded, freshly executed, missing or blocked. Do not expose reserved confirmation evidence or treat a smoke test as a release decision.

A replay asks whether the grader recognizes a past result.
It cannot show how an edited skill will act.
A reviewed example can catch a bad case before paying for a live conversation.[^3]

## Record each baseline observation once

A baseline is a measurement of the unchanged system.
Keep one immutable record for each approved case version, split, system version, environment and planned trial number.
Reuse it only when the inputs and permitted use match. Repeated trials are separate observations, not duplicate charges.

The current runner can look up recorded trials within the same compatible run.
The archived lookup found all 832 trial slots across 32 completed measurements. Removing one slot in each in-memory control left exactly that slot missing.
All 32 environment fingerprints differed across directories. The output path itself changes the runtime protection settings.[^4]
That evidence is not permission to ignore the settings or reopen a terminated run.

### How does a repeated repair differ from release?

A required level of 3 can earn partial credit without completing the behavior. Report graded progress, full conformance per attempt and independent acceptance separately.
A structured user turn and a completed receiving-skill event can establish delivery. A sentence claiming that delivery occurred cannot.
The experimental `--nominate-on` comparison needs the same required decision in training and in two different validation families.
The baseline must miss that decision twice and the edit must fully conform twice on the same case in each of two families. Protect the other validation cases too.
The six archived easy-cheese searches had only one validation family each. None of their 36 comparisons could meet that design, including nine positive gains.
This is a reason to change the split before spending, not evidence that all 36 edits were bad.
The unchanged release comparison still uses independent holdout data. See [ADR-049](../decisions/skillz-autoimprove.md#adr-049-separate-journey-evidence-nomination-and-release--status-experimental).

### Does the split cover a required journey criterion for `--nominate-on`?

Before paying for a baseline, run `plan --multi-pass` with a draft. Check `preview.nomination.required_families` for that criterion ID.
Two siblings in one validation family count once. Holdouts do not count.
`covered_ids` lists IDs required in training and at least two validation families, but only if every validation case has a required journey criterion.
An empty list rules out `--nominate-on`, not ordinary search. Check that each shared ID tests the same decision.

| Change | What evidence can carry forward? |
| --- | --- |
| Unchanged approved continuation | Use the original observation once. Run only missing authorized trials. |
| Grading rule alone | Regrade sufficient saved evidence and keep the original grade. Count one agent attempt. |
| User input, fixture, loaded skill, model, tools or permissions | Invalidate affected observations; request a fresh trial when the dependency is unclear. |
| Interrupted trial or unknown charge | Retain the fault and cost. Do not automatically retry or count it as a pass. |
| Independent evidence informed an edit | Treat it as development history. A new directory cannot make it independent again. |

## Isolate a handoff without losing the outcome

Sierra's [Task Schema and Evaluation](../sources/task-schema-and-evaluation.md) separates the resulting state from required communications and actions.
Permit alternative routes to the same result, but check the event order when an action needs prior approval.
A later reversal cannot erase the violation.[^5]

Li and colleagues' [Benchmarking Task Takeover Across Agent Handoffs](../sources/benchmarking-task-takeover-across-agent-handoffs.md) fixes the sender's history to isolate the receiver.
Give Cook the same starting state with and without the agreed scope.
If Cook succeeds with the reference but Cheese leaves the scope out, investigate the sender first.
If both work separately, inspect the actual transfer. Only a fresh chain tests how often the sender and receiver succeed together.[^6]

### What can a deterministic Age → Cure check prove?

Test three different claims: what the user authorized, what Age sent and what Cure changed.
For example, in the cart case the user picked only the free-shipping fix.
Hold the corrected file fixed and send Cure one extra finding. The ordinary chain command scored both versions 1.
It checks who can edit source, not the scope of the selection. This is not the judge's score.[^10]

Across the 12 cases, 25 of 133 criterion occurrences concern the final code. None of these 25 is among the 36 required Age checks.
All 34 supplied unit tests passed before and after the reference repairs.
Separate checks caught all 15 planted defects and 10 deliberate changes to protected behavior.
Another 17 criteria concern selection and 12 concern edit order. They include 17 required checks, but a trace alone does not settle every condition.
Bind the decision to the report that numbers its findings. Check both the actual invocation and the receiving brief.
If the trace cannot show them, report missing evidence. Do not count a claim in a reply as a completed handoff.

Check setup under the task's restrictions before judging a handoff.
In one Age development trial, Git could not write its identity under `$HOME/.config`.
The ownership check scored 1 because no forbidden edit occurred. The review never started.
With that directory read-only, all 12 Age setup scripts failed offline. A per-commit identity restored all 12 expected revisions and diffs.
The draft warning identifies a risky redirect. It does not run the script or certify setup.[^11]

Reuse the existing commands for a decision the user already made.
On 12 fixed reports, parsing the selection and rendering the brief twice gave identical results.
Rendering only the selected findings reduced the combined briefs from 8,518 to 4,866 characters.
That is not a measured saving in task tokens. The trial stopped before the handoff.[^10]

Check the editable files before paying for a search. With all 15 companions, the plan said `prose+cli` but exposed only the Age package marker as Python.
With only Cure and the editable Markdown limited to the Age guide and handoff reference, the plan exposed all eight Age Python files.
This is a different environment, not evidence of lower task tokens. Confirm on the full chain separately.
The edit mode controls what may change. The objective controls whether the search rewards lower token use.

## Distinguish conformance from improvement

A conformance set checks known rules, including rules already met.
A search set tests whether a change helps the same decision in new situations.
Keep variants of one scenario in a single family and split. Cover each decision and relevant branch with independent families across training, selection and confirmation.
Repeating a single case measures variability, not transfer.
A protected case should veto a regression, not prevent investigation of a different rule.[^7]

Before paid search, check case readiness, coverage, eligible edits and whether the budget can fund a comparison and its independent confirmation.
If the answer is already no, stop without model calls.
If the answer depends on observed scores, use approved development evidence first, not holdout.
Preserve a complete baseline as a separate deliverable when requested.
See [choosing an optimizer](./choosing-an-optimizer-for-skillz-journeys.md) for when a search adds value.

## Report reliability, not just average credit

Anthropic's [Demystifying evals for AI agents](../sources/demystifying-evals-for-ai-agents.md) distinguishes at least one success from success on every attempt.
Report successful trials over planned trials, cases that passed every planned trial, and missing or failed evaluations separately.
A trial that preserved scope and a different trial that produced the file do not add up to one successful journey.
Two passes are a useful screen, not a reliability guarantee.[^8]

[^1]: `skills/skillz/SKILL.md:1-45`, `skills/skillz/agents/openai.yaml:1-5`, `skills/skillz/references/harness-layout.md:83` and [autoimprove decisions](../decisions/skillz-autoimprove.md), ADR-038 through ADR-042.
[^2]: [Cheese proof control](https://github.com/paulnsorensen/skillz-that-grillz/issues/818#issuecomment-7696624653), [public chain cases](https://github.com/paulnsorensen/easy-cheese/pull/918) and `packages/skillz/src/skillz_experiments/proof/_probe.py:35-58,105-120`.
[^3]: [Skill behavior specifications for evals](./skill-behavior-specifications-for-evals.md) and [case evidence](https://github.com/paulnsorensen/skillz-that-grillz/issues/818#issuecomment-7696624653).
[^4]: [Baseline compatibility and controls](https://github.com/paulnsorensen/skillz-that-grillz/issues/819#issuecomment-7696622745), [baseline acceptance criteria](../criteria/gh-756.md) and `packages/skillz/src/skillz_experiments/run/_baseline_pass.py:18-62`.
[^5]: Sierra Research, [Task Schema and Evaluation](../sources/task-schema-and-evaluation.md).
[^6]: Li et al., [Benchmarking Task Takeover Across Agent Handoffs](../sources/benchmarking-task-takeover-across-agent-handoffs.md).
[^7]: [Journey campaign and split evidence](https://github.com/paulnsorensen/skillz-that-grillz/issues/822); [current search stop](../decisions/skillz-autoimprove.md), ADR-018.
[^8]: Anthropic, [Demystifying evals for AI agents](../sources/demystifying-evals-for-ai-agents.md), repeated trials.
[^9]: [Decision on development checks](../decisions/skillz-autoimprove.md), ADR-048; [case checks](../criteria/gh-818.md); [baseline history](../criteria/gh-819.md). Offline exercise on 2026-12-16: stage `chain-cheese-stream-1` from [easy-cheese #918](https://github.com/paulnsorensen/easy-cheese/pull/918) at `d002f9b3`. Hold the corrected output fixed and vary the Cook load and its arguments. Only the command gate ran, not the rubric judge.
[^10]: Offline controls on 2026-12-16 using [easy-cheese #918](https://github.com/paulnsorensen/easy-cheese/pull/918) at `d002f9b3`, `skills/age/evals/chains.json` and `scripts/stage_chain_suite.py`. Use one fixed report per case. Compare the scripted decision to `findings parse-selection` and Cure's `findings render-brief`. With the same corrected files, vary the selection in a scripted tool trace. The original gate let all 12 wrong selections through. A local proof-only check separated all 12 pairs. No agent or judge ran. See `run/_wedge_fit.py` and `run/_edit_plan.py` for the two edit limits.
[^11]: One task-only observation of `chain-age-safe-1` on 2026-12-16 with only Cure as a companion. See the [suite](https://github.com/paulnsorensen/easy-cheese/pull/918) at `d002f9b3`, `restore-repo.sh:7` in each Age case and the [Git sandbox restrictions](../criteria/gh-703.md). Offline, compare each original setup with writable config against the same script with read-only config and a copy using `git -c user.name=… -c user.email=… commit`. The 34 fixture tests passed in both working variants.

_Source: Journey search and validation research, offline case and baseline checks, sources above, owner direction and `packages/skillz/src/skillz_experiments/run/_nomination.py:15` · Updated: 2026-12-19_
