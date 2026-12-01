# Specification

Specification is the Agent Skills project's format page at agentskills.io, last verified on 2026-11-29.
It supports the rule that `SKILL.md` frontmatter has six fields and no top-level `version` field.
Canonical source: [Specification](https://agentskills.io/specification)

## Frontmatter fields that the Specification defines

The Specification defines six frontmatter fields for an Agent Skills `SKILL.md` file.
`name` and `description` are required.
`license`, `compatibility` (at most 500 characters), `metadata` (a map from string keys to string values), and `allowed-tools` (experimental) are optional.
The example in the Specification puts `version` under `metadata`. No example has a top-level `version`.

## Relevance to skillz and limits of the Specification

The Specification is the base of the allowed-key set in both skillz validators.
PR #777 removes top-level `version` from that set for this reason.
The page shows no date and no version number, so a later change is visible only by a new check.
Hosts add fields outside the Specification; see [Agent skill host facts](../research/agent-skill-host-facts.md).

_Source: https://agentskills.io/specification · Updated: 2026-11-30_
