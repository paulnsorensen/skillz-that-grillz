# MIPROv2 - DSPy

The DSPy project's API reference, verified 2026-12-14, explains how MIPROv2 searches combinations of instructions and example demonstrations for a program's predictors.[^1]
Canonical source: [MIPROv2 - DSPy](https://dspy.ai/current/api/optimizers/MIPROv2/)

## How DSPy builds the choices

A predictor is one step that calls a model.
MIPROv2 can use labeled training examples and can also run the program to collect examples that meet its metric.
This second process is called bootstrapping.
A proposal model can use those examples, information about the dataset and the program, and a generation tip to propose instructions.[^1]

An example in the prompt shows the model how to perform the task.
A validation case instead tests a proposed prompt.
Do not turn validation failures or reserved confirmation cases into demonstrations.

## What the optimizer scores

MIPROv2 uses Bayesian optimization: the scores of combinations already tried guide the next choices.
One trial can set instructions and examples for several predictors.
With minibatches enabled, trials use subsets of the validation set and periodically evaluate promising combinations on the full selection set.
The best full validation result determines which program is returned.[^1]
An independent test still has a different job.

## Instructions without examples

DSPy can return a zero-shot prompt, one with no example demonstrations.
The implementation can use examples during instruction proposal and discard them before combination search.[^1]
An instruction-only output does not mean example collection was free.

The [automatic run settings](./mipro-optimizer-v2-py.md) determine whether small validation sets get a minibatch discount.
The API does not establish that this optimizer is cheaper for a multi-turn skill.

[^1]: [DSPy, MIPROv2 compile method and explanation of the algorithm](https://dspy.ai/current/api/optimizers/MIPROv2/)

_Source: https://dspy.ai/current/api/optimizers/MIPROv2/ · Updated: 2026-12-14_
