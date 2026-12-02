# creation-harness-neutral: skill creation names no host as the unstated default

Source: reconstructed from the harness-neutrality audit of 2026-11-29

| id | kind | criterion | verified by |
| --- | --- | --- | --- |
| AC-1 | test | WHEN `add` step 1 checks a name collision THE SYSTEM SHALL check `skills/` and every tree of `harness-layout.md § Layout` by reference, and name no host tree itself |  |
| AC-2 | test | WHEN `harness-layout.md § Layout` lists the hosts THE SYSTEM SHALL give each host one row with no blank cell: a user tree, a project tree, a relative-path base (an unverified base gives its reason), and a primary source URL, below one check date |  |
| AC-3 | test | WHEN `harness-layout.md § Repo-local skills` names the hosts without `.agents` project discovery THE SYSTEM SHALL name exactly the `§ Layout` hosts whose project trees omit `.agents/skills` |  |
| AC-4 | test | WHEN the reflection prompt describes `@new-cli` THE SYSTEM SHALL state that the `SKILL.md` call site is relative to the skill directory, and that `SKILL.md` tells the agent to resolve it against that directory, not the shell working directory |  |
| AC-5 | process | WHEN a `§ Layout` fact has no primary source THE SYSTEM SHALL mark it unverified with the reason | PR review: research report `agent-skill-discovery-paths-2026`, checked 2026-11-29 |
| AC-6 | process | WHEN the wedge, offload, fromargs, and wedge-brief references and `skills/skillz/assets/` describe CLI creation THE SYSTEM SHALL hold no other host-coupled statement | PR review: the PR body lists each file checked |
| AC-7 | test | WHEN a host reads an administrator-owned skill tree THE SYSTEM SHALL list it in the `§ Layout` system-tree column, and mark each other host `none in the source` |  |
