# Evaluation Protocol · MAS-PromptBench Docs

The MAS-PromptBench team's evaluation protocol, verified 2026-12-16, separates the search budget, final validation and paired testing.
A higher validation mean decides which prompts reach the test. It is not a release guarantee.[^1]
Canonical source: [Evaluation Protocol · MAS-PromptBench Docs](https://juyangbai.github.io/MAS-PromptBench/docs/evaluation/protocol/)

## What counts against 600 rollouts?

The MAS-PromptBench evaluation protocol allows up to 600 usable optimization rollouts per method, configuration and optimizer seed.
One rollout runs the entire system on one example. It may make many model and tool calls.[^1]

- Correct, wrong and malformed answers count if they can be scored.
- Infrastructure failures do not count. The protocol retries twice with the same request seed, then marks the result unusable.
- The runner reserves a batch before dispatch and trims it at the limit.
- Final validation and testing are outside this allowance. They still use resources.[^1]

The protocol records task, judge and reflection usage separately.
Compare the [cost to reach the first candidate](./run-protocol.md) before treating equal rollout ceilings as equal spend.

## How validation locks the choice before paired testing

MAS-PromptBench fixes train, validation and test IDs before optimization.
Methods can see train and validation, not test. Every dataset has 50 validation examples; the training count is usually 150.[^1]

1. Search returns a candidate set of prompts.
2. Greedy final validation compares it with the initial prompts using paired request seeds for each example.
   Only a strictly higher mean wins. A tie, regression, unusable record or invalid infrastructure run keeps the initial prompts.
3. The runner seals the choice in `selection.json` before loading test rows.
   It tests the chosen and initial prompts with matched seeds. The gain in percentage points is 100 times the difference in test means.[^1]

A fallback therefore gives zero gain. A validation winner can still lose on test.
The protocol aggregates paired results across three optimizer seeds, not three independent datasets.[^2]

## What the score verifies

The MAS-PromptBench protocol scores each usable example zero or one in every phase and averages the results.
It also returns feedback text. It does not define a graded training score for a near miss.[^3]

For LiveCodeBench and APPS the protocol runs only the first three tests.
For SWE-bench it checks the shape of the diff without applying it or running tests.
In contrast, [v1, Appendix A.2](./mas-promptbench-when-does-prompt-optimization-improve-multi-agent-llm-systems.md) describes full code tests and applied patches.[^3][^4]
A patch that looks valid is not proof that a bug is fixed.

[^1]: [Evaluation Protocol, Fixed splits, One job, three phases, Budget and charging, and Telemetry](https://juyangbai.github.io/MAS-PromptBench/docs/evaluation/protocol/).
[^2]: [Evaluation Protocol, Decoding and seeds and Statistics](https://juyangbai.github.io/MAS-PromptBench/docs/evaluation/protocol/).
[^3]: [Evaluation Protocol, Scorers](https://juyangbai.github.io/MAS-PromptBench/docs/evaluation/protocol/).
[^4]: [Bai and Shi, v1, Appendix A.2, p. 19](https://arxiv.org/pdf/2606.23664).

_Source: https://juyangbai.github.io/MAS-PromptBench/docs/evaluation/protocol/ · Updated: 2026-12-16_
