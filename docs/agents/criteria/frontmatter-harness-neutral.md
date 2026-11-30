# frontmatter-harness-neutral: no host is the default in the frontmatter rules

Source: reconstructed from the harness-neutrality audit of 2026-11-29

| id | kind | criterion | verified by |
| --- | --- | --- | --- |
| AC-1 | test | WHEN the CI validator and `audit-facts` read frontmatter THE SYSTEM SHALL accept the same key set, and that set SHALL equal the keys in the `harness-layout.md` frontmatter matrix |  |
| AC-2 | test | WHEN a skill uses a key that the matrix lists THE SYSTEM SHALL pass it in both validators |  |
| AC-3 | test | WHEN a skill uses a key that the matrix does not list, such as `version` THE SYSTEM SHALL fail it in both validators |  |
| AC-4 | test | WHEN a model-invoked skill sets neither `model` nor `effort` THE SYSTEM SHALL pass `model-policy.model-invoked`, because hosts without these keys use the session model |  |
| AC-5 | process | WHEN the matrix names a host field THE SYSTEM SHALL label it with its host column and a primary source checked on 2026-11-29, or keep the cell `unverified` | PR review of `skills/skillz/references/harness-layout.md` § Sources |
| AC-6 | test | WHEN a skill sets OMP `hide: true` THE SYSTEM SHALL treat it as user-only in `audit-facts` and SHALL fail `user-only.canonical-flag` unless it also sets `disable-model-invocation: true` |  |
| AC-7 | test | WHEN a top-level frontmatter key is quoted THE SYSTEM SHALL read it as the bare key in both validators |  |
