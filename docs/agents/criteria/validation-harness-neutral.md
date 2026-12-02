# validation-harness-neutral: skill validation names no default host

Source: reconstructed from the harness-neutrality audit of 2026-11-29

| id | kind | criterion | verified by |
| --- | --- | --- | --- |
| AC-1 | test | WHEN a skill body names a tool or CLI fragment of a host other than Claude Code outside a section or line scoped to that host THE SYSTEM SHALL reject the body and name the token |  |
| AC-2 | test | WHEN a host token is in a section or on a line scoped to a host that owns it THE SYSTEM SHALL accept it, and WHEN the scope names a different host THE SYSTEM SHALL reject it |  |
| AC-3 | test | WHEN a host is in the host token table THE SYSTEM SHALL let a heading or an anchored line lead-in with that host's label scope its tokens |  |
| AC-4 | test | WHEN the audit-facts host link table lists a host THE SYSTEM SHALL report one `repo-local.<host>-symlink` check for that host and keep the `repo-local.claude-symlink` id |  |
| AC-5 | test | WHEN a line lead-in scopes a line to a host THE SYSTEM SHALL use only the line scope for that line, not the scope of the enclosing section |  |
| AC-6 | test | WHEN a heading-like line is inside a fenced code block THE SYSTEM SHALL keep the section scope unchanged and SHALL still check the fenced lines for host tokens |  |
| AC-7 | test | WHEN a heading is deeper than a scoped heading THE SYSTEM SHALL keep the parent scope unless the heading names a host, and WHEN a heading is at the same or a shallower level THE SYSTEM SHALL end that scope |  |
| AC-8 | test | WHEN a body declares a function named `task` in Python, Rust, Go, Kotlin, or JavaScript, declares a method named `task` with a `{` body, calls a member, path, or decorator named `task` directly after `.`, `->`, `::`, or `@`, or writes the prose `task(s)` THE SYSTEM SHALL not report the `task(...)` host token |  |
| AC-9 | test | WHEN a body has a code span at a line start, a fence inside a list item, a setext or empty ATX heading, or a tab-indented line THE SYSTEM SHALL read its block structure as CommonMark does |  |
| AC-10 | test | WHEN a line is inside fenced or indented code THE SYSTEM SHALL use only the section scope for that line |  |
| AC-11 | test | WHEN a heading or a line mentions a host outside a scope phrase of the documented grammar THE SYSTEM SHALL not scope it, and WHEN a scope phrase follows a list marker, an ordered-list marker, a blockquote marker, or bold markers THE SYSTEM SHALL scope it |  |
| AC-12 | test | WHEN a body names a Codex, Gemini CLI, or Antigravity tool that the review found missing outside its host scope THE SYSTEM SHALL reject it, and accept it in its host scope |  |
| AC-13 | test | WHEN a token has two owners THE SYSTEM SHALL accept it in the scope of each owner and reject it in the scope of another host |  |
| AC-14 | test | WHEN a bare `task(...)` call follows indentation or a whitespace run, and its `)` is not followed on the same line by a `{` block or by a `: Type` return type and a `{` that ends the line or closes at once, THE SYSTEM SHALL report the `task(...)` host token, and WHEN a declaration keyword precedes `task(` with any spaces or tabs THE SYSTEM SHALL not report it |  |
| AC-15 | test | WHEN a heading is inside a blockquote or a list item THE SYSTEM SHALL scope only that container with it, and WHEN the container ends THE SYSTEM SHALL restore the outer scope |  |
