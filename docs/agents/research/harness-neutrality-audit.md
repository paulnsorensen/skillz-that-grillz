# skillz harness neutrality audit

The skillz harness neutrality audit of 2026-11-29 found that the published `/skillz` skill is neutral by rule in validation, frontmatter, and creation, and Claude-first in autoimprove.
Four pull requests, #775 to #778, carry the changes. They were open on 2026-11-30, when this page was written; check `main` for what merged.
PR #780 fixes a CI time-ratchet failure on `main`.
Host evidence is in [Agent skill host facts](./agent-skill-host-facts.md).

## Scope and method of the audit

The audit read the code and references at commit `cebb98bb` and ran no command.
It covered four areas: validation, frontmatter requirements, creation in prose and in CLI code, and autoimprove.
One worker for each area then checked its findings against primary sources and opened a pull request.
Each pull request then gets a review from a Codex model and from an Antigravity model.

## Validation: the gate detected only Claude coupling

Validation was mostly neutral, but its body gate knew only Claude Code.

- `.github/scripts/validate_skills.py` rejected four Claude tokens and exempted only Claude-scoped sections. A Codex or Gemini token passed.
- The check `repo-local.claude-symlink` in `packages/skillz/src/skillz_experiments/_facts.py` is correct as the only link check. Claude Code is the only host without project `.agents/skills` discovery.
- The checks for `$ARGUMENTS`, `${CLAUDE_SKILL_DIR}`, and `@file` need no sibling. No other checked host documents a substitution syntax in a skill body.
- PR #776 keys the coupled tokens by host. A token names each host that owns it, and a scope admits only the tokens of its host.
- Review of PR #776 found four defects in the new gate, and the pull request fixes them. A comment in a code fence acted as a heading. A nested heading dropped the scope. A line for another host passed inside a scoped section. `def task():` was a false positive.
- At `9f1d8311`, the gate takes Markdown block structure from markdown-it-py with the CommonMark preset, and the module docstring states the scope grammar. markdown-it-py is in the root environment only as a transitive dependency.

## Frontmatter: two allowlists and a Claude-only model rule

Frontmatter requirements were the Agent Skills spec fields plus Claude Code extensions, held in two lists that disagreed.

- `validate_skills.py` allowed `version`, which `_facts.py` rejected. `_facts.py` allowed `disallowed-tools` and five more keys, which `validate_skills.py` rejected.
- Rule 10 of `skills/skillz/references/harness-layout.md` made a model-invoked skill set `model` and `effort`. Research contradicts the rule: Claude Code applies `model` only on `/name` or with `context: fork`, and Codex has neither key.
- PR #777 keeps one key set: spec fields plus each host extension that a primary source documents. A test pins both validators to the matrix. Top-level `version` is removed.
- A fix pass on PR #777 reversed the Claude fact: it said that inline invocation applies `model` for the rest of the turn. The Claude page says that of `effort` only. On 2026-11-30, the user chose to match the docs.
- At `0854014b`, both `model-policy` checks keep their ids and never fail. Rule 10 says that `model` can take effect only on a `/name` run or with `context: fork`. The matrix cell gives the exceptions: plan mode, auto mode, model restrictions, and `CLAUDE_CODE_EFFORT_LEVEL`.
- `add` step 3 now tells a user-only skill to set `disable-model-invocation: true` and the Codex sidecar (rule 3).

## Creation: prose was Claude-shaped, CLI code was neutral

Creation in prose (`/skillz add`) used a hard-coded list of three skill trees, and creation in CLI code needed one sentence.

- The `add` collision check named `skills/`, `~/.claude/skills`, and `~/.agents/skills`. PR #778 makes it refer to the Layout table, which a test parses. At `88688bd9`, the table covers ten hosts, with system trees and the base of a relative path.
- A wedged CLI is a Python archive that `SKILL.md` calls as `python3 scripts/<name>.pyz`. The call has no host variable.
- The `@new-cli` prompt rule in `packages/skillz/src/skillz_experiments/_new_cli.py` did not state the base of that path. PR #778 states it: the skill directory. The generated skill resolves the path against its own `SKILL.md` directory.
- The audit said that the offload and wedge references had no host-coupled wording. An Antigravity review found that `offload.md` `§ 5. Wire` wrote bare `scripts/` calls, and PR #778 fixes it.

## Autoimprove: three adapters, and Claude was the only full one

Autoimprove was the least neutral area, because adapter capabilities sat in class attributes and in fixed text.

| Feature | `claude` | `codex` | `command` |
| --- | --- | --- | --- |
| Contract surface (tools, MCP, agents, companions) | all | `Write`, `Edit`, `MultiEdit` | none |
| Capture files for the judge | yes | no | no |
| Journey cases | yes | yes | no |
| `--effort`, `--sandbox-read`, `--sandbox-seconds` | yes | no | no |

- Stop messages hard-coded `--harness claude`. One message was stale: it named only `claude` for a journey, which `codex` also runs.
- PR #775 gives each adapter one capability declaration. Each stop message computes the adapters that support the feature, and a test pins the reference table to the code. ADR-005 in [Harness module interface decisions](../decisions/harness-module-interface.md) records the design in that pull request.
- The defaults stay: an omitted `--harness` means `claude`, and a role without `adapter` means `codex`. A new role default changes the frozen identity of existing role files.
  Superseded on 2026-12-28: the runner has no default harness and stops with `harness-required`. See the ADR-005 amendment in [Harness module interface decisions](../decisions/harness-module-interface.md).
- The scaffold wrote the invocation `/{skill}`. PR #775 writes `Use the {skill} skill at {path}.`
- The Codex review found that `intake_contract` in `packages/skillz/src/skillz_experiments/_intake.py` built the invocation `$<name>` for a run with no contract. PR #775 now builds the shared default invocation from one template, `_contract.INVOCATION`.
- Open gaps: the `command` adapter cannot hold a conversation, show captures, or run surface parts without a protocol change. The `codex` adapter runs no MCP server, agent, or companion.

## Pull request states on 2026-11-30

Models from Codex and Antigravity reviewed each pull request, and fix passes followed. None was merged when this page was written.
The table gives the reviewed heads. A squash merge gives new commits.

| PR | Reviewed head | State on 2026-11-30 |
| --- | --- | --- |
| #780 | `d5db7b12` | All checks passed. The plan was to merge it first. |
| #775 | `de8f5f1d` | Review fixes done. `coverage` failed the time ratchet; a fresh run after #780 decides it. |
| #776 | `9f1d8311` | All checks passed, and no thread was open. The Devin thread on an indented JavaScript `task() {}` false positive was resolved; that state does not prove a fix. |
| #777 | `0854014b` | All required checks passed. One Devin thread waited on the user: the audit reads `allow_implicit_invocation: false# comment` as `false`. |
| #778 | `88688bd9` | No open thread. `coverage` failed the time ratchet in three test files that the PR does not change. |

Test merges of these heads found conflicts. #775 conflicts with #776 and with #777 in `pyproject.toml`. #776 conflicts with #777 in `_facts.py` and `pyproject.toml`.

## What the research corrected in the audit

The research and review steps changed six audit statements, which shows why an audit needs a source check before a fix.

- `spawn_agent` is a Codex tool and a Zed tool, not a Codex-only token.
- `TodoWrite` is off by default in Claude Code.
- No other host needs a repo-local link check.
- The `command` adapter also refuses the three Claude run options, through the supplied-configuration rule.
- The audit missed the `$<name>` default in `_intake.py`. A reviewer on another vendor's model found it.
- The audit said that `offload.md` had no host-coupled wording. It wrote bare relative script calls.

_Source: read-only audit of 2026-11-29 at `cebb98bb`, worker reports for PRs #775 to #778, and the Codex and Antigravity reviews of PRs #775 to #778 (source id harness-neutrality-audit-2026-11-29) · Updated: 2026-11-30_
