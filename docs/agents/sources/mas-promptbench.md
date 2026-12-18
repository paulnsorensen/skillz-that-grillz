# MAS-PromptBench

Juyang Bai and Laixi Shi's MAS-PromptBench project page, verified 2026-12-16, reports an expanded benchmark.
No optimizer leads on every workflow. The page compares four main methods and tests eight on a smaller group of tasks, unlike the two in the [arXiv preprint](./mas-promptbench-when-does-prompt-optimization-improve-multi-agent-llm-systems.md).[^1]
Canonical source: [MAS-PromptBench](https://juyangbai.github.io/MAS-PromptBench/)

## Sequential workflows in MAS-PromptBench

The MAS-PromptBench project page defines a sequential workflow as a one-way chain.
Each agent receives its predecessor's output. A user who redirects the conversation or withholds approval changes the problem.[^1]

On nine tasks, sequential workflows gained 7.5 percentage points for MAS-MIPRO and 6.0 for MAS-GEPA.
MAS-GEPA led on independent agents, MAS-MIPRO on sequential and centralized teams, and MASPO on decentralized teams.[^2]
These are gains over each starting configuration, not absolute success rates or a test of which method is cheaper.

The separate eight-method comparison uses only HotpotQA, LiveCodeBench and BFCL.
There, sequential gains were 13.0 points for MAS-MIPRO, 12.0 for MAS-GEPA and 9.0 for MAMUT-GEPA.[^3]
In the four-method model comparison on those tasks, the sequential average fell from 8.6 points with Qwen3.5-9B to 1.4 with Llama-3.1-8B-Instruct.[^3]
A rank from one model is weak evidence for a different harness.

## Freeform versus structured communication

The expanded MAS-PromptBench benchmark reports the largest gain with freeform messages.
On the three tasks above, the average over MAS-GEPA, MAS-MIPRO and MASPO was 4.9 points, versus 2.4 for semi-structured and 3.0 for structured messages.[^4]

This reverses the ordering in [v1, Table 5](./mas-promptbench-when-does-prompt-optimization-improve-multi-agent-llm-systems.md), which compared two methods on two tasks.
Those averages answer different questions. They do not isolate message format across versions.
A larger gain can also reflect a weaker starting point. Do not remove a required handoff field on this evidence.

> ⚠️ Conflicts with the [optimizer overview](./overview-mas-promptbench-docs.md): the project page lists TRUCE where the documentation lists TAVO.
> Whether the names refer to the same implementation needs human resolution. Do not attribute one method's numbers to the other.[^3][^5]

[^1]: [MAS-PromptBench, Contributions and Workflow Topologies](https://juyangbai.github.io/MAS-PromptBench/).
[^2]: [MAS-PromptBench, Findings, Factor 2: Workflow Topology](https://juyangbai.github.io/MAS-PromptBench/).
[^3]: [MAS-PromptBench, Ablation: Optimizers & Task Models](https://juyangbai.github.io/MAS-PromptBench/).
[^4]: [MAS-PromptBench, Findings, Factor 3: Communication Protocol](https://juyangbai.github.io/MAS-PromptBench/).
[^5]: [MAS-PromptBench Docs, The eight methods](https://juyangbai.github.io/MAS-PromptBench/docs/optimizers/).

_Source: https://juyangbai.github.io/MAS-PromptBench/ · Updated: 2026-12-16_
