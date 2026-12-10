# Candidate Selection Strategies

The GEPA team's guide on the `main` branch, verified 2026-12-03, describes how GEPA picks the parent of each proposal and how objective scores enter that choice.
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

The guide is the `main` documentation, not a versioned page for GEPA 0.1.4. The installed 0.1.4 source agrees on the frontier types and the `"scores"` key.
The guide describes parent selection only. Acceptance and the final candidate use the scalar score, as the DSPy GEPA overview states.
See [the multi-objective research page](../research/gepa-multi-objective-search.md) for the effect on the skillz token objective.

_Source: https://github.com/gepa-ai/gepa/blob/main/docs/docs/guides/candidate-selection.md · Updated: 2026-12-03_
