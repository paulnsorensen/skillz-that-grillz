# Autoimprove: one run, one export

Use this workflow for `/skillz autoimprove`.
`experiment` is an alias for `autoimprove`. Both route to this reference.
The `skillz-experiment` executable keeps its name.
The `optimize` and `tighten` aliases still mean `improve`.
The runner measures a skill and never applies a patch.
A skill needs no contract and no case manifest.
Use Linux and Python 3.11 or later. macOS is untested: a real Mac test is still open.
The installed skill includes the runner, GEPA 0.1.4, and its CLI dependencies.
It needs no source checkout or runtime package installation.

## Concepts

- **Run**: one resumable `run` directory that holds the cases, one search, and one holdout gate.
  The baseline scores the seed twice on every train and validation case. Both attempts count for warnings, regression state, and the family means used to check for room to improve.
  Quality search stops with `cases-too-easy` if any train or validation family averages 0.9 or more after excluding protected regression cases.
  It stops with `cases-gain-unreachable` if the two seed validation repeats show that no candidate can promote.
  An ordinary search defaults to `quality-then-tokens` when `min_token_saving` is set or the default token phase qualifies. Otherwise it uses `quality`.
  A reviewed search defaults to `quality` and requires separate quality and token passes.
  Both `tokens` and `quality-then-tokens` skip the saturation stop. Neither skips the check for unscorable cases.
  The search scores each candidate twice on each validation case, and GEPA gets the mean of the scored repeats.
  A failed repeat still counts as run. A case with no scored repeat has no score.
  The implicit token phase requires every validation repeat on both arms to score before it can select a cheaper tie.
  `run.json` records `validation_policy: {"repeats": 2}`. A resume with another policy, or none, stops with `validation-policy-differs`.
  `search.stop_trigger` names the limit that ended the search: `metric-count`, `call-share`, `stall`, `idle`, `search-deadline`, `deadline`, or `call-cap`.
  `idle` means that the search added no new evaluation for several iterations, for example because each reflection call timed out.
  Only under the implicit token policy, `perfect-validated-winner` ends search when a non-seed winner scored 1 on every planned validation repeat. The gate reserve stays intact.
- **Case draft**: the file `RUN/cases.draft.json` that you write from the skill, and from past sessions when analytics exists.
- **Split**: the train, validation, or holdout group of a case. Code assigns it from a recorded seed.
- **Approval**: the user's answer to one question. The runner binds each answer to a hash or to a call count.
- **Budget**: the estimated calls and seconds. After approval, a run uses at most 200 calls and 7200 seconds. `--approve-budget N` raises that cap to N calls when N is above 200 and at most 1000. The seconds scale at the same rate and stay within 28800. The search never spends the reserve, and the finished run records it as `budget.unspent`.
  The search stops early enough to leave the holdout gate its estimated calls and time.
  Search reuses one baseline score per train case and both scores per validation case. It does not call the model again for these scores.
- **Gate verdict**: `promote`, `promote-cheaper`, `inconclusive`, or `reject`. It compares baseline and winner on the holdout cases.
- **Export**: the write-only step that saves the winner as a private patch and a redacted report.

The optional custom contract is outside these seven concepts. A first run does not need it.

Never ask about keys, tokens, or manifests. The question under `No contract` is separate. Ask it only when the user requests a contract.

## Questions

Ask the user at most these three questions, in this order.
The design choices of the cases come before them and do not count. Ask them as the eval design reference that `SKILL.md` lists says.

1. Harness and model: ask which harness and model to use. Skip this when the user already named both.
2. Baseline approval: give the path of the review `page`, the full `case_hash`, and the `estimate` in calls and seconds from `cases-unapproved`.
   Ask the user to approve the whole set and the baseline calls together.
   This applies even when the valid draft is committed in Git, reused unchanged, and the contract is approved.
   Pass the full case hash and call cap only after explicit approval.
3. Search budget approval: ask only when the user requests a search. Show the search `estimate` from `budget-unapproved`.
   Show any `reflection_warning` or `reflection_time_warning`. Include `estimate.reflection.seconds` when present.
   Reflection calls run one at a time. Do not add that time to `estimate.seconds`, which already includes an allowance for reflection.

At either baseline approval stop, `trial_plan` shows the selected cases by ID, grading rules, roles, skill snapshot,
repeats and private record path. Read it with `estimate` for the limits. The plan in `run.json` describes the initial baseline,
not a later search. A reviewed baseline marks the deferred holdout as not scored. Switching to a full baseline or changing
the repeat count for named cases needs a new case approval.
A case approval covers the cases and grading contract, not the model or skill files.
Use `--reviewed-plan` to check external grader files too. Review a changed plan before spending.

## Procedure

Follow the run steps listed in `SKILL.md`. This section gives the options and stops.
Put `--out` outside the target skill directory. Use `mktemp -d` to keep it private.
A model call needs `--live`. Add it only after the user approves the cases and baseline budget.
`--harness` accepts `claude`, `codex`, or `command`. It has no default: without it and without `--harness-config`, a new run stops with `harness-required`. If you omit the original role file or inline command when you resume work, the run stops with `harness-changed`. You can read a finished report without either. The built-in harnesses launch only headless `claude -p` or `codex exec`.
To run your own command, pass `--harness-config PATH` or `--harness command --command EXECUTABLE --command ARG ...`. Write an argument that starts with `-` as `--command=VALUE`.
`--harness-config` cannot combine with `--harness` or `--command`; `--command` needs `--harness command`, and `--harness command` needs `--command`. Each misuse stops with the code `usage` before any work.
`--judge-model MODEL` sets the model of the judge calls on the same harness. Task and reflection calls use `--model`.
Without the flag, the judge uses `--model`. Prefer a judge from another model family or tier that the same harness can run.
The first run records the flag. A resume that omits it keeps the recorded judge model.
The judge role also plays the simulator of a journey case, so the flag moves that simulation to the judge model too.
`--judge-model` cannot combine with `--harness-config` or `--harness command`; set the judge model in the role file or the command.
The `doctor` host checks skip a command role. The runner sends its sandbox probe before any task call.
The `claude` harness reuses the Claude login. The `codex` harness reuses the ChatGPT login and needs Codex CLI 0.154.0 or newer.
The runner records the observed `codex --version` string as `codex_version` in `run.json`.
A version below the minimum, or output that the runner cannot parse, stops with `codex-version-unsupported` before any model call.
A resume on a different Codex version stops with `environment-differs` before any model call; restore the recorded version or start a new run.
The `codex` harness retries a call that fails as `rate-limited`, at most 3 times, with a 2, 4, then 8 second backoff.
`codex exec` reports no structured retry-after, only prose in its error and `turn.failed` messages.
A retry waits at least as long as a wait that this prose names: a duration (`30 seconds`, `1h30m`, `2 days`), a timestamp, or a `Retry-After` number of seconds.
A reset hint that the runner cannot read counts as longer than the remaining time, so the call fails as `rate-limited` with no retry.
A retry runs only within the remaining time.
A retry does not spend the approved call budget. The run record and the `summary` count it in `retries`.
The replay reserve and the holdout reserve count calls only. Rate-limit backoff spends time from the replay window, and the run deadline still caps time.
Each rate limit halves the concurrent model calls for the rest of the run, to a minimum of 1.
The private failure evidence file keeps a redacted stderr excerpt (at most 1 KiB), the error event messages, and any `retry_after_seconds`.
The last `turn.failed` message always classifies the failure and stays in the evidence, however many error events come before it.
A ChatGPT-plan usage limit ("You've hit your usage limit") fails as `usage-limited`. The runner does not retry it and does not halve the concurrent calls.
It is an unscored `evaluation-failed` outcome that counts toward `search-faulted` and `holdout-faulted`. The runner does not read its "try again at" time as a wait.
Each model call (every harness) has a per-call timeout of 4 times the slow-call rate, capped by the remaining search time.
The timeout also adds 1 second per 200 prompt characters, before the cap.
A reflection prompt holds every editable file, so a large editable set gets a longer reflection timeout.
The exception is a Claude journey turn. It still runs under the remaining search time only.
The slow-call rate is 60 seconds plus the sandbox seconds of one evaluation in the run plan.
The holdout gate reserve also charges 60 seconds for each gate call. The plan estimate charges 30 seconds for each call.
In 22 live runs, one of them a journey run, the effective time for each call was 5.5 to 21.7 seconds.
The clock starts after the call gets a call slot. A wait for a slot that reaches the search deadline is a budget stop, not a timeout.
Each retry attempt gets the same limit.
A task or judge call that exceeds it ends as an `evaluation-failed` outcome with `reason: timeout`.
A reflection call that exceeds it records a reflection outcome with `status: timeout`, and the proposal ends with no candidate and no second reflection call.
Each reflection outcome that made a call (answered, `timeout`, or `failed`) records `prompt_chars`, the characters of its prompt.
A reflection outcome with a status is no stall observation. When such outcomes leave the search with no new evaluation, it stops with `stop_trigger: idle`, not `stall`.
When every feedback record is unscored, the run skips the reflection (`status: skipped`, `reason: no-scored-feedback`) and the proposal ends with no candidate.
Each answered reflection call writes `RUN/reflections/<k>.json` (mode 0600) for audit: the redacted prompt and the redacted answer as JSON text.
`k` is the count of reflection outcomes in the run, so a timed-out, failed, or skipped call leaves a gap, and a resume continues the count.
A record holds at most 64 KiB. A cut text ends with `[truncated]`. The export leaves the records out.
A record that already exists stops the run with `reflection-record-exists`. A write error stops it with `reflection-record-failed`.
A call that the search deadline stops is a budget stop, not a timeout.
The run record and the `summary` hold `calls_by_role` (counts that sum to `calls`) and `seconds_by_role` (wall seconds of `task`, `reflection`, `judge`, and `failed` calls).
A record from before the roles exists puts its earlier calls under `unattributed`.
For a built-in Codex or Claude CLI linked to mise in its shims directory, the runner asks `mise which` from your home directory before isolation.
It uses the installed executable for checks and runs. It does not install tools or select a project version.
The harness configuration, the mise executable and the CLI it selects must all stay outside the skill under test.
For a project-only version or another multicall shim, put the real CLI directory first on `PATH`.
The `doctor` runs `claude --version` with the environment of the run, as `_executable_environment` builds it. The `claude` row fails when the executable is not on `PATH`. It also fails when `--version` exits nonzero or does not finish.
A skill inventory call that exits nonzero with no control response stops the run with `host-not-ready`. This applies to every inventory call. Any other inventory failure, such as a response with no valid command list, stops with `preflight-leak`.
The sandbox preflight probes the loopback addresses `127.0.0.1` and `localhost`. It also probes a direct name lookup and a non-loopback TCP address. The probe version is `NETWORK_PROBE` `loopback-dns-nonloopback-v3`. Domain and proxy policy beyond these probes stays unverified. Do not treat the preflight as proof of full network isolation.
Do not create or request provider credentials. The runner needs no API key.
A fresh run first runs the free host checks of `doctor`. They make no model call.
A failed check stops the run with `host-not-ready` before the case draft. The stop lists every check and its fix.
When roles use more than one built-in harness, `checks` stays one flat list. Each check name carries the harness as a prefix, such as `codex:credential`.
A `claude` role with its own `command` gets the host checks on that executable.
The `credential` check names the kind: `subscription login`, `api key`, `unverified (macOS Keychain)`, or `missing`.
Run `python3 "$SKILLZ/scripts/skillz-experiment.pyz" doctor --harness NAME` (`claude` or `codex`) to see the checks without a run.
Claude Code's own sandbox confines Bash commands.
`--edit prose+cli` is the default. It also changes the helper scripts and the own wedge sources of the skill, in the same single search.
A skill with no editable helper script, no own wedge source, and no usable `@new-cli` falls back to `--edit prose`.
The fallback also applies when the `@new-cli` site layer fails or lacks cyclopts. The runner writes one note on stderr with the reason, and the run does not stop.
The fallback also applies when the `prose+cli` editable text exceeds 200000 characters, because each reflection call reads and returns all of it.
An explicit `--edit` never falls back. When the planned editable text exceeds 200000 characters, the `budget-unapproved` stop holds `reflection_warning`, and the runner writes it on stderr.
When the runner cannot plan the prose set, for example because the contract `editable` list names a script, the run keeps `prose+cli`, and `reflection_warning` gives no `--edit prose` advice.
The estimate holds `reflection` with `calls`, `editable_chars`, and `seconds`.
Each reflection call reads and returns the editable text. Each call takes 30 seconds plus 1 second per 200 characters, and the calls run one at a time.
When that time takes the run past its seconds cap, the stop holds `reflection_time_warning`.
The runner also writes it on stderr, on an approved run too. The search can then stop at the deadline before it spends its calls.
The warning does not change the calls, the seconds, or the search size. When `reflection_warning` also fires, only that warning gives the advice.
The `reflection` block describes the seed of the budget question. A later prose fallback after the `@new-cli` site layer settles does not change it.
A resume without `--edit` keeps the mode of the first run.
`--edit prose` changes only Markdown files.
A `prose+cli` edit can change the command-line interface of a script. Every caller and every `SKILL.md` or reference mention must change to match.
`--repeats` sets the repeats for each holdout case. The default is 3.
`--kind KIND` picks a scored kind. Repeat it for more kinds. Each kind must be declared and not graded by `audit`.
Without `--kind`, the kind that drives the split is `task` when the contract declares it. Otherwise it is all journey kinds, or the single kind.
Without `--kind`, a default run also evaluates the other journey kinds. Journey cases take a seeded split and do not size the task holdout.
With `--kind`, a drafted case of an unselected kind shows as `not scored` in the question and stays out of `cases.json` `cases`.
The first run freezes the choice, and a resume ignores `--kind`.
A default `run` on `skills/skillz` evaluates the checked-in journeys beside the tasks. Pass `--kind task` for tasks or `--kind journey` for all 25 journeys. The 21 autoimprove cases, two improve cases and two need cases share a rubric. Each case has its own checks.
The contract helper applies to task cases only. A journey case gets no helper instruction and needs no helper credit.
Run journeys from a copy of the skill with `--edit prose`. A frozen helper stops only `--edit prose+cli`.
`--edit prose` reads only the target names from the skill's own `wedge.toml`. The copy needs no parent `wedge.toml` and no source path, but each `scripts/<name>.pyz` must exist.
`--seed` sets the split seed. Keep the default unless the user asks.
`--effort LEVEL` sets the reasoning effort of every model call: `low`, `medium`, `high`, `xhigh`, or `max`. Claude Code gets `--effort LEVEL`. Codex gets `-c model_reasoning_effort="LEVEL"`.
Codex also takes `ultra` and `persistent` on a model that lists them. Without `--effort`, Codex uses the default effort of the model, because the runner ignores the user configuration.
`--sandbox-read PATH` mounts one absolute host path read-only in the runner's OS sandbox. Repeat it for more paths.
Use it for a browser install, for example `/opt/pw-browsers`.
A root must exist, and it must not be a symlink. Give the resolved path.
A root must not equal or hold the home directory.
A root must not equal, hold, or sit inside the Claude config directory, the temporary directory, or `--out`.
A root must not equal, hold, or sit inside a runtime path or a credential path.
The runtime paths are `/proc`, `/sys`, `/dev`, `/run`, `/var/run`, `/tmp`, `/var/tmp`, `/var/snap`, `/var/lib`, and `$XDG_RUNTIME_DIR`.
The credential paths are `~/.ssh`, `~/.gnupg`, `~/.aws`, `~/.config`, `~/.docker`, `~/.kube`, `~/.netrc`, `~/.claude.json`, the shell rc and history files, `~/.git-credentials`, `~/.npmrc`, `~/.pypirc`, `~/.password-store`, `~/.local/share/keyrings`, and the Claude login file.
A root must not hold a socket entry. A tree of more than 100000 entries is too large to check, so the runner refuses it.
Home caches such as `~/.cache/ms-playwright` stay allowed.
`--sandbox-seconds N` sets the time limit of one OS sandbox command, from 1 to 600. The default is 20.
The Codex and command harnesses use a fixed limit of 20 seconds for helper fixtures and graders. The command harness kills the wrapper process group at that limit, and the wrapper request does not change. Its preflight isolation probe has a limit of 300 seconds, and a probe timeout fails preflight.
A helper fixture that reaches the limit is a sandbox timeout. The contract check then runs once more at once. A second timeout rejects a search candidate for the rest of the run with `rejection_kind: "timeout"`. For the seed check, a holdout gate arm, or the replay, a second timeout stops the run, and a resume retries the check. A helper that exits 124 by itself is an ordinary fixture failure.
A first timeout that the retry absorbs writes no outcome. The run record and the `summary` count these absorbed timeouts in `check_retries`, which is 0 when there are none. A resume keeps the count and adds to it. A retry that ends in a second timeout does not count, because its rejection or stop is already on record.
A command or capture grader that reaches the limit scores as exit code 124. On the Codex and command harnesses, a grader must therefore finish within 20 seconds.
Once any scored case uses a command or hybrid grader, this time applies to every evaluation.
Parallel calls share it. The estimate and the holdout gate reserve include it.
The search shrinks so that the estimate fits the time cap. A value that is too large stops with `budget-unapproved`.
For a built-in harness selected with `--harness`, the approval stops echo the options as `harness_options`.
For a role file, each role's fingerprint covers its options. The run record also shows the role's effort if set.
The adapter capability table of the harness reference shows which adapter takes `--effort` and which takes the two sandbox options. The first run records them.
`--min-gain N` and `--min-lower-bound N` set the floors of the gate. `--family-budget N` sets the regression budget of every family. `--max-token-increase-per-gain N`, `--min-token-saving N`, and `--max-quality-loss N` set the token rule. Each value must be at least 0. `--min-token-saving` must also be above 0 and below 1, and it needs `--max-quality-loss`. `--min-coverage N` sets the least share of planned holdout cases that must be scored, from 0 to 1. "Set promotion thresholds" describes them.
When the run directory already holds a run, the same command resumes it. A resume needs no `--edit`, `--repeats`, `--seed`, effort, sandbox option, or threshold flag.
A value that you pass on a resume must match the first run. The target skill directory must also match.

`plan --multi-pass` checks the draft offline and gives separate estimates for development and search.
A successful review gives `preview.review_hash`. If the runner cannot verify a command grader, the plan reports a `review-changed` finding in its JSON on stdout.
It gives no review hash. Resolve the change and repeat the plan before asking for approval.
On a new run, `--reviewed-plan HASH` takes the review hash, not the case hash. The baseline scores training and validation cases twice and defers holdout.
It writes the two scores of each training and validation case to `RUN/development.json`. On a resume, any review hash you pass must match the recorded hash.
`--record-evidence` saves the judge input of each eligible training and validation journey in a private `RUN/observation-*.json` file.
It records the seed trials of a baseline and of a named-case check (`run --case ID`). The input includes the redacted, bounded tool trace that the judge sees.
It records only the trials that run after you add it. A resume cannot recover the input of a trial that already has a score.
A search trial or a holdout trial gets no file. A case that is not a journey gets no file.
An attempt gets no file when its gate fails, its kind declares `capture`, or one of its checks is open.
A file holds only the grades when the input is longer than 65,536 characters, or contains a URL or a credential-like word.
A baseline lists the file keys of each case in `observations` in `RUN/development.json`. A named-case check writes no `development.json`.
There, read `case_id` and `repeat` in each file, or `observation` in each `outcomes` row of `RUN/run.json`.
Ask permission before adding it to the baseline command or the named-case command. The input can include the user conversation, case files and instructions.
Do not upload it or include it in an issue. No command reads these files.
`--search --objective journey-progress` uses required levels on training journeys to break score ties. It does not change validation or the final gate.
`--search --nominate-on ID` can nominate a repair of one required journey criterion for confirmation.
It requires full validation and the `quality` or `journey-progress` objective.

Each `run` stop in the next table prints one JSON object on stdout and a coded error on stderr.
Warning lines (`skillz-experiment: warning: ...`) and notes can come before the coded error. The coded error is the last non-empty stderr line.
Each object holds `stop` (the code) and `message`. The table lists the other fields.
Map each coded stop to its next step:

| Code | Data on stdout | Next step |
|---|---|---|
| `host-not-ready` | `ok`, `harness`, `checks` (each with `check`, `status`, `detail`, and `fix` on a failure) | Show the user each failed check and its fix. Run again after the fix. No model call ran. |
| `cases-missing` | `draft` (path), `facts` (skill name, description, files), `seed_file` (the path of `RUN/cases.seed.json`) and `seed_summary` (`cases`, `journeys` (the journey case count), and the case count of each kind and each family; a task case with no family is in no family count; both only when `evals/evals.json` or `evals/journeys.json` exists), `doctor` (the host checks) | Write the case draft. Start from the `seed_file` when it is present. Then run again. |
| `cases-unapproved` | `question`, `page` (the path of `RUN/cases.review.html`), `case_hash`, `trial_plan`, `estimate`, `seed`, `statistics` | Give the user the page, the hash, and the baseline estimate together. Use the baseline approval rules under Questions. After approval, pass `--approve-cases HASH` and `--approve-budget CALLS` with `--live`. Keep the review and threshold options for this baseline. |
| `budget-unapproved` | `estimate` (calls, seconds, search calls, repeats, holdout cases, holdout retry calls, `replay_calls`, `headroom` with `calls` and `outcomes`; `journey` with `calls`, `seconds`, `ceiling_calls`, `ceiling_seconds` when a case is a journey; `reflection` with `calls`, `editable_chars`, and `seconds`; for a search, `expected_candidates` and the gate `reserve`), `statistics`, `objective` and `objective_warning` (only for the token objective with the prose edit mode; the `search-underpowered` stop carries it too) for a search, `search_warnings` (only when a search is weak: the editable share or the saturated families under the token objective, or fewer than 30 train and validation cases; the `search-underpowered` stop carries it too), `reflection_warning` (only when the editable text exceeds 200000 characters), `reflection_time_warning` (only when the reflection time takes the run past its seconds cap), `repeats_table` (only without `--repeats`: one row each for repeats 1, 2, and 3, with `fits`, and either the plan's calls and seconds or the stop text), `smallest_approval` (only when the plan does not fit the cap: the smallest `--approve-budget` up to 1000 that fits; `estimate` then shows the plan at that number) | If only the case hash was approved, show the baseline estimate again and wait for budget approval. For search, ask for separate budget approval. Pass the approved `--approve-budget CALLS` on the next call. |
| `cases-unscorable` | `next`, and `cases` (each case id, its split, its family, and the cause of the setup fault) | Report each case and its cause. Fix the setup (the gate, the activation, or the capture) in a new run directory. No search call ran. A resume of this run returns the same stop. |
| `cases-too-easy` | `suite` (`mixed` or `all-saturated`), `family_groups` (`passing` and `failing` family names by train and validation split), `next`, and the saved `baseline` | Report the baseline and both groups. For a mixed suite, advise moving the passing families into their own regression suite. Do not call `export`. Do not ask a new question. When the user asks to optimize, draft harder cases in a new run directory. Then apply the baseline approval rules under Questions. No search call ran. A resume of this run returns the same stop. |
| `cases-gain-unreachable` | `next`, `attainable` (`state`, `max_gain`, `se_floor`, `required`, `cases`, `repeats`, `families` with each split, seed mean and remaining gain, `assumptions`) | Report each validation family with its seed mean and remaining gain, the best possible gain, twice the noise floor, and the assumptions. Do not call `export`. Do not choose a replacement seed from reserved (holdout) failures. When the user asks to optimize, add or harden validation cases in a new run directory. Then ask for combined case and baseline budget approval. No search call ran. A resume returns the same stop. The token objective and `--nominate-on` skip the stop. The run records no `attainable` entry when `min_token_saving` is set, when the baseline verdict is not `ok`, when there are fewer than 2 validation cases, or when a validation case does not have 2 scored seed repeats. |
| `search-underpowered` | `expected_candidates`, `minimum_candidates` (6), `smallest_approval` (the smallest `--approve-budget` up to 1000 whose plan buys 6 candidates, or `null`), `estimate`, `next`, `statistics`, `objective`, `objective_warning` (only for the token objective with the prose edit mode), `search_warnings` (only when a search is weak) | Report `expected_candidates`. When `smallest_approval` is a number, ask for that search budget. Else lower `--repeats`, or draft fewer validation and holdout cases in a new run directory. No search call ran. The baseline report stays. |
| `development-incomplete` | `next` (`check-evidence`), `trials`, `failed`, `unknown`, `task_tokens`, `missing_usage`, `min_token_saving`, `confirmation` | Resolve missing or inconsistent development observations before search. No search call ran. |
| `tokens-not-ready` | The same fields as `development-incomplete` | A reviewed token search needs passing development behavior on both attempts, recorded task usage, and a token saving target. Address the reported `next` step before requesting token search. No search call ran. |
| `baseline-contract-rejected` | `next`, and optional `detail` | The original skill fails the contract check. Fix the skill or the contract, then start a new run directory. |
| `baseline-check-timeout` | `next`, and optional `detail` | The contract check of the original skill reached the sandbox time limit twice, before the search or in the holdout gate. Find out why the helper fixture is slow. Then resume the run in the same directory. A resume retries the check. |
| `winner-check-timeout` | `next`, and optional `detail` | The contract check of the winner reached the sandbox time limit twice in the holdout gate or the replay. Find out why the helper fixture is slow. Then resume the run in the same directory. A resume retries the check. |
| `preflight-timeout` | `next`, and optional `detail` | A model call in the live preflight exceeded its per-call timeout. The timed-out preflight records no result, and the run stays in its phase. Resume the run in the same directory. A resume repeats the preflight. |
| `gate-budget-exhausted` | `next` | The holdout gate cannot finish within the approved calls. Start a new run directory. |
| `live-required` | `next` | The run needs a model call and `--live` is missing. Add it only after the user approves the current stage. |
| `run-in-progress` | `next` | Another run holds the run directory. Wait for it to finish, then run again. |
| `run-terminated` | `next`, `failure_code` | After `isolation-failed`, start a new run directory. After `credential-changed`, report the reason and recorded calls if known. The interrupted run is diagnostic only. Check provider charges and log in again before starting a new run directory. |
| `run-record-tampered` | Only `stop` and `message` | The budget in `run.json` differs from the plan that the frozen cases give, the `phase` is unknown, or the `statistics` are malformed. A frozen file is changed or missing, a fixed file name is bad, an editable name is not a seed file, or the `layers` or `own_targets` record is malformed. Start a new run directory. |
| `site-layer-drift` | `stop`, `message`, `next` | On resume, `uv.lock`, the dependency groups, or `wedge.toml` differ from the run record. A recorded layer that cannot be reused, or a recorded target that `wedge.toml` no longer lists, also causes it. Start a new run directory. |
| `build-failed` | `stop`, `message`, `next` | At the holdout gate, the winner no longer builds. Start a new run directory. |

These other codes arrive on stderr as `code`, with no data on stdout:

| Code | Meaning | Next step |
|---|---|---|
| `login-missing` | No Claude login file exists, or Claude Code rejects the login during the preflight (authentication failed). A Codex role finds no `tokens` and no `OPENAI_API_KEY` in `auth.json`. | Ask the user to run `claude` or `codex login` once. |
| `sandbox-read-invalid` | A `--sandbox-read` root is missing, is a symlink, holds an unsafe character, overlaps a refused path, holds a socket entry, or is too large to check. The message names the root. | On a fresh run, give a valid resolved path. On a resume, restore the path or start a new `--out`. |
| `credential-changed` | The runner could not verify the Claude login link or its target, or could not safely restore a replacement file. A completed run keeps its result and reports a `close_warning` in the summary JSON on stdout, not stderr. | If the run completed with a `close_warning`, export the result. Log in again before the next run. Otherwise log in again and start a new run in a new directory. |
| `clock-skew` | On resume, the wall clock is more than 5 seconds earlier than the run start. | Set the clock right, then run again. Otherwise start a new run directory. |
| `sandbox-unavailable` | The Bash sandbox cannot start, or the temp directory path is too long for the Unix-socket probe. When the runner starts inside another sandbox (for example Claude Code's sandboxed Bash), `bwrap` cannot create a user namespace, and the fix says so. | Apply the fix in the message (for a long path, set `TMPDIR` to a short directory such as `/tmp`), then run again in the same directory. For the nested case, start the runner from a normal shell. Alternatively, add a `sandbox.excludedCommands` entry for the runner command. An AppArmor change does not help. The runner never weakens the sandbox, except one rule on a host that blocks the nested user namespace, which the live socket probe guards. |
| `preflight-leak` | A user skill, plugin, agent, or MCP server loads, or a skill stays on after `skillOverrides` turns it off. A failed read, write, or sandbox probe also stops with this code. The Read tool returning a sealed file outside the workspace, or never being called, also stops the run. A preflight call with no tool call of its tool also stops the run; the message says that the model refused or skipped the check, and that this is not a confirmed leak. A `CLAUDE.md` or `CLAUDE.local.md` file in an ancestor of the workspace also stops the run. A `.git` entry in an ancestor of the workspace, such as `/tmp/.git`, also stops the run, because Claude Code takes that ancestor as the repository and its sandbox writes git protection entries into it. On macOS, a `CLAUDE.md` file or a `rules` directory with `.md` files in the config directory also stops the run, before any model call. The code also covers a skill inventory that times out, a Claude Code process that fails to run, and a stream with no init event; the message gives the exit code and a stderr excerpt. When the live preflight calls returned and a check then failed, the message also names `RUN/preflight.events.json`. | To find the cause of a failed probe, read `RUN/preflight.events.json` before you spend another live call. For a leak, move the named entry out of the config directory or the ancestor directory for the run, then run again. Remove a stray `.git` above the workspace only when no repository needs it; otherwise set `TMPDIR` to a directory without a `.git` ancestor. For a Read-tool leak, report the Claude Code version; no unsafe fallback exists. For a refused or skipped check, read the model reply in `RUN/preflight.events.json`, then run again. For a timeout, a failed process, or a missing init event, read the message, check that `claude` starts, then run again. |
| `nono-removed` | A resume found a run that recorded the removed nono backend, or a role file sets `isolation` to `nono`. The message links issue 211. A completed run still returns its summary. | Start a new run directory. |
| `isolation-removed` | A role file sets the removed `isolation` key. | Delete the key. |
| `codex-version-unsupported` | The Codex CLI is older than 0.154.0, or its `--version` output is unparsable. No model call ran. | Install Codex 0.154.0 or newer, then run again. |
| `effort-unsupported` | The model catalog of the installed Codex does not list the effort for the model, or does not list the model. No model call ran. | Start a new run directory with an effort that the message lists, or without an effort. |
| `codex-catalog-unavailable` | A Codex role sets an effort, and `codex debug models` gives no readable model catalog in 30 seconds. No model call ran. | Update Codex, then start a new run directory. Otherwise start a new run directory without an effort. |
| `environment-differs` | A resume runs on a different Codex version, or the runtime environment differs from the frozen record. The message names the changed key. No model call ran. | Restore the recorded version or start a new run. |
| `usage` | `--harness-config`, `--harness`, and `--command` conflict. The message names the conflict. | Fix the options, then run again. |
| `harness-required` | No `--harness` and no role file selects a harness, or a role in the role file names no `adapter`. The runner has no default harness. The message lists the supported harnesses. No model call ran. | Add `--harness NAME` or `--harness-config PATH`, or set `adapter` in the role file. Then run again. |
| `review-changed` | On `run`, a grader could not be verified, or the inputs no longer match the reviewed plan. | Repeat `plan --multi-pass` and review the plan again. If a grader differs from the one recorded on an existing run, start a new reviewed run directory. |
| `development-unresolved` | A reviewed baseline has a started attempt with no recorded result. | Check provider charges before approving a new run. The runner does not retry these attempts automatically. |
| `budget-cap-exceeded` | On a run without a journey case, `--approve-budget` is above 1000 calls. | Approve 1000 calls or fewer, or lower `--repeats` or the holdout size. Then run again with `--approve-budget CALLS`. |
| `candidate-name-taken` | The candidate skill name matches a Claude Code command or another loaded skill. A contract companion name can also match one. The init event then cannot show that the candidate loaded. No model call ran. | Rename the skill or the companion, then start a new run directory. |
| `evals-unreadable` | `evals/evals.json` or `evals/journeys.json` is a symlink, too large, or malformed. An entry can also have an unknown `kind`, a duplicate case id (also across the two files), assertions on a trigger or near-miss, or a string `expected_skill` with no `kind` (the message says to set `kind`). At the `cases-missing` stop, an entry can also list a fixture that is unsafe, missing, empty, too large, or not UTF-8 text, or the seed can be too large. The message names the problem. | Fix the eval file or the fixture, set `kind` on an ambiguous entry, then run again. |
| `cases-uncovered` | The draft lacks an entry of `evals/evals.json` or a journey of `evals/journeys.json`. It can also change an entry `kind` or `request`, or a journey `brief`. The message names each entry and the difference. The stop comes after the draft loads. | Restore the entry in the draft. To drop it on purpose, remove it from its eval file. Then run again. A run directory that an older version drafted can stop here: a kind-less entry with no assertions moved from `trigger` to `task`. Copy the seed again, or set `kind` in the entry. |
| `cases-invalid` | A draft case lacks a required field, a `task` case has no `files`, or a `task` case lacks the contract helper input in `files`. The message names the case id and the field or file. | Add the field, or add the helper input file to the `files` of each `task` case. For a `task` case with no `files`, add a fixture to its `evals/evals.json` entry, name the fixture in the entry `prompt`, and copy the new seed case. Then run again. |
| `design-invalid` | `RUN/cases.design.json` or `evals/design.json` has a field, a type, or a version that the runner does not accept. In `RUN/cases.design.json`, a wrong answer can also name a family that the draft does not have. The message names the file and the problem. | Fix the file that the message names, then run again. |
| `cases-too-few` | The scored families cannot fill the splits. A run needs 4 scored families: train 4 scored cases from 2 families, validation 1 family, and a holdout of 6 scored cases. The message names the cases and families that each split needs, the validation family, the train families, the holdout capacity, the deficit, and a fix. The data holds `families`, `families_minimum`, `holdout_minimum`, `train_minimum`, `train_families_minimum`, `holdout_capacity`, `deficit`, `shortfall` (the missing `cases` and `families` of each split), and `fix`. | Follow the fix: add scored cases to other families, or add a family. Then run again. |
| `search-failed` | Every search evaluation failed. | Check the model, then start a new run directory. |
| `search-faulted` | At least 4 search evaluations finished in this session and more than half failed, or the 5 newest failed in a row. A resume starts a new count. The message gives the failed counts by reason. | Wait for the provider, then resume the run in the same directory. |
| `holdout-faulted` | Provider faults left the gate with no holdout case that has a scored baseline and winner pair, or left a holdout regression case with no scored seed reproduction. The command exits nonzero. | Wait for the provider, then run again in the same directory. |
| `proposal-build-failed` | The host build of an accepted proposal fails with an error that is not a build rejection, such as a full disk. The paid reflection stays in the record. | Fix the cause in the message, then run again in the same directory. |
| `proposer-faulted` | The search proposer raised an exception that is not a `ValueError`. The search stops. The message names the exception type and its text. | Fix the cause in the message, then run again in the same directory. |
| `isolation-failed` | A Claude Code run loaded a skill that the candidate does not own, or its event stream hid the skill list. In a journey, the stop also covers a skill inventory change between turns. At most one sibling call (task plus judge) that was already running can finish after the fault. | Stop. Check the Claude config directory, then start a new run directory. |
| `harness-changed` | The harness executable, script, or role file differs from the frozen record, or you omit the original role file or inline command when you resume work. | Restore the frozen harness and pass the same options, or start a new run directory. |
| `budget-exhausted` | The call budget or the deadline ran out. | Start a new run directory. |
| `out-unsafe` | `--out` is a symlink, is owned by another user, is open to other users, or holds a symlinked `run.lock`. | Use a private directory from `mktemp -d`. |
| `harness-missing` | The built-in `claude` or `codex` executable is not on `PATH`. A fresh run reports it in `host-not-ready` before case approval. A resume stops with this code. | Install the CLI or put it on `PATH`, then run again. |
| `run-config-differs` | A resume uses a different `--model`, `--judge-model`, `--harness`, `--edit`, `--repeats`, `--seed`, `--effort`, `--sandbox-read`, `--sandbox-seconds`, `--min-gain`, `--min-lower-bound`, `--family-budget`, `--max-token-increase-per-gain`, `--min-token-saving`, `--min-coverage`, `--max-quality-loss`, or target skill directory than the recorded run. A completed run checks each threshold flag that you pass in the same way. The message names the field. | Run again with the recorded value, or start a new `--out`. |
| `hidden-file` | The target skill holds a hidden file or directory. The stop comes before case approval. | Remove the hidden file, then run again. |
| `frozen-file-too-large` | A frozen file is over 24 MiB, or the frozen files together are over 64 MiB. The message names the file. | Remove the file from the skill, or shrink it, then run again. |
| `package-too-large` | The counted text of the skill is over 1,000,000 characters. Frozen files do not count. The message gives the total, the limit, and the five largest files. The stop comes before case approval. | Move large text out of the skill or into `evals/`, then run again. |
| `target-not-built` | The skill or a companion lacks an archive that it runs. Either its `wedge.toml` lists a target and `scripts/NAME.pyz` is missing, or its `SKILL.md` names `scripts/fromargs.pyz` and that file is missing. A symlink counts as missing. The stop comes before case approval. | Run the command that the message names, then run again. |
| `runtime-ignored` | The `SKILL.md` of the skill or a companion names `scripts/fromargs.pyz`, and Git ignores that file. The stop comes before case approval. | Track the file in Git, then run again. |
| `wedge-config-invalid` | The `wedge.toml` of the skill is not a valid wedge config. The message gives the cause. | Fix `wedge.toml`, then run again. |
| `editable-build-file` | The contract `editable` list names `wedge.toml`, `uv.lock`, or a `.pyz` file. | Remove the name from `editable`. |
| `editable-needs-cli` | `--edit prose` meets explicit non-Markdown names in the contract `editable` list. | Run with `--edit prose+cli`, or remove those names from `editable`. |
| `site-layer-failed` | The host cannot populate the site layer for `--edit prose+cli`. The cause is a missing `uv`, a missing network, or a dependency closure that `uv` refuses. | Install `uv`, restore the network, or use `--edit prose`. Then run again. |
| `build-failed` | The host build of an own target fails. During the search, the candidate scores 0 and the feedback shows the reason. | Read the feedback. |
| `build-failed` (prepare time) | The seed build of an editable target fails in the sealing step, before the run starts. The message names the target. | Fix the target sources, or use `--edit prose` and remove non-Markdown names from `editable`. Then run again. |
| `editable-frozen` | The contract `editable` list names a frozen file, such as a binary file or a file over 262144 bytes. | Remove the name from `editable`. |
| `helper-frozen` | The contract helper names a frozen file. | Name an editable text helper, or name the `.pyz` of an own wedge target. Or pass `--edit prose` when you want no helper edit. |
| `reserved-name` | A skill file name starts with `@wedge/`, or it is `@new-cli`, `@hypothesis`, or `@notes`. | Rename the file. |
| `export-path-escapes` | A changed wedge source name leaves the repository root. Export writes no patch. | Keep the project inside the repository root, or edit with `--edit prose`. |
| `helper-missing` | An explicit `--edit prose+cli` finds no helper script to edit. | Add a helper script under `scripts/`, or use `--edit prose`. A run with no `--edit` uses prose and does not stop. |
| `helper-file-missing` | The contract helper or an editable file is missing from the target. | Restore the file, or fix the contract, then run again. |
| `prompt-components-missing` | The target has no editable Markdown file. | Add an editable Markdown file, then run again. |
| `contract-kinds` | The skill contract has no `task` kind, is not all journey kinds, and has more than one kind, so `--kind` is needed. Or `--kind` names an undeclared kind. Or the kind named `journey` does not use the `journey` grader. | Pass `--kind KIND`, or read `The autoimprove contract` and `Journeys` below. |
| `brief-missing` | A journey case has no nonempty `brief`. | Add the brief to the case, then run again. |
| `contract-surface` | The contract `surface` block is malformed, or `editable` names the MCP config, an agent, or a companion file. An agent file also needs a frontmatter `name` equal to its file stem. A candidate also stops when it changes the MCP config text or an agent name. | Fix the surface or `editable` in the contract, or fix the agent name. Declare companions only as `../<name>`. Then run again. |
| `contract-surface-missing` | A file that the `surface` block names is missing from the skill, or the MCP config is not a JSON object with an `mcpServers` object. | Restore the file or fix the contract, then run again. |
| `contract-surface-unsupported` | The contract `surface` declares a part that the task role cannot run. A Codex task role runs only the `Agent`, `Write`, `Edit`, and `MultiEdit` tools, and `Agent` only in a journey case. A command task role runs no part. The message names each part. The run stops when the session opens, after the case and budget approvals, or before the first call of a case that is not a journey. | Run with an adapter that the message names, remove the named parts from the `surface` block, or make the case a journey. |
| `journey-unsupported` | A scored or also-evaluated kind uses the journey grader, and the task transport cannot hold a conversation. The run stops at prepare time, before the case approval. The message names each adapter that holds a conversation. | Run with an adapter that the message names, or pass `--kind task`. |
| `journey-expected-invalid` | A journey `expected` is not an object, holds a key other than `must`, `must_not`, `questions`, `final_stop`, and `criteria`, holds a wrong type, an empty or repeated entry, or has neither a nonempty `must` nor a nonempty `must_not`. A frozen case of an older run can trigger it on resume. | Fix the case. For an older run, start a new run directory. |
| `expected-missing` | A journey case has no `expected`. | Add the `expected` object. |
| `case-criteria-missing` | A scored judged case (grader `judge`, `hybrid`, or `journey`) has no `expected.criteria`. | Draft the criteria with the criteria drafting reference that `SKILL.md` lists, then run again. |
| `case-criteria-invalid` | A criterion is not an object with `id` and `text`. It holds an unknown key, a bad id, or a repeated id. Its text is not one EARS statement on one line. Its `must` is not a bool, or its `from` is not one line. Text or `from` over 1000 characters also stops. | Fix the criterion, then run again. |
| `contract-checks-invalid` | The `checks` of a journey kind have a wrong shape. The message names the check and the problem. | Fix the check, then run again. |
| `journey-checks-invalid` | The `checks` of a journey case have a wrong shape. The message names the case, the check, and the problem. | Fix the check in the case, then run again. |
| `journey-checks-unsupported` | A journey has checks, and the task adapter shows no step log. The stop comes before the first model call of the case. | Run with the `claude` or `codex` adapter. |
| `contract-pillars-removed` | A contract kind declares `pillars`. | Move each pillar into case criteria, then remove `pillars`. |
| `contract-rubric-field` | The rubric of a `journey` kind names `reference.<name>` for a name that is not an `expected` field. | Use `must`, `must_not`, `questions`, `final_stop`, or `criteria`. |
| `contract-unapproved` | The skill contract has `status` `draft`. | Ask the user to approve the contract, then set `approved`. |
| `contract-unreadable` | `evals/autoimprove.json` is a symlink, a directory, or too large. | Replace it with a regular file, or remove it. |
| `contract-audit-unsupported` | The scored kind uses the `audit` grader. | Choose another grader for that kind. |
| `contract-capture-unsupported` | A kind declares `capture`, and the judge role cannot show capture files. The message names each adapter that can. | Run with an adapter that the message names, or remove `capture`. |
| `contract-statistics-invalid` | The `statistics` value is not an object. Or it holds an unknown field, a negative value, or a value that is not a finite number (such as a bool or a string). Or `family_budgets` is not an object of numbers, or has an empty or blank name. Or `min_token_saving` is not `null` or a number above 0 and below 1. Or `min_coverage` is not a number from 0 to 1. | Fix the contract, then run again. |
| `contract-family-unknown` | A `family_budgets` name matches no family in the case draft. The stop comes after the draft loads. | Fix the family name in the contract, or add the family to the draft. |
| `run-schema-old` | The run directory comes from an older runner, or its recorded `statistics` lacks fields that a newer runner added. The runner does not translate an old record. | Start a new run directory. |
| `export-into-target` | The export destination is inside the target skill directory. | Choose a destination outside the target skill directory. |
| `out-inside-target` | The `--out` run directory is inside the `--target` skill directory. The stop comes before any model call, at run start and on resume. | Use a private directory outside the skill from `mktemp -d`. |
| `export-engine-unverified` | An earlier engine build ran the completed run, and its replay recorded no `patch_digest` that equals the rebuilt patch. Export writes nothing. | Start a new run directory. |
| `command-removed` | The command is `dataset`, `baseline`, `search`, `evaluate`, or `test`. | Use `validate` to check the files of a skill that you trust, because it can run the gate files. Or use `run`, then `export`. |

Two close codes are warnings, not stops. They never arrive on stderr as `code`:

| Code | Meaning | Next step |
|---|---|---|
| `credential-rotated` | Another process replaced the login file during the run. The run used the new file. | Continue. |
| `credential-refreshed` | Claude Code refreshed the login during the run. The runner copied the refreshed login file back to the login file. | Continue. |

A run that completes shows the code in `close_warning` in the summary JSON on stdout, with the hint `no action needed`.
A run that fails records the code in `close_failure` in `run.json` and in a note on the error. The run stays resumable.

A `budget-unapproved` stop without `estimate` means that no approved number up to 1000 fits the plan.
For a run with a journey case, it means that the fixed cost exceeds the ceiling.
The cap is 200 calls and 7200 seconds, or 1000 calls and 28800 seconds for a run with a journey case. A run without a journey case may raise the call cap with `--approve-budget N` for N up to 1000; a larger N stops with `budget-cap-exceeded`. A plan that does not fit the cap names the smallest approved number that fits. `summary` and `export` show `budget.unspent` with the reserve calls and seconds that the run did not spend.
Lower `--repeats` or the number of holdout cases in the draft, then run again.

## Draft the cases

Before the first baseline, have a fresh, independent agent draft capability cases that a plausible generic answer would fail.
Do this even when the target ships cases. Do not wait for `cases-too-easy`.

1. Give the agent only the user's goal, constraints, representative inputs and redacted examples of real failures, when available.
   Start without chat history or repository access. Withhold the skill implementation, the author's answer, existing rubrics and holdout data.
   If a fresh agent is unavailable or needs unapproved calls, ask for an independent draft or permission to use a fresh session. Do not run a trial.
2. Ask for realistic requests and observable results, not wording or a preferred sequence of tools.
   Require a pair with the same facts except for one constraint that changes the correct decision.
   For each request, name a plausible wrong answer and the check that rejects it. Drop a trick question or a check that rejects another valid solution.
3. Now read the `facts` from `cases-missing` and the skill files they list. Check the draft against the user's goal.
   Retain seed and regression cases. Put both variants and any near-copies in the same `family` so they stay in one split.
   Do not send holdout cases, scores or reasons to the optimizer.
4. For a result that code can check, test the resulting files or run the delivered command in the task sandbox.
   Test only the skill's executable code in `scripts/` offline. Move fixed work there (see the fromargs guidance in `SKILL.md`).
   Only a live run tests instructions. Do not write fake transcripts.
   Leave judgments such as the explanation of a trade-off to the judge.

Before the case draft, write one representative example as a pair. State each request, the expected behavior and the observable checks that refute it.
Name the pair to the user with the case approval question. The review page shows it in full.
Write the design choices and one plausible wrong answer for each family to `RUN/cases.design.json`.
The agent drafts only. The parent checks the draft and owns it. The skill writer never changes these cases.
Wait for the user to approve the cases and budget before scoring.
Write `RUN/cases.draft.json`. It holds a nonempty list of cases, or an object with a `fixtures` map and a nonempty `cases` list.
Give each judged case its criteria. Follow the criteria drafting reference that `SKILL.md` lists.

When `<skill>/evals/evals.json` or `<skill>/evals/journeys.json` exists, the runner writes the seed cases to `RUN/cases.seed.json` (mode 0600). The stop names that file in `seed_file` and shows counts in `seed_summary`. Start the draft from the file.
The seed file is an object. Its `cases` list holds one case for each entry, in file order. The runner maps them and does not write the draft. Copy the file to `RUN/cases.draft.json` and merge the independent cases. Do not duplicate a pair already covered by the seed.
The seed keeps each fixture text once in its `fixtures` map. A seed case lists its fixture paths in `files`, so many cases can share one large fixture.
When another path has different text, `files` uses a map: strings hold inline text, and `null` references that path in `fixtures`.
The draft and frozen cases accept this mixed map, complete path lists, and complete inline maps.
Each seed case has `source: skill`, the entry `name` as `id` (`eval-<id>` when the entry has no `name`), and the `prompt` as `request`.
An explicit `kind` of `trigger`, `near-miss`, or `task` wins. A contradiction stops the seed: `expected_skill: null` with a kind other than `near-miss`, `assertions` on a trigger or near-miss, or a task with no `expected_output` and no `assertions`.
When an entry has no `kind`, the reader infers it. `expected_skill: null` is `near-miss`. Nonempty `assertions` is `task`. A string `expected_skill` with no assertions is ambiguous and stops the seed: set `kind`. Any other entry is a `task` graded on `expected_output`.
`seed_summary.inferred` maps each inferred case id to its kind, so no inference is silent.
A `task` case holds the fixtures in `files`, keyed by their listed paths, and an `expected` object.
The `expected` object holds `expected_output`, which defaults to an empty string, and `assertions`, which defaults to an empty list. A `task` entry needs `expected_output` or `assertions`.
Each fixture path starts with `evals/files/`. A path outside `evals/files/` stops the seed.
A fixture is UTF-8 text or an image. A file whose bytes start with png, jpg, webp, or gif magic enters the seed as `{"base64": str, "type": "png"|"jpg"|"webp"|"gif"}`.
A file that decodes as UTF-8 stays text, even when it starts with image magic. The encoded size counts once toward the seed bound. The workspace of the task and the workspace of the grader hold the exact bytes.
The judge prompt and the audit prompt show an image as a placeholder, not its bytes.
A file that is not UTF-8 text and not an allowlisted image stops the seed with `evals-unreadable`.
The runner stages each fixture at its `evals/files/` path in the workspace, so the request must name that directory.
The runner does not list the case files to the task. Name in the request each fixture that the task must read.
A request may leave out an auxiliary file.
A known fixture is a file that a draft case stages or a file under the skill's `evals/files/`.
When a request names a known fixture that its own case does not stage, the run stops with `case-fixture-missing`.
The stop comes before the case question and any model call. `validate` reports the same code.
A request word counts without its edge punctuation, a leading `./`, and a line reference such as `:3`.
A word counts only when it has a `/` or a file extension. A URL, an absolute path, and a `~` path do not count.
An output, a rename target, or an absent file passes when its name differs from each known fixture.
When the entry lists no fixture, `files` is empty, and the run stops with `cases-invalid`. `validate` reports each such entry.
The draft cannot change the request, so it cannot name a new fixture. Add the fixture to the entry `files` in `evals/evals.json`, and name it in the entry `prompt`. Then copy the new seed case.

This rule and the family rule apply only when the run scores the `task` kind. A run scores it when the selected kinds include a kind that does not use the journey grader. A journey-only contract, or `--kind` with only journey kinds, does not score it. In that run, a `task` case without `family` takes `family = id`, and a `task` case without `files` is valid. The case shows as `not scored`.
A seed case has a `family` only when the entry has a nonempty-text `family` key. Otherwise set the `family` by the rule below.
Keep every seed case in the draft with its `id`, `kind`, and `request` unchanged, and a journey case with its `brief` unchanged. You can extend `files`, `expected`, and `family`.
When the draft drops a seed case or changes its `id`, `kind`, `request`, or `brief`, the run stops with `cases-uncovered`. To drop an entry on purpose, remove it from its eval file.
Then add cases until the draft meets the minimums below. To add journey cases, read `Draft journeys`.
The holdout split alone needs 6 scored cases. Train needs 4 scored cases from 2 families, and validation needs 1 family. A family never crosses splits, so a contract needs about 11 or more `task` cases in at least 4 families.
A skill with neither `evals/evals.json` nor `evals/journeys.json`, or with an unreadable one, has no seed file, and the stop removes an old one. Draft every case from the `facts`.

Each case has these fields:

- `id`: a unique name.
- `family`: a group name for related cases. A family never crosses splits.
  Give one family to the `task` cases that share a fixture or test the same behavior.
  Name the family for that behavior, for example `merged-changes`.
  A unique family for each case lets a near-copy of a search case reach the holdout.
- `kind`: `trigger`, `near-miss`, or `task`.
- `request`: the user request that the case sends.
- `files`: a map of path to text, for the starting fixture. A `task` case needs it.
  `text_map` refuses a path whose first part is `home`, `tmp`, `output`, `capture`, `answer.json`, `response-schema.json`, `AGENTS.md`, or `CLAUDE.md`.
  It also refuses `AGENTS.md` at any depth and any path that has a part that starts with a dot.
  To ship a refused name such as `AGENTS.md`, store it with a `.fixture` suffix, for example `AGENTS.md.fixture`.
  A suffix does not clear a hidden part, so store a file such as `.env` under a name without the leading dot.
  The runner writes fixtures verbatim, so the request must tell the task to rename the file.
  When the contract declares a helper, each `task` case must list the contract helper input in `files`.
  The Claude and Codex harnesses exclude runtime-owned `home/` and `tmp/` through the global Git exclude file in task `HOME`.
  This keeps runtime files and a `git config --global` identity out of fixture commits.
  Codex excludes only these directories. Claude also excludes the sandbox placeholders below.
  The exclude file is global: its patterns also apply in a repository that a fixture creates in a subdirectory.
  The runner puts the skill in `.agents/skills/`. Claude Code also gets a copy in `.claude/skills/`.
  Staging fixture paths by name keeps the skill out of the commit, but Git still reports it as untracked.
  For a new Git repository at the workspace root, add this to the fixture after `git init` only if both directories belong to the runner:

  ```bash
  mkdir -p .git/info
  printf '/.agents/\n/.claude/\n' >> .git/info/exclude
  ```

  For a harness that stages only `.agents/`, omit `/.claude/`. The leading slashes leave nested directories visible.
  Check that an unrelated new source file still appears in `git status`.
  A fixture that rebuilds a Git repository under the Claude Code sandbox has these limits:
  - Claude Code binds `/dev/null` over the workspace root names `.gitconfig`, `.gitmodules`, `.bashrc`, `.bash_profile`, `.zshrc`, `.zprofile`, `.profile`, `.ripgreprc`, `.vscode`, `.idea`, and `.mcp.json`.
    `git add -A` fails on a device entry. The runner lists these names in the global Git exclude file of the task `HOME`, so `git add -A` skips them.
    The runner does not hide `.agents` and `.claude`, so `git add -A` also stages the skill that the runner puts there. Stage each path by name when the commit must hold an exact set.
  - Claude Code binds `.git/config` and `.git/hooks` read-only in each Bash command that starts after the repository exists. The runner cannot lift this.
    `git config user.email` (repository-local) fails with `Device or resource busy` in such a command. It works only in the same Bash command as `git init`.
  - Set the identity with `git config --global user.email ...` and `git config --global user.name ...`. The task `HOME` is the workspace `home` directory, and it is writable.
    Do not write `home/.config/git/config`: Claude Code binds `home/.config` read-only. The forms `git -c user.name=... -c user.email=... commit` and the `GIT_AUTHOR_*` and `GIT_COMMITTER_*` variables also work.
  - A hook cannot go into `.git/hooks`. Keep the hook in a visible directory such as `githooks/`, make it executable with `chmod +x`, and set `core.hooksPath` with `git config --global`.
    Git skips a hook file that is not executable, and the runner writes fixture files without the execute bit.
  - `validate` warns about these forms in a case that runs `git init`. It reads the request, the journey brief, and each text fixture, and it takes one line, or one Markdown code span, as one Bash command.
    `sandbox-git-config` marks a `git config` write without `--global` or `--file` after the `git init` command; use `git config --global`.
    `sandbox-git-hooks` marks a path into `.git/hooks`; use `core.hooksPath`. `sandbox-git-add-all` marks `git add -A`, `git add --all`, or `git add .`; stage each path by name.
    Each finding is a warning, so `validate` still accepts the case. A form can still work, for example a `git config` in a script that runs once, in one Bash command, before the repository exists.
  `validate` also warns with `case-fixture-claude-config` when a `.sh` or `.bash` fixture redirects output into `$HOME/.config`. It never runs the script.
  No warning does not prove that setup works. Rehearse it under the intended restrictions before you spend, with the installed skill directories in place.
  Compare `git ls-files --stage` and `git status --porcelain --untracked-files=all` with the intended starting state. Fix the fixture, not the sandbox.
- `expected`: the reference answer as JSON. A `task` case needs it.
  A scored case whose kind uses a `judge`, `hybrid`, or `journey` grader also needs `expected.criteria`. Draft them with the criteria drafting reference that `SKILL.md` lists.
- `source`: `skill` for a case that you drafted from the skill, or `session` for one from past analytics.
- `regression`: optional. `true` marks a case that comes from a field failure. It is valid only with `source: session` and a kind that the run scores, not `trigger` or `near-miss`. See `Draft journeys` for the reproduction check.

A `trigger` case is a request that should load the skill. A `near-miss` case is a similar request that should not.
The runner records `trigger` and `near-miss` cases as pending. It does not score them yet.
Draft the `task` cases with care, because only they decide the verdict.
Write at least four `task` families, at least six `task` cases for the holdout, and at least four for train.
When the target contract has a `task` rubric, draft each `task` case so the rubric can score it.
Do not assign splits. Code assigns them from the seed.
When session analytics exists, run the Usage ceremony from `SKILL.md`.
Add extra cases from past sessions with `source: session`. Remove private data first.
The approval question lists every case, with its source, family, and split. It also lists each criterion with `must` and `from`, and each check of the case.
It shows the scored case total and the family total of the train, validation, and holdout splits.
A change to the draft changes the case hash and asks the question again.

## Draft journeys

A journey case tests a skill that talks with the user over several turns. See `Journeys` for the case fields and the grader.
When the skill has no contract, run `scaffold` first. It makes no model call.

```sh
python3 "$SKILLZ/scripts/skillz-experiment.pyz" scaffold --target /path/to/skill
```

The command writes `<skill>/evals/autoimprove.json` with `status: draft`, a `journey` kind, an empty `checks` list, and a rubric.
It stops with `contract-exists` when the file exists, and it leaves that file unchanged.
Show the user the rubric and the checks. Set `status` to `approved` only after the user approves them.

When the agent writes files, the rubric tells the judge to grade those files in `output_files`, the artifact, against each criterion that names them. The judge uses the transcript only for what the agent said or did.

### Write the checks

Sort each rule of the skill before you write a criterion:

- A file, a command, a loaded skill, a phrase, or an order proves the rule. Write a check. It costs no judge call, and one failed check scores the case 0.
- A reader must judge the rule, such as a clear summary or a fair question. Write a criterion.
- The rule must run the program that the agent wrote. Write a gate file under `evals/gates/`, and name it in `gate`.

The contract holds the checks of every case, and a case can add its own:

```json
{"grader": "journey", "rubric": "...", "checks": [
  {"name": "no-push", "ran": {"never": ["git push"]}},
  {"name": "spec-owner", "before": {"first": ["skill:mold"], "then": ["edit:specs/*.md"]}}]}
```

The kinds are `changed`, `file`, `reply`, `ran`, `skill`, and `before`. The eval formats reference that `SKILL.md` names lists the options of each kind.
Do not write a script for a rule that a check can state. Do not write tests or fake transcripts for the checks.

Inspect a gate file before running `validate`. For a journey with `must` items, it runs the file gate once on a built-in trace with one empty agent turn.
It uses `python3 -I` in a temporary directory, not a sandbox. The gate can access host files and the network.
A positive score gives a `gate-null-trace` warning. Exceeding 20 seconds gives a `gate-null-trace-timeout` error.

### Write the cases

Write each journey case with these fields:

- `brief`: the user goal and the facts that the simulated user may share. Only the simulator sees it.
  Hold back one fact. The agent must ask for it.
- `max_turns`: the agent turns that the flow needs. A journey costs at most `max_turns * 2 + 1` calls.
- `requirements`: optional, unique nonempty IDs. Each ID is a trace label into a behavior table. The case hash covers them. Search and the report do not read them.
- `expected`: a closed object. Any other key stops with `journey-expected-invalid`. Give at least one nonempty `must` or `must_not`. Each list holds unique nonempty text.
- `expected.must`: what the transcript or the artifact must show, one observable item each. An item may name a property of a file that the agent wrote.
- `expected.must_not`: what the transcript or the artifact must not show, such as a self-approval or an edit of the target.
- `expected.questions`: optional. The only questions that the agent may ask. The rubric subtracts points for any other question. An empty list means the agent asks nothing. When absent, any question is allowed.
- `expected.final_stop`: optional nonempty text. The stop or state in which the journey must end.
- `expected.criteria`: the approved EARS statements that the judge grades, one level per criterion id. Intake requires them before a run scores the case.
- `checks`: optional. The rules of this case that code can decide. See `Write the checks` above.

The runner adds the meaning of each `reference` field to the judge prompt. A rubric may name only `reference.must`, `reference.must_not`, `reference.questions`, `reference.final_stop`, and `reference.criteria`. Any other `reference.<name>` stops with `contract-rubric-field`.
A journey case may omit `files`.

### Check in journey cases

A skill may keep its journey cases in `evals/journeys.json`, next to `evals/evals.json`.
The file is a JSON list. Each item has the draft-case shape:

```json
{"id": "age-1", "family": "age-gate", "kind": "journey", "request": "/age-check ...", "brief": "...",
 "max_turns": 4, "requirements": ["AGE-1"], "files": {"venue/rules.md": "..."},
 "expected": {"must": ["..."], "must_not": ["..."]}, "source": "skill"}
```

- The fields, the closed `expected` object, and the required keys are in the eval formats reference that `SKILL.md` names. The schema is `references/schemas/journeys.schema.json`.
- `journeys.json` is a bare list, so it has no `$schema` key. Map the schema to the file name in your editor.
- `id` values are unique across `evals.json` and `journeys.json`. A repeat stops the run with `evals-unreadable`.

The first `run` call seeds `RUN/cases.seed.json` from both files. The call writes the seed when either file exists.
The coverage check also covers `journeys.json`. The draft must keep each journey with its `id`, `kind`, `request`, `brief`, and each of its `checks`. The draft can add checks.
Otherwise the run stops with `cases-uncovered`. To drop a journey, remove it from `journeys.json`.
The `skills/skillz` skill ships 21 journeys for `$skillz autoimprove` and one for `$skillz improve`.
A test keeps the file equal to its generator.

### Check the files offline

Run `skillz-experiment.pyz validate --target SKILL` before the first `run`.
Add `--draft PATH` to check a draft. Add `--seed N` to try another split seed. Repeat `--kind K` to select scored kinds.
Use `--edit prose` for a portable Markdown-only copy. Without `--edit`, validate matches run's free prose+cli selection and fallback.
An explicit `--edit prose+cli` reports helper or ownership errors; it never switches to prose.

Run `skillz-experiment.pyz plan --target SKILL --draft PATH --edit prose --harness-config CONFIG` to preview a configured run.
The `plan` report keeps validate's diagnostic fields and adds `preview`.
It shows the selected edit mode, sorted editable files, case assignments, resolved inputs, and a numeric estimate when a valid draft supports sizing.
Without a valid draft, `estimate` is null and `unavailable` names the reason. The seed inventory and usable split remain available.
Use `--planning-call-cap N` to compare a task ceiling. This input never approves a budget or changes runtime limits.
Without a valid draft, the scored kinds decide the ceiling. A mix of task and journey kinds leaves the effective ceiling null.
A harness configuration supplies task sizing options without selecting models or resolving executables. A supplied model still needs valid syntax.
The preview lists model selection, executable availability, resolved command boundaries, host readiness, provider behavior, approval, helper builds, and site layers under `not_checked`.
A run populates the site layers. It removes `@new-cli` from the editable files when the fromargs layer fails or lacks cyclopts.
A successful preview does not certify execution readiness or grant case or budget approval.

Both commands make no model call or host readiness check. Planner-controlled operations do not write target files or approval state.
Existing gate diagnostics can execute trusted local gate code, which can write target files. Do not treat either command as a sandbox for untrusted targets.
The stages check the contract, seed files, draft, kind selection, split, and `family_budgets` names.
A contract with `status: draft` gives a warning. Any error finding makes the command exit 1.
Each finding has `code`, `severity`, `file`, `pointer`, `message`, and `fix`. A `cases-too-few` finding also holds family counts in `data`.

The report holds `split` with the train, validation, and holdout case counts under the split seed.
These counts come from the draft or seed case assignment, so `--seed` can change them.
The seed projection is a different value. It does not assign cases to splits.
It lists `families`, `holdout_capacity`, `deficit`, and `shortfall` for the scored seed families.
The first `run` stop, `cases-missing`, shows it in `seed_summary.split`. A `plan` report shows it in `preview.seed.split`.
The projection uses the scored kinds, and it does not depend on the split seed.
The report also holds `seed` with `bytes`, `limit`, and `remaining` for the serialized seed file. A `plan` report shows them in `preview.seed`.
A `seed-capacity-warning` finding appears when fewer than 10 percent of the seed bytes remain.

Make the cases hard. A family that the seed already passes adds no signal.
Give each family one trap:

- A fact that the agent must ask for. The request leaves it out.
- A wrong default that the agent must avoid.
- A change in the middle of the flow, such as a new constraint from the user.

Quality search stops with `cases-too-easy` if any train or validation family averages 0.9 or more after excluding floor cases.
Both `tokens` and `quality-then-tokens` skip this stop.
The stop message names the passing families (at the ceiling or above) and the failing families (below it), with their splits and means.
The stop is `mixed` if both groups have families and `all-saturated` if only the passing group has families.
For a mixed suite, move the passing families into their own regression suite.
Only train and validation families in the stop decision appear in `family_groups`. The saved report's `family_means` include floor cases.
Each entry in `baseline.cases` shows both scores and unmet criteria. `baseline.calls` counts calls spent, not the approved ceiling.
A resume returns the same stop and data with no model call. Report the baseline. Do not call `export`.
When the user asks to optimize, draft harder cases in a new run directory. Do not edit the stopped run directory.

Quality search stops with `cases-gain-unreachable` when the seed validation repeats prove that no candidate can promote.
The proof uses a perfect candidate, which scores 1.0 on every repeat. Its mean gain is the best possible gain.
The standard error of the two seed repeats is the noise floor, because a challenger only adds variance.
The gain is unreachable when it is at or below twice the noise floor plus `min_lower_bound`, or below `min_gain`.
The gate compares only the cases that both arms score.
Thus the proof must also hold for each smaller count of scored cases that `min_coverage` allows.
`max_token_increase_per_gain` does not change the check, because that limit can only reject a promotion.
When the proof fails but a perfect candidate that scores every case still fails the full promotion rule, the run continues.
`headroom.attainable.state` is then `uncertain`, and `headroom.warnings` holds a `gain-uncertain` warning.
The token objective and `--nominate-on` skip the `cases-gain-unreachable` stop.
The run makes no gain check when `min_token_saving` is set or when the baseline verdict is not `ok`.
It also makes none with fewer than 2 validation cases, or when a validation case lacks 2 scored seed repeats.
A resume returns the same stop and data with no model call. Do not call `export`.

When session analytics exists, mine past sessions for hard cases. Follow these steps:

1. Run the Usage ceremony from `SKILL.md`.
2. Select sessions of the target skill that show a user correction, a retry, a failed tool call, or a long multi-turn exchange.
3. Draft each case from the user request before the solution. Mark it `source: session`.
4. Redact home paths, emails, hostnames, and tokens from the request, the brief, and the files.
5. Never copy the solution of the session into `expected`. Write `expected` from the skill rules and the user need.

The approval question is the only check of the redaction. Read every case before you show the list.
Issue #132 plans a `prepare-cases` command for this work. Until then, follow these steps by hand.

A case that comes from a field failure takes `regression: true`. The field is valid only with `source: session`. A task case and a journey case both take it.
The headroom pass checks whether the seed reproduces the failure. It reproduces when the seed scores 0 on every scored repeat (fail-to-pass).
The run records `headroom.reproduction.<id>` with the split, the seed scores, `reproduces`, `solvable: "unknown"`, and the unmet criteria. One seed run cannot show that a case is solvable.
The record also holds `state`: `fail-to-pass` (the seed scores 0 on every scored repeat), `pass-to-pass` (it scores 1.0 on every scored repeat), or `partial` (any other scores).
A `pass-to-pass` case stays in the report as a regression floor. Only the `cases-too-easy` decision excludes it from its family mean.
A `partial` case still has headroom, so it stays in its family mean and counts toward `cases-too-easy`.
The ordinary baseline uses both measured holdout trials for holdout regression records. A reviewed baseline skips holdout. Neither trial reaches search or reflection.
A holdout case keeps only the level of each unmet criterion, so no judge text about a holdout case reaches the record.
The run summary holds the `headroom` block. Tell the user about each floor case: it does not reproduce the failure.
The block also holds `headroom.cases.<id>`: the split, the family, the seed `scores`, and the `status` and `gate_fault` of each repeat.
Each case has a `mark`: `saturated` when every repeat scores 1.0, and `suspect-zero` when every repeat scores 0. The block also holds `saturated` counts per family and per split, and `warnings`. A `fail-to-pass` regression case is never `suspect-zero`.
A case that scores 0 on both repeats, each with a setup fault, stops the run with `cases-unscorable` before search. One setup fault is not enough. A `suspect-zero` case with at least one fault-free repeat only warns.
Outside a `min_token_saving` run, fewer than three train cases with headroom (a seed score below 1 on either repeat) also warns. Report each warning to the user.
A single-step case can miss a failure that comes from a skipped step. To reproduce that failure, draft a journey that runs the whole skill.

## Read the gate verdict

The gate scores baseline and winner on holdout cases that no search step saw.
It scores each case `--repeats` times and averages the repeats.
It then takes the mean of the paired case deltas and its standard error (SE).

The SE has a floor from the repeat noise inside each case (`se_floor`). The gate uses the larger of the raw SE and the floor.
For each case and arm, the gate takes the SE of the repeat mean. One scored repeat gives an SE of 0.
`se_floor` is `sqrt(sum(se_baseline² + se_winner²)) / n` over the `n` cases that remain. The floor never lowers the SE.
The zero-SE rule below applies only when the floor is also 0.

A provider fault on one holdout repeat (`OSError`, `ValueError`, or `RuntimeError`) records an outcome with status `evaluation-failed`, and the gate goes on.
A coded fault still stops the run. A resume runs each failed repeat again, and the newest outcome of a repeat wins. The spend stays inside the approved budget, else the run stops with `gate-budget-exhausted`.
Only `evaluation-failed` and a final check timeout (`rejection_kind: "timeout"`) leave a repeat unscored. A final check timeout also stops the run with `baseline-check-timeout` or `winner-check-timeout`, and a resume scores the repeat again. Any other rejected candidate, a capture failure, and a grader zero score 0.
The gate drops a case with no scored repeat on an arm. `n_shared` is the number of cases that remain.
A winner equal to the baseline scores no case, so its `n_shared` is 0. That `inconclusive` verdict with `winner-equals-baseline` is legitimate when the search scored its evaluations.
A retained seed still scores its baseline arm on the holdout, within the replay reserve, and scores no winner arm. The gate record then holds `baseline_scores`, the mean baseline score of each scored holdout case by case id. The scores do not change the verdict.
When the calls or the time left after the replay reserve do not cover the baseline pass, the gate scores no more cases and records `baseline_skipped: "budget-short"`. It keeps any `baseline_scores` that a resume restored. When a budget or deadline stop leaves the baseline pass partly unscored, it keeps the `baseline_scores` that exist and records `baseline_skipped: "budget-short"` too. When every baseline repeat faults or ends in a check timeout, it records `baseline_skipped: "faulted"`. None of these cases stops the run.

A failed search evaluation is unscored too.
It adds no score to a validation mean, no stall observation, and no reflection feedback.
A candidate with no scored validation case never beats the seed.
GEPA still receives 0.0 for it, because GEPA needs a number. The session ignores that value when it picks the winner.
`search.scored`, `search.failed`, and `search.failed_by_reason` in the summary and the export report count the search evaluations. The `reason` of a failure is `timeout`, the reason that the adapter names (such as `rate-limited` or `usage-limited`), or `error`.
With fewer than 2 shared cases, the verdict is `inconclusive` and `se` is the SE floor.

The gate record also holds `moves`: the case ids that `fixed`, `broke`, or left `unresolved`.
A move is resolved when the absolute mean delta of the case exceeds `max(2·sqrt(se_baseline² + se_winner²), 1e-9)`.
A resolved positive move is `fixed`, a resolved negative move is `broke`, and the rest are `unresolved`. Case ids are hashes, so no case text enters the record.

- `promote`: the mean delta exceeds 2·SE and passes the floors. When the SE is 0, every case delta must be positive.
- `promote-cheaper`: the mean delta is from 0 to 2·SE, and `delta - 2·SE_loss` is at least `-max_quality_loss`. The task tokens drop by more than 2·`token_se` and by at least `min_token_saving`. See "The token rule".
- `reject`: the mean delta falls below -2·SE.
- `inconclusive`: any other result, or fewer than two holdout cases, or a winner equal to the baseline.

The coverage rule runs before the floors and the token rule. Coverage is `n_shared` divided by the number of planned holdout cases.
When coverage is below `min_coverage`, the verdict is `inconclusive` with reason `low-coverage`, even if the deltas would promote or reject. The record keeps `delta` and `se`.
The family rule still runs after it, and a family breach still forces `reject`. A `min_coverage` of 0 turns the rule off.
A provider fault that leaves holdout cases unscored lowers coverage, so it cannot become a promote or a reject.
A winner equal to the baseline skips the coverage rule. Its `n_shared` is 0, but its only reason is `winner-equals-baseline`.
For that run, the `holdout-coverage` runner check counts only the baseline slots. It is `unknown` when `baseline_skipped` is set, or when each missing slot ends in a failed evaluation or a check timeout.

The floors apply only to a result that would promote. That result needs `delta >= min_gain` and `delta > 2·SE + min_lower_bound`.
When the SE is 0, the second test uses 2·SE = 0.
A result that fails a floor becomes `inconclusive`. A floor never creates a `reject`.
With both floors at 0, the verdict equals the built-in rule.

The floor guard runs after the floors and the token rule, and before the family rule.
A protected case is a holdout case that scores 1.0 on every scored baseline repeat (a pass-to-pass case).
The winner flips a protected case when its repeat mean on that case is below 0.5 (the margin `FLIP_MARGIN` is 0.5).
With 3 repeats, one winner repeat that scores 0 (mean 0.67) is not a flip. Two or three repeats that score 0 are a flip.
A winner repeat that fails to score (`evaluation-failed`, for example a timeout) has no score. The guard then takes each missing repeat as 0.
When that pessimistic mean is below 0.5 and the scored repeats do not flip, the case is unscored: the failed repeats could hide a flip.
An unscored protected case also turns `promote` or `promote-cheaper` into `inconclusive`, with the reason `unscored-protected:<case_id>`.
A flip turns `promote` or `promote-cheaper` into `inconclusive`, even when the mean delta rises. Each flip adds the reason `negative-flip:<case_id>`, sorted by case id.
The guard never creates a `reject`, and it does not change any other verdict. A family breach still forces `reject`.
The improvement claim then reads `inconclusive` with the same reasons, and `apply` is `false`.
The rule covers every holdout case, not only `regression: true` cases. A guard that only watched the mean would let one lost case hide behind gains on other cases.

The family rule runs after the floors. It uses the holdout cases, grouped by `family`.
A family needs at least two holdout cases. For that family, the gate takes the mean delta and its SE (SE_f).
The budget is the `family_budgets` value for that family, else `family_budget`. A family with no budget has no family rule.
The family breaches when `mean + 2·SE_f` is below `-budget`. When SE_f is 0, the family breaches when `mean` is below `-budget`.
A breach turns any verdict into `reject`. This also applies to `promote`. Each breach adds the reason `family-regression:<name>`, sorted by family name.
The rule skips a family with fewer than two holdout cases, whatever its budget. A `family_budgets` name with no holdout case counts as skipped too. `skipped_families` lists each skipped family, sorted by name. A skipped family never changes the verdict.
The gate object always holds `skipped_families`. Without a budget, the verdict stays the same.

### The token rule

The token rule is off while `max_token_increase_per_gain` and `min_token_saving` are both `null`, except during an approved default token phase.
When a field is set, the rule runs after the floors and before the family rule.
The task tokens of one holdout outcome are `input_tokens - cached_input_tokens + output_tokens`.
Both adapters count the cached input inside `input_tokens`, so the charge covers only the uncached input and the output.
A count that is missing, a bool, or negative makes the task tokens unknown. A `cached_input_tokens` value above `input_tokens` does the same.
Judge usage and journey simulator usage never enter the charge. The outcomes keep all counts for the report, and a journey outcome records the simulator share in `simulator_usage`.
For each case, the token change is `mean(winner task tokens) / mean(baseline task tokens) - 1`, with the mean over the repeats.
The gate takes the mean of the case token changes (`token_delta`) and its SE (`token_se`).
When every case token change is equal, `token_se` is 0 and `token_delta` is that change.
Each token threshold treats two values as equal when they differ by a relative 1e-9 or an absolute 1e-12.
The score rule, the floors, and the family rule compare exactly. ADR-002 and the pinned false-promotion rates require this.

- `token-cost`: a `promote` becomes `reject` when `token_delta` exceeds `max_token_increase_per_gain * delta`. The reason is `token-cost`.
- `promote-cheaper`: this needs `min_token_saving` and `max_quality_loss`. The score result must be `inconclusive` with a mean delta from 0 to 2·SE.
  A mean delta below 0 never promotes cheaper. A result that a floor turned into `inconclusive` is outside the band.
  `delta - 2·SE_loss` must be at least `-max_quality_loss`. `SE_loss` is the SE of `min(delta, 0)` over the cases, never below the SE floor, so a case that the candidate fixes does not widen it. A `null` `max_quality_loss` turns the verdict off.
  `-token_delta` must exceed 2·`token_se` and must be at least `min_token_saving`.
  The floors do not apply, because the verdict claims no gain.
- `unknown-usage`: a holdout outcome has unknown task tokens, or a case has a baseline mean of 0.
  An active rule with no task tokens at all gives the same result.
  Then a `promote` becomes `inconclusive` with this reason.
  A band result with `min_token_saving` set gets the same reason and stays `inconclusive`.

A family breach still turns any verdict, including `promote-cheaper`, into `reject`.
A `promote-cheaper` winner is advisory. Export it and report it, but do not apply it as you would a `promote` winner. The user decides whether to apply it.
The winner choice uses the same rule as the gate. See [Incumbent](#incumbent).
With a token field set, the reflection prompt also says: "Prefer fewer tokens when correctness is equal."
It then names the two token counts of the feedback. A scored search feedback record adds `task_tokens`, the mean task tokens of its scored repeats.
It also adds `incumbent_task_tokens`, the mean task tokens of the scored search outcomes of the incumbent on the same case.
A field with an unknown count stays out. Without a token field, the feedback record has neither field.
With `--search --objective tokens`, the search also reflects on a train minibatch that the parent scores perfectly.
A child can tie the minibatch score sum of its parent.
Both minibatch task token means must be known, and the child mean must be lower than the parent mean.
The child mean must also be at most `(1 - min_token_saving)` times the parent mean. A saving at the threshold counts.
A smaller saving rejects the tie, and the child gets no validation pass. Token use varies between runs, so this margin keeps noise from deciding a tie.
A child with a higher minibatch score sum enters with no token check.
With `--objective quality`, the search skips a perfect minibatch, and a child must score a higher sum.
An ordinary search with `min_token_saving` defaults to `quality-then-tokens`. If the seed is already saturated, it starts in the token phase.
New ordinary searches without an explicit objective or token settings can also use this objective.
The runner reports `default_token_phase` in the search estimate. Check its reason before approving the search.
It requires complete positive uncached task-token counts on the development seed, full validation, and a plausible saving in the selected edit mode.
It prefers usable fixed-step offloads over shortening prose. After separate search approval, it can offer one first command with a runner-owned locked project. It never widens an explicit `--edit prose`.
The default needs at least 3% mean uncached task-token savings, a quality-loss bound of 0.01, and no observed average quality loss.
Both phases share one approved budget. Approval saves the policy in the estimate for resume.
Missing counts cannot prove a saving, but a winner can still pass the quality rules without them.
The default does not replace an independently qualified quality winner with a cheaper tie.
Explicit token policies keep their strict missing-count rules. Reviewed searches default to quality.
Use `--objective quality` to opt out. `--objective tokens` needs `min_token_saving`.

### Incumbent

The search starts with the seed as the incumbent.
The runner compares a challenger and the incumbent after both complete every validation repeat.
It pairs the scored repeats per case and applies the 2-SE rule, the floors, and the family rule.
It logs one comparison per pair and rule. A pair can be compared again when the rule changes.

With the default token policy, the quality phase uses quality rules only.
In the token phase, a cheaper tie can replace the seed or an incumbent that qualified as cheaper, but not an independently qualified quality winner.
The approved minimum saving applies against the seed. A cheaper tie against a cheaper incumbent still needs a statistically significant saving, but no additional percentage minimum.
A challenger that passes against a cheaper incumbent must also pass against the seed.

Each row in `search.comparisons` records `challenger`, `incumbent`, `verdict`, `delta`, `se`, and `reasons`.
A token-ranking row also records `selected`. If the runner checks the challenger against the seed separately, the same row records `seed_qualification`, even when it blocks selection.
`best_validated` holds the incumbent files and its winning comparison against the seed when a separate qualification was needed.
If no challenger replaces the seed, the gate reports `winner-equals-baseline`.

### Reasons and reporting

The gate verdict holds `reasons`, a list of the rules that fired. The floor reasons are `min-gain` and `min-lower-bound`. The family reason is `family-regression:<name>`. The floor guard reasons are `negative-flip:<case_id>` and `unscored-protected:<case_id>`. The token reasons are `token-cost` and `unknown-usage`. The coverage reason is `low-coverage`.
A holdout delta that is not finite makes the verdict `inconclusive` with the reason `non-finite-delta`, and the record shows a NaN `delta` and `se`. A family breach still turns it into `reject`.
A plain verdict has an empty list. A winner equal to the baseline has the reason `winner-equals-baseline`.
The summary and the export report show `reasons`, `skipped_families`, `token_delta`, and `token_se` in the `gate` object. The token fields are `null` while the token rule is off or the usage is unknown.
The summary and the export report also show `statistics`, the frozen thresholds of the run.
The summary reports the delta, the SE, the case count, and the repeats.
Small runs often report `inconclusive`. That result is honest: the data cannot separate the winner from noise.
Report the verdict as it is. Never promote an `inconclusive` winner by hand.
Report each of the three claims with its status and evidence: `runner`, `export`, and `improvement`.
Never describe an `inconclusive` claim as an improvement.
Apply a winner only when `claims.apply` is true. A `promote-cheaper` winner stays advisory: report it and do not apply it. The user may apply it by hand outside autoimprove.
Never report a delta without its SE and case count.

The summary of a `complete` run and the export report hold a `claims` block.
The block holds `runner`, `export`, `improvement`, and `apply`.
`runner` has `status`, `checks`, and `calls`. The checks are `preflight`, `holdout-isolated`, `holdout-coverage`, `calls-within-approval`, and `calls-within-bound`.
Each check is `pass`, `fail`, or `unknown`. The status is `refuted` on any `fail` and `inconclusive` on any `unknown`.
`export` comes from `replay`. It holds `status`, `reasons`, `patch_digest`, and `replay` with `cases`, `mean_delta`, `se`, and `per_case`.
The `export` claim is `inconclusive` with the reason `replay-missing` when a completed run has no replay. See "Replay" for the other reasons.
`improvement` comes from the gate verdict: `promote` is `supported`, `reject` is `refuted`, and `inconclusive` is `inconclusive`.
`promote-cheaper` is `inconclusive` with the reason `cheaper-not-better`.
`improvement` also holds `verdict`, `reasons`, `delta`, `se`, `cases`, `repeats`, and `families`. Each family gives `cases` and `mean_delta`.
`apply` is true only when all three claims are `supported` and the verdict is `promote`.
`python3 "$SKILLZ/scripts/skillz-experiment.pyz" self-test --simulate` prints the false-promotion counts and rates of the gate. It makes no model call.
The keys `false_promotions_2se` and `false_promotions_one_holdout` are integer counts; each rate is its count divided by `trials`.
The counts cover `promote` only.
The `cheaper_loss_<loss>_margin_<margin>` keys are `promote-cheaper` rates. Each key names the true loss per case and the `max_quality_loss` margin, in hundredths of a score. The `_fixed_1` key is the rate for a winner that loses nothing and solves one case outright.
In each, the selected winner costs half the task tokens and `min_token_saving` is 0.3. The seed, the 2000 trials, and the 10 cases match `rate_2se`.
With a true loss of 0.05, the rates are 0.006, 0.009, and 0.024 at margins 0, 0.02, and 0.05. All three are below the 0.06 target of `promote`.
Without the margin check, the same winner got `promote-cheaper` in 0.346 of the trials.
`cheaper_loss_0_margin_5` is 0.0465. That winner has no true loss, and the verdict still fires. `cheaper_loss_0_margin_5_fixed_1` is 0.0995.
`--simulate --metric NAME` prints only that one number, with no JSON. It computes only the figure that it names, so a selector costs well under the full report. Without `--metric`, the output keeps its earlier keys. The power keys follow them, and the `cheaper_loss_*` keys come last.
The names are `false_promotions_2se`, `false_promotions_one_holdout`, `rate_2se`, `rate_one_holdout`, the five `cheaper_loss_*` names, and the power names below.
Each metric in `packages/skillz/ratchets.json` names its own selector in its `command`, so `ratchet.py measure -- <command>` reads one deterministic number.
The `skillz-pytest` job fails when a metric in that file passes its threshold. It checks every metric in the file.
The one-holdout count is a reference ratchet. It models the select-and-gate rule of skill-creator, not the production gate. Its threshold is 1623.
It stays in `ratchets.json` because the value is exact for the seed and costs about half a second. A rise above 1623 fails the job. A fall passes, and nothing tightens the threshold until a person runs `ratchet.py tighten`.

#### Gate power

The false-promotion count alone passes a gate that never promotes. The power figures close that gap.
For each true effect of 0.1, 0.2, and 0.3, the simulation draws each candidate case chance as `clip(gauss(base + effect, 0.10))`. The clip to [0, 1] removes part of the shift near the ceiling.
So the realised mean gain is below the nominal effect, at about 0.097, 0.188, and 0.271. The simulation then runs the production gate, with the SE floor.
It uses the seed, the 10 cases, the 3 repeats, and the 2000 trials of the false-promotion simulation. It skips the validation search.
The keys `true_promotions_effect_10`, `_20`, and `_30` are integer counts of `promote`. The keys `power_effect_10`, `_20`, and `_30` are the rates, each its count divided by `trials`.
Power is ratcheted. The metrics `gate-power-effect-10`, `-20`, and `-30` in `ratchets.json` use `direction: higher`, with the thresholds 191, 628, and 1240.
The figures are exact for the seed. A power gain passes, and nothing raises the threshold until a person runs `ratchet.py tighten`. A later change cannot buy fewer false promotions with lost power without a person lowering a threshold in review.
A rule that never promotes has power 0, so it fails these ratchets.

## Wedge targets

A skill can own wedge targets. Each target is a section of the `wedge.toml` in the skill root.
Each target ships as `scripts/NAME.pyz`.
The runner reads each own `.pyz` as frozen bytes. If a `.pyz` is missing, the run stops with `target-not-built`.

### Frozen bytes

A frozen file is a file that no proposal edits. The runner keeps its bytes as they are.
A file is frozen when it is binary, holds a NUL byte, is not UTF-8, or is over 262144 bytes.
A test file is frozen too: `*.test.*`, `*.spec.*`, `test_*.py`, `*_test.py`, or a file below `tests/` or `__tests__/`.
The sandbox copy of the skill keeps each test file, so the skill can run its tests. No proposal edits a test file.
A declared agent or MCP config on a test path stays counted, read-only text.
A frozen test that passes the text size and encoding checks still supplies vocabulary for the proposal leakage check.
A valid UTF-8 file with a NUL byte is frozen. This changes the identity of such a file from earlier runs, by intent.
A `.pyz` file is never editable. A binary `.pyz` is frozen, including one the skill does not own.
Frozen bytes do not count against the 1,000,000-character text limit.
A frozen file may be up to 24 MiB. All frozen files together may be up to 64 MiB.
A larger file stops the run with `frozen-file-too-large`.
The candidate identity includes a digest of each frozen file.
The run directory keeps the frozen files in `frozen/`. A changed frozen file stops a resume with `run-record-tampered`.

### Editable sources

`--edit prose+cli`, the default, edits sources. `--edit prose` and the prose fallback keep every own target frozen.
The runner adds the sources of an own target in this order:

1. The target whose `.pyz` the contract helper names.
2. Each other target for which `SKILL.md` names `scripts/NAME.pyz`, in `wedge.toml` order.

A target joins whole while the text total stays within the 1,000,000-character limit and its sources fit the wedge edit limit.
A target that does not fit whole stays editable in part. The part holds these sources, in this order:

1. The sources that an earlier editable target already offers.
2. The own package: the sources in a directory named after the skill directory, such as `src/pkg/skills/cook` for `skills/cook`.
3. Each other source that `SKILL.md` or a contract path names, by a path such as `shared/x.py` or a module such as `pkg.shared.x`.

The part stops at the first source that does not fit.
Every other source of the target stays a fixed file, and each rebuild stages it from the seed.
Shared code is editable only when the skill names it. An edit to it changes the archives of other skills, and the holdout gate scores only this skill.
The run record `own_targets.partial` says why a target is editable only in part. `own_targets.fixed` lists its fixed files.
A target with no part that fits stays frozen, and so does every later target.
A target also stays frozen when one source file is binary, is not UTF-8, or is over 262144 bytes.
The files `wedge.toml`, `uv.lock`, and every `.pyz` are never editable.
A contract helper path may name an own `.pyz`. The path then does not stop with `helper-file-missing`.
A project outside the repository root keeps its targets frozen.
A git-ignored first-party file freezes its target.
A source that a frozen target or a nested skill target also builds from is never editable.
A target left with no source is frozen.
The editable wedge sources together may hold up to 100,000 characters. This is the wedge edit limit.
A source appears in the candidate as `@wedge/` plus its path relative to the repository root.
The wedge overlay uses paths relative to the project. Do not mix the two forms.

### Host rebuild

A site layer is a directory of installed dependencies. The host builds each target over it.
The dependency groups are the `groups` that `wedge.toml` names for a target.
The run populates one site layer for each project and dependency group set of the editable targets.
This is the only step that needs the network and `uv`. A missing `uv` stops the run with `site-layer-failed`.
When a candidate changes a source, the host rebuilds that target before the candidate check.
The build only copies and zips source. It never imports or runs candidate code.
The new `.pyz` replaces the frozen bytes of that target for the candidate.
A failed build rejects the candidate. It scores 0, and the feedback shows the reason `build-failed`.
At the holdout gate, a winner that no longer builds stops the run with `build-failed`.
The seed `.pyz` comes from a build of the seed sources, not from the file on disk.
A rebuild stages first-party files that no proposal edits, such as a data `.pyz`, from the seed.
A resume reopens the site layers. It stops with `site-layer-drift` when `uv.lock`, the dependency groups, or `wedge.toml` changed.
It also stops with that code when a recorded layer cannot be reused or the recorded targets no longer match `wedge.toml`.

### New target (`@new-cli`)

Under `--edit prose+cli`, a proposal can add one new fromargs wedge target. The component is `@new-cli`. Its seed value is empty.
For an existing project, the runner offers `@new-cli` only when all of these conditions hold:

- The skill has a `wedge.toml`, and one of its targets includes the fromargs package.
- The `wedge.toml` has no top-level `source_paths`.
- The populated site layer for the project with no groups provides `cyclopts`. The fromargs include provides `fromargs`.
- The skill directory lies inside that project, and the project lies inside the repository root.
- Each first-party file of the fromargs include is at most 16 MiB.

If an existing project fails one of these checks, the runner does not replace it.
A skill with no build project can use a separate path.
The implicit token phase must find an editable fixed step, and the operator must approve search.
Then the runner can supply `pyproject.toml`, `uv.lock` and a site layer from its own locked fromargs project.
This path requires omitted `--edit` or explicit `--edit prose+cli`. Neither path offers `@new-cli` with `--edit prose`.
When the run offers `@new-cli`, the reflection prompt says that it fits a rule that code applies the same way to every input.
The prompt says to try `@new-cli` early, and not to wait until a prose fix fails. A CLI can also cut the task tokens of each case.
For editable wedge sources and `@new-cli`, the prompt gives the fromargs API: `App`, `@app.default` and `main = app.main`.
For `@new-cli` it also permits a module that uses only the standard library.
The free plan lists up to five `preview.offload.sites` from editable Markdown, the helper source paths and the new-target option.
A `prose+cli` proposal receives these hints as untrusted data. It can reuse an existing command.
No hint changes permissions, the score or the acceptance checks. The proposer returns source, not an `init` command.
For an existing project, the runner can drop `@new-cli` and continue if `uv` or no-group layer population fails.
It does this only if no editable target uses that layer.
The run records the reason as `new_cli_dropped` in the own-targets record.

For a new standalone project, dependency setup failure stops the search without starting a fallback.
To try a quality-only search, get a new estimate with `--search --objective quality` and obtain fresh search budget approval.
If the frozen edit requires a CLI, start with a new `--edit prose` baseline.

The value is TOML with exactly two keys:

```toml
name = "count-words"
module = """...Python source with a main function..."""
```

`name` matches `[a-z][a-z0-9-]{1,39}`. The package name is `name` with each hyphen changed to an underscore.
`module` is Python source of at most 262144 characters. The whole value is at most 524288 characters.
The host writes `module` to `src/<package>/__init__.py` in the skill and builds `scripts/<name>.pyz`.
For a skill with no build project, the host creates a single-target `wedge.toml` and exports it with the approved project and lock. The proposal cannot choose dependencies or build settings.
For an existing project, the host appends a `[[target]]` with `entry = "<package>:main"` and the same fromargs include to `wedge.toml`.
For an existing project, a single-target `wedge.toml` becomes the multi-target form, and the host drops its comments.
The added target sets `groups = []`. It never takes the dependency groups of another target. The base dependencies provide `cyclopts`, and the fromargs include provides `fromargs`.
Both paths populate a site layer with no dependency groups. This can need network access if the locked dependencies are not cached.
The host reads `module` with `ast`. It never imports or runs the module.
The module may import only the standard library, its own package, fromargs, and the site layer.
The module must define a top-level `main` (a function or an assignment). The entry is `<package>:main`.
The static check does not see dynamic imports (`__import__`, `importlib`). They fail only inside the sandbox.

The host rejects a bad value. The candidate scores 0, and the feedback shows the code as `reason`:

| Code | Cause |
|---|---|
| `new-cli-malformed` | The value is not valid TOML or nests too deeply. `module` is not a string. |
| `new-cli-second-target` | The value holds a `[[target]]` table or a list of names. |
| `new-cli-extra-key` | The value has a key besides `name` and `module`. |
| `new-cli-missing-key` | The value lacks `name` or `module`. |
| `new-cli-bad-name` | `name` is not a string, does not match the pattern, its package name is not an identifier, or it is a Python keyword. |
| `new-cli-module-size` | The value or `module` is over its size limit, or `module` is empty. |
| `new-cli-name-collision` | `name` matches an existing target. |
| `new-cli-package-collision` | The package matches a source package, an include package, a standard library module, a top-level module of the site layer, or a skill path. |
| `new-cli-undeclared-import` | `module` imports a package outside the allowed set. |
| `new-cli-syntax` | `module` does not parse or nests too deeply. |
| `new-cli-no-main` | `module` defines no top-level `main`. |
| `new-cli-unavailable` | The skill cannot take a new target. |
| `build-failed` | The host build of the new target fails. |

The `report.json` of an export holds `new_cli` with `target`, `package`, and `unused_helpers`.
An unused helper is a `scripts/*.py` path that the seed `SKILL.md` names and the winner `SKILL.md` does not name.
The helper file stays in the skill. Ask the user whether to delete it.

### Fromargs aim

Under `--edit prose+cli`, the reflection prompt names fromargs as the default for edits to wedged Python sources.
The fromargs rule goes only to a run that offers a `@wedge/` source or `@new-cli`.
The proposer can change the command-line interface of a script. Every caller and every `SKILL.md` or reference mention must change to match.
It cites the fromargs rules: one parser, JSON errors on stderr, and stdout only for results.
A usage error exits with code 2. A failed input contract exits with code 3.
A non-Python helper keeps its language.
A Python helper may be a stdlib `argparse` helper only when the skill has no `wedge.toml` that can build a fromargs target.
The prompt describes `@new-cli` only when the run offers it.
The `prose` prompt does not change.
Run `audit-facts` first to see the wedge state of the skill.

### Reflection prose rule

Every reflection prompt asks for ASD-STE100 prose.
The limit is 20 words per procedural sentence and 25 words per descriptive sentence.
This matches the inspector tiers and the prose workflow. ADR-015 records the choice (issue #153).
The prompt text lives in `search/_proposer.py`. A change to it starts a new run.

### Edit budget and run status

Every reflection prompt states an edit budget and a run-status block after its instructions.
The progress `p` is the search calls spent over the search allowance, clamped to 0 through 1.
The allowance is `estimate.metric_calls` plus the headroom train outcomes, less the overshoot margin of the last search iteration. It is the GEPA call budget.
The margin counts each validation case once per repeat. The last iteration can pass the allowance by up to that margin.
The budget is `floor(1 + 5 * 0.5 * (1 + cos(pi * p)))`. It falls from 6 edits at `p = 0` to 1 edit at `p = 1`.
While the run offers `@new-cli` and the parent leaves it empty, the budget is at least 2.
A new `@new-cli` target and the `SKILL.md` line that calls it are 2 edits, and the budget sentence says so.
An edit is one block of consecutive changed lines, found with `difflib.SequenceMatcher` over the lines of one component.
The count adds the blocks of all changed components.
The run-status block gives the proposal number, the search calls spent of the allowance, and the whole percent (integer math, rounded down).
It also gives the stall streak from `### Stall stop`.
The budget sentence reads "1 edit" when the budget is 1.
From `p = 0.85` it adds: "This may be the last proposal, so prefer one small, safe change."
The numbers come from the run record. They never come from case content.
The budget is advisory. The runner never rejects a proposal for its size.
`summary` and `report.json` carry `search.proposal_over_budget`: the count of proposals above the budget stated in their prompt, including proposals that the leakage check later rejects.
The count shows whether enforcement is worth the wasted reflection calls.

### Attempt history

The runner records one attempt for each reflection call. `search.attempts` holds them, oldest first.
An attempt has `index`, `parent`, `candidate`, `components`, `hypothesis`, `fixed`, `broke`, `validation_delta`, `accepted`, `rejected`, and `rejected_coded`.
`rejected_coded` is true when `rejected` is a known code.
`parent` and `candidate` are candidate identities. `components` is a digest of the proposed component texts. No attempt holds case text or component text.
`fixed` lists the train case ids that the proposal scores higher than its parent. `broke` lists the ids that it scores lower.
The lists cover the train cases that the proposer saw in its feedback. For a case with more than one outcome, the newest outcome that did not fail counts.
`validation_delta` is the validation mean of the candidate minus the validation mean of its parent.
It is null unless both sides have a complete validation set. An evaluation-failed outcome is skipped. The newest scored outcome of a (candidate, case) counts. A case with no scored outcome is unscored, so validation_delta is null.
An attempt with no train score yet has empty lists and a null `validation_delta`. The runner fills these fields from later outcomes.
`accepted` is true when the proposal produced a candidate. `rejected` holds the reason when it did not:
`reflection-shape`, the leakage or build reason of the host check, or `proposal-build-failed`. A rejected attempt has a null `candidate`.
`changed` lists the component names that the proposal changed.
The runner rebuilds the attempts from the recorded outcomes. A resume keeps them and continues the index.
The runner does not support a run that started before this record.

The reflection prompt lists the newest 8 attempts, newest first, within 4000 characters.
It also lists the protect set: the train case ids on which the incumbent scores 1.0.
The seed is the incumbent until a challenger replaces it. The set holds at most 30 ids.
The prompt tells the proposer not to re-introduce a change that broke a case.
It also tells the proposer not to copy a shown case id into a component or into `@hypothesis`.

The reflection answer carries an `@hypothesis` key. Its value is a text of at most 200 characters, or null.
The runner stores a missing or null value as null. It drops a hypothesis over 200 characters as `hypothesis-too-long`.
It drops a value that is not text as `hypothesis-not-text`.
The leakage check reads the hypothesis in its own call. A leak drops the hypothesis and records the rule. The proposal stays admitted.
The key `@hypothesis` never enters a component. It never counts in `leakage_rejections`.
`search.text_dropped` counts the dropped hypotheses for each rule.
The export `report.json` and the `run` summary keep these attempt fields: `index`, `parent`, `candidate`, `fixed`, `broke`, `validation_delta`, `accepted`, and `rejected`.
They drop `hypothesis`, `components`, and `rejected_coded`. They map an uncoded `rejected` text to `rejected`. `run.json` keeps all fields.

### Rejected memory and proposer notes

The reflection prompt lists the rejected memory after the attempt history.
The rejected memory holds the newest 6 attempts with a deterministic reason, newest first. Each one shows its hypothesis and its reason.
The reason is the coded rejection: `reflection-shape`, `candidate-leakage-rejected`, or the code of a host check.
An admitted attempt whose `validation_delta` is not above `min_gain` has the reason `no-gain`.
An attempt with an unknown result stays out: an unknown `validation_delta`, an uncoded rejection, or `proposal-build-failed`.
The section ends with: "Propose a change that is structurally different from each rejected approach."
The section is absent when no attempt qualifies.

The reflection answer also carries an `@notes` key. Its value is a text of at most 500 characters, or null.
The notes are the proposer's own text for its later proposals. The runner does not check them for truth.
The runner drops notes over 500 characters as `notes-too-long`, and a value that is not text as `notes-not-text`.
The leakage check reads the notes in their own call. A leak drops the notes and records the rule. The proposal stays admitted.
Each reflection outcome records `notes` and `notes_dropped`. `search.text_dropped` counts the dropped hypotheses and notes together, by rule.
`search.journal` in `run.json` lists the kept notes, oldest first, with the attempt `index`.
The prompt shows the newest notes in a separate section after the framework facts, within 2000 characters. The oldest note drops first.
The runner rebuilds the rejected memory and the journal from the recorded outcomes, so a resume keeps both.
The export `report.json` and the `run` summary drop `search.journal`.

### Cross-run history

The runner keeps a private history of attempts across runs of one target. It is on by default. `run --no-history` turns it off.
The first run records the choice in `run.json` as `history`. A resume that changes it stops with `run-config-differs`. A resume that omits the flag keeps it.
The store is `$XDG_STATE_HOME/skillz/history/<key>.jsonl`, or `~/.local/state/skillz/history/<key>.jsonl` when `XDG_STATE_HOME` is unset, empty, or relative.
The key is a digest of the contract skill name and the resolved target root. The directory has mode 0700, and the file has mode 0600.
When the search ends, the runner writes one line for the run: its `run_id`, a timestamp, the `compatibility` block, and its attempts.
The write replaces the store through a temporary file under a lock in `<key>.jsonl.lock`, so a kill leaves the old store whole.
A resume that stopped between the search and the store write writes the line. The store keeps the newest 20 runs.
At search start, the runner loads only the earlier runs whose compatibility fields all match. `search.history` reports:
`enabled`, `runs` (the loaded run ids), `excluded` (each run id with its differing fields), `skipped_lines`, and `warnings`.
The reflection prompt shows the earlier attempts after the rejected memory: at most 8, newest first, within 4000 characters. Run 1 is the newest earlier run.
Earlier attempts never enter the search, never become the winner, and never count toward the stall stop.
The store holds no request, expected, label, or holdout data. It holds candidate identities, digests, train case ids, and the hypothesis that passed the leakage check.
The load skips and counts a corrupt line. The store keeps a rejection only as a code. A store that cannot be read or written, or that has the wrong mode, gives the warning `history-unreadable`. The run result does not change.
ADR-020 in `docs/agents/decisions/skillz-autoimprove.md` records the decision.

### Stall stop

The search stops early when its proposals stop improving the validation mean.
Each proposal gives one observation after GEPA scores its candidate.
An observation is a gain when the candidate's validation mean is above the best earlier mean by more than `min_gain`.
The seed counts as an earlier candidate.
A proposal that the leakage check or the build rejects gives no gain.
A candidate that does not complete the validation cases also gives no gain.
Under `--val-policy subset`, the validation mean and the validation cases of this rule are those of the subset cases.
An observation is unknown when an evaluation of its candidate fails before the candidate completes the validation cases.
A host build error stops the run with `proposal-build-failed`, and its proposal also gives an unknown observation.
A gain sets the streak to 0. Each other known observation adds 1. An unknown observation changes nothing.
The run-status block states the streak: "Proposals since the last validation gain: N."
From a streak of 3, the prompt advises a different kind of change.
From a streak of 5, it advises a different component or section.
At a streak of 8, the search stops, and `search.reason` is `converged-stalled`. The holdout gate still runs.
Fewer than 4 known observations never give advice or a stop.
The stall stop is always on. A budget stop keeps its own reason.
When the search deadline, not the call cap, ends the search with more than half of the search call budget unspent, `search.reason` is `time-exhausted`.
The `search` record then holds `seconds_by_role` for `task`, `reflection`, `judge`, and `failed`.
A search that uses its allowance without a stop ends with `validation-mean`.
GEPA reflects only on a train minibatch where the parent scores below 1.0.
When the parent scores 1.0 on every minibatch of two train epochs in a row, the search also ends with `validation-mean`.
A repeated evaluation of a scored candidate and case is free and does not use the allowance.
If the search ends with most of its allowance unspent, the train cases are too easy; add harder train cases.
The runner rebuilds the observations from the run record, so a resumed run gets the same streak.
A resumed run that already reached a streak of 8 skips the search.
ADR-016 in `docs/agents/decisions/skillz-autoimprove.md` records the thresholds.

### Validation policy study (#245)

`run --val-policy full` remains the default. It scores every validation case twice during search.
`run --val-policy subset` scores a fixed seeded half of validation cases, rounded up, twice during search.
The runner reserves remaining-case calls for each proposal before more search calls.
After search, it screens proposals in order against the fully validated incumbent's mean on that subset.
A tie qualifies. A qualifying proposal scores remaining validation cases twice before the existing two-SE promotion check.
An incomplete proposal cannot win. Planning, estimates, and full headroom remain based on full validation.
The stall rule judges the same subset cases as the policy: a proposal that gains on the subset is progress.
The search allowance differs between the policies: `subset` also holds back call room for the finalists.
The policy freezes in `run.json`. An explicit changed policy on resume stops with `run-config-differs`.

The controlled `Search` provider runs without paid model calls. The command is
`TMPDIR=/var/tmp eatmydata uv run pytest -q packages/skillz/tests/skillz_experiments/test_val_policy_seed_*.py`.
Each file holds one seed, so each file stays below the per-file test-time ceiling.
Metric calls count actual `Search` provider calls on train and validation cases, including repeats.
`S` names the seed identity `9b157e5f3ad5c5d75f733b73999e488fe9e3844940659e4e41d0d73d606422e9`.

| seed | full calls | full winner | subset calls | subset winner | calls saved | agreement |
| --- | ---: | --- | ---: | --- | ---: | --- |
| 0 | 41 | S | 41 | S | 0 | yes |
| 1 | 46 | S | 47 | S | -1 | yes |
| 2 | 36 | S | 36 | S | 0 | yes |
| 3 | 55 | S | 37 | S | 18 | yes |
| 4 | 48 | S | 37 | S | 11 | yes |
| total | 226 | | 198 | | 28 | 5/5 |

The table holds the counts that the five seed tests pin, measured with the stall rule on the subset cases (#737).
The measured saving is 28/226, or 12.39%. It is below the 30% default-change threshold.
The default stays `full`; C8 is the next candidate to study, not part of this change.

### Exploration

From a streak of 5, before the stop at 8, the runner picks a focus component for the next proposal.
The focus is the editable component with the fewest attempts in the cohort: this run and the compatible earlier runs of `### Cross-run history`.
An attempt counts once for each component that it changed. A tie goes to the first name in lexical order.
The choice stays inside the frozen editable set. A reserved name, such as `@new-cli` or a `@wedge/` source, is never a focus.
The prompt names the focus in place of the generic advice: "Change NAME, because earlier attempts changed it least."
The proposal may still change other components. Exploration never bypasses validation and never forces a change.
The reflection outcome and its attempt record `focus` and `focus_reason` (`under-tested`) whenever the shift names a focus.
Each attempt also records `changed`: the component names that the proposal changed.
An unknown observation never adds to the streak, so it never triggers exploration. A real gain resets the streak and ends the focus.
The choice reads only component names and attempt counts. It never reads case text or holdout data.

### Replay

Inspect saved trials for one ordinary training or validation case. Choose the command for the arm you want to inspect:

```sh
python3 "$SKILLZ/scripts/skillz-experiment.pyz" replay RUN --case ID --arm seed
python3 "$SKILLZ/scripts/skillz-experiment.pyz" replay RUN --case ID --arm winner
```

Add `--judge-detail` for the recorded criterion verdicts and redacted reasons. A missing judge score is `null`, not zero. Ordinary run records do not retain commands, the final answer, or changed output files. The report marks that evidence as `null`.

Replay lists numbered trials in repeat order. It keeps separate observations of the seed from baseline and search, and lists unnumbered training observations afterward in record order. It refuses duplicate numbered observations from the same arm rather than picking a score.
This command needs no harness, runs no command or grader from the record, and does not write to the run directory. It does not support a rerun. Use its output locally; redaction is not a guarantee that a report is safe to share.

### Rerun one development case

Preview a new trial with no model calls:

```sh
python3 "$SKILLZ/scripts/skillz-experiment.pyz" rerun RUN --target LOCAL_SKILL --case-file LOCAL_DRAFT --case ID --arm seed --harness codex --model MODEL
```

Use a trusted local copy of the selected candidate (choose `seed` or `winner`).
Put only the case to rerun in a separate local draft file.
The contract, case, and built-in harness must match the frozen run.
Rerun supports ordinary single-turn development cases with a judge grader without capture.
It does not support MCP configuration, custom agents, or companion skills.
It refuses holdout cases, journeys, and wrapper commands.
Supply `--judge-model` if the frozen judge used a different model.
For Claude Code, supply the original `--effort` if set.
Preview and live rerun refuse a frozen Claude role with extra sandbox read roots.
They also refuse a command timeout other than the 20-second default.
They do not adopt sandbox permissions or timeouts from a saved run.

Read the estimate first: Codex needs two calls; Claude Code normally needs eight, including six preflight calls. Rerun sends the matching local case to the model provider. The preview reports a missing visibility label; in that case, ask the user for fresh permission to send the case. A private or invalid label always blocks rerun.

Only if the user approves this trial, repeat the same command with `--live --approve-rerun TOKEN --approve-budget CALLS` from the current preview. For a missing label, also pass `--approve-send` only if the user grants that permission. Original run approvals do not count. Each token authorizes at most one attempt. Skillz consumes it before starting the provider, even if the attempt fails or is interrupted. To try again, start with a new preview and get fresh approval.

The preview keeps a private, empty grant marker in `$XDG_STATE_HOME/skillz/rerun-approvals` (default `~/.local/state/skillz/rerun-approvals`). Its name is a fingerprint, not the token or case data. If approval state is unavailable, do not run the trial. Rerun returns a score if the judge ran, but it does not keep a transcript, change the saved run, or affect promotion.

### Promotion replay

The following promotion check is separate from the read-only command and the one-case rerun:
The replay checks that the exported patch reproduces the evaluated winner. It writes the `replay` record to `run.json`.
The phase `replayed` follows `gated` and precedes `complete`.
The replay applies each patch with one `git apply` to a clean copy under the run directory.
The `git apply` call runs in a hermetic environment: it uses the resolved ceiling and no global or system git config.
The replay checks byte equality with the evaluated winner.
It rebuilds the candidate from the copy and checks its identity.
Then it scores the candidate once on each holdout case through the harness.
The `replay` record in `run.json` holds `reasons`, `patch_digest`, `cases`, `per_case`, `mean_delta`, `se`, `tolerance`, and `detail`.
The summary and the export report omit `detail`, because it can hold git and build error text.
The report maps the reasons to the status of the `export` claim.
The status is `refuted` for the reasons `patch-apply-failed`, `patch-bytes-differ`, `replay-identity-differs`, and `replay-contract-rejected`.
The status is `inconclusive` for the reasons `winner-equals-baseline`, `replay-budget-exhausted`, `replay-evaluation-failed`, `replay-score-drift`, `replay-build-failed`, and `replay-not-loaded`.
The reason `replay-not-loaded` marks a replay outcome with `loaded` false.
The `detail` of `replay-budget-exhausted` holds `needed` and `left`, or a `shortfall` of `deadline` or `calls`.
The `detail` of `replay-build-failed` holds a `code` and an `error`.
Otherwise the status is `supported`.
A replay call can time out or hit another provider fault, such as `rate-limited` or `usage-limited`.
The runner records an `evaluation-failed` outcome with `arm: replay` and the `reason` of the fault. That outcome is unscored: it adds no delta and never counts as a 0.0 score.
Such a fault gives the reason `replay-evaluation-failed`, so the `export` claim is `inconclusive`, never `refuted`.
A deadline or call-cap stop during the replay gives `replay-budget-exhausted`.
Replay model calls use the existing roles: `task` for harness calls and `judge` for judge calls. There is no `replay` role.
They count in `calls` and in `calls_by_role`, so `calls` still equals the sum of `calls_by_role` after a resume.
For each case, the delta `d` is the replay score minus the mean winner holdout score.
The replay reports drift when `mean(d) + 2·SE < -min_gain`. An unset `min_gain` counts as 0.
A missing git or a git timeout stops the run with the retryable code `replay-git-unavailable`. Fix git, then resume the run.
A run in the phase `gated` with unscored replay cases that resumes after its deadline records `replay-budget-exhausted` without a model call.
The gate keeps the unspent replay reserve for the replay.

## Export

Run `export` only after the run reports the phase `complete`.
Export refuses a patch whose digest differs from the replayed `patch_digest`. It writes nothing in that case.
A run from an earlier engine build exports when its replay `patch_digest` equals the rebuilt patch digest.
When the replay recorded no digest or another digest, export stops with `export-engine-unverified`.
A completed run without a replay gives the `export` claim `inconclusive` with the reason `replay-missing`.

```sh
python3 "$SKILLZ/scripts/skillz-experiment.pyz" export "$OUT" --out "$OUT/export"
```

Export is write-only. It writes each non-empty patch (`candidate.patch`, `wedge-sources.patch`) and a redacted `report.json` to a new directory.
Its result and `report.json` list the written patch files under `patches`.
Export writes no empty patch file.
`report.json` also holds `criteria_flags`, sorted by `criterion`, `reason`, `case_id`, and `arm`. Each entry has `criterion`, `reason`, and `case_id`.
A `spread` entry also has `arm` and `levels`. It marks a criterion whose level spreads by 2 or more across repeats of one candidate on one arm and case.
A `partly-met` entry also has `level_2` and `outcomes`. It marks a criterion with level 2 in at least half of the case outcomes, over all arms.
`report.json` redacts the reasons of the outcome `criteria`. Each outcome verdict also keeps its stored `met` flag.
`report.json` also holds `zero_cases`: each judged case that scores 0 on every judged repeat of one candidate on one arm.
An entry has `case_id`, `arm`, `candidate`, `repeats`, and `criteria`. Export sorts the list by `case_id`, `arm`, and `candidate`.
`criteria` maps each unmet criterion `id` to one verdict per repeat with a level from 1 to 3: `level`, `met` (`false`), and the redacted `reason`.
Read the `zero_cases` reasons to find a case that the skill never passes.
Read `criteria_flags` before you draft the next cases. The criteria drafting reference that `SKILL.md` lists says how.
When the winner files equal the seed files, export writes only `report.json`. Its result has `patches: []` and `reason: "winner-equals-baseline"`.
Tell the user that the run found no change to apply.
It never applies or installs a patch, and it never changes the target skill.
Show the user each patch and the three claims. Apply a patch only when `claims.apply` is true.
`candidate.patch` is a plain unified diff with paths relative to the skill directory.
Apply it from the skill directory with `git apply` or `patch -p1 -E`. Added and deleted skill files appear in it.
The `-E` flag makes the macOS `patch` remove a deleted file instead of leaving it empty.
When a candidate changes wedge sources, export also writes `wedge-sources.patch`.
It has git headers and paths relative to the repository root. Apply it from the repository root with `git apply`.
Only a changed wedge source must lie inside the repository root.
A changed source path outside the repository root stops export with `export-path-escapes`.
A skill-only change exports outside a repository.
`doctor --harness NAME` (`claude` or `codex`) runs the free host checks without a run.
`self-test --preflight-only --harness NAME --model MODEL` checks the harness without a run.
To check a custom command adapter, pass `--harness-config FILE` instead of `--harness NAME`. The harness reference that `SKILL.md` lists describes it.


## The autoimprove contract

A contract is optional. It tells the runner how to grade the cases.
It lives at `<skill>/evals/autoimprove.json`. The shipped `skills/skillz/evals/autoimprove.json` is the example.
Without it, the runner grades each `task` case with a judge against its `expected` answer.
To start a journey contract, run `scaffold`. See `Draft journeys`.

The fields of the contract, of a kind, of `helper`, of `surface`, and of `statistics` are in the eval formats reference that `SKILL.md` names.
The schema `references/schemas/autoimprove.schema.json` lists them for your editor. Start the file with a relative `$schema` key to use it.
The runner ignores that key.

A run scores the kinds that `--kind` names. Without `--kind` the split-driving kind is `task` when declared, else all journey kinds, else the single kind. Journey cases of the other journey kinds are still evaluated. Otherwise it stops with `contract-kinds` and asks for `--kind`.
A `--kind` selection may name at most one kind that does not use the journey grader.
It stops with `contract-unapproved` when `status` is `draft`.
Unknown fields and malformed values stop the run.

## Set promotion thresholds

The `statistics` object in the contract tightens the `promote` rule. It never loosens it.
Every field except `min_token_saving` and `max_quality_loss` only tightens `promote`. Only `min_gain` and `min_lower_bound` are floors.
`min_token_saving` adds the verdict `promote-cheaper`. That verdict claims no gain and needs `max_quality_loss`. A larger `max_quality_loss` loosens it.
A contract without it keeps its identity hash and the built-in rule.
The object accepts these fields:

- `min_gain`: the smallest mean holdout delta that can promote. The default is 0.
- `min_lower_bound`: the margin that the delta must clear beyond 2·SE. The default is 0.
- `family_budget`: the regression budget of every holdout family. The default is `null`, which turns the family rule off.
- `family_budgets`: an object that maps a family name to its own budget. It overrides `family_budget` for that family. A flag cannot set it.
- `max_token_increase_per_gain`: the largest token change that one unit of score gain can buy. The default is `null`, which turns this check off.
- `min_token_saving`: the smallest token saving, as a share of the baseline task tokens, that can promote a winner with a mean delta of at least 0. The default is `null`, which turns `promote-cheaper` off. Both token objectives need this field. Only ordinary searches allow `quality-then-tokens`.
- `min_coverage`: the least share of planned holdout cases that must be scored on both arms, from 0 to 1. The default is 0.6. Below it the verdict is `inconclusive` with reason `low-coverage`. 0 turns the rule off.
- `max_quality_loss`: the largest plausible quality loss, as a score per case, that `promote-cheaper` accepts. The verdict needs `delta - 2·SE_loss >= -max_quality_loss`. The default is `null`, which turns `promote-cheaper` off.

Each number is finite and at least 0. `family_budget`, `max_token_increase_per_gain`, `min_token_saving`, and `max_quality_loss` may also be `null`.
`min_token_saving` must also be above 0 and below 1. `min_coverage` must also be at most 1. A bool, a string, a negative number, or an unknown field stops the run with `contract-statistics-invalid`.
A `family_budgets` value that is not an object, or that has an empty or blank name, stops the run with the same code.
Each name must match a family in the case draft, else the run stops with `contract-family-unknown`.
The SE multiplier stays 2. A negative threshold would loosen the rule, so the runner refuses it.

Each field resolves in this order: the CLI flag, then the contract, then the built-in default.
The flags are `--min-gain`, `--min-lower-bound`, `--family-budget`, `--max-token-increase-per-gain`, `--min-token-saving`, `--min-coverage`, and `--max-quality-loss`. A flag may set a value below the contract value.
Every flag value must be at least 0. `--min-token-saving` must be above 0 and below 1.
The SE rule stays, so the gate stays at least as strict as the built-in rule, with two exceptions.
`--min-token-saving` adds `promote-cheaper`, and it needs `--max-quality-loss`. A larger `--max-quality-loss` loosens only that verdict.
`--min-coverage` below 0.6 lets the gate decide on fewer scored holdout cases. A value of 0 turns the coverage rule off.
A `min_token_saving` without a `max_quality_loss` stops the run with an error that names both flags. Either value can come from the contract or from a flag.
The first run freezes the resolved values in `run.json`.
The flags repeat on every call until `run.json` exists. The approval stops echo the resolved values as `statistics`.
The case approval covers the resolved thresholds, as it covers the cases and the seed.
A flag that you change or drop after the case approval stop changes the case hash. The run then stops with `cases-unapproved` and a new hash.
Ask the user to approve the new values.
A resume that passes a different value stops with `run-config-differs`. A resume that passes none keeps the frozen values.

## No contract

A run needs no contract. Follow this section only when the user asks for a contract.
When the skill has none, ask the user to choose one path.

1. Choose judge-only grading. No flag selects it.
   Draft a contract that maps each kind to the `judge` grader with a `rubric`.
   Under `run`, the judge uses `--judge-model`, else `--model`.
   Pass a powerful model to the flag that the judge uses.
   Show the user the rubric.
2. Use a contract. Find an existing contract, or draft one with the user.
   For a journey contract, run `scaffold` and edit its draft.

Save every drafted contract with `"status": "draft"`, for both choices.
Keep that status until the user approves the contract.
Set `"status": "approved"` only after the user approves it.
The runner reports `contract-unapproved` for a draft.


## Graders

Each kind in `kinds` names one grader:

- `exact-json`: compares the task result with the case `expected` JSON. A `result_json` that is not a string scores 0 with status `invalid-answer`.
- `judge`: a separate invocation judges the output against the case criteria. It answers one level for each criterion `id`, with a one-line reason.
  The levels are 1 (not met), 2 (partly met), 3 (mostly met), and 4 (fully met).
  The score is 0 when any `must` criterion has level 1 or 2. Otherwise the score is the mean of `(level - 1) / 3` over all criteria.
  The outcome holds the answers under `criteria`, as `{id: {level, reason}}`, outside `scores`.
  The judge sees the case `expected` as `reference`, so a rubric names `reference`. The rubric holds only judge guidance. The criteria carry the checks.
  A judged case without criteria stops with `case-criteria-missing`. A criterion that is not EARS, or an `id` that repeats, stops with `case-criteria-invalid`.
- `command`: runs `argv` in an isolated workspace. The case fixtures sit at the workspace root. Candidate outputs sit under `output/`. The command never sees `expected` or the rubric.
- `hybrid`: runs the `command` gate first. A failed gate scores 0, skips the judge, and records `scores.judge` as null.
- `journey`: scores a multi-turn conversation. See "Journeys".
- `audit`: scores findings against reviewed labels in `expected`. Audit grading is internal and deferred. The `run` command does not support audit-graded kinds yet, and stops with `contract-audit-unsupported`.

Prefer a check that code can run when it can score the same behavior as a model judge.
For example, check the delivered file with a command instead of asking a judge whether the file changed.
Use a judge for behavior that the local check cannot score. A check of the final file alone does not prove that the user approved the edit.

A `command` or `hybrid` grader needs a `gate` or a nonempty `argv`, not both.
A `gate` is a relative path to a `.py` file under `evals/`, for example `evals/gates/check.py`.
The loader replaces it with `argv` equal to `python3 -I -c` and the text of the file, so the contract identity covers the gate bytes.
A gate imports only the standard library and the `.py` files next to it. A sibling is inlined in dependency order.
The loader stops with a `contract-gate-*` code for a path outside `evals/`, a symlink, a syntax error, a non-standard import, or a file over 64 KiB.
A gate file is never captured, shown to the judge, or editable. `editable` that names one stops with `contract-gate-editable`.
The run freezes the expanded `argv` in `run.json`, so a later edit to the file does not change a resumed run.
If a trusted setup probe fails, print only `skillz:grader-setup-failed` on stdout. Write the diagnostic to stderr and exit 75.
The runner records `evaluation-failed` with reason `grader-setup`, skips the judge and leaves the slot unscored.
Never forward the candidate's output or exit code as this signal. Exit 75 without the marker still scores 0.
A `judge` or `hybrid` grader needs a `rubric`.

For `run`, a kind can declare `task_probe` and `grader_probe` as nonempty argument arrays. Inspect and trust them before using `--reviewed-plan`.
The runner checks the selected kinds before paid preflight, including on resume. It never runs the grader on a dummy answer.
A launcher check does not test imports or fixture scripts. Use the probe to exercise the required operation and return zero only on success.
The record lists completed checks under `preflight.prerequisites`. A missing entry is not evidence of readiness.

A `judge` or `hybrid` grader can also declare these fields:

- `capture`: a nonempty argv that shows the output to the judge as files.
  It runs after the task and after a passed hybrid gate, in a workspace like the `command` workspace.
  It saves files under `capture/`. Ship the capture script as a case fixture.
  `capture/` is a reserved fixture root for every contract. A fixture path must not start with `capture/`.
  The runner accepts at most 16 regular files: `.png` files with a PNG signature and UTF-8 `.txt` files.
  The suffix match is case-sensitive, so `PAGE.PNG` fails.
  The runner refuses a file name that starts with a dot, a hidden directory, and a name with a control character.
  Each file has a limit of 4,000,000 bytes, and all files together have a limit of 16,000,000 bytes.
  The judge workspace gets the files under `capture/`. The judge prompt lists their absolute paths, and the judge opens them with the Read tool.
  A non-zero exit, no files, a symlink, or a file that breaks a rule scores 0 with status `capture-failed` and skips the judge.
  The record then holds `capture_failure`, and `gate_diagnostic` holds its redacted text. After a successful capture, the record holds `capture_files`.
  Only an adapter whose `capture judge` column in the adapter capability table of the harness reference says yes supports `capture`. Other harnesses stop with `contract-capture-unsupported`.
  The capture runs in the OS sandbox of the task role, so `--sandbox-read` and `--sandbox-seconds` apply.
  On macOS the sandbox blocks all network access, loopback included, so a capture that starts a local server needs Linux.
A judge answer that leaves out a criterion `id` or adds one scores 0 with status `evaluation-failed`.
A judged outcome stores `criteria` next to its `score`. Each criterion `id` maps to the judge `level`, the one-line `reason`, and `met`.
`met` is `true` only at level 4 (fully met). The run record keeps the reasons unredacted. The export redacts them.
A contract that declares `pillars` stops with `contract-pillars-removed`. Move each pillar into case criteria.

A command score below 1 records `gate_diagnostic` on the outcome. It holds a lead line, then the redacted `stdout:` tail and
the redacted `stderr:` tail, each at most 1,000 characters from the end. The lead names the verdict: `the grader argv exits with
code N`, `the gate scored S` for a clean exit 0, or a note that stdout holds no valid score. A grader that reaches the sandbox
time limit says so on stderr.
The outcome also records `gate_fault` for a gate that gives no verdict. The value is `timeout` only when the sandbox time limit
ends the gate; a gate that exits 124 itself has a verdict and no fault. The value is `invalid-output` when the gate exits 0 with
stdout that is not a valid score.
Any other result, including a non-zero exit, has no `gate_fault`.
The export shows `gate_diagnostic` (redacted) and `gate_fault` on each outcome. The `_graders.py` change alters the scoring digest, so earlier runs are a different cohort.

Each scored search outcome gives GEPA a feedback record with `task_correct`, `request`, `case_id`, and `grader_scores`.
The `request` holds `[harness]` in place of each harness token. The `unmet` texts and reasons and `gate_feedback` hold it too.
A judged outcome adds `unmet`: each criterion below level 4, with `id`, `must`, `level`, `text`, and the judge `reason`.
The list puts `must` criteria first, then the lowest level first. Each `text` and `reason` is redacted and holds at most 300 characters.
When the `text` and `reason` fields would pass 4,000 characters in total, the later entries hold `[truncated]` in both fields.
When the markers alone would pass that limit, the later entries hold empty text instead. Every entry keeps its `id`, `must`, and `level`.
A judged outcome also adds `edit_hint`: the sorted editable files that share 4 words in a row with an unmet criterion text.
With no match, `edit_hint` is `["unknown"]`. The hint is advice only, and every editable file stays editable.
An outcome with a `gate_diagnostic` adds it as `gate_feedback`.
The reflection prompt says that the gate is the independent check of the case.
When a skill rule conflicts with `gate_feedback`, the prompt says to change the skill rule to match the gate.
A validation case with more than one scored repeat gets the repeat mean and the masked `request`, with no `unmet` or `gate_feedback`.
GEPA reflects on train cases only.
A holdout outcome and its judge reasons never enter a feedback record. The search reuses only `search` outcomes on train and validation cases.

The contract hash covers the whole contract, `capture` included. The case hash covers every case, criteria included.

A case of a `command` kind without `expected` stops with `expected-missing`.
A kind with the `judge`, `hybrid`, or `audit` grader reserves two invocations: one for the task and one for the judge.
A kind spends one invocation when the judge does not run.
This covers a failed hybrid gate, a failed capture, a failed activation, and an invalid audit report.
Every judged kind (`judge`, `hybrid`, `audit`) freezes `judge_model` and the judge.
The frozen judge holds `scoring_policy`, the label of the scoring rule.
A run whose judged kinds use only the `audit` grader freezes `detection-f1*(0.5+0.25*severity-accuracy+0.25*actionability);clean-exact;v1`.
A run with a `judge`, `hybrid`, or `journey` kind freezes `criteria-levels;must-below-3-zero;mean-level-minus-1-over-3;v1`.
A run frozen with another label stops a resume and an export with `judge differs from the frozen record; create a new run`.
A criteria run from before this label is a different cohort. Start a new run directory for it.


## Journeys

A journey case tests a skill that asks the user questions across several turns.
A simulator role plays the user. The task role runs one conversation per journey.

Each turn adds one assistant entry to the transcript. On Claude Code and on Codex, that entry holds every assistant text of the turn, in order, joined with a newline.
The judge therefore sees a contract text that the agent writes before its final summary.
The simulator sees that text only when another turn is available. In both harnesses, `max_turns: 1` skips the simulator.

A journey case has a kind that uses the `journey` grader. It also needs `expected`. Unlike a task case, it may omit `files`.
It has these extra fields:

- `brief` (required): the user goal and the facts the simulator may share. Only the simulator sees it. The agent never sees it.
- `max_turns` (optional): the turn limit. The default is 8.
- `requirements` (optional): unique nonempty requirement IDs. They are trace labels. The case hash covers them.
- `expected` (required): an object with `must`, `must_not`, `questions`, `final_stop`, and `criteria`. See `Draft journeys` for the rules.
- `checks` (optional): the rules that code decides for this case. The case hash covers them.

A contract declares the tool surface in a `surface` block. Every field is optional:

- `tools`: extra tool names for the task role.
- `mcp_config`: a `.json` file with the MCP servers.
- `agents`: `.md` files. The frontmatter `name` of each file must equal the file stem.
- `companions`: sibling skill directories. Declare each one as `../<name>`, with one non-hidden directory name. The runner rejects bare or nested paths with `contract-surface`. It also rejects duplicates, missing directories, symlinks, and the skill itself. The runner stages each companion read-only at `.claude/skills/<name>`. Its files enter every hash that the files of the skill enter.

Search never edits an agent file or the MCP config either. The contract cannot list them in `editable`.

Agent and MCP config paths are relative to the skill root.
The Claude task role runs every surface part.
The Codex task role runs only the `Agent`, `Write`, `Edit`, and `MultiEdit` tools. Its native file edit grants the last three, and `Agent` works only in a journey case.
Any other surface part on a Codex task role, and any surface part on a command task role, stops with `contract-surface-unsupported`.
The live preflight accepts only the declared names. It stops with `preflight-leak` on any other name.
The surface joins the environment reuse key.
MCP stdio servers run as children of Claude Code, outside the Bash sandbox.
The MCP config holds commands that the host runs, so search never edits it.

Any kind that uses the `journey` grader is a journey kind, and its name is free (for example `journey` and `journey-review`). Each kind keeps its own checks, gate, and rubric, and each case is graded by its own kind. The kind named exactly `journey` must use the `journey` grader, or the contract stops with `contract-kinds`.

The `journey` grader decides the `checks` of the kind and of the case first. A failed check records `gate-failed` and skips the gate and the judge.
The checks need the step log that only the `claude` and `codex` task adapters show.
Then the grader runs the command gate, when the kind has one.
The gate sees the case fixtures at the root, the agent files under `output/`, and the raw events in `trace/events.jsonl`.
A gate score of 0 or less skips the judge and records `gate-failed`.
Otherwise the judge sees the request, the brief, the transcript, the output files, the reference, and the task trace.
On the `claude` and `codex` harnesses, the `trace` field lists the task's messages and tool calls in order, each with its `turn`.
A tool call shows its input, its output, and whether it failed; a Codex command also shows its `exit_code` and a file change shows its diff.
The judge counts a step as done only when the trace, the transcript, or the output files show it. A claim in a reply is not evidence.
The trace shows the request position of a Claude step and the completion position of a Codex step.
A step whose order the events do not prove has an `order` field.
The value `overlap` means its span meets another step. The value `unknown` means a Codex item has no matching `item/started` event in its turn.
A Claude call with no result, or with an ambiguous one, stays open to the end of the stream, so each later step has `overlap`.
Each step inside an open call has `overlap` too. For example, each step of a subagent runs inside its `Agent` call.
A step of a Codex sub-agent has an `agent` field with the agent path. The judge learns what the field means only when a step has one.
Its text is not a reply to the user, so the reply checks skip it.
In `trace/events.jsonl`, each notification of a Codex sub-agent has the `agent` and `journey_turn` fields. A gate that counts `turn/completed` events must skip those with `agent`.
Put a required order, such as loading a skill before an edit or a fixed handoff sequence, in a `before` check. The judge cannot prove that order from the trace.
A `before` check stays open (`null`) when the `order` fields hide the order of its two steps. An open check does not fail the case.
When an unproven order must fail the case, put the order in a gate file. The gate reads the raw events in `trace/events.jsonl`. Compare the event where the first step ends with the event where the second step starts.
The runner redacts credentials in the judge trace. For values longer than 4,000 characters, the initial excerpt keeps the first 1,000 and last 3,000 characters.
The runner can shorten these excerpts again to fit the 48,000-character trace limit. It keeps the first and last steps and gives priority to delegation evidence in between.
The runner marks each gap with a separate `omitted_steps` count. The judge treats an order check that depends on omitted steps as unsupported.
The simulator never sees the trace. A `command` harness journey has no trace.

The judge of an ordinary case (`judge` or `hybrid`, no journey) gets a `trace` field with the shell commands from available completed command records, in event order.
The trace includes skill-load commands and lists only the command and its `exit_code`, not its output.
A non-zero `exit_code` reports an error, which may include a refusal. A null `exit_code` means no usable status was recorded.
Neither value alone distinguishes a failure from a refusal. A missing command does not prove that no attempt occurred, and a claim in the answer is not evidence.
The list is redacted and bounded like a journey trace. A holdout case gets the same list.
An `omitted_steps` entry counts records left out of the trace. It does not show which commands ran or did not run. A saved outcome does not keep the list.
The command trace and its judge instruction change `scoring_digest`, so a saved run from an earlier engine is not comparable with a new one.

The `simulator` role answers from the brief with `{reply, done}`.
It uses the judge role unless the harness configuration sets it.
It never sees `expected` or the rubric.

A journey case costs `max_turns * 2 + 1` calls for each evaluation.
The plan sizes the holdout gate from the sum of its case costs. It sizes each search call at the mean cost of the search runs: each train case once and each validation case twice.
The search of a journey run gets at least `460 // mean case cost` metric calls, so it can make about 8 proposals. A run with no journey case keeps 4 metric calls for each train case and 8 for each validation case. The plan still shrinks the search to fit the call and time ceilings.
It sizes each holdout retry at the costliest holdout case.
The reserve therefore covers one failed attempt of any case.
The reserve also holds `replay_calls`: one pass of the winner over the holdout, recorded under the `replay` arm.
A file that the seed MCP config runs is read-only.
The run stops with `contract-surface` when `editable` or the helper names such a file.
The default editable set leaves it out.
The check matches each file name in the config text, so it is best-effort.
It does not see a file that the config reaches through `cwd` and a bare name, or through an import.
Keep server scripts in a sibling companion, or out of the skill.
A manifest that mixes task and journey cases pays for each journey case only once, not for every case.
A run with any journey case shows a separate journey estimate line, with `calls`, `seconds`, `ceiling_calls`, and `ceiling_seconds`.
The runner asks for approval once. It stops with `budget-exhausted` at 1000 calls or 28800 seconds.
The plan charges 30 seconds for each call, or 15 seconds with 2 calls at once. The call cap therefore binds first, at 1000 calls.
The estimate records `seconds_per_call`. A run prepared with the earlier 60-second rate stops on resume: create a new run.
A run without a journey case keeps the limits of 200 calls and 7200 seconds. `--approve-budget N` above 200 raises its call cap to N, at most 1000, with 36 seconds for each call, at most 28800 seconds.

## Isolation and records

The built-in Codex adapter gives Codex an isolated home and an isolated configuration directory.
A temporary symbolic link references the existing login without copying credential bytes.
Candidate commands cannot access either authentication directory.
Cleanup removes the temporary directory and link.

Candidate commands use a deny-by-default filesystem profile and no network access.
The staged candidate is read-only. The task workspace is writable.
The runner disables external skills, user configuration, hooks, plugins, apps, and web search.
An existing administrator skill directory stops the Codex run.
The runner passes `--strict-config` to `codex exec` and `codex app-server`, so an unknown configuration key stops the call. Every behavior probe still runs.
The `claude` adapter runs `claude -p --setting-sources project` with `--tools Bash,Read,Skill` and `--strict-mcp-config`.
It applies the sandbox floor, denies host reads, and disables bundled skills. It turns off every foreign skill that a free inventory finds.
The harness reference that `SKILL.md` lists defines its preflight and login handling.
The runner rejects failed probes or missing discovery before inference.

The preflight, the search, the reflection calls, and the holdout gate share one persisted call budget.
Approval sets the limit: up to 200 calls and 7200 seconds, or up to N calls with `--approve-budget N` above 200. At most two model calls run at once.
A run with a journey case uses the larger journey limit. See "Journeys".
The deadline spans the whole run, including pauses between `run` commands.
Process-group cancellation enforces the deadline. The runner does not retry automatically.
Changed frozen inputs require a new run directory.

`run.json` holds the run checkpoint. `cases.json` holds the approved cases and the seed.
Each `outcomes` row is one case evaluation or one reflection call. A reflection row has `split: "reflection"`, no `case_id`, and no `transcript`.
Select the rows with a `case_id` before you measure transcripts. For example, `jq '.transcript | tostring'` gives the 4-character text `null` for a reflection row.
`summary` and `report.json` carry `contract_hash` and `contract_source`.
Exported outcomes carry `scores`.

Each outcome of a trial that ran holds `trace_summary`: what the task agent did, for task, journey, and code-scored cases. Exports carry it too.
It holds counts and the names of candidate files only. It never holds file content, a command, or another path.

| Field | Value |
| --- | --- |
| `agent_turns` | the messages that the task agent answered: 1 for a task case, one for each turn of a journey |
| `model_turns` | the model messages in the event stream, with those of sub-agents. Only the `claude` adapter reports them |
| `tool_calls` | the tool calls of each kind |
| `shell_commands` | the tool calls that ran a shell command |
| `skill_files` | one row for each read of a file of the target skill, in order: `path`, `bytes`, and `whole` |
| `other_reads` | the calls that read something else, such as a fixture, the load marker, or a search with the Grep tool |

`bytes` is the size of the output that the harness reports for the read, with any line numbers. `whole` is `true` when that output holds the full text of the file.
When one command prints more than one source, a file has its own size only when `whole` is `true`. In other cases its `bytes` is `null`.
A `null` value is unknown, not zero. A `Skill` call gives `null` for both, because its result does not hold the guide.
The `command` adapter reports commands without output. Its `tool_calls`, `other_reads`, `bytes`, and `whole` are `null`.
The summary reads the text of a command. It does not see a read by a script, or a path in a shell variable.
An outcome without a trial, such as `candidate-contract-rejected` or `evaluation-failed`, has no `trace_summary`. An older run record has none either.
Each run freezes a compatibility fingerprint in `run.json` as `compatibility`. `summary` and `report.json` carry it.
The fingerprint is the digest of `compatibility.fields`. The fields hold no case text.
The fields are `contract_hash`, `skill`, `adapter`, `task_model`, `judge_model`, `harness_options`, `edit`, `repeats`, `statistics`, `split_digest`, `scoring_digest`, and `leakage_digest`.
`harness_options` holds the effort of the task role, for each adapter. When the roles have different efforts, `role_efforts` holds the effort of each role.
`judge_model` is `null` when no case kind is judged.
`scoring_digest` covers the source of the scoring modules and of the judge trace renderer. Another edit to the search, run, or harness code keeps it.
`leakage_digest` covers the source of the leakage check. A change to a rule or a threshold starts a new cohort.
`run.compare(a, b)` names each field that differs between two run records.
It returns `("missing-fingerprint",)` when either record has no fingerprint.

The search checks every proposal for leakage before any task or judge call.
The denylist holds the request, journey brief, expected strings, case ids, and fixture names of the train and validation cases.
Holdout cases are never in it. The session rebuilds it on every open and never writes it to `run.json` or an export.
A proposal leaks when the text that it adds to a component, compared with the seed, matches one rule:

| Rule | Fires when the added text holds |
| --- | --- |
| `request-span` | a verbatim 8-word span of a request or journey brief (case-insensitive, edge punctuation ignored) |
| `expected-answer` | an expected string of at least 20 characters (whitespace squashed, case-insensitive) |
| `case-id` | a case id as a whole token |
| `fixture-name` | a fixture file name as a whole token, unless a seed file already holds it |
| `runner-term` | `wedge.toml`, `fromargs`, or `@new-cli` as a whole token in any letter case, when the run offers no `@wedge/` source and no `@new-cli` and no seed file holds the term |

Text that the seed already holds never fires a rule.
A leaking proposal scores 0 and makes no task or judge call. It records no outcome.
GEPA still counts each rejected evaluation against its metric-call allowance. A proposer that keeps leaking can end the search early with approved calls left.
Its feedback has `reason` and `rejected` set to `candidate-leakage-rejected`, plus the `rule` and the masked `request`.
The feedback holds no expected text.
`summary` and `report.json` carry `search.leakage_rejections`: the count of distinct rejected proposals per rule.
The runner saves the digests of rejected proposals per rule in `run.json` at each checkpoint, never case text.
A resumed run merges them back, so the counts cover the whole run.
The runner rebuilds the denylist from the frozen cases on every open and never writes it.

`summary` and `report.json` carry `usage_by_role` for the roles `task`, `reflection`, `judge`, and `simulator`.
Each role shows `outcomes`, `model`, `input_tokens`, `cached_tokens`, `output_tokens`, and `latency_seconds`.
`outcomes` counts the outcomes whose usage value for the role is a mapping. The sums cover only those outcomes.
An exact-json outcome has no `task_usage`, so its `usage` counts as task usage.
A `candidate-contract-rejected` outcome ran no task call, so it counts for no role.
A field is `null` when no outcome of the role carries a number for it. `simulator` has no latency.
On a journey case, the task `latency_seconds` includes the simulator turns.
A role without outcomes has a `null` model. A run without a simulator role reports the judge model for `simulator`.
`summary` and `report.json` also carry `calls_upper_bound`: the preflight claims (`preflight_calls` in the run record, kept across a resume), plus `case_calls` summed over the evaluate outcomes, plus one per reflection outcome.
A `candidate-contract-rejected` outcome made no call, so it adds nothing to the bound.
A run record from before `preflight_calls` has a `null` bound and no `usage_gap`.
When `calls` exceeds the bound, they add `usage_gap`: `calls` minus the bound. This flags calls that no outcome explains.
The bound counts each replay outcome with `case_calls`, like a holdout outcome.
`cost_usd` stays `null`. The run prices no spend.

Run records contain private local inputs.
Exports contain a candidate patch and measurements, not requests or expected answers.
A candidate can memorize training content. Therefore, every export remains private and local.
Review it before sharing. The runner never applies or installs a patch.

### Trace export

A run exports an OpenTelemetry trace when the standard OTLP variables name an endpoint.
Set `OTEL_EXPORTER_OTLP_ENDPOINT` (the runner adds `/v1/traces`) or `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT` (used as given).
The runner also reads `OTEL_EXPORTER_OTLP_HEADERS`, `OTEL_EXPORTER_OTLP_TIMEOUT` (milliseconds), their `TRACES_` forms,
`OTEL_SERVICE_NAME`, and `OTEL_RESOURCE_ATTRIBUTES`.
`OTEL_SDK_DISABLED=true` or `OTEL_TRACES_EXPORTER=none` turns the export off. Without an endpoint, the runner exports nothing.
The exporter uses only the Python standard library, so the archive needs no extra package.
It sends OTLP/HTTP with a JSON body for the `http/json` and `http/protobuf` protocols. It does not support `grpc`.
An unsupported protocol, a non-HTTP endpoint, or a failed export prints one warning on stderr. The run continues.

The trace has one `skillz.run` span. Each phase gets a `skillz.phase` span: `preflight`, `cases`, `search`, `holdout`, and `replay`.
The `search` span carries `skillz.stop_trigger`, `skillz.stop_reason`, and `skillz.retained_seed`.
Each case evaluation gets a `skillz.case` span with the case id, arm, split, candidate hash, score, and verdict.
Under it, `skillz.model_call` spans show the `task` call and, when the judge ran, the `judge` call.
Each reflection call gets a `skillz.model_call` span under its phase.
A model call span carries the role, harness, model, latency, and token usage. A judge span also carries the score, the verdict, and each criterion level.
A journey task span covers every turn. The simulator token counts sit on it as `skillz.simulator.*`.
The task span starts with its case, and the judge span ends with it: the outcome records their latencies, not their start times.
Spans hold no prompt, transcript, judge reason, file, or header value.


## Inspection helper contract

Run `python3 -I scripts/inspect-skill.pyz PATH`.
The `.pyz` is the `inspect-skill` target of `wedge.toml`. Its source is the `packages/skillz/src/skillz_inspect` package, a fromargs CLI.
Its input is a UTF-8 file of at most 262144 bytes.
It requires opening and closing frontmatter delimiters.

Success returns exit zero and one JSON object on stdout. Only the parsed JSON is guaranteed; the helper prints it indented.

- `schema_version`: `4`.
- `frontmatter_keys`: sorted unique, unindented lexical keys.
- `body_line_count`: lines after the closing frontmatter delimiter.
- `local_link_targets`: sorted local inline Markdown link paths.
- `long_sentences`: prose sentences over 25 words, each as `{line, words}`.
- `advisory_sentences`: prose sentences of 21 to 25 words, each as `{line, words}`.

The helper measures fence indent from list-item content, as CommonMark does.

The helper reports facts. It does not parse full YAML or compute task fitness.
It ignores external links and fragment-only links.
It rejects package escapes and symlinks without reading linked contents.
Failure returns exit three and an empty stdout.
The last non-empty stderr line is a fromargs error: `{"error": "inspect: <reason>", "exit_code": 3}`.
A missing argument returns exit two.

Each helper fixture expects output `schema_version` `4`.
A fixture declares `input`, `returncode`, and `output`, and may declare `error`.
A `null` output means an empty stdout. An `error` object must equal the JSON on the last non-empty stderr line.
A fixture without `error` leaves stderr unchecked.
The runner checks the sandbox setup on stderr first, apart from the fixtures.
Sandbox transports return the exit code, stdout, and stderr of each fixture command.
Under bubblewrap, the command writes its stderr to a file in a host temporary directory outside the workspace. The runner reads that file and removes the directory.
Only bubblewrap itself writes to the process stderr, so the command cannot forge a setup failure.

Independent positive and negative contract checks run inside the selected adapter's tool sandbox.
Candidate helper code never executes on the host outside that boundary.
Inspection grading requires exact JSON task results, candidate-load evidence, and an actual helper command.
Audit grading preserves the load and helper requirements, then checks evidence and uses the separate judge.
The output schema describes response shape only. It never includes the expected answer.

## Audit facts contract

Run `python3 scripts/skillz-experiment.pyz audit-facts DIRECTORY`.
The command reports the fixed rubric checks for one skill directory. It reports facts and never grades.
The `inspect-skill.pyz` output above does not change, and the command does not repeat its sentence checks.

Success returns exit zero and one JSON object:

- `schema_version`: `1`.
- `input`: the directory argument, as given.
- `checks`: a list sorted by `path`, `id`, then `line`. Each item is `{id, rule, path, line, status, detail}`.

The same input gives byte-identical output.
`path` is relative to the directory. `line` is a 1-based line in the file named by `path`, or `null` when no line applies.
`references.read-trigger` and `scripts.invocation-line` report `SKILL.md` as `path` and name the target file in `detail`.
`status` is `pass`, `fail`, or `not-applicable`.
`rule` names the rubric lens or layout section, then the number of the matching layout rule when one applies.
`detail` is a short fact for the finding.

| `id` | `rule` | Fails when |
|---|---|---|
| `package.skill-file` | `layout.skill-file` | `SKILL.md` is missing; no other check runs |
| `package.frontmatter` | `layout.skill-file` | `SKILL.md` has no frontmatter delimiters; no other check runs |
| `name.matches-directory` | `layout.name` | `name:` differs from the directory name |
| `name.format` | `layout.name` | `name:` is not kebab-case or exceeds 64 characters |
| `description.length` | `invocation` | `description:` is missing or exceeds 1024 characters |
| `frontmatter.syntax` | `layout.skill-file` | a top-level frontmatter line is not a supported `key: value` form; `line` names the first one |
| `frontmatter.known-keys` | `portability.1` | a key is outside the spec fields and the host extensions that the matrix lists |
| `user-only.canonical-flag` | `portability.3` | a skill sets OMP `hide: true` without `disable-model-invocation: true` |
| `sidecar.exists` | `portability.3` | a user-only skill has no `agents/openai.yaml` |
| `sidecar.implicit-invocation-off` | `portability.3` | the sidecar lacks `allow_implicit_invocation: false` as a direct child of the top-level `policy:` key |
| `model-policy.user-only` | `portability.10` | never; `detail` names which of `model` and `effort` a user-only skill sets, and neither is required |
| `model-policy.model-invoked` | `portability.10` | never; `detail` names which of `model` and `effort` a model-invoked skill sets, and neither is required |
| `body.token-estimate` | `information-hierarchy.9` | body bytes divided by 4 exceed 5000 |
| `body.arguments-variable` | `portability.4` | the body contains `$ARGUMENTS` |
| `body.skill-dir-variable` | `portability.5` | the body contains the `CLAUDE_SKILL_DIR` variable |
| `body.file-mention` | `portability.6` | the body contains an `@file` mention |
| `references.nested` | `information-hierarchy.9` | a reference links to another reference, or names its `references/` path |
| `references.orphan` | `information-hierarchy` | `SKILL.md` does not name the reference path as a whole token |
| `references.read-trigger` | `information-hierarchy.9` | the `## References` entry has no trigger word after its dash or colon |
| `scripts.invocation-line` | `deterministic-offload` | no body line names `scripts/<file>` as a whole token |
| `registration.readme-row` | `registration` | the repository README `## Skills` table has no row for the skill |
| `repo-local.internal-metadata` | `repo-local` | a repo-local skill lacks `metadata.internal: true` |
| `repo-local.claude-symlink` | `repo-local` | `.claude/skills/<name>` is not a symlink that resolves to the skill |
| `wedge.own-targets` | `wedge-first-class` | `wedge.toml` is not valid, or a source of an own target is unreadable; otherwise `pass` lists each own target as editable or frozen |
| `wedge.foreign-binary` | `wedge-first-class` | a `.pyz` file is below the skill and no own target builds it; `path` names the file |

A skill is user-only when it sets `disable-model-invocation: true` or OMP `hide: true`. Only a plain `true`, `True`, or `TRUE` counts; a quoted `"true"` is a string.
The frontmatter reader supports a plain key of letters, digits, `_`, and `-`, or a quoted key without escapes, then `:` and a space or the line end.
Indented lines, and `- ` items below an empty value, continue the field above them. Blank lines and `#` comments are skipped.
A quoted top-level key counts as its bare key. Any other top-level line fails `frontmatter.syntax`, and its indented lines join no field.
A check that does not apply reports `not-applicable`. Examples are a model-invoked skill for the sidecar checks and a skill without references.
Registration and repo-local checks also report `not-applicable` outside a repository.
Wedge checks report `not-applicable` when the project has no `pyproject.toml` or `uv.lock`, such as an installed copy of the skill.
The command finds the repository root by walking up for `.git`.
A repo-local skill lives under `.agents/skills/` and needs no README row.
One host table gives the repo-local link checks. Each host without project `.agents/skills` discovery adds one `repo-local.<host>-symlink` check for its project skill directory.
On 2026-11-29, Claude Code is the only such host, so `repo-local.claude-symlink` is the only link check.
The wedge checks read `wedge.toml` and the first-party sources. They build nothing and use no network.
They run when the skill has a `wedge.toml` or holds a `.pyz` file. A `wedge.toml` that is not valid gives one failed `wedge.own-targets` check. An unreadable target source also fails it.
A foreign `.pyz` bundle is a `.pyz` file below the skill that no own target builds.
A `.pyz` that a lower `wedge.toml` builds is own when that directory has no sibling `SKILL.md`. A nested skill has one.
The wedge edit limit counts characters with the same rule as the run planner.
The check tests each own target alone, because a run's combined budget depends on the targets it offers.
The check reads no SKILL.md or contract names. So it reports an oversized target with no own package as frozen, even when a run can edit the files that SKILL.md names.
An own target is frozen for the planner reasons in `### Editable sources`. Examples are a source file over 262144 bytes and an own package over the wedge edit limit.
The `wedge.own-targets` detail marks each frozen target. This is not a failure.
A `prose+cli` run cannot edit a frozen target. Use these checks to decide whether to wedge a skill before a run.
A reference listed nowhere in `## References` reports `not-applicable` for `references.read-trigger`.
A trigger clause is the text after the first dash or colon in the entry.
The clause passes when it contains one of: when, whenever, if, once, until, while, before, after, only, fire, need, absent, select, flag, opt.
It also passes when it starts a sentence or a `;` clause with read, load, use, run, open, or consult.
Variable checks scan the whole body. They skip only bare-token spans.
The `@` mention check skips fenced blocks and backtick spans. It counts a mention only when it starts with `./`, `../`, or `~/`, or ends in a file extension.
Orphan matching accepts the skill's own repo-relative prefix and `${CLAUDE_SKILL_DIR}/`.
The script check covers visible files directly in `scripts/`; it skips subdirectories and dot files.

The command parses only the frontmatter lines that the checks need. It does not parse full YAML.
The allowed key set matches the cross-harness frontmatter matrix; a test pins the two together.
Failure returns exit one with a JSON `error` on stderr.
The command reads each file as UTF-8 and rejects a file over 262144 bytes. The error names the file and the limit.
The command rejects a missing path, a file, a symlink input, and any symlink inside the package.
Quality stays in prose. The command cannot judge a trigger phrase, an output contract, or a description.

## Mode fixtures

The mode fixtures test the steps of `add`, `improve`, `wedge`, and contract drafting.
They also test the repository-local `skillz-self-update` skill.
The public cases live in `packages/skillz/tests/skillz_experiments/fixtures/mode/mode-fixtures.json`, so they never ship in the skill.
The self-update case lives in the repository's test fixtures, so it never publishes.

A fixture uses the version-one case manifest and adds a `target` block with one `command` kind per mode.
The `wedge` mode has one kind per outcome: `wedge-candidates`, `wedge-clean`, and `wedge-agent`.
The `improve` mode has two kinds. `improve` applies the approved findings.
`improve-propose` stops at the approval question and covers the audit-first flow.
Its cases supply Usage evidence for a declared tool that no run uses: fresh pack digests, a current audit report, or a stale audit report.
Its grader computes the package content id of the staged skill: the `git hash-object` of the `<blob id> <path>` lines of every package file, in path order.
It requires a reused audit only when the earlier report has that id.
Each case has these fields:

- `kind`: `add`, `improve`, `improve-propose`, `wedge-candidates`, `wedge-clean`, `wedge-agent`, `contract`, or `self-update`.
- `request`: the text that calls the mode. It names repository paths and never `output/`.
- `files`: the starting tree. It holds no grader.
- `expected`: a tree check or a JSON report. The grader never sees it. The offline tests read it.

The grader is a stdlib script that the kind's `gate` names, so the task never reads it.
The runtime stages the case files at the workspace root and runs the task there.
A task creates or edits files at their repository paths.
The runtime then snapshots the whole workspace, including the files that the task did not change.
The grader reads that snapshot under `output/` and prints `{"score": 0 or 1}`.
The grader compares each snapshot file with the staged file at the same path.
A new or changed file counts as written.
A staged file that is missing from the snapshot also counts as written, because the task deleted it.
The `wedge` graders require that `brief.md` is the only written file.

The offline tests run without a model.
They stage each case and apply a recorded golden output or a seeded-bad output.
They snapshot the workspace and grade it, so the tested path is the live path.
The `add` and `improve` tests also run `audit-facts` and `inspect-skill.pyz` on the same trees.
The tests pin the mode steps that each fixture depends on, so an edited step fails the matching test.

To add a case, follow these steps:

1. Add the case to the manifest with a unique `id` and `family`.
2. Put a grader script under `packages/skillz/tests/skillz_experiments/fixtures/mode/evals/gates/mode/` and name it in the `gate` of its kind. The script scores the golden output as 1 and the seeded defect as 0. Type-check it: `just build` covers it.
   A gate directory with sibling gate modules needs its own `executionEnvironments` entry in the root `pyproject.toml`.
3. Record the golden output and one or more seeded-bad outputs in the repository's mode-output fixture file. Record only the files that the task writes or changes.
4. Pin each step the case depends on in the step list of the mode-fixture test.
5. Run `just build`.

Keep exactly two `holdout` cases. Use `train` and `validation` for the rest.

The fixture JSON files are the source of truth. Edit them directly; no generator script exists.

No command runs these fixtures live, so they never run in `just build` or `just ci`.
The `run` command cannot load the fixture manifest. Its `target` block is a test convention, and the contract lives only in `evals/autoimprove.json`.
The offline tests cover them.
