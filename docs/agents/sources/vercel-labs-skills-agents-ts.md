# agents.ts

agents.ts is the per-agent path table in the source of the `skills` CLI from `vercel-labs/skills` on GitHub, last verified on 2026-11-29.
It supports the fact that the `skills` CLI installs to `.agents/skills` in a project for every host except Claude Code.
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

## Limits of agents.ts

The table has no OMP entry.
The check read the `main` branch, where the file has 954 lines. It is not a release tag.
An install path is where the CLI writes. It does not prove that the host reads that path.
Topic page: [Agent skill host facts](../research/agent-skill-host-facts.md).

_Source: https://github.com/vercel-labs/skills/blob/main/src/agents.ts · Updated: 2026-11-30_
