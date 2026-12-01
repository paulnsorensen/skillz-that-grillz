# agents.ts

agents.ts is the per-agent path table in the source of the `skills` CLI from `vercel-labs/skills` on GitHub, last verified on 2026-11-30.
It supports the fact that the `skills` CLI installs to `.agents/skills` in a project for every checked host in the table below except Claude Code. Other agents in the file use their own paths, such as `.aider-desk/skills` for AiderDesk.
Canonical source: [agents.ts](https://github.com/vercel-labs/skills/blob/main/src/agents.ts)

## Install paths in agents.ts

The file agents.ts maps each agent to a project path and a global path.

| Agent | Project path | Global path |
| --- | --- | --- |
| claude-code | `.claude/skills` | `~/.claude/skills` |
| codex, pi, zed | `.agents/skills` | `~/.agents/skills` |
| cursor | `.agents/skills` | `~/.cursor/skills` |
| github-copilot | `.agents/skills` | `~/.copilot/skills` |
| gemini-cli | `.agents/skills` | `~/.gemini/skills` |
| opencode | `.agents/skills` | `~/.config/opencode/skills` |
| antigravity, antigravity-cli | `.agents/skills` | `~/.gemini/config/skills` |

The Antigravity entries set `globalReadsCanonical: false`. Their code comment says that agy, the IDE, and Antigravity 2.0 do not read `~/.agents/skills` outside a workspace. The Antigravity docs do not state this.
The Antigravity rows were read at commit `2816232` on 2026-11-30.

## Limits of agents.ts

The table has no OMP entry.
The check read the `main` branch, where the file has 954 lines. It is not a release tag.
An install path is where the CLI writes. It does not prove that the host reads that path.
Topic page: [Agent skill host facts](../research/agent-skill-host-facts.md).

_Source: https://github.com/vercel-labs/skills/blob/main/src/agents.ts · Updated: 2026-11-30_
