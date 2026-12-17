# Run Protocol

The MAS-PromptBench team's Run Protocol README, verified on the main branch on 2026-12-16, shows why the budget needed to try one proposal differs between GEPA and MIPRO.
These are rollout counts for a specific configuration, not model calls or prices.[^1]
Canonical source: [Run Protocol](https://github.com/juyangbai/MAS-PromptBench/blob/main/optimizers/protocol/README.md)

## Cost of the first GEPA proposal

The Run Protocol's small-budget example uses 150 training rows and 50 validation rows.
GEPA spends 50 rollouts evaluating the original prompts on validation.
It then compares parent and candidate on three training rows each.
That requires 56 usable rollouts to score the first proposal and 106 to validate it if it wins.[^1]

MAMUT-GEPA has the same thresholds in this example.
A smaller allowance can exhaust the budget before a proposed improvement receives a score.
This is different from measuring a proposal and finding no gain.

## Cost of bootstrapping demonstrations for MIPRO

The Run Protocol charges MIPRO for collecting successful examples on training data before testing combinations.
Collection stops after at least five successes or at twice the training set size.
It then costs 50 rollouts to score the original prompts on validation and 50 per complete trial.[^1]

With 150 training rows, the first trial therefore needs 105 to 400 usable rollouts, depending on how many attempts the examples took.
The lower bound assumes immediate success. The upper bound allows 300 collection attempts.
It does not promise that the method found enough good examples.
The documented configuration runs up to three trials.[^1]

## What those counts leave out

The Run Protocol's thresholds describe different milestones.
GEPA's 56 buys a small training comparison. MIPRO's first trial already includes a full validation pass.
Neither number tells us how many model calls a rollout makes or includes the separate final comparison.[^2]

For skillz, count example collection and reserve confirmation before comparing methods.
Use the same task, eligible changes and spending cap. Do not import the benchmark's thresholds as a budget.
See the [evaluation protocol](./evaluation-protocol-mas-promptbench-docs.md) for what the shared allowance covers.

[^1]: [Run Protocol, Smoke budgets and Settings](https://github.com/juyangbai/MAS-PromptBench/blob/main/optimizers/protocol/README.md).
[^2]: [Run Protocol, Overview and Execution and charging](https://github.com/juyangbai/MAS-PromptBench/blob/main/optimizers/protocol/README.md).

_Source: https://github.com/juyangbai/MAS-PromptBench/blob/main/optimizers/protocol/README.md · Updated: 2026-12-16_
