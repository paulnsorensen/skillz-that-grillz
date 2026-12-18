# MAS-PromptBench: When Does Prompt Optimization Improve Multi-Agent LLM Systems?

Juyang Bai and Laixi Shi's arXiv preprint (2606.23664v1, submitted 2026-06-22) compares two ways to improve a team's answer by changing role prompts.
The preferred optimizer depends on how agents communicate. The paper explicitly excludes skills from the editable instructions.[^1]
Canonical source: [MAS-PromptBench: When Does Prompt Optimization Improve Multi-Agent LLM Systems?](https://arxiv.org/pdf/2606.23664)

## One team score, two ways to search

MAS-PromptBench v1 maximizes a task metric between zero and one for the whole system, subject to a limit on complete task runs.
The prompts form one joint configuration. This does not specify how many prompts change in a proposal.[^1]

- **MAS-GEPA** keeps a candidate pool per agent. It rotates through roles, changing one while holding the others fixed.
  Reflection uses the agent's trace, surrounding messages, team result and written feedback.
  Training batches contain three examples. Five full validation rounds without improvement stop the search.[^2]
- **MAS-MIPRO** treats agents as modules. Each gets three instruction choices and three sets of up to four examples collected from training runs.
  It tries three combinations across agents and evaluates each on the full validation set.[^2]

> ⚠️ Conflicts with §5: the overview describes both methods as sequential per-agent updates.
> Appendix A.4 explicitly describes joint search for MAS-MIPRO. The account above follows the detailed method.
> Whether the overview accurately describes the original runs needs human resolution.[^2]

Both methods use 25 training and 25 validation examples.
Only a configuration that beats the starting prompts on validation advances. Final evaluation excludes optimization examples.[^2]
Neither method assigns a measured share of the end result to each intermediate step.

## Where the preferred optimizer changes

Table 5 of MAS-PromptBench v1 compares gains over the starting prompts on HotpotQA and LiveCodeBench across four multi-agent workflows.
The entries are average changes in percentage points, not final accuracy.[^3]

| Method | Freeform | Semi-structured | Structured |
| --- | ---: | ---: | ---: |
| MAS-GEPA | +1.6 | +2.4 | +4.3 |
| MAS-MIPRO | +0.1 | +4.8 | +6.3 |

The nine-task study in §5.1 uses MAS-GEPA. The authors add MAS-MIPRO only in §5.5.
For BFCL, a tool-calling task, sequential teams gained 24 points in CrewAI and lost 4 in LangGraph.[^3]
That difference does not isolate the framework as the cause.

The [expanded project results](./mas-promptbench.md) reverse the communication trend on a different comparison.
The [website protocol](./evaluation-protocol-mas-promptbench-docs.md) also uses different code checks.
Neither should be read back into v1.

[^1]: [Bai and Shi, v1, §3, equations 2–3 and Remark 1](https://arxiv.org/pdf/2606.23664).
[^2]: [Bai and Shi, v1, §5 introduction and Appendix A.4, pp. 6 and 21](https://arxiv.org/pdf/2606.23664).
[^3]: [Bai and Shi, v1, Tables 2, 3 and 5 and §5.5](https://arxiv.org/pdf/2606.23664).

_Source: https://arxiv.org/pdf/2606.23664 · Updated: 2026-12-16_
