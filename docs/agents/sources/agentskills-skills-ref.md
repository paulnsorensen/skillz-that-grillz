# skills-ref

skills-ref is the reference library of the `agentskills/agentskills` repository on GitHub, last verified on 2026-11-29.
It supports the fact that no reference validator checks the body of a `SKILL.md` file.
Canonical source: [skills-ref](https://github.com/agentskills/agentskills/tree/main/skills-ref)

## What skills-ref validate checks

The command `skills-ref validate` checks the frontmatter keys, the name rules, a description of at most 1024 characters, and a compatibility of at most 500 characters.
It also checks that `name` equals the directory name.
It discards the body of the file.

## Limits of skills-ref

The README states: "This library is intended for demonstration purposes only. It is not meant to be used in production."
The check read the `main` branch, not a release tag.
The skillz body gate in `.github/scripts/validate_skills.py` is therefore a project rule with no upstream reference.
Topic page: [Agent skill host facts](../research/agent-skill-host-facts.md).

_Source: https://github.com/agentskills/agentskills/tree/main/skills-ref · Updated: 2026-11-30_
