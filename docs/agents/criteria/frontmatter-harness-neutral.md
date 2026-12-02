# frontmatter-harness-neutral: no host is the default in the frontmatter rules

Source: reconstructed from the harness-neutrality audit of 2026-11-29

| id | kind | criterion | verified by |
| --- | --- | --- | --- |
| AC-1 | test | WHEN the CI validator and `audit-facts` read frontmatter THE SYSTEM SHALL accept the same key set, and that set SHALL equal the keys in the `harness-layout.md` frontmatter matrix |  |
| AC-2 | test | WHEN a skill uses a key that the matrix lists THE SYSTEM SHALL pass it in both validators |  |
| AC-3 | test | WHEN a skill uses a key that the matrix does not list, such as `version` THE SYSTEM SHALL fail it in both validators |  |
| AC-4 | test | WHEN a model-invoked or user-only skill sets `model`, `effort`, both, or neither THE SYSTEM SHALL pass its `model-policy.*` check, and its `detail` SHALL name the keys that the skill sets |  |
| AC-5 | process | WHEN the matrix names a host field THE SYSTEM SHALL label it with its host column and a primary source with its check date in `## Sources`, or keep the cell `unverified` | PR review of `skills/skillz/references/harness-layout.md` § Sources |
| AC-6 | test | WHEN a skill sets OMP `hide: true` THE SYSTEM SHALL treat it as user-only in `audit-facts` and SHALL fail `user-only.canonical-flag` unless it also sets `disable-model-invocation: true` |  |
| AC-7 | test | WHEN a top-level frontmatter key is quoted THE SYSTEM SHALL read it as the bare key in both validators |  |
| AC-8 | test | WHEN a top-level frontmatter line is not a supported `key: value` form THE SYSTEM SHALL fail `frontmatter.syntax` in `audit-facts`, and SHALL add the indented lines below it to no field |  |
| AC-9 | test | WHEN a user-only flag holds a quoted string such as `"true"` THE SYSTEM SHALL not treat the skill as user-only |  |
| AC-10 | test | WHEN `agents/openai.yaml` sets `allow_implicit_invocation: false` outside the top-level `policy:` key THE SYSTEM SHALL fail `sidecar.implicit-invocation-off` |  |
| AC-11 | test | WHEN `model-policy.user-only` reports a line for a skill without `model` or `effort` THE SYSTEM SHALL report the line of the flag that makes the skill user-only |  |
| AC-12 | test | WHEN a plain user-only flag continues on indented lines that hold only `#` comments, or holds a plain `true` on the next indented line THE SYSTEM SHALL read the plain value and treat the skill as user-only; a quoted value and a block scalar stay strings |  |
| AC-13 | test | WHEN the top-level `policy` key of `agents/openai.yaml` holds a trailing comment or is quoted THE SYSTEM SHALL count its direct child `allow_implicit_invocation: false` |  |
| AC-14 | test | WHEN a top-level key holds only a comment and an unindented `- ` list follows it THE SYSTEM SHALL read the list as the value of that key and SHALL pass `frontmatter.syntax` |  |
