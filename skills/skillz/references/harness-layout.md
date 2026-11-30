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

| Field | Spec | Claude | Codex | Copilot CLI | Cursor | Gemini CLI | OMP | OpenCode | Pi | Zed |
|---|---|---|---|---|---|---|---|---|---|---|
| `name` (≤64, kebab) | required; must match the directory | optional; defaults to the directory | required; ≤64 | required | must match the folder | required; `:\/<>*?"\|` become `-` | yes | display only; the path sets the ID | ≤64; a mismatch with the directory is allowed | a bad name fails the load |
| `description` (≤1024) | required | recommended; listing truncates `description`+`when_to_use` at 1536 | required; shortened to fit the skill-list budget | required | missing → warning | required; missing → skill skipped | yes | missing → not advertised | ≤1024; missing → not loaded | >1024 loads with a warning; catalog capped at 50KB |
| `license`, `compatibility` (≤500), `metadata` (string map) | optional | accepted; Claude Code does not act on them | ignored, except `metadata.short-description` | `license` optional; others unverified | `metadata` read; others unverified | ignored | kept as metadata | accepted, not interpreted; reads `metadata.opencode` | yes | unverified |
| `allowed-tools` | optional; experimental | permission grant for the turn; not a deny list | ignored | tools used without asking; no prompt guarantee | unverified | ignored | kept as metadata; enforcement unverified | unverified | experimental pre-approval | unverified |
| `disable-model-invocation` | — | yes | ignored → `agents/openai.yaml` | unverified | yes | ignored | yes (alias of `hide`) | yes; `metadata.opencode.autoinvoke` wins | yes | yes |
| `disallowed-tools` | — | removes tools while the skill is active | ignored | unverified | unverified | ignored | kept as metadata | unverified | unverified | unverified |
| `user-invocable`, `argument-hint`, `arguments`, `when_to_use` | — | yes | ignored | unverified | unverified | ignored | kept as metadata | unverified | unverified | unverified |
| `model`, `effort` | — | `model` applies only when the user runs `/name`; `effort` (`low`…`max`) applies for the turn | ignored | unverified | unverified | ignored | kept as metadata | unverified | unverified | unverified |
| `context: fork`, `agent`, `background`, `hooks`, `shell` | — | yes | ignored | unverified | unverified | ignored | kept as metadata | unverified | unverified | unverified |
| `paths` | — | globs that activate the skill | ignored | unverified | globs; legacy fallback | ignored | kept as metadata | unverified | unverified | unverified |
| `hide`, `enabled`, `globs`, `alwaysApply` | — | ignored | ignored | unverified | unverified | ignored | `hide` removes the skill from the catalog; `globs` and `alwaysApply` are metadata only | unverified | unverified | unverified |
| `icon`, `color` | — | ignored | ignored | unverified | yes | ignored | kept as metadata | unverified | unverified | unverified |
| `$ARGUMENTS`, `$0`, `$N` substitution | — | yes | unverified; free text follows the mention | unverified | unverified | unverified | no; the prose around `/skill:<name>` is passed as arguments | unverified | no; text after `/skill:<name>` is appended as a user request | unverified |

Unknown keys: Claude Code ignores them without an error, Codex and Gemini CLI do not parse them, and OMP conventional scanners keep them as metadata.
Pi warns on most invalid fields. Copilot CLI, Cursor, OpenCode, and Zed are unverified.
Strict packagers accept the six spec fields only: OMP Agent Plugins packages, claude.ai uploads, the Skills API, and `package_skill.py`. That surface is out of scope for repo skills.

## Rules (the Portability lens)

1. Use spec fields plus the host extensions in the matrix. Each extension is labelled by its host column. Do not invent keys. A host that does not read an extension ignores it.
2. Claude skills use `disallowed-tools` to remove tools for the current turn. Their `allowed-tools` grants permission without prompts. Claude agent files use `disallowedTools` for denials. For every other limit, state whether the host enforces it or only receives prose.
3. A user-only skill sets `disable-model-invocation: true` **and** ships `agents/openai.yaml` with `allow_implicit_invocation: false`.
4. State arguments with `argument-hint`. Parse them in prose as "the text after the skill name". Never depend on `$ARGUMENTS`.
5. Reference helpers by repo-relative path (`skills/<name>/scripts/...`) or by the loaded `SKILL.md` directory. Never use `${CLAUDE_SKILL_DIR}`.
6. Cross-reference skills by `/name`. Never `@file`.
7. Name a sub-agent dispatch by contract first (fresh context, read-only, tier, synchronous), then show the host syntax as an example (`Agent(...)`, Codex `spawn_agent`, OMP `task(...)`).
8. State a GitHub action first, then the transport: host primitive, then `gh`.
9. Keep the body ≤5k tokens (o200k). Keep references one level deep, each with a read trigger.
10. Model policy: `model` and `effort` are optional Claude Code extensions. No other host in the matrix documents them for skills, so no skill needs them. A user-only skill omits both and inherits the session model.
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
# optional Claude Code extensions for a model-invoked skill; other hosts ignore them:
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
| Claude Code | <https://code.claude.com/docs/en/skills> | frontmatter reference, unknown keys, `model` and `effort` scope, listing truncation | 2026-11-29 |
| Agent Skills spec | <https://agentskills.io/specification> | field set and limits | 2026-11-29 |
| Anthropic skills repo | <https://github.com/anthropics/skills> | reference layouts, skill-creator, frontmatter keys in use | 2026-11-29 |
| Codex | <https://developers.openai.com/codex/skills> and `codex-rs/skills/src/{parser,metadata}.rs` in <https://github.com/openai/codex> | scan paths, parsed fields, `agents/openai.yaml` | 2026-11-29 |
| Copilot CLI | <https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/create-skills> | fields, scan paths | 2026-11-29 |
| Cursor | <https://cursor.com/docs/context/skills> | fields, scan paths | 2026-11-29 |
| Gemini CLI | `docs/cli/skills.md`, `docs/cli/creating-skills.md`, and `packages/core/src/skills/skillLoader.ts` in <https://github.com/google-gemini/gemini-cli> | parsed fields, scan paths | 2026-11-29 |
| OMP | <https://github.com/can1357/oh-my-pi/blob/main/docs/skills.md> | provider priority, honored fields, `/skill:` | 2026-11-29 |
| OpenCode | <https://opencode.ai/docs/skills> | fields, `autoinvoke`, scan paths | 2026-11-29 |
| Pi | <https://pi.dev/docs/latest/skills> | paths, validation, `/skill:` | 2026-11-29 |
| Zed | <https://zed.dev/docs/ai/skills> and <https://zed.dev/docs/ai/external-agents> | native vs ACP scope | 2026-11-29 |
| skills CLI | <https://github.com/vercel-labs/skills> (`docs/agents.md`, `docs/creating-skills.md`) | per-agent path table, compatibility matrix | 2026-11-29 |

A cell marked "unverified" in the matrix means the current primary source does not state the fact.

## Rejected

- `${CLAUDE_SKILL_DIR}` as a portable helper path — Codex passes the literal string (easy-cheese `harness-portability.md`).
- Top-level `version` as a frontmatter key — the spec lists six fields and puts `version` under `metadata` in its example. No host documents a top-level `version`.
- "A model-invoked skill sets `model` + `effort`" — Claude Code applies `model` only when the user runs `/name`. Codex and Gemini CLI parse neither key, and no other host documents them for skills.
- "Codex honors `disable-model-invocation`" — the Codex parser reads `name`, `description`, and `metadata` only. A user-only skill still needs the sidecar.
- "`disable-model-invocation` is a spec field" (the Pi page lists it with the spec fields) — the spec field table does not list it. It stays a host extension.