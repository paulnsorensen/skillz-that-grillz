# skillz-quality-then-tokens: a search spends its first phase on quality and its second on tokens

Source: skillz-autoimprove ADR-016 and ADR-018 amendments of 2026-12-04, spec skillz-phased-token-search

| id | kind | criterion | verified by |
| --- | --- | --- | --- |
| AC-1 | test | WHEN a `--search` call names no `--objective` and the contract sets `min_token_saving` THE SYSTEM SHALL use the objective `quality-then-tokens` and record it in `run.json` |  |
| AC-2 | test | WHEN a `--search` call names no `--objective`, sets no `min_token_saving`, and does not qualify for the default token phase (gh-875) THE SYSTEM SHALL use `quality` |  |
| AC-3 | test | WHILE the quality phase holds THE SYSTEM SHALL accept a child only with a higher minibatch sum, make no reflection when every record has `task_correct` of 1.0 or more, and reflect when a record is unscored |  |
| AC-4 | test | WHEN the stall signal reaches `stop`, `skip_limit` iterations pass idle, or half of the allowance is spent in the quality phase THE SYSTEM SHALL switch to the token phase, keep the pool, record the reason in `search_phases`, and not end the search, except when the [gh-875](gh-875.md) implicit policy cannot replace a perfect validated winner |  |
| AC-5 | test | WHILE the token phase holds THE SYSTEM SHALL use the cheaper-tie acceptance, reflect on a perfect minibatch, and count a cheaper tie as progress in the stall signal |  |
| AC-6 | test | WHERE the objective is a token objective THE SYSTEM SHALL report `scores.neg_tokens_if_held` per search case: `-min(tokens/seed_tokens, 2)` when the case score is at least the seed score, else `-2*(N+1)`, and report the penalty for a failed, rejected, or unknown-count outcome and nothing where the seed count is unknown |  |
| AC-7 | test | WHERE the objective is a token objective THE SYSTEM SHALL pass `frontier_type="hybrid"` to GEPA; WHERE the objective is `quality` THE SYSTEM SHALL send no `scores` key in the GEPA feedback |  |
| AC-8 | test | WHEN a candidate holds more cases than another THE SYSTEM SHALL give it the higher mean `neg_tokens_if_held`, whatever the token counts |  |
| AC-9 | test | WHEN a run resumes THE SYSTEM SHALL restore the current phase and the `search_phases` record, and SHALL refuse a different `--objective` |  |
| AC-10 | test | WHEN the seed saturates a family and the objective is `quality-then-tokens` THE SYSTEM SHALL start in the token phase and SHALL NOT stop with `cases-too-easy` |  |
| AC-11 | process | The `autoimprove` and `skillz-self-update` procedures keep two passes: pass 1 names `--objective quality`, pass 2 names `--objective tokens`, and they state that one `quality-then-tokens` run waits on the A/B follow-up | review of `skills/skillz/references/autoimprove-run.md` (Improve in two passes) and `.agents/skills/skillz-self-update/SKILL.md` |
| AC-12 | process | ADR-016 and ADR-018 carry amendments for the phased search, and gh-757 AC-1 is marked superseded by AC-1 | review of `docs/agents/decisions/skillz-autoimprove.md` and `docs/agents/criteria/gh-757.md` |
| AC-13 | test | WHEN the phase switches THE SYSTEM SHALL reset the idle count, compute the stall level only from observations after the switch, and make at least one token-phase proposal, except for the perfect validated winner stop under [gh-875](gh-875.md) |  |
| AC-14 | test | WHILE a phased search runs THE SYSTEM SHALL count both phases against one `metric_calls` bound, and after a half-allowance switch the token phase spends the rest |  |
| AC-15 | test | WHEN a candidate lacks the objective on some validation cases THE SYSTEM SHALL complete a real GEPA 0.1.4 run, which averages over the cases that report it |  |
| AC-16 | test | WHEN GEPA judges a proposal THE SYSTEM SHALL apply the rule of the phase that holds at that time |  |
