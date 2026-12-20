# Building State-of-the-Art Enterprise Agents 90x Cheaper with Automated Prompt Optimization

Databricks' engineering article, verified 2026-12-14, distinguishes the calls spent finding a prompt on IE Bench from the cost of serving the resulting model.[^1]
Canonical source: [Building State-of-the-Art Enterprise Agents 90x Cheaper with Automated Prompt Optimization](https://www.databricks.com/blog/building-state-art-enterprise-agents-90x-cheaper-automated-prompt-optimization)

## Search cost on IE Bench

Databricks evaluated prompts for information extraction, a task that turns documents into structured results.
GEPA gave the highest scores of the three optimizers in this comparison.
The authors estimate that its search used roughly three times as many model calls as MIPRO or SIMBA, taking about two to three hours rather than one.
They describe runtime as an empirical estimate, not a fixed ratio.[^1]

The text calls the comparator MIPRO.
The estimate does not specify a cost for the DSPy MIPROv2 settings, models and multi-turn cases a skillz operator might choose.

## What the 90x figure compares

The article's 90x comparison is between serving GEPA-optimized gpt-oss-120b and baseline Claude Opus 4.1.
Databricks estimated serving cost from observed input and output tokens and model prices.
The article separately considers how many later requests would spread out the initial search cost.[^1]

For a one-off skill revision, there may be few later requests.
Measure proposal calls, agent turns, simulated users, grading, retries and confirmation before projecting a saving.
A cheaper deployed model does not establish a cheaper search.

[^1]: [Databricks, IE Bench optimizer comparison, lifetime cost and notes 2–3](https://www.databricks.com/blog/building-state-art-enterprise-agents-90x-cheaper-automated-prompt-optimization)

_Source: https://www.databricks.com/blog/building-state-art-enterprise-agents-90x-cheaper-automated-prompt-optimization · Updated: 2026-12-14_
