# GEPA multi-objective search and the skillz token objective

This page began as research into the pre-`quality-then-tokens` implementation. That historical search used task correctness as its only scalar and sent no GEPA objective scores. The current default, when `min_token_saving` is set, is one gated quality-then-token search. An explicit `--objective quality` still uses only correctness; an explicit `--objective tokens` starts in the token objective.
GEPA 0.1.4 uses objective scores to select parents, while the scalar minibatch score governs acceptance and the scalar validation mean ranks final GEPA results. The durable research report is `research/gepa-multi-objective-cost-search/gepa-multi-objective-cost-search.md` in the cheese corpus.

## Current skillz behavior

The search passes the scalar objective string "Maximize independent task correctness." and uses `candidate_selection_strategy="pareto"` with `frontier_type="hybrid"` ([engine](../../../packages/skillz/src/skillz_experiments/search/_engine.py)). An explicit quality objective emits no token `scores`. A phased objective emits gated `neg_tokens_if_held` side information in **both** phases for the hybrid parent frontier. During the quality phase, acceptance ignores the token tie, skips a perfect minibatch, and admits only a higher scalar minibatch sum. The token phase enables the cheaper tie and reflects on perfect minibatches. Its score rewards fewer task tokens only where correctness holds against the **original seed**; a dropped case gets a penalty. `CheaperTie` admits an equal-correctness child only if its task-token saving meets `min_token_saving`. The token phase still accepts a higher-correctness child by scalar score.

A phased run switches after a stall, idle limit, or half of its **live** search allowance after finalist reserves. Replayed outcomes do not count as new live calls. On resume, a token phase starts GEPA from the admitted quality parent, while scoring and holdout comparisons still use the original seed baseline. The run keeps an independent holdout gate and its finalist and holdout call reserves. The export's `"cost_usd": None` does not measure or optimize dollar cost.

## Recommended two-pass procedure

For more control, run a quality search first and a token search second, each with its own baseline, approvals, and budget ([autoimprove-run](../../../skills/skillz/references/autoimprove-run.md), [gh-757 AC-9](../criteria/gh-757.md)). This remains the recommended procedure pending an A/B comparison with the phased search, especially when the operator needs a separate quality checkpoint before spending a token budget. ADR-016 records the token rule, and ADR-018 lets an explicit token search skip `cases-too-easy` ([decisions](../decisions/skillz-autoimprove.md)).

## What GEPA 0.1.4 does with objective scores

GEPA 0.1.4 reads objective scores from `side_info["scores"]` (`gepa/adapters/optimize_anything_adapter/optimize_anything_adapter.py:672-681`).
Each value must be higher is better, so a token count needs a sign flip or an inverse ([Candidate Selection Strategies](../sources/gepa-candidate-selection.md)).
`optimize_anything` defaults to `frontier_type="hybrid"`: one frontier per validation case plus one per objective (`gepa/optimize_anything.py:482`, `gepa/core/state.py:584-600`).
An objective frontier holds only the programs with the highest mean on that objective (`gepa/core/state.py:474-484`). It is not a set of non-dominated vectors.
`StrictImprovementAcceptance` compares only the sums of the scalar minibatch scores (`gepa/strategies/acceptance.py:44-53`).
`best_idx` takes the highest scalar validation mean (`gepa/core/result.py:76-79`).
The [DSPy GEPA overview](https://dspy.ai/api/optimizers/GEPA/overview/) states the same split: "objectives only affect parent and merge selection".

## Trade-offs against two passes

The phased search can reflect from an admitted low-token parent without losing the correctness gate. Its scalar acceptance cannot trade away correctness merely because an objective frontier favors a cheap parent. A two-pass run still gives each objective its own approval and budget, and a separate gate verdict for each patch. Neither procedure turns lower tokens into evidence of better task performance.

Open GEPA issue [#532](https://github.com/gepa-ai/gepa/issues/532) notes that sum-based acceptance can accept a child that loses a case its parent passed. The skillz token feedback therefore penalizes cases that fall below the original seed, and the independent holdout gate remains decisive.

_Source: GEPA 0.1.4 installed source, skillz code at 2026-12-10, [Candidate Selection Strategies](../sources/gepa-candidate-selection.md), DSPy GEPA overview, GEPA issue #532 · Updated: 2026-12-10_
