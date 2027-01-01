# Choosing an optimizer for skillz journeys

Choose the search method by the feedback available, not by the number of skills.
Use a full journey to test the user's outcome. Look for a fix in the smallest part that reproduces the error.
Neither GEPA nor MIPROv2 checks that a journey is a good test.
Start with [regression tests for multi-skill journeys](./regression-tests-for-multi-skill-journeys.md).

## What warrants a search?

A known missing rule calls for a direct edit and a test, not an optimizer.
For example, if the owner requires the receiver to keep an agreed limit, first state that rule and test both sides of the transfer.
If the rule is unsettled, ask the owner. If the grader misses a violation, fix the grader first.

For an unresolved failure, match the search to the evidence:

| Available evidence | First comparison | Reason |
| --- | --- | --- |
| An execution trace shows where one skill lost the user's constraint | Compare unchanged text, a direct edit and a GEPA proposal for that skill | A specific training failure can guide a rewrite. |
| A handoff fails in the chain but works with complete context | Hold the receiver fixed and check what the sender supplied | Changing both prompts hides which input changed the result. |
| A stable score differentiates combinations of instructions and worked examples | Consider MIPROv2 against the same controls and spending limit | A good combination can be found without a separate label for each step. |
| A different rule in every family, or a grader that accepts a no-op | Neither optimizer | No method can infer transfer from a comparison that does not test the same decision. |

These are design recommendations for [the journey evaluation problem](https://github.com/paulnsorensen/skillz-that-grillz/issues/822), not an optimizer comparison run on skillz.[^1]

## Can GEPA optimize a whole workflow?

[Self-Optimizing Multi-Agent Systems for Deep Research](../sources/self-optimizing-multi-agent-systems-for-deep-research.md) changed one role at a time and scored the final report of four agents.
Its authors used their own GEPA implementation.
With their default feedback instructions, the reported mean rose from 0.513 to 0.685 for minimal prompts but from 0.667 to 0.670 for expert prompts.[^2]
This supports testing the whole system while editing one part. It does not predict a gain here.

[GBC: Gradient-Based Connections for Optimizing Multi-Agent Systems](../sources/gbc-gradient-based-connections-for-optimizing-multi-agent-systems.md) used errors from conversations with a simulated customer to update several prompts.
Its attribution method requires model gradients, which ordinary skill transcripts do not supply.[^3]
For an interaction between skills, first compare the unchanged pair, sender edit alone, receiver edit alone and both edits on the same cases.
Require permission for both edit surfaces. A pair-only gain implicates the interaction, not one guilty skill.

## When would MIPROv2 help?

[Optimizing Instructions and Demonstrations for Multi-Stage Language Model Programs](../sources/optimizing-instructions-and-demonstrations-for-multi-stage-language-model-programs.md) reports how the original MIPRO searched choices across modules using one downstream score.
[MIPROv2 - DSPy](../sources/miprov2-dspy.md) describes the later optimizer: it proposes instructions and can collect examples from successful training runs.
Bayesian optimization uses previous scores to select the next combination. It can return instructions without examples.[^4]

A concrete trial could vary how Cheese expresses scope and which worked example Cook sees.
That would require explicit choices for those two components and cases that can tell their effects apart.
The [DSPy implementation of MIPROv2](../sources/mipro-optimizer-v2-py.md) enables automatic minibatches only above 50 selected validation examples.
With two validation cases, there is no automatic saving from scoring a smaller subset.[^5]
This is not a recommendation to collect 51 cases. Two repeats of one case still test one situation.

Databricks' [Building State-of-the-Art Enterprise Agents 90x Cheaper with Automated Prompt Optimization](../sources/building-state-of-the-art-enterprise-agents-90x-cheaper-with-automated-prompt-optimization.md) estimates roughly three times as many search calls for GEPA as for MIPRO or SIMBA on information extraction.
The 90x figure instead compares serving two different models. Neither ratio estimates the cost of a skillz journey.[^6]

## Does MAS-PromptBench justify optimizing a whole skillz journey?

Bai and Shi's [MAS-PromptBench: When Does Prompt Optimization Improve Multi-Agent LLM Systems?](../sources/mas-promptbench-when-does-prompt-optimization-improve-multi-agent-llm-systems.md) scores the whole system, but it does not establish which skill caused a failure.
The paper excludes skills. Its sequential agents pass messages forward, unlike a journey where the user can redirect the work.[^10]

Appendix A.4 describes MAS-GEPA rotating through one role at a time and MAS-MIPRO searching combinations of instructions and examples across roles.
Section 5 instead calls both sequential. Do not infer a joint edit from the phrase “joint prompts.”[^10]
The [MAS-PromptBench optimizer overview](../sources/overview-mas-promptbench-docs.md) identifies the website's MIPRO as DSPy MIPROv2.
It lists MAMUT-GEPA separately: one joint GEPA search over role prompts can still rotate which role it edits.[^11]
Skillz already gives GEPA one set of editable components. That does not authorize editing a companion skill.[^12]

The [MAS-PromptBench project page](../sources/mas-promptbench.md) reports larger sequential gains for MAS-MIPRO than MAS-GEPA across nine tasks, but MAS-GEPA leads on independent agents.
The expanded comparison favors freeform messages. The paper's two-task comparison favors structured messages, and the leading optimizer changes with the format.[^10][^11]
Neither result picks a winner for skillz. Compare GEPA when a trace suggests a local edit, and MIPROv2 when worked examples and combinations are legitimate choices.

Whole-chain optimization is the goal, not an approved run.
Require permission for both skills before testing paired edits. Show that the interaction matters and cover the same decision in independent scenarios.
Keep the reviewed success and close failure for each required behavior, reuse only matching trial records and make automatic assessment read-only.
The [journey checks](./regression-tests-for-multi-skill-journeys.md) do not authorize a model call.

## Can a near miss help training without passing the journey?

The [skillz journey design](../criteria/gh-814.md) separates a graded **training signal** from the **acceptance score** used to judge a result.
At `0dac74b9` a required criterion at level 1 or 2 makes the score zero.
The proposer can see the unmet criterion and reason, but the two scores tie even if the second attempt got closer.[^13]

Test an offline search with the required handoff stuck at level 2. Raise required routing from 2 to 3.
Only an explicitly enabled training comparison may break this tie. Both acceptance scores must stay zero, including on replay, validation, export and holdout.
An optional improvement alone, or better routing at the expense of required consent, must not break the tie.
A failed gate, setup fault or incomplete judgment supplies no training credit. Check that the default search still retains the tie.[^13][^15]

A better middle step is evidence about **what** changed, not **who** caused it.
For example, Cook might produce the right file after losing the user's limit.
Check the transfer of that limit separately, then require both the handoff and the file in one attempt.
Compare the same receiver with correct and missing context before blaming either skill.

The [MAS-PromptBench evaluation protocol](../sources/evaluation-protocol-mas-promptbench-docs.md) uses one binary task result in every phase, plus feedback text.
Before paired testing it keeps the seed unless a candidate scores strictly higher on validation.
This is not evidence for graded training or a reason to change the skillz release rule. Keep production selection and independent confirmation unchanged.[^7][^14]

### Would graded progress have saved validation runs?

In the offline test, `--objective journey-progress` advanced a routing repair to validation.
The handoff still failed, so both official scores stayed zero and the original skill stayed in place.
No second judgment was needed. The extra validation still cost four simulated trials.[^15]

On the six recorded searches, the tie-break changed **0 of 55** training decisions.
Only two batches tied on every case and included a zero.
One lacked a judgment. The other had no qualifying repair.[^16]

Replacing the training score with the mean of required levels would be a different rule.
Of 36 completed validation comparisons, 32 had complete training grades on both sides.
That rule would have discarded 11 of those 32, or 44 observed validation trials.
Three of the 11 beat the current leader on average, three tied and five lost.
None of the three gains met the margin for replacing the leader.[^8][^16]

An edit can lose to its parent but beat the current leader. They differed in 18 of 36 comparisons.
Use the parent to measure what the edit changed and the leader to measure what selection would miss.
This replay fixed the proposals. It cannot predict the cost or results of a new search.[^16]

## Why the 36 comparisons stopped before holdout

[Candidate Selection Strategies](../sources/gepa-candidate-selection.md) explains which existing version GEPA chooses as the parent of another proposal.
That is not the decision to replace the starting skill, called the seed.
In the quality search at `0dac74b9`, skillz uses four different decisions:[^7]

1. GEPA samples a parent from versions that lead on different examples or objectives.
2. A proposal must improve on a small training sample to advance in ordinary quality search.
3. Skillz compares the challenger with the current leader on validation cases. It uses its own rule, not GEPA's returned winner.
4. Only an eligible finalist can face the independent holdout, the cases reserved for confirmation.

In six completed searches the 36 validation decisions were 31 inconclusive and five rejections.
Counting mean differences within 0.000000001 of zero as ties gives nine higher, eight tied and 19 lower.
No edited version reached independent comparison. These were not six losses on holdout.[^8]

In Culture the strongest observed change gained 0.5104 on average, but the required margin was 0.8125.
The two case gains differed substantially. The rule uses twice the standard error of the paired gain, with a floor for repeat variation.
A large gain concentrated on one case can therefore lose to a smaller, more even gain.
In two other Culture runs all 14 proposals lost on validation. A looser positive-gain rule would not have rescued them.[^8]

In all six searches the two validation cases belonged to **one family**. Two repeats did not provide another independent situation.
Choosing the highest positive mean would have nominated four versions if the first proposal won ties.
In `mold-4`, two edits tied at +0.0185. The first took a required criterion from levels 4 and 4 to 2 and 4; the other did not lose that check.
In `mold-9`, the best average hid a 0.0185 loss on the second case.
Do not break a tie by file or proposal order, or count these four nominations as wins.[^17]

### Can a better result make validation fail?

Yes. With two cases, the margin from differences between cases is the absolute difference between their gains.
The smaller gain must exceed a third of the larger gain. Variation across repeats can raise the margin further.
In the recorded Culture run the original means were 0 and 0.75.
A hypothetical edit scoring 0.7381 and 1 on both repeats clears the rule. Raising its first score to 1 makes it inconclusive.[^19]

A failed perfect score does not prove a search is impossible.
Of 32 complete baselines, nine could not clear the default rule with any complete scores between 0 and 1.
In 15 more, perfect scores failed but smaller, more even changes could pass.
Only eight could promote perfect scores. Most of these baselines did not lead to completed searches.[^19]

### Which goals must the edit meet first?

The campaign used staged chain cases, not the ordinary journeys installed with easy-cheese.
A link to an item in `expected.must` identifies its source. Only a criterion marked `must: true` forces a zero for levels 1 and 2.
In the staged sales case, missing the source of the handoff and the amount format can still score 10/12 if the command passes and every other mark is perfect.
Check authorization, transfer and actual output together. Test that the added test fails on the original and passes on the correction.[^20]

Only one of the 36 edits met every marked criterion at least mostly in all four validation attempts.
It still fell short on the questions about existing callers and undo. Lowering the margin to one standard error would have advanced that edit.
No version met every marked criterion fully on all four attempts.[^20]

Test an earlier decision instead. Has a fully judged training example failed a required check, and does the edit now meet every required check fully across the sampled cases?
Applied after the original training decision, this would retain 17 of 36 comparisons, including that Culture edit.
The other 19 cost 76 validation journeys. These are recorded trials, not a forecast of savings from a different search.[^20]
Before paying, name the goal, supply independent scenarios of that goal, and use unrelated regression cases to block losses rather than demand improvements.
If only one family exercises the goal, test conformance instead of claiming it generalizes.

### Does a large score change mean the edit is reliable?

Not on these two cases. Culture edit 2 gained 91.67 points on one case and 10.42 on the other.
The mean gain of 51.04 points had to beat 81.25 points from the difference between cases, not 7.61 points from repeats.
Missing a required recommendation forced both original attempts on the first case to zero.
Without that override the **same marks** give a gain of 11.16 points. This isolates the effect of the override. It does not excuse a failed recommendation.[^21]

Separate a new judgment on the same evidence from another attempt at the task.
In three rounds of grading the same eight saved conversations, 7 of 28 individual marks varied.
No required mark crossed the pass boundary between rounds.
But one original pass became a failure in all three reduced checks.
The runner did not retain the complete original evidence, and the judge fingerprint differed.
These checks cannot isolate the cause of the disagreement with the original grade.[^22]

Use code for observed actions, order and tested results. Keep a separate check for the meaning of a recommendation.
A reply naming both Mold and a spec was not enough in two of the eight conversations.
In 87 of 91 edited validation attempts that scored zero on a required criterion, the failure involved recommending Mold, respecting an excluded review finding or waiting for a user decision.[^23]
A successful tool call cannot prove what the user was told. Missing evidence cannot prove that an action never happened.

## What to compare before spending

The agreed direction is to separate nominating one promising version from approving its release.
Set the worthwhile gain, protected behaviors, tolerated instability, total budget and confirmation reserve before search.
Test the current rule, highest mean and a rule limited to at most one stable, meaningful gain without regressions.
Do not grant the highest mean permission to ship.
Update 2026-12-27: ADR-058 in the [decision record](../decisions/skillz-autoimprove.md) declined a rule for a gain on one case.

Use the offline `Search` provider to check ties, lucky repeats, a localized improvement, a protected failure and a reversal on independent cases.[^9]
A scripted trial tests the decision logic, not model quality.
Only after those controls work, compare methods on the same independent cases and starting versions.
Count proposal, demonstration, agent, simulated user, judge, retry and confirmation costs. Report later use of the winning prompt separately.

The MAS-PromptBench [Run Protocol](../sources/run-protocol.md) shows why a shared ceiling does not buy the same search.
In its example GEPA needs 56 complete runs for a first training comparison, or 106 to validate a winner.
MIPRO needs 105–400 through the first full validation trial, including demonstration collection.
These are different milestones, not a price ratio. The website's 600-rollout search limit excludes final validation and test.[^14]

### Does a two-sided handoff require another optimizer?

An offline control froze the correct sales file and varied only what Culture sent and what Cook understood.
Each side had three choices: no transfer, a packet or a mini-spec.
Only the two matching transfers passed. When Culture already sent the packet, a direct fix to Cook was enough.
When neither side used a transfer, changing just one side could not improve the binary score.[^18]

With up to ten scores on the latter control, one-at-a-time GEPA found a passing pair in 0 of 40 trials.
MIPROv2 found one in 27 and GEPA forced to change both sides in 38.
Forcing two changes removed five of the nine options from the first draw, including the starting pair.
Checking all nine pairs once would also solve this small deterministic example.
These counts test the search setup. They do not show that changing both real skills is necessary or that one optimizer costs less.[^18]
[^1]: [Journey design and evidence](https://github.com/paulnsorensen/skillz-that-grillz/issues/822); [public easy-cheese suites](https://github.com/paulnsorensen/easy-cheese/pull/918).
[^2]: [Self-Optimizing Multi-Agent Systems for Deep Research](../sources/self-optimizing-multi-agent-systems-for-deep-research.md), methods and Table 1.
[^3]: [GBC: Gradient-Based Connections for Optimizing Multi-Agent Systems](../sources/gbc-gradient-based-connections-for-optimizing-multi-agent-systems.md), conversation-level attribution.
[^4]: [Optimizing Instructions and Demonstrations for Multi-Stage Language Model Programs](../sources/optimizing-instructions-and-demonstrations-for-multi-stage-language-model-programs.md) and [MIPROv2 - DSPy](../sources/miprov2-dspy.md).
[^5]: [mipro_optimizer_v2.py](../sources/mipro-optimizer-v2-py.md), automatic run settings, checked 2026-12-14.
[^6]: [Databricks, IE Bench and serving cost](../sources/building-state-of-the-art-enterprise-agents-90x-cheaper-with-automated-prompt-optimization.md).
[^7]: [Candidate Selection Strategies](../sources/gepa-candidate-selection.md); `packages/skillz/src/skillz_experiments/search/_engine.py:223-243`, `packages/skillz/src/skillz_experiments/run/_leaderboard.py:47-104` and [pragmatic decisions](../decisions/skillz-pragmatic-autoimprove.md), ADR-002 and ADR-003.
[^8]: [Validation replay and Culture controls](https://github.com/paulnsorensen/skillz-that-grillz/issues/810#issuecomment-7696619857), [journey results](https://github.com/paulnsorensen/skillz-that-grillz/issues/822) and `packages/skillz/src/skillz_experiments/gate/_statistics.py:217-244`.
[^9]: `packages/skillz/tests/skillz_experiments/test_run_search.py:60-106`; [suggested offline tests](https://github.com/paulnsorensen/skillz-that-grillz/issues/822).
[^10]: [MAS-PromptBench: When Does Prompt Optimization Improve Multi-Agent LLM Systems?](../sources/mas-promptbench-when-does-prompt-optimization-improve-multi-agent-llm-systems.md), §3, §5, Table 5 and Appendix A.4.
[^11]: [MAS-PromptBench](../sources/mas-promptbench.md), workflow and protocol comparisons; [Overview · MAS-PromptBench Docs](../sources/overview-mas-promptbench-docs.md), integrations and method settings.
[^12]: At `0dac74b9`, `packages/skillz/src/skillz_experiments/run/_session.py:234-256` and `packages/skillz/src/skillz_experiments/search/_engine.py:145-148,224-243`.
[^13]: At `0dac74b9`, `packages/skillz/src/skillz_experiments/_graders.py:105-109`, `packages/skillz/src/skillz_experiments/evaluation/_evaluator.py:252-284`, `packages/skillz/src/skillz_experiments/run/_outcomes.py:154-176` and `packages/skillz/src/skillz_experiments/run/_search_phase.py:182-211`.
[^14]: [Evaluation Protocol · MAS-PromptBench Docs](../sources/evaluation-protocol-mas-promptbench-docs.md), scoring, charging and paired evaluation; [Run Protocol](../sources/run-protocol.md), minimum search budgets.
[^15]: [Journey progress and acceptance criteria](../criteria/gh-814.md), AC-1 through AC-3. See `packages/skillz/tests/skillz_experiments/test_journey_progress.py`. The routing example uses scripted judgments, not a measured model improvement.
[^16]: Offline replay on 2026-12-16 of the [chain campaign](https://github.com/paulnsorensen/skillz-that-grillz/issues/822): `age-5`, `culture`, `culture-3`, `culture-5`, `mold-4` and `mold-9`. Match each attempt's parent and candidate to the recorded training cases by candidate and case ID. Try each possible repeated case when the log lists fewer than three distinct cases. Compare `search.comparisons[].delta` against the leader, not `search.attempts[].validation_delta` against the parent. Count differences within 0.000000001 as ties.
[^17]: Same six records as [^16]. Compare the two validation scores for each case and candidate against the seed with `holdout_deltas` and `verdict`. Count losses where both original levels were at least 3 and at least one new level was below 3. Compare the two highest means within 0.000000001 before choosing a nominee.
[^18]: Local control on 2026-12-16, based on `chain-cheese-stream-1` in [easy-cheese #918](https://github.com/paulnsorensen/easy-cheese/pull/918). GEPA 0.1.4 sampled replacements excluding the original instruction. DSPy 3.5.0 MIPROv2 sampled combinations from scripted menus, with two bootstrap evaluations and initial validation counted. Seeds 0–39. The direct route and the Mold detour were variants of one scripted task, not independent cases. No live prompts, demonstrations or release data.
[^19]: Offline replay on 2026-12-16 of the [chain campaign](https://github.com/paulnsorensen/skillz-that-grillz/issues/822) using `gate/_rules.py:183-212` and `gate/_statistics.py:217-244` under `packages/skillz/src/skillz_experiments/`. Fix the two baseline repeats per validation case and assume no new noise. Cap each gain at one minus the case mean. Six baselines had too little total gain to beat the repeat floor. On three others even the least variable gains at that floor missed the margin. Verify a passing example for the remaining 23. Six incomplete starts excluded.
[^20]: Same six searches as [^16]. Compare the original snapshots with [easy-cheese #918](https://github.com/paulnsorensen/easy-cheese/pull/918) at `d002f9b3`. Six of twelve validation case appearances still matched the authored fields. Use the archived criteria for replay. Require a passing command and complete grades. Compare each parent and child on the same training sample. The sales example uses controlled marks and `packages/skillz/src/skillz_experiments/_graders.py:105-109`, not a model run.
[^21]: Original `culture` comparison 2 in [^16]. Hold all levels fixed and average (level − 1)/3 without the automatic zero in `_graders.py:105–109`. The baseline changes from 37.50% to 77.38%. The edit stays at 88.54%. Use the original rule for selection.
[^22]: Local sensitivity check, 2026-12-16. Two cases × two versions × two attempts. Regrade only four conversational items on one case and three on the other. Use the Opus judge with fixed, redacted prompt and schema per conversation, no earlier grades, no new agent runs and no holdout. Keep other original grades fixed. These records lack the original tool trace and final files sent to the judge. See `evaluation/_evaluator.py:136–147` and `_graders.py:286–313` under `packages/skillz/src/skillz_experiments/`.
[^23]: Same six searches as [^16]. Count each edited validation attempt once. Of 144, one failed the command and 91 failed a required item. The latter include 42 failures to offer or recommend Mold for a spec, 27 on the second review and 18 on deciding for the user. Use the archived criteria, not later wording.

_Source: Journey search and validation research, campaign replay, optimizer sources above and owner direction · Updated: 2026-12-16_
