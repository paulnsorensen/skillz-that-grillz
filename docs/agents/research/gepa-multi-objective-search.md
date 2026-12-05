# GEPA multi-objective search and the skillz token objective

The skillz GEPA search optimizes one scalar, task correctness. Token cost enters only as a tie-break under `--objective tokens`, in a second run.
GEPA 0.1.4 can track more objectives, but those objectives choose parents only. The scalar score still decides acceptance and the final candidate.
So wiring a token objective into GEPA cannot by itself replace the two passes.
The durable research report is `research/gepa-multi-objective-cost-search/gepa-multi-objective-cost-search.md` in the cheese corpus.

## What the skillz GEPA search optimizes today

The skillz GEPA search passes one objective string, "Maximize independent task correctness.", and one scalar score per case ([`search/_engine.py:228-229`](../../../packages/skillz/src/skillz_experiments/search/_engine.py)).
`candidate_selection_strategy="pareto"` uses the per-case frontier, not a cost frontier (`search/_engine.py:217`).
`feedback_for` puts the grader sub-scores under `grader_scores`, not `scores` ([`run/_outcomes.py:166-168`](../../../packages/skillz/src/skillz_experiments/run/_outcomes.py)).
GEPA therefore sees no objective scores, and its `hybrid` default acts as an instance frontier.
The export writes `"cost_usd": None`, so no dollar cost is measured or optimized.

## How the token objective works in two passes

The skillz token objective is lexicographic: correctness first, then fewer tokens at equal correctness.
`--objective tokens` needs `min_token_saving` ([`run/_continuation.py:33-58`](../../../packages/skillz/src/skillz_experiments/run/_continuation.py)).
It swaps `strict_improvement` for `CheaperTie` and turns off `skip_perfect_score` (`search/_engine.py:42-62, 220-224`).
`CheaperTie` accepts a higher minibatch sum with no token check. At an equal sum, it asks `cheaper` for the `min_token_saving` margin.
The procedure runs a quality search first and a token search second, each with its own baseline, approvals, and budget ([autoimprove-run](../../../skills/skillz/references/autoimprove-run.md), [gh-757 AC-9](../criteria/gh-757.md)).
ADR-016 records the token rule, and ADR-018 lets a token search skip `cases-too-easy` ([decisions](../decisions/skillz-autoimprove.md)).

## What GEPA 0.1.4 does with objective scores

GEPA 0.1.4 reads objective scores from `side_info["scores"]` (`gepa/adapters/optimize_anything_adapter/optimize_anything_adapter.py:672-681`).
Each value must be higher is better, so a token count needs a sign flip or an inverse ([Candidate Selection Strategies](../sources/gepa-candidate-selection.md)).
`optimize_anything` defaults to `frontier_type="hybrid"`: one frontier per validation case plus one per objective (`gepa/optimize_anything.py:482`, `gepa/core/state.py:584-600`).
An objective frontier holds only the programs with the highest mean on that objective (`gepa/core/state.py:474-484`). It is not a set of non-dominated vectors.
`StrictImprovementAcceptance` compares only the sums of the scalar minibatch scores (`gepa/strategies/acceptance.py:44-53`).
`best_idx` takes the highest scalar validation mean (`gepa/core/result.py:76-79`).
The [DSPy GEPA overview](https://dspy.ai/api/optimizers/GEPA/overview/) states the same split: "objectives only affect parent and merge selection".

## Trade-offs of one multi-objective run against two passes

One multi-objective run would make GEPA breed from the cheapest accepted candidate, because that candidate wins the token key.
It would still need `CheaperTie`, because the built-in acceptance never reads objective scores.
It must also settle three rules that the two passes keep apart:

- The `cases-too-easy` stop applies to quality and is skipped for tokens (ADR-018).
- The six-candidate floor and the budget are per pass (gh-757 AC-6). Two objectives share one budget in one run.
- The gate verdict would cover one patch that mixes quality and token changes, which affects `promote` against `promote-cheaper`.

No source checked on 2026-12-03 compares one multi-objective run with sequential quality-then-cost runs. No GEPA source warns about a trade of correctness for cost.
Open GEPA issue [#532](https://github.com/gepa-ai/gepa/issues/532) notes that sum-based acceptance can accept a child that loses a case its parent passed. It proposes a protected-objective acceptance that has not shipped.
v0.1.4 (2026-07-15) is the latest release. `main` adds a fix that rejects missing objectives before admission.

## Open choices for a multi-objective skillz search

These choices stay open until a `/mold` pass decides them:

- The parent selector: the built-in per-key `pareto` front or a custom `NonDominatedSelector`.
- The token objective form: negated mean tokens, an inverse, or a saving ratio against the seed.
- The frontier type: `hybrid`, `objective`, or `cartesian`.
- The smallest local check: an offline `search()` test with a fake evaluator that returns `scores: {"neg_tokens": ...}` and asserts the parents that GEPA selects.

_Source: GEPA 0.1.4 installed source, skillz code at 2026-12-03, [Candidate Selection Strategies](../sources/gepa-candidate-selection.md), DSPy GEPA overview, GEPA issue #532 · Updated: 2026-12-03_
