---
name: skillz
description: >
  Add, improve, audit, wedge, autoimprove, or measure the need for a skill. Improve and audit also accept a
  sub-agent definition. The result runs predictably on Claude Code, Codex, OMP, and other Agent Skills hosts.
  Use for /skillz <add|improve|audit|wedge|autoimprove|need>, "improve this skill",
  "is this skill still needed",
  "autoimprove this skill",
  "optimize this skill", "tighten this skill",
  "audit this agent", "new skill for X", "skill not triggering", "fix
  trigger rate", "wedge this", "turn this repeated work into a CLI", or
  "what in this skill should be a CLI". Do NOT use for
  CLAUDE.md or system-prompt edits, or for code changes that a cheese
  pipeline skill owns.
disable-model-invocation: true
argument-hint: "<add|improve|audit|wedge|autoimprove|need> [<path>|<name>]"
license: MIT
metadata:
  author: paulnsorensen
  dispatches-agents: audit and improve, when the host offers sub-agents
---

# skillz

The product is a **predictable** definition: the same process on every run and on every harness.
Every lens asks one question of each line: *does this make the run more predictable, or is it sediment?*

The mode is the first word after the skill name.
Every mode requires a target. Ask for a missing mode or target.

## Modes

| Mode | Aliases | Target | Analytics | Writes | Product |
|---|---|---|---|---|---|
| `add <name>` | none | a new skill name | no | creates `skills/<name>/` | a registered skill that passes the rubric |
| `improve <path>` | `optimize`, `tighten` | a `SKILL.md` or agent file | yes, unless it reuses a current audit | the analytics cache; the target after approval | approved fixes + residual findings |
| `audit <path>` | none | a `SKILL.md` or agent file | yes | the analytics cache only; never the target | calibrated report |
| `wedge <path>` | none | a `SKILL.md` | no | the target skill: each selected CLI, its delivery files, its call site, its evals, its helper tests, and any dependency write | an offload brief, then one CLI per selected candidate, each in its own directory when wedged, or with a stated reason |
| `autoimprove <path>` | `experiment` | a skill directory; no contract or manifest | cases that the user approves; agent-drafted session cases when analytics exists | isolated run directory | baseline `report.json`; optional search for a holdout verdict and candidate patch |
| `need <path>` | none | a skill directory | no | `evals/grading.json` after review; `evals/need.json` | a measurement of the skill against no skill on its cases |

The Usage ceremony of `audit`, `improve`, and `autoimprove` case drafting runs `scripts/agent-session-analytics.pyz ingest`, which creates or refreshes the analytics cache.
See `references/analytics-ceremony.md`. Skip Usage and the raw-log fallback write no cache.

Only a live run tests instructions. Move fixed work into `scripts/` (see `references/fromargs.md`) and test that code offline.
For `autoimprove`, use `references/experiments.md` for cases. Improvement starts with a reviewed plan.
Use `references/autoimprove-run.md`, not the shared protocol.
Before you write or check `evals/evals.json`, `evals/journeys.json`, or `evals/autoimprove.json`, read `references/eval-formats.md`.

## Shared protocol

### 1. Read and classify

Read the target. Read a linked reference only when its stated trigger matches the run.
A full-package audit may read every target file.
For a skill directory, run `python3 <this-skill-directory>/scripts/skillz-experiment.pyz audit-facts <skill-directory>` before applying the rubric.
Also run `python3 -I <this-skill-directory>/scripts/inspect-skill.pyz <target>` for the prose facts.
Both JSON outputs are objective package facts, not a fitness score. An agent file has no package, so skip `audit-facts`.
Read `references/experiments.md § Audit facts contract` for the check ids and statuses.
A helper error is not a successful audit; report it.
Classify it as **agent** (`tools:` / `disallowedTools:`, or a definition other than `SKILL.md` under an `agents/` directory). If neither holds, classify it as **skill** (`name:` + `description:`).
For a skill, run `o=$(git ls-files -z -co --exclude-standard <skill-dir> | LC_ALL=C sort -z | xargs -0 sh -c 'for f; do b=$(git hash-object -- "$f") || exit 1; printf "%s %s\n" "$b" "$f"; done' sh) && [ -n "$o" ] && printf '%s\n' "$o" | git hash-object --stdin`.
Its output is the content id. It covers every package file, so a sidecar or reference edit changes it.
For an agent file, run `git hash-object <target>`. Its output is the content id.
When a command fails, the content id is `unavailable`.
Report the body size as `~N tok` against the 5k budget.
For a skill, copy it from the `body.token-estimate` check. For an agent file, count bytes/4 after the frontmatter block.
List the deploy targets the definition reaches (`references/harness-layout.md § Layout`).

### 2. Rubric

Score each lens.

| Lens | Principle → catches | Check |
|---|---|---|
| **Predictability** | Fixed protocol with checkable completion → «premature completion» | Every step ends on a done-condition an agent can verify. |
| **Invocation** | `description` = trigger conditions, front-loaded, third person → «workflow summary», «summary description» | Trigger phrases + "Do NOT use for"; no internal workflow; skills take length from `description.length`, agent files stay at ≤1024 chars by hand; first sentence carries the trigger. |
| **Portability** | Spec-core frontmatter plus labelled host fields; user-only policy on every host → «Claude-only assumption», «sidecar missing», «reliance on a host-specific argument variable» | Cite failed `audit-facts` checks for keys, sidecar pairing, and argument, skill-directory, or file-mention syntax. Judge by hand: args are parsed from the text after the skill name; apply `references/harness-layout.md § Rules` 6-8. |
| **Information hierarchy** | Disclose only what some runs skip; body ≤5k tok; references one level deep, each with a read trigger → «sprawl», «untriggered split», «`@file` force-load» | Cite failed `audit-facts` checks for the token budget, nested references, orphans, and missing read triggers. Judge by hand: some runs skip each relocated block. |
| **Prose (ASD-STE100)** | Active voice, present tense, one instruction per sentence, short sentences → «passive voice», «multi-instruction sentence», «long sentence» | Cite `inspect-skill.pyz` `long_sentences` facts (sentences over 25 words). Cite `advisory_sentences` (21 to 25 words) only for procedural steps. Report passive voice and multi-instruction sentences as findings. |
| **Leading words** | One pretrained word beats a restated triad → «duplication», «no-op weak word» | Collapse restatements; strengthen weak words (`be thorough` → `relentless`). |
| **Pruning** | Single source of truth; delete no-ops → «sediment» | No meaning in two places; no line the model obeys by default. Delete whole sentences. |
| **Deterministic offload** | Fixed computation runs as a bundled command, not regenerated prose → «inline script» | No step makes the model write or re-derive the same parse, count, filter, sort, or projection on every run; `scripts.invocation-line` covers the invocation line; `wedge.own-targets` and `wedge.foreign-binary` cover wedge state; judge whether each bundled script has an output contract. |
| **Tool scoping** | Read-only / write-scoped / focused; use host enforcement when available → «prose-only constraint» | Apply `references/harness-layout.md § Rules` 2. Report actual enforcement per mode and mark prose-only limits as degraded. Do not disable writes for `improve`. |
| **Context & fork** | Fork when output > ~500 lines or only a digest is needed → «monolithic output» | Fork matches size; a wrap-up signal exists; the `model-policy.*` checks cover `model:` + `effort:`. |
| **Prompt quality** | Positive framing, why-over-what, one strong example, "What this never does" → «negation-heavy», «rules without reasons» | Judgment tasks use a scaffold, not always/never. |
| **Calibration** | Judgment agents tag confidence × severity → «judgment without calibration» | `<certain>` / `<speculative>` / `<don't know>`; don't-know never surfaces. |
| **Output format** | Summary first, tables for findings, clean-vs-issues signal → «no output format» | Format defined; summary and detail split. |
| **Usage** *(audit, improve)* | Declared matches actual → «declared-vs-actual», «decay» | Declared tools are the used tools; error rate near baseline; usage not declining. |

### 3. Calibrate

Tag each finding with severity × confidence.
Kernel: `references/calibration.md`. Defaults:

- **Severity by lens** — Predictability, Invocation, Portability, Tool scoping, Calibration → `high`; Information hierarchy, Context & fork, Pruning → `high`/`medium`; Leading words, Prose, Deterministic offload, Output format, Usage → `medium`.
- **Confidence** — a cited line plus a concrete failure, a reference that does it right, or analytics data → `<certain>`; a checkable but unverified observation → `<speculative>`; a misread → `<don't know>`, dropped.
- **Re-derive** — re-read the target and re-derive each `<speculative>` finding once without the first pass. Drop it when it does not reproduce. Do not skip this step.
- Order by severity, then `<certain>` first.

## Prose check

1. Run `python3 -I <this-skill-directory>/scripts/inspect-skill.pyz <target file>` on the `SKILL.md` or agent file.
2. Rewrite every sentence in `long_sentences` (over 25 words).
   Rewrite each `advisory_sentences` entry (21 to 25 words) that is a procedural step.
3. For a changed reference file, apply both limits by hand: 25 words, or 20 words for a procedural step.

The helper rejects files without frontmatter.

## Evals first

The **parent** is the thread that talks to the user. The **skill writer** writes or edits the skill.

1. The parent writes or confirms the covering evals before anyone writes or edits the skill's instructions.
   A use that takes more than one turn needs a journey in `evals/journeys.json`.
   A single-turn use needs task cases in `evals/evals.json` instead.
2. Copy `evals/` outside the skill.
   Brief the skill writer: edit the skill, but never write, change, or weaken these evals.
3. After the edit, run `diff -r <copy> <skill-dir>/evals`. It must print nothing.
   If the writer changed an eval, restore it from the copy.

When one agent does everything, keep this order. Do not change the evals to fit the skill.
When an eval is wrong, the parent fixes it, says so, and makes a new copy.
Skip this rule for an agent file, or for an edit that keeps semantics and behavior.

Offline helper tests do not replace live evals.
After approval, use [Verify helpers with pytest](references/offload.md#verify-helpers-with-pytest) for new offloads and edits to existing helpers.
Check whether the target repository's CI runs those tests. Ask for separate approval before editing CI.

## Mode: need

Measure the task cases of a skill with the skill and with no skill.
Follow `references/need.md`. It does not use the shared protocol. To draft criteria, also read `references/criteria-drafting.md`.
Ask one approval for the suite and the call budget before a live run.
Run the kind `task` alone unless the user asks for a journey kind or for routing.
Never write or change the `decision` object of `evals/need.json`.

Done means: the report shows the answer "on these cases", or says that no measurement ran.

## Mode: add

1. Confirm the name: kebab-case, ≤64 chars, directory name equals `name:`, and no collision in `skills/` or in a tree of `references/harness-layout.md § Layout`.
2. Collect from the argument, or ask for: a one-sentence purpose, ≥5 trigger phrases, anti-triggers, invocation policy, and the harness set.
   The invocation policy is model-invoked or user-only.
   Also collect whether a use takes more than one turn.
3. The parent writes the evals first (§ Evals first). Write `evals/evals.json` from `references/harness-layout.md § Evals`.
   Add one trigger case for each trigger phrase and one near-miss case for each anti-trigger.
   Draft at least three task cases from the purpose.
   Give each task case `assertions` that a grader can check in the output.
   A use of more than one turn also needs a journey in `evals/journeys.json`.
4. Write the skill from `references/harness-layout.md § Template`.
   Keep the body ≤2k tok at birth.
   Create a reference only for a block that some runs skip.
   User-only (`§ Rules` 3): set `disable-model-invocation: true` and sidecar `allow_implicit_invocation: false`.
5. Register the skill in its repo's index (`references/harness-layout.md § Registration`).
   Place a repo-local skill per `references/harness-layout.md § Repo-local skills`.
6. Run the prose check on `SKILL.md` and on each changed reference before you report the mode as done.
7. Run `improve` on the new file once. Skip Usage, because a new skill has no sessions.
8. Write a `family` on each task case. Then run the `need` steps on the task cases (`references/need.md § After add`).
   Write the record to `evals/need.json` and show the report before the deploy step.
   If the user declines the approval, continue and report that no measurement ran.
9. If the answer is `not-needed` or `harmful`, ask the user whether to deploy. Do not decide for the user.
   Then run the repo's deploy step (a sync script, `npx skills add`, or a copy) when one exists.

Done means: the file exists and the repo index names it, or every repo-local host path resolves.
`evals/evals.json` holds a case for each trigger phrase and anti-trigger, plus at least three task cases.
`evals/need.json` holds the record of the run, or the report says that no measurement ran.
A use of more than one turn has a journey. The last `evals/` check of § Evals first prints nothing.
The deploy step exits 0 when one exists and the user did not refuse it. The Invocation lens passes.
The inspector reports an empty `long_sentences` list.

## Mode: improve

1. Get a current audit of the target.
   Reuse an audit report from this conversation when its target and content id match. Name the reused report.
   An `unavailable` content id never matches.
   Otherwise run `audit` steps 1-3. When Usage is absent, state why.
2. Show the findings table before the first edit, with one recommendation per finding.
   Recommend `apply` for a `<certain>` finding of severity medium or higher that does not change protocol semantics.
   Recommend `offload` or `decline` for a Deterministic offload finding. An offload changes protocol semantics, so it needs explicit approval.
   Recommend `apply` or `decline` for every other finding. Give the reason.
   For each proposed offload, state the delivery plan and request approval for any dependency writes in step 3.
3. Ask the user one approval question that covers every surfaced finding.
   Before you apply an edit that changes protocol semantics or behavior, the parent writes or confirms its eval (§ Evals first).
   Apply the approved findings. Implement each approved offload with `references/offload.md`.
   Record the declined findings as residuals.
   A delegated run returns the findings to its parent, and the parent asks.
   A PR body or a report is not approval.
   For an approved edit to an existing helper without an offload, follow [Verify helpers with pytest](references/offload.md#verify-helpers-with-pytest).
4. Keep the target's voice and protocol semantics. Change them only for an approved item.
5. Run the prose check on the target file and on each changed reference before you report the mode as done.
6. Re-measure the body. Report before/after tokens and the residual findings.
7. Run the repo's deploy step when the target lives under a `skills/` or `agents/` tree that a sync distributes.
   Confirm the deployed copy matches the source; a vendored skill with the same name overwrites a local one (`harness-layout.md § Layout`).

Done means: the report names the reused audit or states that the audit is fresh.
The user sees every surfaced finding before the first edit. The user approves or declines each finding that the approval question covers.
The run applies every approved finding. Each behavior change follows § Evals first.
The body is ≤5k tok. The inspector reports an empty `long_sentences` list. The repo's quality gate exits 0.

## Mode: audit

1. Run shared protocol §1 Read and classify to resolve `target_kind`.
2. Run `references/analytics-ceremony.md` with that kind. If DuckDB is absent, read `references/raw-log-fallback.md` and `references/harness-coverage.md` instead. Step 1 of the fallback asks one question: install DuckDB, approve a sampled scan, or skip Usage. Never run the scan without consent.
3. Run shared protocol §2-3 with the Usage digests.
4. Emit the report below. Write nothing except the analytics cache.
5. Close with `Run /skillz improve <path> to apply.` In this conversation, `improve` reuses this report while the content id matches.

Done means: the report lists every surfaced finding with a cited line, and the below-bar count is stated.

## Mode: wedge

Follow `references/offload.md`.

1. Read the target and its `scripts/`. Score the Deterministic offload lens only.
   For an agent file, report that `wedge` changes only skills, then stop.
2. Run Find and Contract for each candidate.
   Rank candidates by how often a run repeats the work, then by target line, ascending.
   With zero candidates, report `No offload candidates` and stop.
3. Emit the brief in `references/wedge-brief.md`.
   Recommend candidates and state the delivery plan. Default to fromargs and wedge each supported CLI.
   Respect explicit constraints. Do not ask users to opt out of fromargs or packaging.
   Treat “do not bundle” as a request for an unpackaged script, not an archive.
   Ask which candidates to implement, unless the user already selected them.
   Even for preselected candidates, request approval for each required dependency write.
   Combine outstanding requests in one question. Wait for the answers before writing.
4. Follow § Evals first. Then run Implement, Deliver, and Wire for each selected candidate.
5. Run the prose check on the target `SKILL.md`. Then run the repo's quality gate.
6. Run `improve` step 7 for the target.

Done means: every candidate cites a line and has all seven contract fields.
Each selected CLI passes its contract tests through its invocation line.
The last `evals/` check of § Evals first prints nothing.
Each CLI that is not wedged states the reason.

## Report

```markdown
## skillz <mode>: <name>

- Type: agent | skill · Invocation: model | user-only · Tools: <N allowed, N disallowed> · Body: ~N tok (before → after for improve)
- Harnesses reached: <list> · Findings: N surfaced, N below the bar
- Target: <path> · Content id: <id | unavailable> · Usage: included | omitted (<reason>) · Audit: fresh | reused <content id> (improve only) · Read-only per Usage pack: host-enforced | prose-only

| # | Severity | Confidence | Lens | Issue (line) | Fix | Recommendation (apply / decline / `/skillz wedge`) | Decision (approved / declined / pending / residual; improve only) |
|---|---|---|---|---|---|---|---|

### Detail (per surfaced finding)
**What** · **Why** (the principle) · **How** (exact section) · **Reference** (a definition that does it right)

### Recommended hooks
Rules that must hold every time, from `references/hooks-catalog.md`. Omit when none.

### Below the bar
N findings were `<don't know>` or trivial (not shown).
```

## What this skill never does

- `improve` never edits before the user answers its approval question, and it never changes protocol semantics without approval.
- `add` never registers a skill whose description fails the Invocation lens.
- It never exempts itself; a finding against `skillz` is filed normally.

## Gotchas

- Over-indexing on missing `disallowedTools` when the host default already constrains the tool list.

## References

Read on demand:

- `references/harness-layout.md` — Portability or Tool scoping lens fires, or `add`.
- `references/need.md` — `need`, or `add` after its improve pass.
- `references/analytics-ceremony.md` — `audit`, `improve` without a reusable audit, or `autoimprove` case drafting from past sessions.
- `references/raw-log-fallback.md` — DuckDB is absent.
- `references/anti-patterns.md` — a finding needs the expanded failure mode.
- `references/offload.md` — `wedge` runs, or `improve` makes an approved offload or helper edit.
- `references/fromargs.md` — start a Python command or wrap a typed function.
- `references/wedge-packaging.md` — package an offloaded CLI.
- `assets/records.py`, `assets/wedge.toml` — subcommand example and packaging manifest template.
- `evals/evals.json` — pressure scenarios for offload procedure changes.
- `references/progressive-disclosure.md` — Information hierarchy fires.
- `references/description-optimization.md` — Invocation fires.
- `references/decision-frameworks.md` — Prompt quality flags rigid rules on a judgment task.
- `references/hooks-catalog.md` — a finding needs enforcement every time, or Invocation recommends a forced-evaluation hook (§1).
- `references/skill-usage.md`, `references/agent-orchestration.md`, `references/drift-regression.md` — the analytics packs; read one only without sub-agents.
- `references/canonical-schema.md` — pack input `schema`; read it for pack SQL.
- `references/query-conventions.md` — pack input `conventions`; read it when you write or run a pack.
- `references/harness-coverage.md` — pack input `coverage`; read it before cross-harness comparisons.
- `references/run-analytics.md` — watch or explain an `autoimprove` run or zero score.
- `references/calibration.md` — you tag a finding's severity and confidence.
- `references/experiments.md` — `autoimprove`, or an `audit` that needs a check id.
- `references/autoimprove-run.md` — run steps.
- `references/criteria-drafting.md` — `autoimprove` case drafting, and the criteria of `need`.
- `references/eval-formats.md` — you write or check an eval file.
- `references/experiment-harness.md` — the user selects the `claude` adapter, or checks custom commands or role files.
- `references/harness-recipes.md` — the user wants experiments on Gemini CLI, Copilot CLI, Cursor CLI, OpenCode, or Pi.
