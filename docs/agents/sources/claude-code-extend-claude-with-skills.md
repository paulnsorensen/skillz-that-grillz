# Extend Claude with skills

Extend Claude with skills is Anthropic's Claude Code documentation page for skills, last verified on 2026-11-30.
It supports three skillz facts: Claude Code reads only `.claude` trees for personal and project skills, ignores an unknown frontmatter key, and applies `model` only on a `/name` run or with `context: fork`.
Canonical source: [Extend Claude with skills](https://code.claude.com/docs/en/skills)

## Skill discovery and command directory in Claude Code

Claude Code reads user skills from `~/.claude/skills` and project skills from `.claude/skills`.
It searches `.claude/skills` in the working directory and in each parent up to the repository root.
The page does not name `.agents/skills`.
Plugin skills load from `<plugin>/skills/<skill-name>/SKILL.md`, wherever the plugin is installed, outside a `.claude` tree.
Claude Code runs a command from a skill in the working directory of the session, and the page uses `${CLAUDE_SKILL_DIR}` for the skill directory.

## Frontmatter behavior in Claude Code

Claude Code ignores an unknown frontmatter key and reports no error.
The `model` field sets the model for the turn when the user runs the skill with `/name`. When Claude runs the skill, the session keeps its model.
Plan mode, auto mode, and model restrictions can also keep the session model.
The `effort` field takes `low`, `medium`, `high`, `xhigh`, or `max`. It sets the effort for the rest of the current turn, but it does not override the `CLAUDE_CODE_EFFORT_LEVEL` environment variable.
With `context: fork`, `model` and `effort` set the model and effort of the forked sub-agent.
Uploads to claude.ai, the Skills API, and `package_skill.py` reject keys outside the Agent Skills specification.

## Limits of this check

The page has about 121,000 characters. The research read the first 100,000 and the end.
On 2026-11-30 the `model` and `effort` table rows were checked byte-exact in the page HTML.
Topic page: [Agent skill host facts](../research/agent-skill-host-facts.md).

_Source: https://code.claude.com/docs/en/skills · Updated: 2026-11-30_
