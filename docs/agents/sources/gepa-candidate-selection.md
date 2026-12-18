# Candidate Selection Strategies

The GEPA team's guide, checked on `main` on 2026-12-03 and at version 0.1.4 on 2026-12-14, explains how GEPA chooses which candidate to edit next.[^1]
Canonical source: [Candidate Selection Strategies](https://github.com/gepa-ai/gepa/blob/main/docs/docs/guides/candidate-selection.md)

## Objective scores in the Candidate Selection Strategies guide

The GEPA candidate selection guide turns on multi-objective tracking through a `"scores"` dict in the evaluator's `side_info`.
Each value in `"scores"` must be higher is better. GEPA then keeps the frontier across these objectives itself.
The guide lists four `frontier_type` values: `instance`, `objective`, `hybrid`, and `cartesian`.
`optimize_anything` defaults to `hybrid`. `gepa.optimize` defaults to `instance`.

## Parent selection on a per-key frontier

GEPA's default `"pareto"` selector keeps the best candidates for each frontier key, a case or an objective.
It samples a parent in proportion to the number of keys that the parent wins.
A candidate that is best on no key is never a parent, even when no other candidate dominates it.
For a few objectives, the guide suggests a custom `NonDominatedSelector` that keeps every non-dominated candidate.

## Skillz relevance and limits of the candidate selection guide

The [GEPA 0.1.4 guide](https://github.com/gepa-ai/gepa/blob/v0.1.4/docs/docs/guides/candidate-selection.md) also describes the Pareto selector as a way to choose a parent for mutation.
This is not a rule for accepting the proposed change or for shipping a patch.[^1]
The installed 0.1.4 source agrees with the main guide on the frontier types and the `"scores"` key.
In GEPA's own quality search, the scalar score governs acceptance and final ranking; that is distinct from parent selection.
In skillz, [validation and the independent test](../research/choosing-an-optimizer-for-skillz-journeys.md) are separate decisions outside the parent selector.[^2]
See [the multi-objective research page](../research/gepa-multi-objective-search.md) for the effect on the skillz token objective.

[^1]: GEPA, [Candidate Selection Strategies, version 0.1.4](https://github.com/gepa-ai/gepa/blob/v0.1.4/docs/docs/guides/candidate-selection.md), introduction and built-in strategies.
[^2]: `packages/skillz/src/skillz_experiments/search/_engine.py:223-243` and `packages/skillz/src/skillz_experiments/run/_leaderboard.py:47-104`.

_Source: https://github.com/gepa-ai/gepa/blob/main/docs/docs/guides/candidate-selection.md and version 0.1.4 · Updated: 2026-12-14_
