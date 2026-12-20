# mipro_optimizer_v2.py

The DSPy project's MIPROv2 implementation on the main branch, verified 2026-12-14, enables automatic minibatching only when the selected validation set has more than 50 examples.[^1]
Canonical source: [mipro_optimizer_v2.py](https://github.com/stanfordnlp/dspy/blob/main/dspy/teleprompt/mipro_optimizer_v2.py)

## Automatic run settings

The MIPROv2 method `_set_hyperparams_from_run_mode` first selects the validation data for the requested preset.
It tests the length of that set against `MIN_MINIBATCH_SIZE`, which is 50.
The comparison is strictly greater than, not greater than or equal to.[^1]

| Validation examples after preset selection | Automatic minibatching |
| ---: | --- |
| 2 | Off |
| 50 | Off |
| 51 | On |

The threshold applies to validation examples, not the number of predictors, messages or calls made by an example.
It is a choice about evaluation cost, not a minimum sample size for a trustworthy result.

## Manual settings and limitations

When `auto` is unset with `None`, the method returns the caller's minibatch choice instead.
The compile path rejects a requested minibatch larger than the validation set when minibatching is active.[^1]
Settings and constants can change on the main branch. Pin a version before budgeting a comparison.

A full evaluation of two examples can still mean two expensive conversations.
Reducing that to one may drop the only example of a decision.
See the [MIPROv2 API](./miprov2-dspy.md) for the separate costs of generating choices and evaluating them.

[^1]: [DSPy source, MIN_MINIBATCH_SIZE, _set_hyperparams_from_run_mode and compile](https://github.com/stanfordnlp/dspy/blob/main/dspy/teleprompt/mipro_optimizer_v2.py)

_Source: https://github.com/stanfordnlp/dspy/blob/main/dspy/teleprompt/mipro_optimizer_v2.py · Updated: 2026-12-14_
