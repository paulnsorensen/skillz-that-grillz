# Demystifying evals for AI agents

Anthropic's engineering article, published 2026-01-09, explains how to evaluate multi-turn agents by checking the state they leave behind, not just their account of the work.[^1]
Canonical source: [Demystifying evals for AI agents](https://www.anthropic.com/research/demystifying-evals-for-ai-agents)

## What to measure in a multi-turn agent

An agent evaluation tests the model together with its tools and instructions.
A task states the starting conditions and the result a user needs.
A trial is one attempt from a clean starting state.
The transcript explains what happened; the outcome is what a user can verify afterwards.[^1]

For example, an agent can report that it updated a skill without changing a file.
Check the file and run the changed command.
Require a particular action only if the action itself matters, as with asking for approval.

## How to check the graders

Anthropic recommends starting with 20–50 tasks drawn from real failures and manual checks, including cases where the agent should refrain from acting.
Test a known solution before treating a low score as a model failure.
Use code for observable facts, and check model judgments against human labels for questions that need interpretation.
Read transcripts alongside scores to catch ambiguous requests, faulty graders and environment failures.[^2]

## What repeated trials show

Anthropic distinguishes two questions about repeated attempts at the same task:[^3]

- `pass@k`: how likely is at least one success in `k` attempts?
- `pass^k`: how likely are `k` successes in `k` attempts?

A capability suite exposes work the agent still struggles with.
A regression suite protects behavior that already works reliably.
Move consistently solved tasks into regression coverage and use fresh failures to test the next improvement.[^3]

## Application to skillz

For a skill that writes a helper, a plausible explanation is not evidence that the helper runs.
See [skill behavior specifications](../research/skill-behavior-specifications-for-evals.md) for a proposed check and [judge calibration](../research/llm-judge-scoring-and-binary-criteria.md) for how to review disagreements.
The article does not establish a pass threshold for skillz or measure this repository's skills.

[^1]: [Anthropic, “The structure of an evaluation”](https://www.anthropic.com/research/demystifying-evals-for-ai-agents)
[^2]: [Anthropic, “Going from zero to one”](https://www.anthropic.com/research/demystifying-evals-for-ai-agents)
[^3]: [Anthropic, “How to evaluate AI agents”](https://www.anthropic.com/research/demystifying-evals-for-ai-agents)

_Source: https://www.anthropic.com/research/demystifying-evals-for-ai-agents · Updated: 2026-12-12 · Supersedes: none_
