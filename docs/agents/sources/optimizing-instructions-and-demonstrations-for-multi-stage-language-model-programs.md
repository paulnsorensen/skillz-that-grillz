# Optimizing Instructions and Demonstrations for Multi-Stage Language Model Programs

Krista Opsahl-Ong and colleagues' research paper, verified 2026-12-14, shows how the original MIPRO tunes several stages of a language model program using a score for the finished task.[^1]
Canonical source: [Optimizing Instructions and Demonstrations for Multi-Stage Language Model Programs](https://arxiv.org/abs/2406.11695)

## Learning without a label for each stage

MIPRO treats the instruction and the examples shown to each module as choices in a larger program.
A program might first retrieve evidence and then produce an answer.
If a grader scores only the answer, it supplies no separate label for the retrieval step.

The authors generate candidate instructions and examples and use past evaluations to predict which combinations are worth testing.
They evaluate combinations against the downstream metric, the score obtained after the full program runs.[^1]
This can identify a useful combination without proving which individual stage caused a failure.

## What the seven programs show

The original MIPRO study reports better results than baseline optimizers on five of seven multi-stage programs using Llama-3-8B.[^1]
The study supports searching more than one module with a shared score.
It does not establish a call budget for interactive journeys, or show that the metric measures every required handoff.

## Version boundary

The MIPRO paper describes the research method.
For the current interface and the distinction between bootstrapping an example and retaining it in a prompt, see [MIPROv2 - DSPy](./miprov2-dspy.md).
The paper is not a head-to-head comparison with the version of GEPA used by skillz.

[^1]: [Opsahl-Ong et al., abstract and reported multi-stage experiments](https://arxiv.org/abs/2406.11695)

_Source: https://arxiv.org/abs/2406.11695 · Updated: 2026-12-14_
