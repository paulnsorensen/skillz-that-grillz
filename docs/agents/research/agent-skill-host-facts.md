# Agent skill host facts

Agent skill host facts records how ten coding-agent hosts treat a `SKILL.md` package, from primary sources checked on 2026-11-29 and 2026-11-30.
Claude Code is the only checked host that does not read project `.agents/skills`.
Only Claude Code documents a skill-level `model` or `effort`.
The maintained tables are in `skills/skillz/references/harness-layout.md` and `skills/skillz/references/harness-recipes.md`.
This page keeps the evidence, the confidence, and the open questions behind those tables.

## Skill discovery paths per host

Skill discovery paths differ per host, and project `.agents/skills` is the one tree that nine of ten hosts read.
Since PR #778, the maintained table is `skills/skillz/references/harness-layout.md` `§ Layout`, with system trees and path bases. This summary keeps the collision facts.

| Host | Project trees | User and system trees |
| --- | --- | --- |
| Claude Code | `.claude/skills`, up to the repository root; a nested `<subdir>/.claude/skills` on demand; in a linked worktree with no `.claude/skills`, the main checkout's skills from v2.1.277 | `~/.claude/skills`; managed `/etc/claude-code/.claude/skills` |
| Codex | `.agents/skills`, up to the repository root; `.codex/skills` | `~/.agents/skills`; `$CODEX_HOME/skills` (deprecated); `/etc/codex/skills` |
| OMP | `.omp/skills`, `.agent/skills`, `.agents/skills`, `.claude/skills`, up to the repository root; `.codex/skills` and `.opencode/skills` in the working directory only | `~/.omp/agent/skills`; `~/.agent/skills`; `~/.agents/skills` |
| Pi | `.agents/skills`, up to the repository root, and `.pi/skills`; both in a trusted project only | `~/.agents/skills`; `~/.pi/agent/skills` |
| Zed | `<worktree>/.agents/skills`, trusted worktrees only | `~/.agents/skills` |
| Cursor | `.agents/skills`, `.cursor/skills`, `.claude/skills`, `.codex/skills`; a nested `.cursor/skills` or `.agents/skills` | `~/.agents/skills`; `~/.cursor/skills`; `~/.claude/skills`; `~/.codex/skills` |
| Copilot CLI | `.github/skills`; `.claude/skills`; `.agents/skills` | `~/.copilot/skills`; `~/.agents/skills` |
| Gemini CLI | `.gemini/skills`; `.agents/skills`; in a trusted folder only | `~/.gemini/skills`; `~/.agents/skills` |
| OpenCode | `.opencode/skills`; `.claude/skills`; `.agents/skills`; V2 also `.opencode/skill`. V2 scans up to the filesystem root, V1 up to the git worktree | `~/.config/opencode/skills`; `~/.claude/skills`; `~/.agents/skills`; `/etc/opencode/skills` |
| Antigravity | `.agents/skills`, up to the repository root; `.agent`, `_agents`, and `_agent` also load | `~/.gemini/config/skills`; CLI only: `~/.gemini/antigravity-cli/skills` and `~/.gemini/skills`; IDE legacy: `~/.gemini/antigravity/skills` |

- Claude Code uses `.claude/skills` for personal and project skills. It also loads plugin skills outside those trees; see [Extend Claude with skills](../sources/claude-code-extend-claude-with-skills.md).
- Codex: the page [Build skills](../sources/codex-build-skills.md) lists the `.agents` roots and `/etc/codex/skills`. Codex reads `$CODEX_HOME/skills` as a deprecated user skills root, and the loader source also adds `.codex/skills`; see [Codex 0.154 skill discovery and isolation](../sources/codex-skill-discovery-isolation.md).
- Pi: the documentation names only the `.agents` paths. The `.pi` paths and the trust gate on both trees come from `package-manager.ts` at `e51e7d8`.
- OMP: an older OMP had a `.github/skills` provider. At commit `fbac17d`, the discovery code has none.
- Gemini CLI: `.agents` wins over `.gemini` in the same tier. The skills page says: "Unpaid tier and Google One users: Gemini CLI was replaced by Antigravity CLI on June 18th, 2026."
- Antigravity: its docs do not list `~/.agents/skills`. Only a code comment in `agents.ts` says that Antigravity skips that tree.
- For each host in the [install-path table](../sources/vercel-labs-skills-agents-ts.md) except Claude Code, the `skills` CLI installs project skills in `.agents/skills`.
  The installer has no OMP entry. An install path does not prove that the host discovers skills there.

Consequence for skillz: Claude Code is the only host that needs a project link to a repo-local skill in `.agents/skills`.

## Frontmatter fields that each host reads

Frontmatter support starts from the six fields of the Agent Skills specification, and each host adds or ignores fields.
The page [Specification](../sources/agent-skills-specification.md) defines `name`, `description`, `license`, `compatibility`, `metadata`, and `allowed-tools`. Top-level `version` is not an Agent Skills spec field.
Since PR #777, the maintained matrix is `skills/skillz/references/harness-layout.md` `§ Frontmatter matrix`. This summary gives the main fields of each host.

| Host | Fields that the host reads or documents | Unknown key |
| --- | --- | --- |
| Claude Code | 20 documented fields, with `model`, `effort`, and `disable-model-invocation` among them | ignored, no error |
| Codex | `name`, `description`, and `metadata.short-description` | ignored |
| Gemini CLI | `name`, `description` | ignored |
| Copilot CLI | `name`, `description`, `license`, `allowed-tools`, `disable-model-invocation`, `user-invocable`, `argument-hint` | unverified |
| Cursor | `name`, `description`, `paths` (legacy `globs`), `disable-model-invocation`, `icon`, `color`, `metadata` | unverified |
| OpenCode | `name` (display only), `description`, `disable-model-invocation`; in V2, the flat `metadata` key `opencode/autoinvoke` wins over `disable-model-invocation` | V1: ignored; V2: unverified |
| OMP | `hide`, `enabled`, `globs`, `alwaysApply`, `disable-model-invocation` | kept as metadata; Agent Plugins packages accept a closed set |
| Pi | the spec fields, with `allowed-tools` as an experimental pre-approval, and `disable-model-invocation` | warns on most invalid fields |
| Zed | `name`, `description`, `disable-model-invocation` | unverified |
| Antigravity | `name`, `description`; plugin skills also `disable-model-invocation`, `license`, `compatibility` | unverified |

- Claude Code applies a skill's `model` only when the user runs `/name`. When Claude runs the skill, the session keeps its model. Plan mode, auto mode, and model restrictions can also keep the session model.
- Claude Code applies a skill's `effort` for the rest of the current turn, for every invocation, unless `CLAUDE_CODE_EFFORT_LEVEL` is set.
- With `context: fork`, Claude Code gives `model` and `effort` to the forked sub-agent instead. The page HTML was checked byte-exact on 2026-11-30; see [Extend Claude with skills](../sources/claude-code-extend-claude-with-skills.md).
- Codex ignores `disable-model-invocation`. A user-only skill needs `agents/openai.yaml` with `policy.allow_implicit_invocation: false`.
- Codex has no skill-level `model` or `effort`. A rule that requires both keys is a Claude Code rule.
- The command `skills-ref validate` checks frontmatter and the directory name, never the body; see [skills-ref](../sources/agentskills-skills-ref.md).

## Invocation syntax and the base of a relative script path

Invocation syntax and path resolution are the two places where a skill body can depend on one host without a host tool name.

- Invocation: Claude Code and Copilot CLI use `/name`. Codex invokes a skill with a `$name` mention. Pi and OMP use `/skill:<name>`. OpenCode uses `@skill-id`. Gemini CLI has no user syntax; the model calls `activate_skill`.
- A prompt that must work on every host names the skill and its path in plain words.
- Path base: Pi, OMP, OpenCode, and Cursor resolve a relative script path in a skill against the skill directory. The Codex skill prompt also resolves it against the `SKILL.md` directory first, but the Codex shell runs in the turn working directory. Claude Code runs commands in the working directory of the session, and Gemini CLI runs them in the workspace target directory. Copilot CLI shows the skill's base directory in an example only. Zed and Antigravity do not state a base.
- A call site such as `python3 scripts/<name>.pyz` must therefore name its base: the loaded skill directory.
- Text after the skill name: only Claude Code, Pi, and OMP document what the host does with it.

## Host tool names in skill bodies

Host tool names are not unique per host, so a table that maps one token to one host is wrong.

| Host | Tool names and commands from its primary source |
| --- | --- |
| Claude Code | `AskUserQuestion`, `Agent`, `EnterPlanMode`, `ExitPlanMode`; `TodoWrite` is off by default, and `TaskCreate` and `TaskUpdate` replace it |
| Codex | `update_plan`, `request_user_input`, `spawn_agent` |
| Zed | `spawn_agent` |
| OMP | `task`, `ask`, `todo`, `bash` |
| Copilot CLI | `ask_user`, `task`, `read_bash`, `write_bash`, `copilot plugin` |
| Gemini CLI | `ask_user`, `write_todos`, `run_shell_command`, `gemini extensions install` |
| OpenCode | `question`, `shell`, `subagent` |

- Shared tokens: `spawn_agent` (Codex and Zed), `ask_user` (Copilot CLI and Gemini CLI), and `task` (OMP and Copilot CLI).
- Generic words such as `task`, `bash`, `question`, and `shell` appear in plain prose. A validator cannot reject them as bare words.
- Unverified names: `claude mcp add`, `codex mcp add`, and the ask and todo tools of Cursor, Pi, and Zed.

## Headless and trust facts for the experiment runner

Headless behavior changed on several hosts after 2026-10-11, and two changes can make a run skip the staged skill without an error.
The confidence of this section is medium: the research read these pages through summarizing fetches.

- Pi: print, JSON, and RPC modes skip project `.agents/skills` when `defaultProjectTrust` is `ask` or `never`. Pass `--approve`.
- Gemini CLI: a headless run in an untrusted folder stops with `FatalUntrustedWorkspaceError`. `--skip-trust` or `GEMINI_CLI_TRUST_WORKSPACE=true` allows it.
- Claude Code: since v2.1.302, `claude -p` starts in Manual mode when nothing sets a permission mode. `stream-json` output needs `--verbose`.
- Codex: `codex exec --json` writes JSONL events `thread.*`, `turn.*`, and `item.*`. `--full-auto` is removed. Project configuration and project MCP servers load only in a trusted project.
- Copilot CLI: `-p` with `--output-format json` writes JSONL. Classic `ghp_` tokens do not work.
- Cursor CLI: the sandbox is Landlock plus seccomp on kernel 6.2 or newer, and a `--sandbox` flag exists.
- OpenCode: `run --format json` writes one JSON line per event. Without `--auto`, the run rejects every permission request. Version 2 stores credentials in a database table, not in `auth.json`.

Versions seen on 2026-11-29: Codex 0.172.0, Claude Code 2.1.332, Gemini CLI 0.71.1, Copilot CLI 1.0.117, Pi 1.7.0.
The decision to support these hosts through recipes is ADR-004 in [skillz harness ergonomics decisions](../decisions/skillz-harness-ergonomics.md).

## Open questions about host behavior

Open questions are host facts that no primary source stated on 2026-11-29.

- Unknown-key behavior of Antigravity, Copilot CLI, Cursor, OpenCode V2, and Zed.
- MCP servers and sub-agents in `codex exec`.
- Whether the Cursor CLI discovers `.agents/skills`, and whether `copilot -p` accepts `/skill-name`.
- Whether Gemini `activate_skill` blocks on its confirmation prompt in a headless run.
- The base directory of a relative path on Zed and Antigravity, and a rule for it on Copilot CLI.

## Sources for the host facts

Source pages in this wiki hold the six sources that decisions rest on: [Specification](../sources/agent-skills-specification.md), [Extend Claude with skills](../sources/claude-code-extend-claude-with-skills.md), [Build skills](../sources/codex-build-skills.md), [skills-ref](../sources/agentskills-skills-ref.md), [agents.ts](../sources/vercel-labs-skills-agents-ts.md), and [Codex 0.154 skill discovery and isolation](../sources/codex-skill-discovery-isolation.md).
Other primary sources, by URL:

- Codex parser: `codex-rs/skills/src/parser.rs` in <https://github.com/openai/codex>
- Gemini CLI: <https://geminicli.com/docs/cli/skills/> and `packages/core/src/skills/skillLoader.ts` in <https://github.com/google-gemini/gemini-cli>
- Copilot CLI: <https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/add-skills>, <https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/create-skills>, and § Skill frontmatter fields of <https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-command-reference>
- Cursor: <https://cursor.com/docs/context/skills>
- OpenCode: <https://opencode.ai/docs/skills/>
- OMP: <https://github.com/can1357/oh-my-pi/blob/main/docs/skills.md>
- Pi: <https://pi.dev/docs/latest/skills>
- Zed: <https://zed.dev/docs/ai/skills>
- Antigravity: <https://antigravity.google/docs/skills.md>, <https://antigravity.google/docs/customization-discovery.md>, and <https://antigravity.google/docs/build-plugins.md> (plugin-skill fields)
- OpenCode V1 and V2: <https://opencode.ai/v1/docs/skills/> and <https://opencode.ai/docs/migrate-v1>
- Tool names: <https://code.claude.com/docs/en/tools-reference>, <https://zed.dev/docs/ai/tools>, <https://geminicli.com/docs/reference/tools/>, <https://opencode.ai/docs/tools/>

_Source: five briesearch reports of 2026-11-29 for PRs #775 to #778 (source ids 65f42a50c6075db5, d855b70b7be035c2, 4fe3d09c8686ca7a, 1bbf2466f2486df3, b769bbc58af53a2b), and the source checks of the PR #778 fix passes on 2026-11-30 · Updated: 2026-11-30_
