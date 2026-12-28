# Ingest Log

## Log


- 2026-09-23 · a1d28331d1b8715c · skipped-near-duplicate · agent-friendly-cli-design.md · cyclopts "Did you mean" correction already present verbatim in the Libraries table
- 2026-09-23 · a1d28331d1b8715c · merged · agent-friendly-cli-design.md · TOON output line superseded ("No independent measurement was found") by independent TOON benchmarks
- 2026-09-23 · a1d28331d1b8715c · new-page · toon-versus-json-for-llms.md · TOON versus JSON model accuracy, generation reliability, and vendor support
- 2026-09-23 · a1d28331d1b8715c · new-page · sources/improvingagents-toon-benchmarks.md · Improving Agents "TOON Benchmarks" source page
- 2026-09-23 · a1d28331d1b8715c · new-page · sources/notation-matters-token-optimized-formats.md · arXiv:2605.29676 "Notation Matters" source page
- 2026-09-23 · a1d28331d1b8715c · new-page · sources/toon-format-spec.md · toon-format README and vendor benchmark source page


- 2026-09-23 · pr86-coderabbit · merged · toon-versus-json-for-llms.md, sources/improvingagents-toon-benchmarks.md, agent-friendly-cli-design.md · review corrections: scope benchmark claims, remove unsupported training-data claim, attribute vendor claims to the secondary summary, toon-python is an encoder and decoder


- 2026-09-23 · bad68b8175321818 · merged · decisions/fromargs-cli-library.md · Cure preserved suggestions for leading flags and resolved nested async backends


- 2026-09-24 · fromargs-app-redesign · merged · decisions/fromargs-cli-library.md · ADR-001 and ADR-003 amended for the App redesign; ADR-005 added for decorators and forced JSON output


- 2026-09-24 · wedge-skill-packaging · new-page · decisions/wedge-skill-packaging.md · content key, release-asset publishing, reproducible builds, launcher trust model, and known limits for the wedge packaging tool

- 2026-09-25 · fdf83ace7cfe13b7 · merged · decisions/wedge-skill-packaging.md · Strip host-bound installed scripts and bump the asset format to 2 after hosted CI exposed cross-host hash drift

- 2026-09-25 · cdb0090a33349460 · merged · decisions/wedge-skill-packaging.md · Disable ZIP compression and bump the asset format to 3 after cross-host hash drift remained

- 2026-09-25 · 314e588 · merged · decisions/wedge-skill-packaging.md · Sort ZIP entries after shiv, bump asset format to 4, and verify macOS lock hash on hosted Linux CI

- 2026-09-24 · fromargs-publish-prep · merged · decisions/fromargs-cli-library.md · ADR-006 added for the tag-driven PyPI publish workflow

- 2026-09-26 · release-lanes · merged · decisions/fromargs-cli-library.md · Kept `v[0-9]*` for skills and future Wedge; secured both tag namespaces and registered the pending `fromargs` PyPI publisher

- 2026-09-26 · pr89-compatibility · merged · decisions/fromargs-cli-library.md, decisions/wedge-skill-packaging.md · Preserved independent fromargs and Wedge distributions after PR #88, and aligned Wedge build inputs with the fromargs release path

- 2026-09-26 · fromargs-v0.1.0 · merged · decisions/fromargs-cli-library.md · Recorded the approved first PyPI publication and the successful release workflow

- 2026-09-26 · pr89-trim · merged · decisions/wedge-skill-packaging.md · Export the skill closure from lib/fromargs/uv.lock so shiv's pip/setuptools/click stop shipping in every .pyz; publish only from the post-merge wedge workflow

- 2026-09-26 · pr89-cure · updated · decisions/wedge-skill-packaging.md · Recorded format 6 metadata normalization across umask 002/022, symlink and lock publication invariants, and no shared concurrency for pending-run safety

- 2026-09-26 · wedge-action · merged · decisions/wedge-skill-packaging.md · ADR-001 and ADR-003 amended for project-relative keys; ADR-007 added for portable wedge.toml projects, format 5, and the public actions/wedge composite action

- 2026-09-26 · pr93-integration · updated · decisions/wedge-skill-packaging.md · Integrated the portable project model with format 7 and the #89 validation and reproducibility safeguards
- 2026-09-26 · pr93-hardening · updated · decisions/wedge-skill-packaging.md · Recorded dependency overwrite protection, non-sudo gh installation, exported runner PATH, and failed-result preservation

- 2026-09-26 · wedge-content-digest · merged · decisions/wedge-skill-packaging.md · ADR-008: pin a digest over uncompressed contents, deflate assets, name them by that digest; bump the asset format to 8

- 2026-09-27 · wedge-mac-path · updated · decisions/wedge-skill-packaging.md · ADR-003 and ADR-008: build with `--no-cache`; publish rebuilds before it trusts an existing asset; record the hardlinked-cache drift evidence

- 2026-09-27 · wedge-fanout · updated · decisions/wedge-skill-packaging.md · ADR-009: every command discovers skills under `--root`; build, lock, and publish fan out with `--jobs` and share one site directory per project; `groups` in wedge.toml; check rejects committed `.pyz`; consumers pin wedge in a uv project of their own

- 2026-09-27 · ab3884d42165d951 · merged · decisions/wedge-skill-packaging.md · ADR-010 scopes direct committed bundles as an opt-in exception to legacy release-asset delivery; records source selection and corrupt-bundle checks.

- 2026-09-28 · skills-to-git-gouda · removed · README.md, .github/copilot-instructions.md, scripts/install.sh, skills/github-copilot-personal-instructions/SKILL.md · Moved prek, oss-hygiene, safe-settings, release, justfile, and github-copilot-repo-instructions to paulnsorensen/git-gouda; dropped them from the skill tables, install.sh known tools, and updated the remaining cross-reference to point at git-gouda
- 2026-09-28 · remove-respond · removed · README.md, .github/copilot-instructions.md, .github/workflows/validate.yml, justfile · Removed the respond skill and its post-reply tests; easy-cheese /affinage covers PR review-comment triage
- 2026-09-28 · retire-last-skills · removed · README.md, AGENTS.md, CONTRIBUTING.md, .github/copilot-instructions.md, .github/instructions/skills.instructions.md, .github/scripts/validate_skills.py, .github/workflows/validate.yml, .github/workflows/release.yml, justfile, .gitignore · Removed skills/gh, skills/file-handler, and skills/github-copilot-personal-instructions — the repo publishes no Agent Skills under skills/; deleted scripts/install.sh and its tests (no skills left to install); validate_skills.py now tolerates an absent skills/ and validates .agents/skills/ instead
- 2026-09-28 · merge-main-skillz · merged · README.md, AGENTS.md, CONTRIBUTING.md, .github/copilot-instructions.md, .github/instructions/skills.instructions.md, .github/workflows/release.yml · Kept skills/skillz from main (#102) as the one published skill; restored the README Skills table and the gh skill publish release steps



- 2026-09-28 · f7dd2d362d5fa3c5 · new-page · research/gepa-session-optimization.md · GEPA/session-analytics research ingest; exact identity and natural retrieval probes pass.
- 2026-09-28 · f7dd2d362d5fa3c5 · new-page · ideas/session-driven-skill-optimization.md · GEPA/session-analytics research ingest; exact identity and natural retrieval probes pass.
- 2026-09-28 · f7dd2d362d5fa3c5 · new-page · sources/skillz-session-analytics-pr-105.md · GEPA/session-analytics research ingest; exact identity and natural retrieval probes pass.
- 2026-09-28 · f7dd2d362d5fa3c5 · new-page · sources/gepa-gskill.md · GEPA/session-analytics research ingest; exact identity and natural retrieval probes pass.
- 2026-09-28 · f7dd2d362d5fa3c5 · new-page · sources/gepa-optimize-anything.md · GEPA/session-analytics research ingest; exact identity and natural retrieval probes pass.
- 2026-09-28 · f7dd2d362d5fa3c5 · new-page · sources/itsmostafa-gskill.md · GEPA/session-analytics research ingest; exact identity and natural retrieval probes pass.
- 2026-09-28 · f7dd2d362d5fa3c5 · new-page · sources/gepa-faq.md · GEPA/session-analytics research ingest; exact identity and natural retrieval probes pass.
- 2026-09-28 · f7dd2d362d5fa3c5 · new-page · sources/gepa-adapters.md · GEPA/session-analytics research ingest; exact identity and natural retrieval probes pass.
- 2026-09-28 · f7dd2d362d5fa3c5 · new-page · sources/gepa-releases.md · GEPA/session-analytics research ingest; exact identity and natural retrieval probes pass.
- 2026-09-28 · f7dd2d362d5fa3c5 · conflict-flagged · research/gepa-session-optimization.md · Resolved gskill identity, Pareto terminology, and prototype holdout claims with primary evidence; prior repositories remain unchanged.



- 2026-09-28 · 472a0c67d38bf2c8 · merged · research/gepa-session-optimization.md; ideas/session-driven-skill-optimization.md · Recorded approved bounded implementation, normalized case boundary, immutable evaluation, and private export. Six frozen retrieval probes passed after one lead repair.

- 2026-09-28 · 472a0c67d38bf2c8 · new-page · sources/codex-skill-discovery-isolation.md · Preserved pinned OpenAI skill-discovery evidence that ignore-user-config did not exclude host skill roots.



- 2026-09-28 · skillz-live-20260928 · merged · research/gepa-session-optimization.md; sources/codex-skill-discovery-isolation.md · Recorded authenticated self-test: 19 charged invocations, 16/16 tasks and 6/6 holdout runs passed; both search modes retained the seed. Preserved Codex exec argument and independent-validation corrections. All six frozen retrieval probes passed.

- 2026-09-28 · fec4e1e9156e1f05 · merged · decisions/wedge-skill-packaging.md · Add the /wedge teaching workflow, required build layout, fixed dependency closure, output-limit boundary, and relocated-launcher verification. All three frozen retrieval probes return the page at rank 1.
- 2026-10-01 · pr106-cure · updated · decisions/wedge-skill-packaging.md · Rebased the /wedge teaching section on ADR-004, ADR-005, ADR-007, ADR-009, and ADR-010 after the merge with main; dropped the superseded lib/fromargs layout and fixed-closure claims; cited files without line ranges.
- 2026-10-01 · skillz-wedge · updated · decisions/wedge-skill-packaging.md · Recorded the /skillz wedge handoff: skillz writes the behavior contract, /wedge packages it, and skillz never invokes /wedge.
- 2026-10-01 · skillz-wedge-bundle · updated · decisions/wedge-skill-packaging.md · /wedge ships its builder as a direct bundle; guard accepts compressed py2.py3 pure wheels; publish skips direct bundles.


- 2026-10-04 · 5f96f7f0ac775c0b · merged · decisions/skillz-autoimprove.md · Record the deferred Claude live-network verification gap from PR #118. All three frozen retrieval probes return the page at rank 1.
- 2026-10-05 · skillz-wedge-offload · updated · decisions/wedge-skill-packaging.md · #151: /wedge moved into /skillz wedge; one offload procedure for wedge and improve; fromargs by default, PEP 723 `uv run --script` when not wedged; builder at skills/skillz/wedge/; ADR-009 nested-in-skill defaults rule. Reverses the 2026-10-01 skillz-wedge split.


- 2026-10-10 · d18eff71e7d8b81a · new-page · research/behavioral-bdd-gherkin.md · Curated BDD altitude, candidate comparison, and regression evidence; no existing topic owner.
- 2026-10-10 · d18eff71e7d8b81a · new-page · research/skill-behavior-specifications-for-evals.md · Curated upstream intent documents, evaluation methods, and schema differences; existing runner decisions remain unchanged.
- 2026-10-10 · skillz-journey-evals · updated · decisions/skillz-autoimprove.md · ADR-008 to ADR-010: journey case kind, declared task tool surface, and a separate journey budget of 1000 calls and 28800 seconds.



- 2026-10-10 · ed696930d458e9fa · new-page · parallel-quality-gate.md · Record bounded gate lanes, dev-only pytest workers, short isolated temporary roots, and incomplete Mac verification. No measured speedup.



- 2026-10-10 · rebase-43a9dbe-parallel-gate · merged · parallel-quality-gate.md · Replace separate lib environments with one shared packages workspace preparation. Record the user-selected Linux CI verification route.



- 2026-10-10 · ci-38102417849-bounded-wait · merged · parallel-quality-gate.md · Record the Linux descendant-state race and approved bounded test observation. Preserve the runtime timeout and final assertion.
- 2026-10-11 · issue-211-nono-removal · updated · decisions/skillz-autoimprove.md, sources/codex-skill-discovery-isolation.md, ideas/session-driven-skill-optimization.md · Mark ADR-007 superseded after the removal of the nono backend and the `--isolation` option. Note that the Codex adapter requires 0.154.0 or newer.


- 2026-10-15 · 1406d6d87eb17d68 · updated · decisions/skillz-autoimprove.md · ADR-017 records the three autoimprove claims, the replay phase, and the claims.apply rule (spec skillz-autoimprove-claims).
- 2026-10-15 · 1406d6d87eb17d68 · merged · ideas/session-driven-skill-optimization.md · Export section now states the replay on a clean copy and the three-claim report.

- 2026-10-18 · pr-363-journey-kits · updated · decisions/skillz-autoimprove.md · Record the kit location `packages/skillz/journey-kits/` in an ADR-008 note and the ADR-019 context, and why PR #363 renamed it from `experiments/`.


- 2026-10-19 · 82aa7d68c88aff27 · new-page · research/llm-judge-scoring-and-binary-criteria.md · Current judge scoring (0-100, pillar mean, one call per case) and judge-scale, binary-checklist, generated-criteria, and EARS research. Research only; the /mold judge design is open. No page owned the topic; ADR and criteria files left unchanged. All five frozen probes return the page at rank 1.

- 2026-10-22 · c1182c6ea19c3c0d · merged · decisions/wedge-skill-packaging.md · Record consumer merge-group validation and separate publication policies. All three frozen probes return the decision page at rank 1; corpus reconciliation remains pending.

- 2026-10-24 · wedge-site-layer-cache · updated · decisions/wedge-skill-packaging.md · ADR-003 and ADR-011 amendments: `build` reuses a manifest-verified site layer from wedge's own cache, and `build_from_layer` links clean layer entries instead of copying them

- 2026-10-25 · wiki-harvest · updated · criteria/index.md · Add the 41 criteria files that the index list lacked, so the list matches the directory.

- 2026-10-27 · gh-324-live-proof · new-page · skillz-live-proof-lessons.md · Lessons from the #324 live proof: split and plain preflight prompts after a live model refusal, the native Read setting, split floors that move suites and caps together, caps that equal the dry estimate, the scoring-label cohort break, CPU-time test margins, and process gotchas. No page owned these gotchas; ADR-006 and the criteria files hold the design.


- 2026-10-30 · 6070cd54e776b3bf · merged · decisions/skillz-autoimprove.md · Record approved trusted activation and native shell/cwd parsing constraints from PR #579.

- 2026-11-01 · 1b8434010d4146fb · merged · criteria/gh-580.md · Stream approval hashing without repeated fixture allocations. Preserve legacy digests and byte limits.


- 2026-11-01 · bc17b82fd0aaa813 · merged · criteria/gh-580.md · Measure the written seed bytes and keep legacy draft schema compatibility. Exact probe ranks first; natural probe ranks second.


- 2026-11-01 · f12ebe3cf4352fbb · merged · decisions/skillz-pragmatic-autoimprove.md · Record PR #577 resume diagnostic precedence without changing rejection eligibility. Frozen exact and natural retrieval probes pass at ranks 1, 1, and 2.

- 2026-11-01 · 01d8d6d36c719c55 · merged · criteria/gh-580.md · Share matching fixture paths despite inline conflicts. Preserve legacy formats, approval hashes, and byte bounds. Frozen exact and natural probes pass at ranks 1, 1, and 2.

- 2026-11-01 · wiki-harvest · updated · criteria/index.md · Add the seven criteria files that the index list lacked (gh-566, gh-568, gh-571, gh-571-calibrate, gh-582, gh-591, gh-596), so the list matches the directory.

- 2026-11-01 · e574f9e59194f5e0 · merged · criteria/gh-580.md · Reject frozen manifests above 2000000 bytes before writing. Exact and natural retrieval probes pass at ranks 1, 2, and 2.


- 2026-11-01 · 2be641dad972fa40 · merged · criteria/gh-580.md · Select fixture values before encoding all manifest sections. Preserve bindings and limits. Exact and natural retrieval probes pass at ranks 1, 1, and 1.

- 2026-11-01 · 3f16f60f2f5659dd · merged · decisions/wedge-skill-packaging.md · Supersede Shiv extraction with direct ZIP execution and exact compiler pins. Preserve lazy imports and record the approved 24 MiB per-file guard with 64 MiB total unchanged. Frozen retrieval probes pass at ranks 1, 2, and 2.


- 2026-11-01 · 69e8cf0dbc9f2d84 · merged · decisions/wedge-skill-packaging.md · Record verified source snapshots, stock fallback ordering, absolute archive paths, metadata priority, preserved startup restrictions, and encoding-aware cached traceback reads. Frozen retrieval probes pass at ranks 1, 2, and 2.


- 2026-11-01 · de53e8ef8445476e · merged · decisions/wedge-skill-packaging.md · Record isolated managed selection, uv 0.13.6 producer pins, and vendored Wedge/fromargs without the obsolete dependency group. Frozen retrieval probes pass at ranks 1, 1, 2, and 1.


- 2026-11-01 · cbf864e1976303ca · merged · decisions/wedge-skill-packaging.md · Record Python 3.11/3.12 default traceback formatting and explicit offline compiler roots. Five frozen retrieval probes pass.


- 2026-11-01 · 94d1d3fbd5485a92 · merged · decisions/wedge-skill-packaging.md · Record bundled .pth and .egg-info initialization, literal keyword imports, private writable compilation copies, verified interpreter candidates, and format-10 invalidation. Frozen probes return the page at ranks 1, 2, and 3. Index reconciliation remains pending.

- 2026-11-02 · harness-ergonomics-recovery · added · decisions/skillz-harness-ergonomics.md · Recovered the four harness ergonomics ADRs from the 2026-10-11 Mold session, with current paths for the Codex version gate and the `run` options.

- 2026-11-08 · 93ff65cfccd58cb14 · merged · decisions/wedge-skill-packaging.md · Record metadata-action human control, failure cleanup, deferred maintainer-push race, and exclusive dist publication. Frozen probes return the page at ranks 1, 1, and 1. Index reconciliation remains pending.

- 2026-11-08 · cb1a4af886af04e5 · merged · criteria/run-observability.md · Record private watcher capabilities and producer-aligned accounting. Three frozen retrieval probes rank first.

- 2026-11-09 · 7cd15be1f26ced93 · merged · criteria/run-observability.md; evidence/pr-691/README.md · Record approved display-sized official PNGs, preserved originals, unchanged 24 MiB cap, and rebuilt-archive screenshots. Retrieval: exact owner rank 1; natural probes ranks 1 and 2.


2026-11-08 · 696842941e9097bb · merged · decisions/harness-module-interface.md · Codex prepares real Git grant roots before launch; AC-1 checks Git non-discovery. All three frozen retrieval probes return the target at rank 1.

- 2026-11-11 · 7b88a43470a98010 · merged · parallel-quality-gate.md · Record the reproduced host-visible Codex sandbox Git-marker race. Keep ancestor guards and full gate lanes enabled. Frozen retrieval probes pass at ranks 1, 2, and 1.

- 2026-11-11 · 04eefeae521cb846 · merged · domain-model.md · Correct the seed projection code citation after Cure. Keep its approved definition. Frozen retrieval probes pass at ranks 1, 1, 3, and 3.
- 2026-11-11 · skillz-free-plan-approved · skipped-near-duplicate · decisions/skillz-autoimprove.md; decisions/architecture-gates.md · Keep the imported Mold decisions without another copy. Cure does not change their design.

- 2026-11-13 · 6b2fb496e7c0e5b3 · merged · criteria/gh-657.md · Record loaded-source metadata, decoder recursion, unreadable traversal, and newline schema parity pitfalls. Preserve all acceptance criteria. Frozen exact and natural probes return rank 1.
- 2026-11-23 · 2bc5caf3b61d22bb · merged · research/gepa-session-optimization.md · Issue #748 records the search budget and the gap between two proposals and the gskill experiment.
- 2026-11-23 · c7efa440277491ef · merged · research/gepa-session-optimization.md · Issue #749 separates observed baseline findings from the proposed measurement-first workflow.

- 2026-11-23 · 6b90116607472ee2 · merged · sources/gepa-faq.md · Record the budget and dataset guidance without making either a hard minimum.
- 2026-11-23 · 6b90116607472ee2 · merged · research/gepa-session-optimization.md · Compare the observed budget, DSPy presets, intentional token tie policy, and proposed noise checks.
- 2026-11-23 · 6b90116607472ee2 · skipped-near-duplicate · research/gepa-session-optimization.md · Keep the existing 70-evaluation field result and official gskill comparison.
- 2026-11-29 · wiki-harvest · updated · criteria/index.md · Add the three criteria files that the index list lacked (gh-740, gh-745, gh-746), so the list matches the directory.


- 2026-11-30 · b769bbc58af53a2b · new-page · research/agent-skill-host-facts.md · Discovery paths and the relative-path base for nine hosts, from the PR #778 research. Exact probe rank 1; three natural probes rank 1.
- 2026-11-30 · 1bbf2466f2486df3 · merged · research/agent-skill-host-facts.md · Frontmatter fields per host and the Claude-only model rule, from the PR #777 research. Central-claim probes rank 2, behind their source pages.
- 2026-11-30 · 4fe3d09c8686ca7a · merged · research/agent-skill-host-facts.md · Host tool names and the tokens that two hosts share, from the PR #776 research.
- 2026-11-30 · 65f42a50c6075db5 · merged · research/agent-skill-host-facts.md · Claude Code and Codex headless facts, from the PR #775 research.
- 2026-11-30 · d855b70b7be035c2 · merged · research/agent-skill-host-facts.md · Headless and trust facts for Gemini CLI, Copilot CLI, Cursor CLI, OpenCode, and Pi, from the PR #775 research. Medium confidence: summarizing fetches.
- 2026-11-30 · harness-neutrality-audit-2026-11-29 · new-page · research/harness-neutrality-audit.md · Audit findings and proposed changes for PRs #775 to #778, which were open on this date. Exact probe rank 1; natural probes ranks 1, 2, and 2.
- 2026-11-30 · 1bbf2466f2486df3 · new-page · sources/agent-skills-specification.md · Agent Skills "Specification" source page: six fields, no top-level `version`. Exact title probe rank 1.
- 2026-11-30 · 1bbf2466f2486df3 · new-page · sources/claude-code-extend-claude-with-skills.md · Claude Code "Extend Claude with skills" source page. Exact title probe rank 1.
- 2026-11-30 · b769bbc58af53a2b · new-page · sources/codex-build-skills.md · Codex "Build skills" source page: `$name` mention and `.agents/skills` roots. Exact title probe rank 1.
- 2026-11-30 · 4fe3d09c8686ca7a · new-page · sources/agentskills-skills-ref.md · "skills-ref" source page: the reference validator never reads the body. Exact title probe rank 1.
- 2026-11-30 · b769bbc58af53a2b · new-page · sources/vercel-labs-skills-agents-ts.md · "agents.ts" source page: install paths of the `skills` CLI. Exact title probe rank 1.
- 2026-11-30 · b769bbc58af53a2b · merged · sources/codex-skill-discovery-isolation.md · Note for commit 4999d81: `$CODEX_HOME/skills` is a deprecated user root, and the project layer adds `.codex/skills`. Exact probe rank 1; natural probe rank 1.

- 2026-11-30 · harness-neutrality-audit-2026-11-29 · merged · sources/claude-code-extend-claude-with-skills.md · The `model` and `effort` rows were checked byte-exact in the page HTML: `model` applies on `/name`, `effort` for the rest of the turn, and `context: fork` gives both to the forked sub-agent. Natural probe rank 1 (host facts page first).
- 2026-11-30 · harness-neutrality-audit-2026-11-29 · merged · research/agent-skill-host-facts.md · Ten hosts: Antigravity trees and fields, scan bounds, trust gates, nested and system trees, Codex and Gemini CLI path bases, the Gemini CLI account change of 2026-06-18. Natural probes for Antigravity trees and the OpenCode scan bound rank 1.
- 2026-11-30 · harness-neutrality-audit-2026-11-29 · merged · research/harness-neutrality-audit.md · Pull request states on 2026-11-30, the reversed and corrected `model` fact in PR #777, the `offload.md` correction, and the `$<name>` fix in PR #775.
- 2026-11-30 · harness-neutrality-audit-2026-11-29 · new-page · decisions/harness-neutrality.md · ADR-001 to ADR-005: the Layout table, skill-relative call sites, one frontmatter key set, the optional model policy, and the host-keyed body gate. Exact title probe rank 1; natural model-policy probe rank 1.
- 2026-11-30 · harness-neutrality-audit-2026-11-29 · merged · parallel-quality-gate.md · Shared-host 120 s pytest timeouts and `GATE_HOST_SLOTS=1`, the CI-only C tracer gap that PR #780 fixes, and the `REFRESH-NO-PR` failures that leave the committed durations stale. Natural probes rank 1.
- 2026-11-30 · harness-neutrality-audit-2026-11-29 · merged · research/agent-skill-host-facts.md, research/harness-neutrality-audit.md, decisions/harness-neutrality.md, parallel-quality-gate.md, two source pages · Review fixes for PR #782: the OpenCode `opencode/autoinvoke` key, the Pi row, Copilot CLI and Antigravity fields, the `CLAUDE_CODE_EFFORT_LEVEL` override, the Claude worktree condition, dated PR states with merge conflicts, and the #780 timing of 43.90 s to 6.19 s.
- 2026-11-30 · affinage-pr-782 · merged · research/harness-neutrality-audit.md, sources/claude-code-extend-claude-with-skills.md · Affinage fixes for PR #782: limit the substitution-syntax claim to the checked hosts, add `context: fork` to the Claude `model` summary, and date the no-merge state to the time of writing.
- 2026-11-30 · harness-neutrality-audit-2026-11-29 · merged · parallel-quality-gate.md, sources/claude-code-extend-claude-with-skills.md, sources/vercel-labs-skills-agents-ts.md, research/agent-skill-host-facts.md · CodeRabbit review of PR #782: the Actions setting as the `REFRESH-NO-PR` fix, Claude Code plugin skill trees, and the `skills` CLI install claim limited to the checked hosts.

- 2026-12-03 · 5f461ceff80c8986 · new-page · sources/gepa-candidate-selection.md · "Candidate Selection Strategies" source page: `side_info["scores"]`, the four `frontier_type` values, per-key parent selection. Exact title probe rank 1; central-claim probe rank 2.
- 2026-12-03 · 5f461ceff80c8986 · new-page · research/gepa-multi-objective-search.md · GEPA 0.1.4 objectives choose parents only; acceptance and the final pick stay scalar; skillz sends `grader_scores`, not `scores`; trade-offs of one run against the two-pass token search. Exact probe rank 1; natural probes rank 1 and 3.
- 2026-12-03 · 5f461ceff80c8986 · merged · sources/gepa-optimize-anything.md · "Components are not objectives" now states the parent-only role of objectives in 0.1.4 and links the research page.


- 2026-12-12 · a51bab865542d207 · new-page · sources/demystifying-evals-for-ai-agents.md · Anthropic on evaluating agent outcomes, choosing graders and interpreting repeated trials.
- 2026-12-28 · wedge-drop-download-mode · updated · decisions/wedge-skill-packaging.md; criteria/index.md; criteria/wedge-skill-packaging.md; criteria/gh-412.md; criteria/gh-413.md; criteria/gh-581.md; parallel-quality-gate.md · ADR-015: the direct bundle is the only wedge delivery mode. Removed the lock, launcher, publish, Action, and `repo` key, and the criteria whose behavior is gone.
- 2026-12-12 · a51bab865542d207 · merged · research/skill-behavior-specifications-for-evals.md · Pair action and restraint cases. Check a delivered tag counter against known inputs and reject a missing helper.
- 2026-12-12 · a51bab865542d207 · merged · research/skill-behavior-specifications-for-evals.md · Distinguish capability from regression coverage, and one successful attempt from consistent success.
- 2026-12-12 · a51bab865542d207 · merged · research/llm-judge-scoring-and-binary-criteria.md · Calibrate with human labels and transcripts. ADR-027 supersedes the single 0-100 score.
- 2026-12-12 · a51bab865542d207 · ingested · — · 3 claims
- 2026-12-12 · pr804-review · merged · research/skill-behavior-specifications-for-evals.md · Correct train regression labels and record how the tag-counter grader handles nested notes and an unavailable runtime.


- 2026-12-14 · 7daca3105316313a · new-page · sources/self-optimizing-multi-agent-systems-for-deep-research.md · Changing one role at a time and measuring a completed research report.
- 2026-12-14 · 7daca3105316313a · new-page · sources/gbc-gradient-based-connections-for-optimizing-multi-agent-systems.md · Attributing dialogue failures across agents requires model gradients.
- 2026-12-14 · 7daca3105316313a · new-page · sources/optimizing-instructions-and-demonstrations-for-multi-stage-language-model-programs.md · The original MIPRO uses a downstream score across modules.
- 2026-12-14 · 7daca3105316313a · new-page · sources/task-schema-and-evaluation.md · Check the resulting state separately from required messages and actions.
- 2026-12-14 · 7daca3105316313a · new-page · sources/benchmarking-task-takeover-across-agent-handoffs.md · Hold history fixed to isolate a handoff and test for shortcuts.
- 2026-12-14 · 7daca3105316313a · skipped-near-duplicate · sources/demystifying-evals-for-ai-agents.md · Reused the existing reference-solution and repeated-trial evidence.
- 2026-12-14 · 7daca3105316313a · skipped-near-duplicate · sources/gepa-releases.md · Reused the existing release-specific GEPA 0.1.4 record.
- 2026-12-14 · 7daca3105316313a · merged · sources/gepa-candidate-selection.md · Checked the pinned selector against the existing guide and distinguished parent selection from shipment.
- 2026-12-14 · 1fd6a5ec40ae5e2a · new-page · sources/miprov2-dspy.md · DSPy instruction proposals, demonstrations and combination search.
- 2026-12-14 · f1ef3f117c7b77fc · new-page · sources/mipro-optimizer-v2-py.md · Automatic minibatches require more than 50 selected validation examples.
- 2026-12-14 · 366616ac833af859 · new-page · sources/building-state-of-the-art-enterprise-agents-90x-cheaper-with-automated-prompt-optimization.md · Separate IE Bench search overhead from the cost of serving a model.
- 2026-12-14 · 7daca3105316313a · new-page · research/choosing-an-optimizer-for-skillz-journeys.md · Compare direct edits and optimizer choices against the 36 validation decisions.
- 2026-12-14 · 7daca3105316313a · new-page · research/regression-tests-for-multi-skill-journeys.md · Separate case grading, live behavior, compatible observations and full-chain reliability.
- 2026-12-14 · 1fd6a5ec40ae5e2a · merged · research/choosing-an-optimizer-for-skillz-journeys.md · Added the distinction between the MIPRO study and the MIPROv2 API.
- 2026-12-14 · f1ef3f117c7b77fc · merged · research/choosing-an-optimizer-for-skillz-journeys.md · Explained why two validation cases do not get automatic minibatching.
- 2026-12-14 · 366616ac833af859 · merged · research/choosing-an-optimizer-for-skillz-journeys.md · Distinguish search costs and deployment costs in optimizer comparisons.
- 2026-12-14 · 18a5c6feae5b6851 · merged · research/regression-tests-for-multi-skill-journeys.md · Record the requested low-cost regression path as design, not an implemented command or permission to spend.
- 2026-12-14 · 18a5c6feae5b6851 · merged · research/choosing-an-optimizer-for-skillz-journeys.md · Record the agreed separation of nomination from approval and the limits on joint edits.


- 2026-12-16 · d335a68a5663fa90 · new-page · sources/mas-promptbench-when-does-prompt-optimization-improve-multi-agent-llm-systems.md · Separate the two v1 search methods, shared system metric and Table 5 comparisons.
- 2026-12-16 · d335a68a5663fa90 · conflict-flagged · sources/mas-promptbench-when-does-prompt-optimization-improve-multi-agent-llm-systems.md · Section 5 calls both updates sequential; Appendix A.4 describes joint MAS-MIPRO combinations.
- 2026-12-16 · 3787623f00b52842 · new-page · sources/mas-promptbench.md · Keep the expanded workflow results and reversed communication trend distinct from v1.
- 2026-12-16 · e671a139fe437fd7 · new-page · sources/overview-mas-promptbench-docs.md · Distinguish DSPy GEPA and MIPROv2, MAMUT-GEPA and methods that estimate role credit.
- 2026-12-16 · 3787623f00b52842 · conflict-flagged · sources/mas-promptbench.md · The project lists TRUCE; the optimizer guide lists TAVO. Do not assume they are aliases.
- 2026-12-16 · eeb27844a0c0f0c8 · new-page · sources/evaluation-protocol-mas-promptbench-docs.md · Record which rollouts count, how selection is locked and which code checks are partial.
- 2026-12-16 · 69ce59bcdc8f7396 · new-page · sources/run-protocol.md · Distinguish the first training comparison from a full MIPRO trial with example collection.
- 2026-12-16 · d335a68a5663fa90 · merged · research/choosing-an-optimizer-for-skillz-journeys.md · Distinguish a team score from evidence that one handoff caused a failure.
- 2026-12-16 · 3787623f00b52842 · merged · research/choosing-an-optimizer-for-skillz-journeys.md · Compare the workflow-dependent gains without declaring a winner for skillz.
- 2026-12-16 · e671a139fe437fd7 · merged · research/choosing-an-optimizer-for-skillz-journeys.md · Separate a joint search from permission to edit multiple skills.
- 2026-12-16 · eeb27844a0c0f0c8 · merged · research/choosing-an-optimizer-for-skillz-journeys.md · Contrast binary benchmark scores and paired testing with the unchanged skillz acceptance rule.
- 2026-12-16 · 69ce59bcdc8f7396 · merged · research/choosing-an-optimizer-for-skillz-journeys.md · Compare rollout costs at matched milestones rather than assuming equal spend.
- 2026-12-16 · a42c4edf9d69d7ac · merged · research/choosing-an-optimizer-for-skillz-journeys.md · Use the gh-814 controls to distinguish required progress in training from passing a journey.
- 2026-12-16 · 25e2da949fda2d95 · merged · research/choosing-an-optimizer-for-skillz-journeys.md · Replay 55 training decisions and separate gains over the parent from gains over the validation leader.
- 2026-12-16 · journey-margin-replay · merged · research/choosing-an-optimizer-for-skillz-journeys.md · Check whether a required repair can clear the margin before spending on validation.


- 2026-12-19 · e57eb72a9441b382 · merged · research/regression-tests-for-multi-skill-journeys.md · Distinguish required ID coverage in the offline plan from behavior and confirmation.

- 2026-12-26 · a95918272a81abe7 · merged · parallel-quality-gate.md · Stage and verify pinned wheels before pytest, not inside the test fixture.
- 2026-12-26 · a95918272a81abe7 · merged · decisions/skillz-autoimprove.md · Stop before search when new standalone dependencies cannot install. Require a new quality-only estimate and approval.
- 2026-12-26 · a95918272a81abe7 · ingested · [PR #891](https://github.com/paulnsorensen/skillz-that-grillz/pull/891) · 2 merged, 0 new pages.

- 2026-12-27 · no-skill-control · new-page · decisions/skillz-no-skill-control.md · Propose a no-skill control arm: no staged skill on the isolated transport, equal trials, a measurement apart from the maintenance decision.
- 2026-12-27 · no-skill-control · new-page · evidence/no-skill-control/README.md · Proof run of `de-slop` against a no-skill control on the Claude transport: 24 trials, 4.27 USD.
- 2026-12-27 · skillz-need · new-page · decisions/skillz-need.md · Accept `need`: a measurement run of its own, two arms, a reviewed control prompt, findings per family, one answer line "on these cases".
- 2026-12-27 · skillz-need · new-page · criteria/gh-933.md · Criteria of layer 1, the `need` runner (AC-1 to AC-21).
- 2026-12-28 · gh-952 · new-page · criteria/gh-952.md · Criteria of the run cost of `need` (AC-1 to AC-5).
- 2026-12-28 · gh-952 · merged · decisions/skillz-need.md · `total_cost_usd` is a running total in one streamed Claude conversation, so a journey costs its last value and not a sum.

