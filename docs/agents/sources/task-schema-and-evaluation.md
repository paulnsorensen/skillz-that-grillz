# Task Schema and Evaluation

Sierra Research's τ-bench evaluation guide, verified 2026-12-14, explains how a reference route defines an expected database state without requiring an agent to copy the route.[^1]
Canonical source: [Task Schema and Evaluation](https://github.com/sierra-research/tau2-bench/blob/main/docs/evaluation.md)

## Reference actions versus required actions

The τ-bench database check runs the reference actions in a fresh environment.
It compares the resulting database state with the one the agent produced.
A different sequence of calls can pass if it reaches an equivalent state.[^1]

The task's `reward_basis` determines which checks count.
The default includes the database and required communication checks.
A task can override that choice. The listed actions themselves must match only when the action check is enabled.[^1]

## Why separate checks matter

A correct final database does not tell a reviewer whether the agent gave the user required information.
A correct message does not establish that the underlying change happened.
The selected checks combine multiplicatively, so a zero on any required part prevents full success.[^1]

For a skill journey, accept different valid ways of producing an artifact.
If an edit before approval is forbidden, also inspect when the edit occurred.
The final artifact cannot reveal an earlier change that was undone.
This last example is an application to skillz, not a claim that τ-bench models that approval process.

[^1]: [Sierra Research, Task Schema and Evaluation, reward basis and reference actions](https://github.com/sierra-research/tau2-bench/blob/main/docs/evaluation.md)

_Source: https://github.com/sierra-research/tau2-bench/blob/main/docs/evaluation.md · Updated: 2026-12-14_
