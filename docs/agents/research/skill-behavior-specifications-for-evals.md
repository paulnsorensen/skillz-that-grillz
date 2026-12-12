# Skill behavior specifications for evals

Separate author intent, concrete cases, execution policy, and grading evidence.
NVIDIA's `evals/EVAL.md` is the closest upstream intent document found in this bounded research.[^1]
It is not a universal Agent Skills behavior schema.
The original survey dates to 2026-10-10. The tag-counter pilot below is a local application of the research.

## What each source provides

| Source | Role | Important limit |
| --- | --- | --- |
| Agent Skills specification | Package metadata and discovery format | The instruction body remains free-form.[^2] |
| Agent Skills evaluation guide | Prompts, expected output, fixtures, and evidence-backed assertions | Qualitative results still need judgment.[^3] |
| Anthropic skill-creator | Authoring interviews, paired comparisons, and activation tests | Its example schema differs from other guides.[^4] |
| NVIDIA SkillEvaluator | Author intent plus dataset and execution artifacts | Extensions belong to its runner.[^1] |
| OpenAI eval-skills | Outcome, process, style, and efficiency goals before authoring | A method and example, not a universal schema.[^5] |
| Firebase evaluation workflow | Baseline, activation, single-skill, and integrated user journeys | Reported practice, not independently reproduced here.[^6] |

These sources complement each other.
Packaging conformance does not prove that a skill performs its task correctly.

## NVIDIA's upstream intent document

The generator reads `Questions`, `Behaviors`, `Negative Cases`, and `Notes` headings.
Author-specified behaviors remain requirements when trial agents omit them.[^1]
That rule protects expected behavior from becoming a description of current failures.

NVIDIA separates these artifacts:[^1]

- `evals/EVAL.md`: author guidance for case generation.
- `evals/evals.json`: prompts, expected outputs, and optional assertions.
- `evals/config.yml`: runtime policy, attempts, and thresholds.
- `evals/files/`: input fixtures.
- `evals/grader.py` or `evals/grader.sh`: custom checks.
- `evals/environment/`: reproducible execution setup.

Optional routing fields include `expected_skill`, `expected_script`, and `acceptable_skills`.
A null expected skill represents a negative routing case.
These fields do not establish cross-runner compatibility.
Refinement can derive expected outputs from trajectories.
Preserve independent author requirements when reviewing those outputs.

## Format differences must remain explicit

The inspected Anthropic schema uses `expectations`.
The Agent Skills guide uses `assertions`.
Their grading examples also differ.[^3][^4]
Select and validate the consumer before generating machine-readable cases.

No inspected source mandates a universal requirement-to-scenario-to-evidence traceability format.
This is a bounded finding, not proof that no such format exists.

## Authoring order and evaluation layers

OpenAI starts with measurable success dimensions before skill authoring.[^5]
Firebase starts with expected outcomes and a no-skill baseline.[^6]
The Agent Skills guide refines detailed assertions after observing initial outputs.[^3]
These sequences differ without contradicting packaging requirements.

Anthropic compares a new skill with no skill, or an update with the previous revision.
It also tests activation with positive queries and near-miss negatives.[^4]
Activation, task success, and multi-skill workflow success are separate questions.
A strong task result does not establish correct activation.

## Check that a skill acts only when it should

A skill that reports success but leaves the files unchanged fails a request to edit them.
The same unchanged files are required when the user asks only for an audit.
Anthropic's [Demystifying evals for AI agents](../sources/demystifying-evals-for-ai-agents.md) recommends grading the resulting state rather than a prescribed sequence of tool calls.[^7]
Pair requests that require action with similar requests that forbid it.
Keep a process check when the process matters: an edit before approval is wrong even if the agent later restores the file.[^8]

The `/skillz wedge` pilot checks a real artifact. Its paired tasks use the same notes skill without a Python project file.[^9]
The deployment host has `uv` in `no-uv-project` and lacks it in `no-uv-binary`.
Both require Python. The first calls the script through `uv`; the second calls it with isolated Python and no external packages.[^10]

1. Use the original case files to select the delivery, not the agent's claim. Check the invocation in the delivered skill and reject new project or packaging files.
2. Run the checked command outside the skill directory in the grader sandbox. Two notes containing `#red #blue #red` and `#red #blue` must produce three red tags and two blue tags. Include a nested note that must not count. Change the notes to test tie order and hard-coded output, then test empty input.
3. Replay trusted examples before a live run. The validator checks both standard-library examples and the missing helper. Replay the positive `uv` example separately with preloaded dependencies. If the trusted import probe fails, the runner skips the judge and leaves the slot unscored. Restore the runtime and resume.[^14]
4. A failed command check skips the judge. Leave the explanation of why the helper shipped unpackaged to the judge.[^11]

## Capability and regression evals for skills

A difficult skill task becomes a regression test when the skill solves it reliably, not the first time it succeeds.
Anthropic's agent evals article distinguishes capability (what can improve) from regression (what must keep working).[^7]
Start with a real failure, repeat the task from clean copies of the same inputs, and inspect unexpected results before changing the skill.

To measure whether a skill succeeds on every attempt, define a binary success condition first.
With one success and one failure, the pair counts as a success for `pass@2` (at least once), but not for `pass^2` (both times).
For a skill that can modify user files, check for unauthorized changes on every trial.
The two baseline scores in `report.json` are observations, not a reliable estimate of either probability.[^12]

The runner's `regression: true` flag records a session failure, not a label for every easy case.
The baseline reports two scores per case. For a train regression, the classifier uses only the first score, which search reuses.
It uses both scores for validation and holdout. All included scores of 1 mean `pass-to-pass`, all zeros mean `fail-to-pass`, and anything else means `partial`.
For example, `[1, 0]` is `pass-to-pass` on train but `partial` on validation or holdout.[^12]

## Draft hard cases before the first baseline

How can skillz tell an expert answer from a plausible generic one?
Give the agent two tasks that differ in one constraint. The right decision must change, and the grader must be able to observe the difference.
The `/skillz autoimprove` drafting instructions now call for a fresh agent **before** the first baseline, even when the skill ships cases.[^13]
Give that agent the goal, constraints, representative inputs and redacted failures. Withhold the skill implementation and the author's solution.
This is a drafting instruction, not a runner-enforced guarantee of independence. The later `cases-too-easy` stop still applies to quality search.
Keep the pair in one family so it stays in one split. Retain regression cases, hide holdout evidence from the optimizer and ask the user to approve the cases and budget before scoring.[^13]

## Proposed local practice

This section is synthesis, not a claim of upstream standardization.

1. Write stable behavior requirements before the candidate skill.
2. Derive cases with explicit inputs and observable expected artifacts.
3. Record the requirement IDs that each case checks.
4. Use executable checks for mechanical facts.
5. Use evidence-backed review for scenario altitude and behavioral meaning.
6. Preserve rejected actions, unchanged-state assertions, and other negative cases.
7. Record environment, revision, commands, failures, and unrun checks.
8. Keep observed baseline failures separate from intended behavior.
9. Keep performance comparisons separate from correctness claims.
10. Use independent holdout cases before claiming general improvement.

For BDD generation, inspect [suite design](./behavioral-bdd-gherkin.md).
Test that generated scenarios detect a representative real regression.
A passing text rubric alone cannot establish that result.

## Relationship to the existing skillz runner

This research does not replace the existing runner's contract or approval workflow.
[Autoimprove decisions](../decisions/skillz-autoimprove.md) describe contracts and command/hybrid graders.
[Pragmatic autoimprove decisions](../decisions/skillz-pragmatic-autoimprove.md) describe approved cases, family splits, budgets, and holdout comparisons.
Follow current runner instructions when adapting these requirements.
Do not label a runner-neutral case document as a compatible runner dataset without validation.

## Sources

[^1]: https://docs.nvidia.com/skills/skillevaluator/eval-datasets
[^2]: https://agentskills.io/specification
[^3]: https://agentskills.io/skill-creation/evaluating-skills
[^4]: https://github.com/anthropics/skills/blob/main/skills/skill-creator/SKILL.md and https://github.com/anthropics/skills/blob/main/skills/skill-creator/references/schemas.md
[^5]: https://developers.openai.com/blog/eval-skills
[^6]: https://firebase.blog/posts/2026/08/eval-driven-development-agent-skills
[^7]: Anthropic, [Demystifying evals for AI agents](../sources/demystifying-evals-for-ai-agents.md), on outcomes, balanced tasks and repeated trials.
[^8]: `skills/skillz/SKILL.md:40-45` distinguishes audit from approved edits.
[^9]: `skills/skillz/evals/evals.json` (cases 5 and 13), `skills/skillz/evals/autoimprove.json:7-19` and `skills/skillz/evals/gates/tag_counter.py`.
[^10]: `skills/skillz/evals/files/notes-skill.md:7-13` and `skills/skillz/references/offload.md:81-117`.
[^11]: `skills/skillz/evals/gates/journey.py:215-231` and `packages/skillz/src/skillz_experiments/evaluation/_evaluator.py:257-269`.
[^12]: `skills/skillz/references/autoimprove-run.md:38-46`, `skills/skillz/references/eval-formats.md:73-83` and `packages/skillz/src/skillz_experiments/run/` (`_baseline_pass.py:18-22,38-44` and `_reproduce.py:17-36`).
[^13]: `skills/skillz/references/experiments.md` (Draft the cases), `skills/skillz/references/criteria-drafting.md:48-54` and `skills/skillz/references/autoimprove-run.md:28-47,63-65`.
[^14]: `skills/skillz/evals/README.md`, `skills/skillz/evals/proofs/` and `packages/skillz/tests/skillz_experiments/test_skillz_tag_counter.py`.

_Source: Skill behavior specification research, Anthropic and the skillz files cited above · Updated: 2026-12-12 · Supersedes: the claim that both train scores determine regression status_
