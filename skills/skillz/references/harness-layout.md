# Cross-harness skill layout

Checked: 2026-11-29. The self-update queried every source in `## Sources` on that date; per-source dates are in that table.
Read when the Portability lens fires or in `add`. Repository maintenance also uses this reference.

## Layout

- One level deep: `skills/<name>/SKILL.md`. The directory name is the command name on every host; keep `name:` equal to it.
- Sidecars: `references/` (read on a trigger), `scripts/` (dependency-free), `assets/`, and `agents/openai.yaml` (Codex policy).
- Deploy targets: Claude `~/.claude/skills`, OMP `~/.omp/agent/skills`, and `~/.agents/skills` for Codex, Pi, and Zed. OMP also reads `.agents` through its `agents` provider. `npx skills add -g` installs to `~/.codex/skills`, `~/.cursor/skills`, and `~/.copilot/skills` for Codex, Cursor, and Copilot. The Codex docs list `~/.agents/skills`, not `~/.codex/skills`; whether Codex reads the latter is unverified. A dotfiles sync may drive all trees from one selection list, which is then the single source of truth.
- OMP scans providers non-recursively. The higher-precedence skill keeps the bare name (native `.omp` > Claude > Codex/`.agents`). A differing lower-precedence skill stays reachable as `<namespace>/<name>`. An identical copy collapses.
- Zed's own agent reads `~/.agents/skills` and `<worktree>/.agents/skills` (flat layout, trusted worktrees only). External agents inside Zed use their native skill trees; Zed Skills do not apply to them. Nothing extra is needed for Zed.
- Pi reads `~/.agents/skills` and `.agents/skills`, and discovers `SKILL.md` recursively; commands render as `/skill:<name>`. The Pi path `~/.pi/agent/skills` is unverified: the current Pi page does not name it.
- A dotfiles sync that vendors skills from source repos copies them after its local selection, so a vendored skill with a local name overwrites it. Remove the name from one side, or give that source an explicit skill list.

## Registration

`add` is done only when the applicable registration requirement for its repository type is satisfied.
The README is an index, not a discovery gate. `npx skills` discovers both `.agents/skills` and `.claude/skills` without a README entry.

- A skills repository (for example `skillz-that-grillz`): the `## Skills` table in `README.md`, plus its Scope table when the skill wraps a CLI.
- A dotfiles repository: the harness selection list its sync reads (for example `claude.skills` in the chezmoi data file); that list feeds every harness.
- A plain harness skills directory: nothing to register; the directory is the index.

## Repo-local skills

Keep a skill for one repository only out of every global selection list.

- Source: `.agents/skills/<name>/`. Set `metadata.internal: true` in a distributed skills repository to exclude it from default installation. Codex, Pi, Zed, and other `.agents` hosts read it directly.
- For each host without `.agents` project discovery, add a relative symlink in its project skill directory. Claude Code reads `.claude/skills/<name>`.
- When `.gitignore` ignores these trees, re-include only the named paths: `dir/*`, then `!dir/skills/`, `dir/skills/*`, `!dir/skills/<name>`.

## Frontmatter matrix

Each host column cites the source in `## Sources`. "ignored" means the host's parser or docs say it does not read the key.

| Field | Spec | Antigravity | Claude | Codex | Copilot CLI | Cursor | Gemini CLI | OMP | OpenCode | Pi | Zed |
|---|---|---|---|---|---|---|---|---|---|---|---|
| `name` (≤64, kebab) | required; must match the directory | optional; defaults to the folder; plugin skills: required, must match the directory, ≤64 | optional; defaults to the directory | optional; ≤64; the loader falls back to the directory name | required | must match the folder | required; `:\/<>*?"\|` become `-` | yes | display only; the path sets the ID | ≤64; a mismatch with the directory is allowed | a bad name fails the load |
| `description` (≤1024) | required | required; plugin skills: ≤1024 | recommended; listing truncates `description`+`when_to_use` at 1536 | required; shortened to fit the skill-list budget | required; ≤1024 | required | required; missing → skill skipped | yes | missing → not advertised | ≤1024; missing → not loaded | >1024 loads with a warning; catalog capped at 50KB |
| `license`, `compatibility` (≤500), `metadata` (string map) | optional | plugin skills: `license` and `compatibility` optional; `metadata` unverified | accepted; Claude Code does not act on them | ignored, except `metadata.short-description` | `license` optional; others unverified | `metadata` read; others unverified | ignored | kept as metadata | accepted, not interpreted; reads the flat key `opencode/autoinvoke` in `metadata` | yes | unverified |
| `allowed-tools` | optional; experimental | unverified | permission grant for the turn; not a deny list | ignored | tools used without asking; no prompt guarantee | unverified | ignored | kept as metadata; enforcement unverified | unverified | experimental pre-approval | unverified |
| `disable-model-invocation` | — | plugin skills: yes | yes | ignored → `agents/openai.yaml` | yes | yes | ignored | yes; normalized to `disableModelInvocation`, which has the effect of `hide` | yes; `opencode/autoinvoke` in `metadata` wins when both are set, so `opencode/autoinvoke: true` overrides the user-only flag | yes | yes |
| `disallowed-tools` | — | unverified | removes tools while the skill is active | ignored | unverified | unverified | ignored | kept as metadata | unverified | unverified | unverified |
| `user-invocable`, `argument-hint`, `arguments`, `when_to_use` | — | unverified | yes | ignored | `user-invocable` and `argument-hint` yes; others unverified | unverified | ignored | kept as metadata | unverified | unverified | unverified |
| `model`, `effort` | — | unverified | `model`: the turn model on a `/name` run, unless plan mode, auto mode, or a model restriction keeps the session model; when Claude runs the skill, the session keeps its model; `effort`: the rest of the turn on every inline run, unless `CLAUDE_CODE_EFFORT_LEVEL` is set; with `context: fork`: the forked sub-agent's model and effort instead; `effort` is `low`…`max` | ignored | unverified | unverified | ignored | kept as metadata | unverified | unverified | unverified |
| `context: fork`, `agent`, `background`, `hooks`, `shell` | — | unverified | yes | ignored | unverified | unverified | ignored | kept as metadata | unverified | unverified | unverified |
| `paths` | — | unverified | globs that activate the skill | ignored | unverified | globs that scope the skill to matching files; replaces `globs` | ignored | kept as metadata | unverified | unverified | unverified |
| `hide`, `enabled`, `globs`, `alwaysApply` | — | unverified | ignored | ignored | unverified | `globs`: legacy fallback for `paths`; others unverified | ignored | `hide` removes the skill from the catalog; `enabled: false` skips the skill in conventional scanners; `globs` and `alwaysApply` are metadata only | unverified | unverified | unverified |
| `icon`, `color` | — | unverified | ignored | ignored | unverified | yes | ignored | kept as metadata | unverified | unverified | unverified |
| `$ARGUMENTS`, `$0`, `$N` substitution | — | unverified | yes | unverified; free text follows the mention | unverified | unverified | unverified | no; the prose around `/skill:<name>` is passed as arguments | unverified | no; text after `/skill:<name>` is appended as a user request | unverified |

Unknown keys: Claude Code ignores them without an error. OMP conventional scanners keep them as metadata.
Codex and Gemini CLI parse the whole block as YAML and ignore the keys that they do not read.
Codex rejects a block that is not valid YAML, after it tries to quote plain values that hold `: `.
When the YAML parse fails, Gemini CLI reads `name` and `description` line by line.
Pi warns on most invalid fields. Antigravity, Copilot CLI, Cursor, OpenCode, and Zed are unverified.
OMP also reads the camel-case spelling `disableModelInvocation`. Write `disable-model-invocation` in repository skills; the key sets do not list the alias.
Strict packagers accept the six spec fields only: OMP Agent Plugins packages, claude.ai uploads, the Skills API, and `package_skill.py`. That surface is out of scope for repo skills.

## Rules (the Portability lens)

1. Use spec fields plus the host extensions in the matrix. Each extension is labelled by its host column. Do not invent keys. A host that does not read an extension ignores it.
2. Claude skills use `disallowed-tools` to remove tools for the current turn. Their `allowed-tools` grants permission without prompts. Claude agent files use `disallowedTools` for denials. For every other limit, state whether the host enforces it or only receives prose.
3. A user-only skill sets `disable-model-invocation: true` **and** ships `agents/openai.yaml` with `allow_implicit_invocation: false` under `policy:`. It does not set `opencode/autoinvoke: true` in `metadata`: on OpenCode that key wins over `disable-model-invocation` (OpenCode row in `## Sources`). Host limit: Gemini CLI reads only `name` and `description` and no sidecar, and its model calls `activate_skill` when a task matches the description (Gemini CLI row in `## Sources`). No frontmatter key keeps a skill user-only there.
4. State arguments with `argument-hint`. Parse them in prose as "the text after the skill name". Never depend on `$ARGUMENTS`.
5. Reference helpers by repo-relative path (`skills/<name>/scripts/...`) or by the loaded `SKILL.md` directory. Never use `${CLAUDE_SKILL_DIR}`.
6. Cross-reference skills by `/name`. Never `@file`.
7. Name a sub-agent dispatch by contract first (fresh context, read-only, tier, synchronous), then show the host syntax as an example (`Agent(...)`, Codex `spawn_agent`, OMP `task(...)`).
8. State a GitHub action first, then the transport: host primitive, then `gh`.
9. Keep the body ≤5k tokens (o200k). Keep references one level deep, each with a read trigger.
10. Model policy: `model` and `effort` are optional Claude Code extensions. No other host in the matrix documents them for skills, so no skill needs them. In Claude Code, `model` can take effect only on a `/name` run or with `context: fork`. `effort` can take effect on every invocation. The Claude Code cell of the matrix gives the exceptions.
11. Put the trigger in the first sentence of `description`, in third person, with a "Do NOT use for" clause.

## Sidecar

Codex reads `interface`, `policy`, and `dependencies` from this file. Other hosts ignore it.

```yaml
# skills/<name>/agents/openai.yaml
interface:
  display_name: "<Name>"
  short_description: "<one line>"
policy:
  allow_implicit_invocation: false
```

## Template (`add`)

```markdown
---
name: <name>
description: >
  <Verb> <object> <outcome>. Use when the user says "<phrase 1>", "<phrase 2>",
  "<phrase 3>", or invokes /<name>. Do NOT use for <adjacent task> (/<other>).
# user-only skills:
# disable-model-invocation: true
# argument-hint: "<args>"
# optional Claude Code extensions; other hosts ignore them.
# model can apply only on a /name run or with context: fork; effort on every run (exceptions: the matrix):
# model: sonnet
# effort: medium
license: MIT
metadata:
  author: <handle>
---

# <name>

<One sentence: what this produces.>

## Inputs

<argument grammar; "the text after the skill name">

## Flow

1. <step> — done when <check>.

## Output

<format block>

## What this skill never does

- <boundary>

## References

- `references/<file>.md` — read when <trigger>.
```

## Evals (`add`)

`add` writes `evals/evals.json` in the agentskills.io shape.
Anthropic skill-creator and NVIDIA SkillEvaluator read the same shape.
The repository validator also requires a unique `name`, an explicit `kind`, and fixtures that exist under `evals/files/`. A file from outside this repository may omit `name` and `kind`; the `id` then names the case.

- `kind`: `trigger`, `near-miss`, or `task`.

- `expected_skill`: the skill name, or `null` for a near-miss case.
- `assertions`: checkable statements about the output. A trigger case has none.
- `files`: fixture paths relative to the skill directory. Each fixture must sit under `evals/files/`.

`autoimprove` seeds its case draft from this file: the `cases-missing` stop writes one seed case for each entry to `RUN/cases.seed.json` and names that file in `seed_file`.
An entry may also have an optional `family` key with nonempty text. Related cases share one family, so near-copies stay in one split.

```json
{
  "skill_name": "<name>",
  "evals": [
    {"id": 1, "name": "trigger-<slug>", "kind": "trigger", "prompt": "<trigger phrase>",
     "expected_output": "The <name> skill loads.", "files": [], "expected_skill": "<name>", "assertions": []},
    {"id": 2, "name": "near-miss-<slug>", "kind": "near-miss", "prompt": "<anti-trigger request>",
     "expected_output": "The <name> skill stays unloaded.", "files": [], "expected_skill": null, "assertions": []},
    {"id": 3, "name": "task-<slug>", "kind": "task", "prompt": "<realistic request>", "expected_output": "<what a correct run produces>",
     "files": ["evals/files/<fixture>"], "expected_skill": "<name>", "assertions": ["<a statement a grader can verify>"]}
  ]
}
```

## Sources

The repository-local `skillz-self-update` skill queries each source for changes since its `Checked` date.
The top-level `Checked:` date equals the oldest date in this table.

| Host | Source | Re-check | Checked |
|---|---|---|---|
| Claude Code | <https://code.claude.com/docs/en/skills> | frontmatter reference, unknown keys, `model` and `effort` scope, listing truncation | 2026-11-30 |
| Agent Skills spec | <https://agentskills.io/specification> | field set and limits | 2026-11-29 |
| Anthropic skills repo | <https://github.com/anthropics/skills> | reference layouts, skill-creator, frontmatter keys in use | 2026-11-29 |
| Antigravity | <https://antigravity.google/docs/skills.md> and <https://antigravity.google/docs/build-plugins.md> | fields, plugin skill fields | 2026-11-30 |
| Codex | <https://developers.openai.com/codex/skills>, `codex-rs/skills/src/{parser,metadata}.rs`, and `codex-rs/ext/skills/src/loader/host.rs` in <https://github.com/openai/codex> | scan paths, parsed fields, `name` fallback, `agents/openai.yaml` | 2026-11-30 |
| Copilot CLI | <https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/create-skills> and § Skill frontmatter fields of <https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-command-reference> | fields, scan paths | 2026-11-30 |
| Cursor | <https://cursor.com/docs/context/skills> | fields, scan paths | 2026-11-30 |
| Gemini CLI | `docs/cli/skills.md`, `docs/cli/creating-skills.md`, and `packages/core/src/skills/skillLoader.ts` in <https://github.com/google-gemini/gemini-cli> | parsed fields, scan paths | 2026-11-30 |
| OMP | <https://github.com/can1357/oh-my-pi/blob/main/docs/skills.md> and `packages/coding-agent/src/extensibility/skills.ts` | provider priority, honored fields, `/skill:` | 2026-11-30 |
| OpenCode | <https://opencode.ai/docs/skills> | fields, `opencode/autoinvoke`, scan paths | 2026-11-30 |
| Pi | <https://pi.dev/docs/latest/skills> | paths, validation, `/skill:` | 2026-11-29 |
| Zed | <https://zed.dev/docs/ai/skills> and <https://zed.dev/docs/ai/external-agents> | native vs ACP scope | 2026-11-29 |
| skills CLI | <https://github.com/vercel-labs/skills> (`docs/agents.md`, `docs/creating-skills.md`) | per-agent path table, compatibility matrix | 2026-11-29 |

A cell marked "unverified" in the matrix means the current primary source does not state the fact.

## Rejected

- `${CLAUDE_SKILL_DIR}` as a portable helper path — Codex passes the literal string (easy-cheese `harness-portability.md`).
- Top-level `version` as a frontmatter key — the spec lists six fields and puts `version` under `metadata` in its example. No host documents a top-level `version`.
- "A model-invoked skill sets `model` + `effort`" — Claude Code applies `model` only on a `/name` run or with `context: fork`, and `effort` for the current turn or, with `context: fork`, the forked sub-agent. Codex and Gemini CLI read neither key, and no other host documents them for skills.
- "A user-only skill omits `model` and `effort`" — a `/name` run is the one inline invocation where Claude Code applies `model`.
- "Codex honors `disable-model-invocation`" — the Codex parser reads `name`, `description`, and `metadata` only. A user-only skill still needs the sidecar.
- "`disable-model-invocation` is a spec field" (the Pi page lists it with the spec fields) — the spec field table does not list it. It stays a host extension.