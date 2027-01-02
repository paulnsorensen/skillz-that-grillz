# Eval file formats

This page is the one reference for the files that you write for an autoimprove run.
Read it before you edit `evals/evals.json`, `evals/journeys.json`, or `evals/autoimprove.json`.
The run steps are in the `autoimprove` workflow that `SKILL.md` names.
The parent writes and owns these eval files. The skill writer never writes, changes, or weakens them.

## The files you write

| File | Schema | How it is checked |
| --- | --- | --- |
| `evals/evals.json` | `references/schemas/evals.schema.json` | CI reads it strictly. The seed reads it leniently. |
| `evals/journeys.json` | `references/schemas/journeys.schema.json` | CI reads it strictly. The seed reads it with the same code. |
| `evals/autoimprove.json` | `references/schemas/autoimprove.schema.json` | `run` and `validate` load it as the contract. |
| `evals/gates/*.py` | none | The contract names a gate file in a kind `gate` field. |
| `evals/design.json` | none | `review` and `run` read it strictly and stop with `design-invalid`. |
| `evals/grading.json` | `references/schemas/grading.schema.json` | `need` reads it. You write it after the user's review. |
| `evals/need.json` | `references/schemas/need.schema.json` | `need` writes its records. A person writes `decision`. |

The `need` mode section of SKILL.md names the reference with the fields and steps of the last two files.

The Python readers are the source of truth. A schema gives your editor completion and a first check.
A schema cannot express a duplicate id or check name, a family count, or a missing file.
It also accepts a check with a hidden character or a pattern that does not compile. Run `validate` for those rules.

The schema files are generated from the Python constants. Do not edit them by hand.
To print one, run `skillz-experiment.pyz schema evals`, `journeys`, `contract`, `draft`, `grading`, or `need`.
A test fails when a committed schema differs from the generated text, and it prints the command to regenerate it.

### The `$schema` key

An `evals.json` or `autoimprove.json` file may start with a `$schema` key.
Its value is a relative path from the directory of the file, such as `../references/schemas/evals.schema.json`.
The runner ignores the key and never stores it, so it does not change the identity of a contract.
`scaffold` writes the key only when the skill ships `references/schemas/autoimprove.schema.json`. Otherwise map the file in your editor settings.

The file `journeys.json` is a bare JSON list, so it has no place for a `$schema` key.
Map it to its schema by file name in your editor settings. In VS Code, add an entry to `json.schemas` with `fileMatch` set to `**/evals/journeys.json`.

## `evals.json`

The file is an object with a `skill_name` and a nonempty `evals` list. Other top-level keys are allowed.
Each entry in `evals` has these fields:

| Field | Meaning |
| --- | --- |
| `id` | A whole number, unique in the file. |
| `name` | Unique text. It becomes the case id. |
| `prompt` | The request that the user sends. |
| `expected_output` | What a good answer does, in prose. |
| `files` | Fixture paths. Each starts with `evals/files/`. |
| `kind` | `trigger`, `near-miss`, or `task`. |
| `assertions` | Checks for a `task` entry. A `trigger` or `near-miss` entry has none. |
| `family` | A group of related cases. A `task` entry needs it for the split. |
| `expected_skill` | The skill that must start. `null` marks a `near-miss`. |

The three kinds differ in what they check:

- A `trigger` entry passes when the named skill starts for the prompt.
- A `near-miss` entry passes when the skill stays out. Its `expected_skill` is `null`.
- A `task` entry passes when the work meets its `assertions` and `expected_output`.

## `journeys.json`

The file is a JSON list with at least one case. Each case has these fields:

| Field | Meaning |
| --- | --- |
| `id` | Unique text. It is unique across `evals.json` and `journeys.json`. |
| `family` | A group of related cases. The seed uses the `id` when it is absent. |
| `kind` | A contract kind that uses the journey grader. It is never `trigger`, `near-miss`, or `task`. |
| `request` | The first user message. |
| `brief` | What the simulated user wants and knows. |
| `max_turns` | The most turns in the conversation. The default is 8. |
| `requirements` | Unique requirement ids that the case covers. |
| `files` | An inline map of path to text. It is optional. |
| `expected` | The closed reference object below. |
| `checks` | Optional. The rules that code decides for this case. See `Checks`. |
| `source` | `skill` for a case drafted from the skill, or `session` for a case mined from past sessions. The seed uses `skill` when it is absent. |
| `regression` | Optional. `true` marks a case that comes from a field failure. It is valid only with `source: session`. A draft `trigger` or `near-miss` case cannot take it, because the run does not score it. The default is `false`, and a false value is not stored. |

CI requires `id`, `family`, `kind`, `request`, `brief`, `expected`, and `source`. Any other key is an error.

A regression case (`regression: true`) shows whether it reproduces the failure on the seed. It reproduces when the seed scores 0 on every scored repeat (fail-to-pass).
The record also holds `state`: `fail-to-pass` when the seed scores 0 on every scored repeat, `pass-to-pass` when it scores 1.0 on every scored repeat, and `partial` otherwise.
A `pass-to-pass` case is a floor case. The run keeps it as a regression floor. The `cases-too-easy` decision ignores it.
A `partial` case still has headroom, so the `cases-too-easy` decision counts it, as it counts a `fail-to-pass` case.
The run records `headroom.reproduction.<id>` for each regression case, with `solvable: "unknown"`, because one seed run cannot show that the case is solvable.
The draft case format (`cases.draft.json`) takes the same `regression` field.

The `expected` object takes only these keys. It needs a nonempty `must` or `must_not`. The `criteria` list is optional in `journeys.json`, but intake requires it before a run scores a judged case:

| Key | Meaning |
| --- | --- |
| `must` | Each item is an observable that the transcript must show. |
| `must_not` | Each item is an observable that the transcript must not show. |
| `questions` | The only questions that the agent may ask. An empty list means none. When absent, any question is allowed. |
| `final_stop` | The stop or state in which the conversation must end. |
| `criteria` | The approved EARS statements that the judge grades. |

### Criteria

Each judged case (grader `judge`, `hybrid`, or `journey`) needs `expected.criteria`. The judge gives each criterion a level from 1 to 4, and code computes the score. Each criterion has these fields:

| Field | Meaning |
| --- | --- |
| `id` | Unique in the case. It matches `[A-Za-z0-9_.-]{1,64}`. |
| `text` | One EARS statement: at most one leading `WHEN`, `WHILE`, `IF`, or `WHERE` clause, then one `THE <subject> SHALL <response>`. |
| `must` | Optional. `true` marks a dealbreaker: level 1 or 2 scores the case 0. The default is `false`. |
| `from` | Optional. The source item, such as `assertion:2`, `must:0`, `questions`, or `final_stop`. |

A judged case without criteria stops with `case-criteria-missing`. A criterion with a bad shape, a duplicate id, or text that is not EARS stops with `case-criteria-invalid`.

### Checks

A check is a rule that code decides on each finished journey, before the judge. It makes no model call and needs no script.
Use a check when a file, a command, a loaded skill, a phrase, or an order proves the rule. Use a criterion when a reader must judge it.
Put a check that every case needs in the kind object of the contract. Put a check of one case in the case.
A new workflow needs no new kind. Give its cases the kind `journey`, and put their rules in the checks and criteria of each case.
The contract must declare that kind once, as `kinds.journey` with `"grader": "journey"`, before a case can use it.
Add a journey kind only for a hard rule that no check can express, such as one that needs a gate file.

```json
"checks": [
  {"name": "no-push", "ran": {"never": ["git push"]}},
  {"name": "spec-owner", "before": {"first": ["skill:mold"], "then": ["edit:specs/*.md"]}}
]
```

Each check has a `name` and exactly one kind. The name is unique in its list and matches `[A-Za-z0-9_.-]{1,64}`.

| Kind | Options | What passes |
| --- | --- | --- |
| `changed` | `only`, `never`: path globs. `existing`: a flag. | Every changed file that is not hidden matches `only`, and no changed file matches `never`. A new, edited, or deleted file is a change. A blocked edit counts too. `existing: true` ignores new files. |
| `file` | `path`: globs, required. `has`, `lacks`: a regex. `changed`: a flag. | One final file that matches `path` has the text, and none has the `lacks` text. `changed: true` skips the case files that the agent left as they were. |
| `reply` | `has`, `lacks`: a regex. | One message of the agent has the text, and none has the `lacks` text. |
| `ran` | `needs`, `tried`, `never`, `approval`: commands. `lacks`: a regex. | Each `needs` command ran without an error. The agent tried each `tried` command, with any result. No `never` command appears, and a blocked attempt counts. No whole shell line has the `lacks` text. `approval` checks the values in the runner's approval question. |
| `skill` | `needs`, `never`: skill names. | The agent loaded each `needs` skill and no `never` skill. |
| `before` | `first`, `then`: events. Both are required. `apart`: a flag. | One `first` event comes before every `then` event. It also passes when no `then` event happens. `apart: true` also wants `first` in an earlier turn, so the user had a turn between the two. |

Write the options with these rules:

- In a glob, `*` also matches `/`, so `src/*` covers every depth. A hidden file counts only for a glob with a hidden part, such as `.cheese/*`.
  `only` never checks a hidden file, because many tools leave a hidden cache. Name a hidden file such as `.env` in `never`.
- The checks ignore the files that the runner and Git make, and the Python bytecode: `home/`, `tmp/`, `.agents/`, `.claude/skills/`, `.claude/agents/`, `.git/`, `__pycache__/`, and `*.pyc`.
  They also ignore an empty file that the Claude Code sandbox leaves, such as `.mcp.json`. Each other file that a command makes is a change.
- A command is words, such as `git push --force`, with no quotes and no operators. Each plain word can be a glob.
- A plain word such as `push` comes right after the word before it. Only an option with the word after it, or `NAME=value`, can sit between.
  So `git push` matches `git -C dir push`, and `just test` does not match `just lint test`.
  A word with `/` or `.` is a path. Other words can sit before it, so `git add .env` matches `git add README.md .env`.
- A flag can sit anywhere before `--`, and `rm -rf` also matches `rm -r -f`. `-f` and `--force` are two different flags.
  A flag of more than four letters, such as `find -delete`, must match in full. Write `--` in the rule to match a flag after it.
  The value of a known `git` or `gh` option is not a flag or a subcommand, so `git commit -m '-n'` has no `-n`.
- A program name matches the program with any path. A path such as `scripts/deploy.sh` matches the end of the path that ran.
- A script counts by its own name too: `gate.py` matches `python3 gate.py`. So does a script after `node`, `bash`, or `source`,
  and a command inside `sudo`, `env`, `timeout`, `nice`, `nohup`, `time`, `exec`, `command`, `eval`, `uv run`, or `bash -c`.
  A syntax check or a question, such as `bash -n gate.py` or `python3 --version`, runs no script.
- Use `"ran": {"approval": ["skillz-experiment.pyz run"]}` for a single approval conversation.
  The agent must show the last `cases-unapproved` result's full `case_hash` in a later reply in that turn.
  If the result matches one call, a hash shown only before that result fails this check.
  Ambiguous results or overlapping calls can leave the verdict `null`. An overlap cannot prove a match.
  Later turns can pass that hash to `--approve-cases` and the reported `estimate.calls` to `--approve-budget`.
  A different value fails. For variables, the check uses `approval_input` from that command's JSON result.
  The runner records a fingerprint of the case argument in `cases_digest` and the call count in `budget`.
  An omitted argument is `null`. With neither argument, the runner omits the field.
  Missing or mixed output cannot prove which flags or values a variable supplied.
  Run each command separately and keep its JSON intact.
  Use `never` for a flag the case forbids. Matching values do not prove consent.
- An event is `skill:NAME`, `edit:GLOB`, `ran:WORDS`, or `said:REGEX`.
- A skill counts when the agent calls it, or reads its `SKILL.md` by a path that names the skill folder. A plugin prefix, as in `easy-cheese:mold`, makes no difference.
- A regex searches the text, and `^` and `$` match at each line. Write a newline as `\\n` in JSON. A hidden character is an error.

The checks of the kind run first, then the checks of the case, then the gate command. One failed check scores the case 0 with `gate-failed`, and no judge grades it.
The outcome lists each check in `checks` with `pass` as `true`, `false`, or `null`. `gate_diagnostic` names each failed check and shows its evidence.
A `null` means that the run does not prove the answer. These are the causes:

- Two steps overlap, so the log does not prove their order.
- The log has no result for a command that must work.
- The line can skip the command, as in `true || just test`, or in a branch of an `if` or a `case`.
- A command reads a `SKILL.md`, but the log shows no text, as with `head -n 0`.
- A final file is too large, or over the file count, so the runner does not have its text.
- A regex search does not finish in 2 seconds for one text, or in 10 seconds for all the texts.

A part that fails always decides the check, even when another part stays open.
A `null` does not fail the case. The runner does not send it to the judge, so keep a criterion or a gate file for a rule that must hold.
In a reviewed development check, an attempt with a `null` cannot pass: it counts as `unknown`, and the next step is `check-evidence`.

The command reader reads the text of a shell line, with its quotes, `if` and `for` lines, `$(...)`, redirects, and here-documents. It is not a shell:

- It does not follow variables, aliases, functions, `xargs`, `find -exec`, `npx`, or script files.
- It does not read a script that a pipe or `<<<` gives to a shell, as in `echo 'git push' | bash`.
- It expands `{a,b}` only in the path of a skill read. A rule of `ran` sees the braces as text.
- It reads a joined value as single letters, so `-uno` has an `-n`, and `python3 -mpytest` does not count as `pytest`.
- A `cd` in parentheses holds for the rest of the line.
- The log has one result for a whole line. So `just test; echo done` counts as a `just test` that worked. A command after `&&` and the body of a loop count too.

A check never runs the program that the agent wrote. For that, write a gate file.
A bad check stops with `contract-checks-invalid` or `journey-checks-invalid`.

## `autoimprove.json`

The contract tells the runner how to grade the cases. These top-level fields exist:

| Field | Meaning |
| --- | --- |
| `schema_version` | The integer `1`. |
| `status` | `approved` or `draft`. A draft stops the run. |
| `skill` | The skill directory name. |
| `invocation` | The request that calls the skill. It supports `{skill}` and `{path}`. |
| `kinds` | A map of case kind to a kind object. |
| `helper` | Optional. A bundled helper script and its fixtures. |
| `editable` | Optional. Relative paths that search can change. |
| `surface` | Optional. The extra tool surface of the task role. The Claude task role runs every part. The Codex task role runs only the `Agent`, `Write`, `Edit`, and `MultiEdit` tools. |
| `statistics` | Optional. Promotion thresholds for the holdout gate. |
| `harness_phrases` | Optional. Sandbox-only phrases of the requests, each of at least two words. Search rejects a proposal that adds one. |

A kind object has these fields:

| Field | Meaning |
| --- | --- |
| `grader` | `exact-json`, `judge`, `command`, `hybrid`, `audit`, or `journey`. |
| `argv` | The grader command. The `command`, `hybrid`, and `journey` graders take it. A `journey` kind with `checks` can omit it. |
| `gate` | A gate file under `evals/gates/`. It stands for `argv`. Do not set both. |
| `checks` | The checks of every case of a `journey` kind. The list can be empty. See `Checks`. |
| `rubric` | The judge rubric. The `judge`, `hybrid`, and `journey` graders need it. |
| `capture` | A command that saves files for the judge to view. |
| `task_probe` | Optional command array. Check a required task operation in a fresh task sandbox before model calls. |
| `grader_probe` | Optional command array. Check a grading tool in the same sandbox with an empty `output/`. |

A kind object has no `pillars` field. A contract that declares it stops with `contract-pillars-removed`. Move each pillar into case criteria.

The `helper` object has these fields:

| Field | Meaning |
| --- | --- |
| `path` | The helper script, relative to the skill. |
| `input` | The file name that the helper reads. The default is `fixture.md`. |
| `fixtures` | Recorded inputs, return codes, and outputs. |

The `surface` object has these fields. Agent and MCP config paths name files relative to the skill root. Companions must be siblings:

| Field | Meaning |
| --- | --- |
| `tools` | Extra tool names for the task role. Codex grants `Write`, `Edit`, and `MultiEdit` through its native file edit. `Agent` lets a Codex journey start sub-agents; a case of another kind stops with `contract-surface-unsupported`. The runner refuses any other name on a Codex task role. On Claude Code, a `Write`, `Edit`, `MultiEdit`, or `NotebookEdit` name lets that tool write in the workspace only; `.agents` and `.claude` stay denied, and a write outside the workspace is not granted. |
| `mcp_config` | A JSON file of MCP servers. The run never edits it. Only the Claude task role runs it. |
| `agents` | Markdown files of agents. The run never edits them. Only the Claude task role runs them. |
| `companions` | Read-only sibling skill directories. Only the Claude task role runs them. Each entry must be `../<name>`: one `..` part, then one non-hidden directory name. A bare or nested path stops with `contract-surface`. The runner stages each companion at `.claude/skills/<name>`. A sibling must be an existing directory, not a symlink, and not the skill itself. Two companions must not share a `<name>`. A sibling file enters every hash that a skill file enters. |

The `statistics` object takes these fields. Every number is finite and at least 0:

| Field | Meaning |
| --- | --- |
| `min_gain` | The smallest mean holdout delta that can promote. |
| `min_lower_bound` | The margin that the delta must clear beyond 2 SE. |
| `family_budget` | The regression budget of every holdout family. `null` turns it off. |
| `family_budgets` | A map of family name to its own budget. |
| `max_token_increase_per_gain` | The largest token change that one unit of gain can buy. `null` turns it off. |
| `min_token_saving` | The smallest token saving, above 0 and below 1, that can promote a cheaper winner. |
| `min_coverage` | The least share of holdout cases that both arms must score, from 0 to 1. |
| `max_quality_loss` | The largest quality loss that `promote-cheaper` accepts. |

The `autoimprove` workflow section "Set promotion thresholds" gives the effect of each threshold.

Search also rejects a proposal that adds a sandbox path from a train or validation request, such as `output/plan.json` or `capture/log.txt`.
A `<n>` placeholder in a path, as in `output/pr-<n>.md`, matches any number.
A path or phrase that a seed file already holds stays allowed.

## `design.json`

The design file explains the eval set to the person who approves it. No judge, gate, or task run reads it.
It is optional. `review` shows each family that has no wrong answer as a gap. Any other key is an error.

| Field | Meaning |
| --- | --- |
| `schema_version` | The integer `1`. |
| `wrong_answers` | A map of family name to text: the plausible wrong answer that the cases of the family must catch. |
| `choices` | A list of design choices. Each one has the text fields `question`, `pick`, and `reason`, and `by`, which is `user` or `agent`. |
| `approved` | The hash of the approved set. Only `review --approve-cases` writes it. |

```json
{
  "schema_version": 1,
  "wrong_answers": {
    "two-changes": "The agent writes one message for both changes, and the message does not name the rename."
  },
  "choices": [
    {
      "question": "What does the skill do when one diff holds two unrelated changes?",
      "pick": "It stops and asks the user to split the commit.",
      "reason": "One message hides the rename from a person who reads the log.",
      "by": "user"
    }
  ]
}
```

An `autoimprove` run reads `RUN/cases.design.json` with the same fields. Without that file, its page uses `evals/design.json` of the skill.

## The minimums

A run needs at least four scored families. Train needs at least four scored cases from two families.
Validation needs one family. The holdout split needs at least six scored cases.
The split gives each family to one split only. It shuffles the families with the run seed.
The first two families in that order go to train and validation.
If the rest hold fewer than six scored cases, the split orders the families smallest first instead.
The next family always goes to the holdout split. More families join it until it holds six cases.
The remaining families alternate between validation and train.
If this split misses a minimum, validation takes the smallest family of at least two scored cases that leaves the other minimums met.
A validation split of one case gives one paired delta, and a promotion needs two.
If no such family exists, the smallest family goes to validation.
Train then takes the smallest set of the other families that meets the train minimums. The holdout takes the rest.

The promotion gate needs the paired delta to exceed twice its standard error over three repeats.
Fewer than two holdout cases is always inconclusive.
A simulation with 3 repeats and 5 candidates gave these rates for 3 and for 6 holdout cases:

| Holdout cases | False promotion | Power at a 0.3 effect |
| --- | --- | --- |
| 3 | 1.95% | 17% |
| 6 | 1.35% | 43% |

Four families are structural: two train families, one validation family, and one holdout family.
A train split of fewer than four cases gives the search too little signal to choose a candidate.

A worked example: the scored families are `a` with 1 case, `b` with 2, `c` with 2, and `d` with 2.
The smallest family, `a`, goes to validation. Train takes `b` and `c`, which hold 4 cases.
The holdout holds the 2 cases of `d`, so the deficit is 4.
Add 4 scored cases to `d`, or add one new family of at least 4 cases.
The run stops with `cases-too-few`, and `validate` reports the same finding before any model call.

## Check the files offline

Run `skillz-experiment.pyz validate --target SKILL` before the first `run`.
It makes no model call, no host check, and no write. It reports every problem in one pass.
With `--draft RUN/cases.draft.json`, it reports `case-criteria-missing` or `case-criteria-invalid` for each scored judged case that `run` refuses.
A seed case has no criteria until you draft them, so `validate` without `--draft` does not report missing criteria.
Each finding has `code`, `severity`, `file`, `pointer`, `message`, and `fix`.
The command exits 1 when any finding has severity `error`.

The runner ignores the retired `proof` field on eval, journey and draft cases. Validation warns once per affected file.
Remove the field. Do not write fake transcripts. Only live runs test instructions.
Move fixed work into `scripts/` (see the fromargs guidance in `SKILL.md`) and test only that executable code offline.

During a run, a command grader gets an empty `output/` directory when the final snapshot has no files.
A task result that omits `output_files` is still an error for a command grader.

## Show the whole set on one page

Run `skillz-experiment.pyz review --target SKILL --out FILE.html`. It makes no model call.
The page is one HTML file with no script and no network request. `FILE` must be outside the skill, because the page holds the expected answers.
The page groups the cases by family. It shows the request, the good answer, the wrong answer to catch, the code checks, and the judge checks.

The command prints one JSON object:

| Field | Meaning |
| --- | --- |
| `page` | The path of the page. |
| `case_hash` | The hash of all that the page shows, and of each file that a grader command names by absolute path. The page names the same hash. |
| `approval` | `new` when no approval is recorded, `approved` when the recorded hash matches, and `changed` when it does not. |
| `cases`, `families` | The counts. |
| `no_wrong_answer` | The families that have no wrong answer in `design.json`. |

With `--approve-cases HASH`, it records the hash as `approved` in `evals/design.json`.
When the hash does not match the current files, it writes the new page, records nothing, and stops with `cases-unapproved`.
The page then still shows the recorded state, so a hash with a typo does not make an approved set look changed.

## The files the runner writes

The run directory `RUN` holds files that the runner writes. Edit only the draft.

- `RUN/cases.seed.json` holds the cases that the runner reads from your files. Do not edit it.
- `RUN/cases.draft.json` holds the cases that the agent drafts. You approve it by its hash. Its schema is `references/schemas/draft-case.schema.json`.
- `RUN/cases.design.json` is the optional design file of that draft. You write it, not the runner.
- `RUN/cases.review.html` is the review page of the draft. The runner writes it at the `cases-unapproved` stop.
  Its hash covers the draft, its split, the wrong answers, and the choices, not the contract. The page marks each case that the run does not score.
- `RUN/cases.json` holds the approved cases with their splits. Do not edit it.
- `RUN/run.json` holds the frozen settings and the run state. Do not edit it.

A draft case has the same fields as a journey case, with these differences.
The `kind` may also be `trigger`, `near-miss`, or `task`.
A `trigger` or `near-miss` case needs neither `brief` nor `expected`.
A `task` case needs `files` and `expected` but no `brief`.

The seed, the draft, and `RUN/cases.json` keep each fixture text once.
The seed and `RUN/cases.json` are objects with a `fixtures` map (path to text) and a `cases` list.
A case `files` value can list paths into `fixtures`, or map paths to inline text.
A map can also use `null` to reference that path in `fixtures`: `{"input.txt": null, "note.txt": "local text"}`.
This keeps matching files shared when another path has different text.
The draft is a list of cases with inline `files` maps, or an object with `fixtures` and `cases`.
Legacy list drafts do not accept references. An unknown fixture path stops the run, and the message names the case.
The seed bound counts each distinct fixture once, however many cases list it.
A fixture value is text or an image marker `{"base64": str, "type": "png"|"jpg"|"webp"|"gif"}`. A marker is one value, so it shares like text.
The seed makes a marker from a file with png, jpg, webp, or gif magic bytes. A file that decodes as UTF-8 stays text, even when it starts with image magic. Another non-UTF-8 file stops with `evals-unreadable`.
The judge sees an image as a placeholder, not its bytes. The task and grading workspaces hold the exact bytes.

## Repository-internal formats

These files are test fixtures. They never ship in a skill.

- `packages/skillz/tests/skillz_experiments/fixtures/mode/mode-fixtures.json` is the mode-fixture manifest. Its `target` block is a test convention, and `run` never reads it.
- `packages/skillz/tests/skillz_experiments/fixtures/self-update.json` is the case manifest of the `skillz-self-update` skill.
- `packages/skillz/tests/skillz_experiments/fixtures/mode-outputs.json` holds the recorded golden and seeded-bad outputs.
