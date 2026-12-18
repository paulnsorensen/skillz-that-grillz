# Overview · MAS-PromptBench Docs

The MAS-PromptBench team's optimizer documentation, verified 2026-12-16, distinguishes the DSPy GEPA and MIPROv2 integrations from MAMUT-GEPA, a single GEPA search over all role prompts.[^1]
The editable unit is a prompt, not the whole workflow.
Canonical source: [Overview · MAS-PromptBench Docs](https://juyangbai.github.io/MAS-PromptBench/docs/optimizers/)

## Which parts of the real runner can change?

MAS-PromptBench exposes a predictor for each role to DSPy GEPA and MIPROv2.
An adapter installs the proposed prompts in the actual workflow runner.
Examples selected by MIPRO become part of the prompt. The task model, tools, connections and scorer stay fixed.[^1]

The adapter restores mandatory answer-format instructions outside the editable text.
The scorer returns a binary result and an explanation for reflective methods.[^2]
Sharing a runner does not guarantee that the scorer checks the full task. See the [evaluation protocol](./evaluation-protocol-mas-promptbench-docs.md).

## Joint search is not simultaneous editing

The MAS-PromptBench optimizer overview distinguishes three ways to search a set of role prompts:[^1][^3]

| Integration | How it proposes or selects edits |
| --- | --- |
| GEPA | DSPy uses Pareto selection, rotates components, reflects on batches of three and can merge candidates. |
| MIPRO | DSPy MIPROv2 tries instructions and examples. It uses three candidates, three trials, up to four bootstrapped examples, no labeled examples and no minibatching. |
| MAMUT-GEPA | The GEPA engine manages one joint search across roles. Its defaults still rotate components and allow merges. |

One search can retain a configuration across roles while revising just one component on a turn.
The labels do not tell us that every proposal changes every prompt.
The [v1 paper](./mas-promptbench-when-does-prompt-optimization-improve-multi-agent-llm-systems.md) describes MAS-GEPA and MAS-MIPRO, not the separate MAMUT-GEPA comparison.

## Credit for an intermediate role

The optimizer overview describes explicit approaches to local credit: HiveMind evaluates role coalitions and TAVO uses trajectory credit.
MAPRO mutates role choices using blame, MASPO judges pairs of alternatives and MASPOB selects variants with a bandit.[^1]
These are different mechanisms, not additional per-step labels supplied by the common task scorer.

The methods do not all cover the same configurations.
For example, GEPA and MIPRO each cover 147, while MAMUT-GEPA covers 12.[^1]
Compare only matched cases, and keep the [project page's naming discrepancy](./mas-promptbench.md) separate from the method descriptions.

[^1]: [MAS-PromptBench Docs, What gets optimized and The eight methods](https://juyangbai.github.io/MAS-PromptBench/docs/optimizers/).
[^2]: [MAS-PromptBench Docs, The real-runner bridge](https://juyangbai.github.io/MAS-PromptBench/docs/optimizers/).
[^3]: [MAS-PromptBench Docs, Method settings](https://juyangbai.github.io/MAS-PromptBench/docs/optimizers/).

_Source: https://juyangbai.github.io/MAS-PromptBench/docs/optimizers/ · Updated: 2026-12-16_
