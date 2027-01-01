# Agent Instructions for skillz-that-grillz

## Vision

Help authors ship portable skills that make agents more reliable on real tasks.
Let users type short commands instead of repeating instructions or learning helper flags.
Make predictable steps deterministic. Reduce token use without sacrificing quality.
As models change, help authors decide which skills to keep, shorten, or retire.

## Product direction

Design `/skillz` around five user goals. The README lists the commands available today.
Change the command set only when asked. Extend an existing action before adding another.

- `add`: Create a skill from a purpose and cases the author approves.
  Start `need` automatically before deployment. Ask before spending.
- `audit`: Find problems and explain their impact without editing the target.
- `improve`: Apply approved fixes. A request to move fixed work into tested code
  needs no separate command, full audit, or session analysis.
- `measure`: Report quality and token use without editing the skill.
  Compare an edit with the previous version on the same cases.
- `need`: Compare the same tasks with and without the skill. Leave the decision to the author.

If `need` reports `not-needed` on these cases, offer to shorten the skill
to a prompt shortcut. With approval, use `improve` to cut one instruction
at a time. Prefer `fromargs` when shorthand needs validation or defaults.
Use `measure` to compare each cut on the same cases. Keep the shortest
version that preserves quality and safeguards within the approved budget.
Report typing saved separately from whole-run token savings.

For an existing skill, accept a unique name, directory, or `SKILL.md` file.
Ask when the target is ambiguous. Get approval for cases and a call budget before live runs.

Run automated search only on request. Address quality first.
Search for fixes only when the failure has no known solution.
Then pursue token savings when usage is measurable and savings are plausible.
Require a reviewed, eligible baseline from `measure`, never from `need`.
Get separate approval for the search budget. Confirm the result on held-out
cases and get approval before applying a patch.

## Principles

- This repo is a toolbelt for skills, not an agent framework or an orchestrator. No published skill requires an MCP server or calls another skill.
- Move fixed work into tested code. Use a model only for what code cannot decide.
  Let code validate shorthand and apply defaults. Never infer consent.
- Estimate the net token cost before moving work into code. If the only goal
  is to save tokens, reject a change that breaks even or costs more.
- Reuse an existing command when it fits. Otherwise, prefer `fromargs` for typed Python CLIs.
- Prefer `wedge` to distribute a CLI and its dependencies with a skill.
  Bundling is optional. A skill can use `fromargs` without `wedge`.
- Vary one factor at a time in comparisons. Count tokens across the whole run,
  including tool calls and results. Show which tasks improved and which got worse.
- Only a live run tests a skill's instructions. Do not let the name of a check promise more than it proves.
- Keep claims apart. An inconclusive result is not an improvement, and a cost saving is not a quality gain. Say what is unverified.
- Fail closed. Stop with a named code and a fix; do not fall back to a weaker check.
- A human approves cases, spending, and raised limits. Tools measure and propose.
- Name no agent host as the default. Each host adapter declares its capabilities as data.
- Add a slice, registry, or option only under real pressure, not for size alone; the 300-line limit still applies. Remove a feature that does not earn its place.
- Each release is the new baseline. Do not add compatibility shims, deprecation paths, or migrations.
- Write prose in Simplified Technical English. Cheese flavor belongs in user-facing docs, not in commits or YAML frontmatter.

## Local verification and CI

- Run only the tests that exercise the code you changed.
  For a bug fix, show that the focused test fails before the fix and
  passes after it.
- Skip local checks for prose-only changes, except under `skills/skillz/`, where tests read the Markdown and evals.
  There, run `test_skill_docs.py`, `test_seed.py`, and `test_autoimprove_claims.py`.
- Leave the full suite and repository-wide checks to CI. Do not run
  `just build` or `just ci` locally unless explicitly requested.

## Skills in this repo

The [`## Skills` table in `README.md`](README.md#skills) is the single source of
truth for every published skill in this repo — paths, commands, and purpose.
Read it there rather than duplicating it here. `.agents/skills/` is the source
of truth for repo-local skills (tooling for work on this repository only).

## Branch targets for bots and jobs

- `main` is the source branch. `dist` is the default installation branch, not a development branch.
- Set every Dependabot version-update entry to `target-branch: main`.
  Set `commit-message: {prefix: chore, include: scope}` so PR titles pass the title check.
- Dependabot security updates always use the default branch. `target-branch` does not redirect them.
  Recreate their dependency changes on a branch from `main`; do not merge a branch cut from `dist`.
- Keep CodeRabbit `reviews.auto_review.base_branches: ["^main$"]`.
  This adds `main` to its default-branch review scope; it does not remove `dist`.
- Keep source protection rules on `refs/heads/main`, not `~DEFAULT_BRANCH`.
- Run source validation on PR merge commits and pushes to `main`. Review dependencies on PRs targeting `main`.
  PR labeling uses the event payload and does not check out source.
- Keep release tag checks against `origin/main`. Check out the tag, not the default branch, for release builds.
- `publish dist` checks out `main` explicitly, including scheduled and manual runs. Only this publisher writes `dist`.
- Scorecard intentionally scans `dist`: published results require the default branch.
- The retarget job handles PRs targeting `dist` without running PR code.
  Retargeting does not repair unrelated history or remove built archives from a branch cut from `dist`.
- The `close linked issues` workflow runs on pushes to `main` and closes referenced same-repo issues.
  GitHub auto-closes linked issues only on merges to the default branch (`dist`).
  Each pushed commit message is a closing authority, not only the last one.
  By default, a squash merge copies the PR body into that message, so a closing keyword in the body closes the issue.
  If you edit the squash message, keep the closing keyword or link the issue in the sidebar.
  It also closes the sidebar links of the merged pull request whose `merge_commit_sha` is that commit.
- Audit branch targets when adding bots, schedules, manual jobs, or release jobs.
  Do not replace event merge refs or release tags with `main` in validation or release checkouts.

## Development notes

- Use `uv` for Python: `uv run <script>`, `uv pip install <pkg>`
- Keep skills self-contained; avoid external dependencies
- SKILL.md files must pass `validate_skills.py` (YAML frontmatter validation)
- Repo-local skills (for work on this repo only) live in `.agents/skills/<name>/`,
  with a relative symlink in `.claude/skills/`. Set `metadata.internal: true`
  so `npx skills add` does not publish them. Keep them out of the README table.
- `skills/*/scripts/*.pyz` archives are build output, and Git ignores them. `just build` writes them before the tests run.
  When a focused test needs them, build only the archives: `uv run --locked --project packages/wedge wedge bundle skills/skillz`.
  The `publish dist` workflow appends `main` plus the archives to `dist`, the default branch
  (`docs/agents/decisions/wedge-skill-packaging.md` ADR-012). Branch from `main`, never from `dist`.
  Target `main`: pass `--base main` to every `gh pr create`. `dist` shares no history with `main`,
  so a PR without `--base` targets the default branch and GitHub refuses it.
- Use `/skillz-self-update` to refresh cross-harness research and maintain the published `/skillz` skill. Do not use `/skillz self-update`.
- A ticket's PR adds `docs/agents/criteria/gh-<n>.md` (its Acceptance list, one row per criterion) and marks each test
  `@pytest.mark.ac("gh-<n>:AC-<m>")`. `just build` fails on an untested `test` criterion or an unknown marker;
  see `docs/agents/criteria/index.md`.
- Conventional Commits format for all commits
- Architecture (Sliced Bread):
  - A slice is a subpackage of `packages/skillz/src/skillz_experiments/`. Import it only through its
    `__init__.py` facade (`docs/agents/decisions/skillz-autoimprove.md` ADR-011).
    A test may import slice internals. Keep logic out of a crust `__init__.py`; it only re-exports.
  - Move a flat root module into a slice when a change puts pressure on it
    (`docs/agents/decisions/skillz-autoimprove.md` ADR-011).
  - `packages/skillz/tests/skillz_experiments/test_layout.py` holds the frozen sets: `ROOT_MODULES`
    and `KERNEL` (the root modules that a slice may import).
    Each entry cites an ADR id as `<decision file stem>:ADR-NNN`.
  - The `src/` code of a workspace package does not use a private `_` module of another workspace package.
    `.github/scripts/check_architecture.py` enforces this. Its `ALLOWED` set may only shrink.
  - Write or amend an ADR when a PR adds, removes, or renames a slice or a workspace package,
    adds a `ROOT_MODULES` or `KERNEL` entry, adds a cross-package import edge,
    or adds a second public seam to a slice. A move into an existing slice needs no ADR.
  - Do not add methods to `Session` or `ClaudeCode`. Add a collaborator in the slice.
  - `slices.toml` maps every `packages/*/src` file to one slice or spine node. A human owns it.
    `.github/scripts/check_slices.py` (the slice guard) enforces it; `sbguard-baseline.json` only shrinks.
    A new module must go into a mapped path, or a human adds the path to `slices.toml`.
  - `.github/scripts/check_depth.py` (the depth ratchet) caps six depth keys per slice in `depth-ratchet.json` (block mode).
    When `check` reports `improved`, run `check_depth.py tighten` in the same change.
    When it reports `regressed`, move the logic behind the crust, or ask the human owner to raise the cap.
  - Never edit `slices.toml`, `sbguard-baseline.json`, or `depth-ratchet.json` to make a check pass.
    Do not pass `--accept-denominator-gains`; that decision belongs to the human owner.
    See `docs/agents/decisions/architecture-gates.md`.
- Quality ratchets (`docs/agents/decisions/quality-ratchets.md`):
  - `.github/scripts/check_file_lengths.py` holds each `packages/*/src` file to 300 lines;
    `[tool.skillz.file-size.exceptions]` in `pyproject.toml` lists the measured ceilings.
    When a waived file shrinks, run `check_file_lengths.py tighten` in the same change. Split a file that grows; only a human raises a ceiling.
  - `.github/scripts/check_test_counts.py` holds each test file to 80 collected cases and each parametrized test function to 12 rows;
    `[tool.skillz.test-size.files]` and `[tool.skillz.test-size.functions]` in `pyproject.toml` list the measured waivers.
    When a waived count falls, run `check_test_counts.py tighten` in the same change. Cut or split a table that grows; only a human raises a ceiling.
  - pytest-timeout fails one test after 120 s in each pytest lane and after 600 s in `skillz-e2e-pytest`.
    `run_gate.py` kills a step that runs longer than `GATE_STEP_SECONDS` (default 3600 s; `0` turns it off).
  - The CI `coverage` job fails a skillz test file above its `[tool.skillz.test-time]` ceiling (default 20 s).
    The local gate reports the committed durations, so it does not show a new slow test.
    Keep a new file near 2.5 s with local `-n0`. Split a slow file; only a human raises a ceiling.
  - The `coverage` lane fails below `[tool.coverage.report].fail_under`, on a function with zero coverage hits,
    and when the lines a change adds are below `[tool.skillz.coverage].diff_fail_under`.
    Add tests; never lower a floor. Raise `fail_under` when the gate asks for it.
