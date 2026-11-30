# skillz harness neutrality decisions

These records explain how the published `/skillz` skill stays neutral across coding-agent hosts in validation, frontmatter, and creation.
They come from the audit of 2026-11-29 and PRs #776 to #778; see [skillz harness neutrality audit](../research/harness-neutrality-audit.md).
Each record names the PR that implements it. Check `main` for what merged.
The autoimprove design, capabilities as data, is ADR-005 in [Harness module interface decisions](./harness-module-interface.md).
Host evidence is in [Agent skill host facts](../research/agent-skill-host-facts.md).

## Records

### ADR-001: The Layout table is the one source of skill-tree facts  [status: accepted]

- **Context:** `add` step 1 checked a name collision in `skills/`, `~/.claude/skills`, and `~/.agents/skills`. The ten checked hosts read more trees, with different scan bounds, trust gates, and system trees. One review round on PR #778 found 17 defects, and most were wrong or missing table facts.
- **Decision:** `skills/skillz/references/harness-layout.md` `§ Layout` gives each host its user, project, and system trees, the base of a relative path, and a primary source. A fact from source code cites a pinned commit. `add` step 1 keeps the check of the repository `skills/` and names no host tree; it refers to the table for the host trees. A test checks the table header and delimiter, one complete row for each host, and the absence of tree roots in step 1 (PR #778).
- **Consequences:** A host change updates one row, and `/skillz-self-update` rechecks the rows. A row changes only after a source check, because a review claimed one tree (OMP `.github/skills`) that the pinned source no longer has.

### ADR-002: A skill call site is relative to the skill directory  [status: accepted]

- **Context:** Pi, OMP, OpenCode, and Cursor resolve a relative path against the skill directory. Claude Code and the Codex shell run commands in the session working directory, and Gemini CLI runs them in the workspace target directory.
- **Decision:** `SKILL.md` writes a helper call site, such as `python3 scripts/<name>.pyz`, relative to the skill directory. The step that runs it tells the agent to resolve the path against the loaded skill directory. The `@new-cli` prompt rule and `offload.md` `§ 5. Wire` say the same (PR #778).
- **Consequences:** No skill body needs a host variable such as `${CLAUDE_SKILL_DIR}`.

### ADR-003: One frontmatter key set holds spec fields and documented host extensions  [status: accepted]

- **Context:** `validate_skills.py` and `_facts.py` held two allowlists that disagreed: one allowed `version`, and the other allowed `disallowed-tools` and five more keys.
- **Decision:** The frontmatter matrix in `harness-layout.md` is the key set: the six Agent Skills fields plus each host extension that a primary source documents. A test pins both validators to the matrix. Top-level `version` is not a key (PR #777).
- **Consequences:** A new host key needs a primary source and a matrix row before a validator accepts it.

### ADR-004: `model` and `effort` are optional, and no check fails on them  [status: accepted]

- **Context:** Rule 10 required `model` and `effort` on a model-invoked skill. The Claude Code page says that `model` applies on a `/name` run and that the session keeps its model when Claude runs the skill. `effort` applies for the rest of the turn on every run. With `context: fork`, both keys apply to the forked sub-agent instead. A fix pass reversed this fact, and on 2026-11-30 the user chose to match the docs.
- **Decision:** Both `model-policy` checks keep their ids and never fail; their `detail` names the keys that a skill sets. The matrix cell holds the exceptions: plan mode, auto mode, model restrictions, and `CLAUDE_CODE_EFFORT_LEVEL`. Rule 10 and the template point to it (PR #777 at `0854014b`).
- **Consequences:** A user-only skill may set `model`, because a `/name` run is where `model` takes effect. `add` step 3 gives a user-only skill `disable-model-invocation: true` and the Codex sidecar (rule 3).

### ADR-005: The body gate keys host-coupled tokens by host  [status: accepted]

- **Context:** The body gate in `validate_skills.py` rejected four Claude tokens and no token of another host. Some tokens belong to two hosts, such as `spawn_agent` (Codex and Zed).
- **Decision:** One token table names the owning hosts of each token. A scope phrase for one host exempts only that host's tokens, by the grammar in the module docstring. Block structure comes from markdown-it-py with the CommonMark preset (PR #776).
- **Consequences:** markdown-it-py is in the root environment only as a transitive dependency. To declare it needs a wedge re-lock; this was open on 2026-11-30.

_Source: PRs #776, #777, and #778 at their 2026-11-30 heads, their Codex and Antigravity reviews, and the user decision of 2026-11-30 on the model policy · Updated: 2026-11-30_
