# ![Grilled cheese ASCII art with the skillz-that-grillz title](assets/skillz-that-grillz-logo.png)

[![CI](https://img.shields.io/github/actions/workflow/status/paulnsorensen/skillz-that-grillz/validate.yml?branch=main&label=CI&style=flat-square)](https://github.com/paulnsorensen/skillz-that-grillz/actions/workflows/validate.yml)
[![License: MIT](https://img.shields.io/github/license/paulnsorensen/skillz-that-grillz?style=flat-square)](LICENSE)
[![Latest release](https://img.shields.io/github/v/release/paulnsorensen/skillz-that-grillz?style=flat-square)](https://github.com/paulnsorensen/skillz-that-grillz/releases/latest)
[![skills.sh](https://skills.sh/b/paulnsorensen/skillz-that-grillz)](https://skills.sh/paulnsorensen/skillz-that-grillz)
[![Conventional Commits](https://img.shields.io/badge/Conventional%20Commits-1.0.0-yellow?style=flat-square)](https://www.conventionalcommits.org)
[![PRs welcome](https://img.shields.io/badge/PRs-welcome-brightgreen?style=flat-square)](https://github.com/paulnsorensen/skillz-that-grillz/pulls)

> _`/skillz` audits, improves, and packages Agent Skills so they run the same way on every harness._

## Why

An Agent Skill is a prompt that you ship. It can fail in quiet ways.
`/skillz` checks the failures that you can verify:

- **Skills trigger unpredictably.** The Invocation lens checks that the
  `description` holds trigger phrases and anti-triggers, front-loaded.
- **Skills drift across harnesses.** The Portability lens checks the
  frontmatter against a cross-harness matrix for Claude Code, Codex, OMP, and
  other Agent Skills hosts.
- **Skills repeat fixed work.** Move predictable steps into a tested command.
  Reuse a command when you can. For a new Python CLI, prefer `fromargs`.
  You can bundle it with `wedge` if it needs to travel with the skill.
- **Nobody knows if an edit helped.** Compare both versions on the same
  cases. Check which tasks got better or worse, then compare token use.
- **Findings come without a confidence level.** Every finding carries a
  severity and a confidence. `audit` never changes your target.

## Quick start

Install the skill with the [skills.sh](https://skills.sh) installer:

```sh
npx skills@latest add paulnsorensen/skillz-that-grillz --skill skillz
```

Add `--global` to install user-wide. Without it, the skill installs into the
current repo under `.agents/skills/`. The installer reads the default branch,
`dist`, which holds the built `scripts/*.pyz` archives. Then run the skill in
your agent harness:

```text
/skillz audit skills/my-skill/SKILL.md       # report only; never edits the target
/skillz improve skills/my-skill/SKILL.md     # shows every finding, then asks what to apply
/skillz wedge skills/my-skill/SKILL.md       # optional: move repeated work into a CLI
/skillz measure skills/my-skill              # report quality and token use; never edits the skill
/skillz need skills/my-skill                 # compare with and without the skill
```

`/skillz` is user-only. A phrase such as "audit this skill" does not invoke it.
Type the command.

### Install without a terminal

You do not need `npx` or a terminal agent. Each release after v0.4.0 attaches
[`skillz-desktop.zip`](https://github.com/paulnsorensen/skillz-that-grillz/releases/latest/download/skillz-desktop.zip).
It holds one `skillz` folder: the skill and its helper scripts. The helper
scripts ship as source only, so the ZIP stays under the 30 MB upload limit.
Each helper starts about 0.25 s slower than in a terminal install. The
[requirements](#requirements) still apply.

**Claude desktop app and claude.ai chat.** This path is untested.

1. Turn on code execution in **Settings > Capabilities**.
2. Go to **Customize > Skills**, select **+**, then **Create skill > Upload a skill**.
3. Upload `skillz-desktop.zip` as it is, and turn the skill on.
4. Attach the whole skill that you want to check, not only its `SKILL.md`:
   a ZIP of its folder, or every file, including `references/` and `scripts/`.
   The audit reads those files. Ask Claude to "use the skillz skill to audit
   this skill".

Chat runs in a sandbox, not on your computer, so only `audit` and `improve`
apply there. `wedge`, `autoimprove`, `measure`, and `need` need a coding app. The chat app does not
document user-only skills such as `skillz`, so Claude can ignore it.

**Coding apps.** Unzip `skillz-desktop.zip`. Copy the `skillz` folder into the
skills folder of your app, then restart the app:

| App | Skills folder |
| --- | --- |
| Claude Code desktop app, VS Code, or JetBrains extension | `~/.claude/skills/` |
| Codex app and other Agent Skills hosts | `~/.agents/skills/` |

The result must be `~/.claude/skills/skillz/SKILL.md` or
`~/.agents/skills/skillz/SKILL.md`. `~` is your home folder, for example
`C:\Users\<you>` on Windows. In the macOS Finder, press Cmd+Shift+. to show
hidden folders such as `.claude`. Then type `/skillz audit <path>`.

### What an audit looks like

This trimmed example shows the report format. The skill name and findings are
illustrative.

```markdown
## skillz audit: release-notes

- Type: skill · Invocation: user-only · Body: ~1.8k tok
- Harnesses reached: Claude Code, Codex · Findings: 2 surfaced, 1 below the bar
- Target: skills/release-notes/SKILL.md · Usage: included

| # | Severity | Confidence | Lens | Issue (line) | Fix | Recommendation |
|---|---|---|---|---|---|---|
| 1 | high | certain | Invocation | description summarizes the workflow (L3) | List trigger phrases and anti-triggers | apply |
| 2 | medium | certain | Deterministic offload | step 4 re-sorts commits on every run (L41) | Move the sort into a CLI | /skillz wedge |

Run /skillz improve skills/release-notes/SKILL.md to apply.
```

## Modes

| Mode | What it does |
| --- | --- |
| `add <name>` | Creates a new skill that passes the rubric, with trigger and task evals. |
| `improve <path>` | Applies a specific change you approve without an audit or session analysis. For a general request, it audits first and asks which fixes to apply. Also accepts `optimize` and `tighten`. |
| `audit <path>` | Scores a skill or sub-agent file against the rubric and reports calibrated findings. It never modifies the target. |
| `wedge <path>` | Finds fixed computation, writes a behavior contract for each candidate, and builds the ones that you select as `fromargs` CLIs. |
| `autoimprove <path>` | [Measures the current skill](skills/skillz/references/autoimprove-run.md) without editing it. Search for edits requires a separate request and budget approval. Also accepts `experiment`. |
| `measure <path>` | [Reports quality and token use](skills/skillz/references/autoimprove-run.md) after you approve the cases and the call budget, then stops. It can also compare an edit with the previous version on the same cases. It never edits the skill. |
| `need <path>` | Measures the task cases with the skill and with no skill, after you approve the cases and the call budget. It gives no verdict. See [the need steps](skills/skillz/references/need.md). |

### How evals work

[![A task has one user message. A journey adds simulated replies. Compare versions on the same cases to assess an edit, or compare with and without the skill to decide whether it helps.](docs/research/skillz-eval-model.svg)](docs/research/skillz-eval-model.md)

For “Fix the typo in evals/files/fixture.md. Ask before editing.”
a **task eval** checks whether the agent asks first. A **journey** lets a
simulated user say “no” and checks whether the agent stops. See both case
files in the [eval guide](docs/research/skillz-eval-model.md).

- **Did my edit help?** Use `/skillz measure skills/my-skill` to measure
  a baseline. [Compare the original and edited versions](skills/skillz/references/autoimprove-run.md#compare-two-reviewed-baselines-privately)
  on the same cases without making more model calls.
- **Do I need the skill?** Use `/skillz need skills/my-skill` to compare
  the same tasks with and without the skill. You decide whether to keep it.

For example, `/skillz improve skills/todo-sort Ask which list to sort when there are several`
goes straight to the requested change. You still approve the behavior and its cases.

If a new `need` result says `not-needed` on these cases, a short command may still save typing.
You can decline or [compare a shorter version](skills/skillz/references/improve.md#compare-one-cut).
Keep the last verified version if any task gets worse. Less typing does not prove lower token use.
Live calls and deployment need separate approval.

## Requirements

- Python 3.11+ for the bundled helpers.
- [uv](https://docs.astral.sh/uv/) on `PATH` to wedge a CLI. Without uv,
  `skillz wedge` ships the Python source beside one shared fromargs runtime.
  If you rule out bundles, it uses a stdlib `argparse` CLI or a shell pipeline.
- Optional: the `duckdb` CLI for the Usage lens. Without it, `skillz` offers a
  slower sampled scan of raw logs, only with your consent. You can skip Usage.
  The session cache comes from
  [`agent-session-analytics`](packages/agent-session-analytics/README.md).
- Optional: Codex, Claude Code, or a configured trusted harness wrapper for
  `autoimprove`, `measure`, and `need`. See [the autoimprove workflow](skills/skillz/references/experiments.md).

No MCP server and no source checkout are needed.

## Skills

| Skill path | Command | Purpose |
| --- | --- | --- |
| `skills/skillz/SKILL.md` | `/skillz` | Create, audit and improve skills. Measure quality and token use, or compare results with and without the skill. You can also audit and improve sub-agent definitions. |

This repo no longer publishes other skills. See the [changelog](CHANGELOG.md#unreleased) for where they went.

## Also in this repo

- **`wedge`** packages a `fromargs` CLI as a content-addressed `.pyz` for a
  skill. It is not on PyPI. Run it from git, for example
  `uvx --from 'git+https://github.com/paulnsorensen/skillz-that-grillz#subdirectory=packages/wedge' wedge bundle --root skills`.
  See [`packages/wedge/README.md`](packages/wedge/README.md).
- **[`fromargs`](https://pypi.org/project/fromargs/)** is the self-healing
  Cyclopts CLI library that `wedge` builds on. Install it with
  `pip install fromargs`. See [`packages/fromargs/README.md`](packages/fromargs/README.md).
- **[`agent-session-analytics`](https://pypi.org/project/agent-session-analytics/)**
  ingests coding-agent session logs into DuckDB and queries them read-only.
  Install it with `uv tool install agent-session-analytics`. See
  [`packages/agent-session-analytics/README.md`](packages/agent-session-analytics/README.md).

Each package keeps its own changelog next to its README. The root
[`CHANGELOG.md`](CHANGELOG.md) covers the `skillz` skill and the repo.

## Related

- [easy-cheese](https://github.com/paulnsorensen/easy-cheese) covers the design,
  implement, and review workflow (mold, cook, press, age, cure). Its `/plate`
  handles staging, commits, pushes, and PR creation.
- [git-gouda](https://github.com/paulnsorensen/git-gouda) holds the repository
  setup and maintenance skills that used to live here.

## Contributing

```sh
git clone https://github.com/paulnsorensen/skillz-that-grillz.git
cd skillz-that-grillz
just build   # runs all formatters, linters, and test suites
```

See [`CONTRIBUTING.md`](CONTRIBUTING.md). Open pull requests against `main`.
The default branch is `dist`, which CI writes after each merge.
For the design notes behind the code, see the [docs guide](docs/README.md).

## License

MIT. See [LICENSE](LICENSE).
