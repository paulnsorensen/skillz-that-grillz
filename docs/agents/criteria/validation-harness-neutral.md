# validation-harness-neutral: skill validation names no default host

Source: reconstructed from the harness-neutrality audit of 2026-11-29

| id | kind | criterion | verified by |
| --- | --- | --- | --- |
| AC-1 | test | WHEN a skill body names a tool or CLI fragment of a host other than Claude Code outside a section or line scoped to that host THE SYSTEM SHALL reject the body and name the token |  |
| AC-2 | test | WHEN a host token is in a section or on a line scoped to a host that owns it THE SYSTEM SHALL accept it, and WHEN the scope names a different host THE SYSTEM SHALL reject it |  |
| AC-3 | test | WHEN a host is in the host token table THE SYSTEM SHALL let a heading or an anchored line lead-in with that host's label scope its tokens |  |
| AC-4 | test | WHEN the audit-facts host link table lists a host THE SYSTEM SHALL report one `repo-local.<host>-symlink` check for that host and keep the `repo-local.claude-symlink` id |  |
