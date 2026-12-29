# Parallel quality gate

The quality gate uses bounded parallel check lanes and pytest workers.
Local verification remains incomplete on this shared Mac.
CI supplies Linux verification when this branch has a pull request.[^1]
Do not treat this implementation as a measured speed improvement.[^2]

## Commands

`just build` runs format fixes before checks.
`just ci` runs the same checks without format fixes.
`just test` runs test lanes.
`just test-fromargs [python]` keeps the optional Python version argument.[^3]

## Execution order

The scheduler runs the markdown and YAML format steps at the same time as one sync of all workspace packages, development groups, and extras.
The format steps write only root Markdown and tracked YAML, and the sync reads none of these files, because the root project is not a package.
A failed format step stops the gate before the archive build.
The packages share the root `.venv` and `uv.lock`.
Concurrent uv readers use `--no-sync` after that preparation.
Before launching the Skillz unit test lane, the full gate and the shard runner stage the pinned standalone CLI wheels and check their sizes and SHA-256 hashes.
The pytest fixture reads only the staged wheels. For a cold offline run, set `SKILLZ_TEST_OFFLOAD_WHEELS` to a directory with the pinned wheels.[^19]
With the default `GATE_JOBS` value, the first four lanes are the skillz-e2e, wedge, skillz, and fromargs pytest lanes.
The smaller test lanes start as these lanes finish.
Each failed lane prints its captured diagnostics.
The scheduler returns nonzero if any lane fails.[^4]

## Worker limits

`GATE_JOBS` sets the maximum concurrent check lanes.
`TEST_WORKERS` sets the worker count for each pytest suite.
Both settings default to four and require positive integers.
These limits are separate.
The four first pytest lanes can each start four workers at the same time.[^5]
When `TEST_WORKERS` is unset, the `skillz-pytest` lane gets half of the host CPUs, and never fewer than four workers.
This lane holds most of the skillz test time in `packages/skillz/.test_durations`, so it is the last lane to finish.
A 4-vCPU CI runner keeps four workers.
A set `TEST_WORKERS` value applies to every pytest lane.

## Shared-host limits

When `eatmydata` is on PATH, the five pytest lanes run under it.
`eatmydata` makes fsync a no-op for the lane process tree.
The skillz run records fsync each file and its directory, so concurrent gates cause a flush storm on one SSD.
These lanes write only below the gate temporary root, so a lost flush loses no persistent state.
The output marks each wrapped lane as `→ <lane> (eatmydata)`.
Set `GATE_EATMYDATA=0` to keep fsync.
The preparation steps and the standalone package modes always keep fsync, because `uv sync` writes the shared environment.
Tests that replace `os.fsync` still see their replacement.

`GATE_HOST_SLOTS` sets how many gates of one user on a host run their lanes at the same time.
The default is 2, and `0` removes the limit.
A gate takes a slot after preparation and holds it until its lanes finish.
Each slot is a `flock` lock on `$XDG_RUNTIME_DIR/skillz-gate/slot-<n>.lock`, or on `~/.cache/skillz-gate/slot-<n>.lock` when that variable is unset.
A gate that waits prints `… waiting for a host gate slot`.
The kernel releases the lock when the gate process exits, also after `SIGKILL`.
On CI, each job has its own runner, so a slot is always free.

With several agent sessions on one host, the default two slots still let the load average pass 60.
On 2026-11-29 and 2026-11-30, archive-build tests then hit the 120 s pytest timeout and passed when run alone.
Examples are `test_press_inspect_v4.py`, `test_run_search.py`, and wedge tests.
Set `GATE_HOST_SLOTS=1` for a gate that an agent runs on a shared host.[^15]

## CI lane split

`GATE_SKIP` holds a comma list of lane names that the scheduler skips.
An unknown name fails before any work.
The CI `gate (just ci)` job skips `skillz-e2e-pytest`, `skillz-pytest`, and `wedge-pytest`.
Eight parallel `skillz shard (<n>/8)` jobs run those three lanes through `just test-skillz`.
The required `skillz tests` check passes only when every shard passes.
Before the original split, the two skillz lanes set the full wait on all 12 sampled pull-request runs.
The median full wait was 560.5 seconds.[^10]
Local `just build` and `just ci` leave `GATE_SKIP` unset and run every lane.

`GATE_SHARD=<index>/<count>` applies only to `run_gate.py skillz`; another mode or a malformed value exits 2.
Each shard runs its wedge group after both skillz lanes finish, so wedge does not compete with the timed tests.
Wedge uses the same split without a durations file and contributes coverage but no skillz timing data.

Each skillz lane runs one pytest-split group: `--splits <count> --group <index> --splitting-algorithm least_duration`.
`least_duration` gives each test, longest first, to the group with the smallest sum of durations.
The durations come from the committed `packages/skillz/.test_durations` file.
A test without an entry gets the mean duration of the tests that have entries.
pytest-split selects after the conftest hooks, so the marker checks still see every collected test.
Each lane stores the durations of the tests that it ran in `$GATE_COVERAGE_DIR/durations/<lane>.<index>of<count>.json`.
A stored duration is the sum of the setup, call, and teardown phases.
Each shard job uploads its files as the `durations-shard-<n>` artifact.
The `coverage` job merges them with `merge_durations.py` and uploads the result as the `test-durations` artifact.
The merge fails when a test is in two shard files.
Each lane also writes a JUnit report, `<lane>.<index>of<count>.xml`, beside its durations file.
The `coverage` job then runs the time ratchet, `check_test_durations.py check`, on the merged file.
It fails on a test file above its ceiling, and when the merged file holds fewer test ids than the JUnit reports count.
Local `just build` and `just ci` print the same per-file report from the committed file and do not fail on it
(`docs/agents/decisions/quality-ratchets.md` ADR-006).
The first committed file gives each test the same value, so that split balances by test count
(`docs/agents/decisions/quality-ratchets.md` ADR-004).
A new or renamed test file has no committed duration, so only the CI `Check test times` step measures it.
Local `-n0` time underestimates CI time: in PR #758, one e2e test took 2.16 s locally and 15.29 s on CI (about 7x).
A packaged-CLI test took 5.1 s locally and 21.7 s on CI (about 4x).
Keep a new skillz test file at about 2.5 s of local `-n0` time to stay below the 20 s default ceiling.
Split a slow parametrized test into one file for each row, because the ceiling applies to each file.
On 2026-11-29, the ratchet failed on main for a reason that a local run could not show.
Before PR #780, CI ran Python 3.12, where coverage used its C tracer, while local runs used Python 3.15, where `sys.monitoring` is the default.
PR #780 sets `core = "sysmon"` and records the reason in `docs/agents/decisions/quality-ratchets.md` ADR-002.[^16]
The `refresh test durations` workflow refreshes the committed file each Monday and on `workflow_dispatch`.
It reads the `test-durations` artifacts of the last three green `validate` push runs on main.
`refresh_durations.py` gives each test of the newest run its maximum seconds over these runs.
It writes that map to the file when the map differs.
It then lowers the improved time ceilings from the slowest of the runs for each test file.
With fewer than three runs, it does not lower a ceiling.
On no change, the run logs `no change` and opens no PR.
On a change, the run force-pushes `chore/refresh-test-durations` and opens or updates one PR against main.
When `GITHUB_TOKEN` opens or updates the PR, its `pull_request` workflow runs require approval.
A user with write access can select **Approve workflows to run** in the PR merge box.[^18]
The scheduled runs of 2026-11-09, 2026-11-16, and 2026-11-23 failed with `REFRESH-NO-PR` (`docs/agents/decisions/quality-ratchets.md` ADR-004): they pushed the branch, but `GITHUB_TOKEN` cannot open the PR.
The fix is the repository setting that lets GitHub Actions create pull requests; the next refresh with a change then opens the PR itself.
Until then, a human can open a PR from the pushed branch and merge it; otherwise the committed durations stay stale.[^17]
One unsharded `skillz tests` job took 478 to 509 seconds on four runs.
The 4-vCPU runner was CPU-bound: a tmpfs on `/tmp` saved about 3 percent.
With four shards, the shards took 87 to 157 seconds and the full wait was 164 seconds.
The [six-shard run with Wedge](https://github.com/paulnsorensen/skillz-that-grillz/actions/runs/52021924081) finished its last shard 108 seconds after the gate job.
Eight shards spread those tests across two more standard runners.

## Merge queue title validation

Mergify tests queued changes with temporary draft pull requests.
PR #595 passes source title validation, but queue draft #598 fails on its generated title.[^11]
Dependabot already uses a valid Conventional Commits title, so rewriting its commits does not fix this failure.

The title workflow exempts only Mergify-owned bot drafts on this repository's `mergify/merge-queue/` branches.
It retains the required `conventional commits pr title` check and skips only the semantic-title action.
Normal pull requests still use the pinned semantic-title action.
Title edits rerun the separate title workflow, not code validation.
Code checks remain unchanged for queue drafts.[^12]

## Resource ownership

The scheduler creates a unique private short directory under `/var/tmp`.
It sets child `TMPDIR` to this owned root for every gate mode and restores the caller value when the gate returns.
Each pytest suite receives a separate base directory and cache.
Short bases avoid the Mac Unix-socket path limit after xdist adds worker directories.
The scheduler stops owned process groups before it deletes the temporary root on interruption.[^6]

Before preparation, every gate mode fixes an absolute `UV_PYTHON_INSTALL_DIR` for its children.
A nonempty caller value selects the root, including the value that CI exports.
Otherwise, the scheduler queries `uv python dir` under the original home and preserves that result.
Failed discovery or empty output stops the gate before preparation.
Tests can then assign private `HOME` values without changing ordinary compiler storage.
The scheduler sets `UV_PYTHON_INSTALL_BIN=0` to prevent compiler installation from creating user bin links.
Existing archive preparation provisions the compiler matrix; the scheduler adds no installation step.
Tests that deliberately override the compiler root still use their isolated cold roots.[^13]

### Codex sandbox commands and temporary Git markers

The former shared `/tmp` test base could report `preflight-leak` for `/tmp/.git` during concurrent Codex sandbox commands.
On this Linux host, a controlled sandbox command exposes a temporary Git marker to host processes.
The host marker disappears when the sandbox command exits.
The real Claude ancestor check rejects the marker while present and passes after removal.[^14]

The scheduler now uses its owned `/var/tmp` root for test bases and child temporary files.
The `short_tempdir` fixture uses child `TMPDIR` and keeps real preflight Unix-socket paths short.
A `TMPDIR` too long for the socket path falls back to `/var/tmp`.
This avoids the shared `/tmp` marker without changing sandbox or ancestor checks.
Keep all gate lanes and ancestor checks enabled.
Changing `TMPDIR` alone would not have moved the former fixed `/tmp` test base.
Do not delete a shared Git entry without ownership evidence.

A direct pytest run does not use the scheduler root, so its test directories can be below `/tmp`.
The `host_login` fixture therefore hides the directories above `tmp_path` from the Claude workspace checks.
This also covers a group-writable `TMPDIR`, which `mkdir` makes under umask 002.
One test in `test_claude_git_ancestor.py` runs the unbounded walk of production.

A private `/tmp` bubblewrap wrapper is not a verified workaround on this host.
Its nested sandbox cannot create a namespace under the host security policy.
Do not weaken that policy or replace the real boundary checks.

## Dependencies and artifact keys

pytest-xdist remains a development dependency in both workspace packages.
Runtime dependency declarations remain unchanged.
The root lock records the changed development dependencies.
The cheese-cave example key changes because its key includes the root lock.
Its bundled content digest remains unchanged.[^7]

## Verification limits

The repeated timing benchmark is cancelled during its warmup.
It supplies no completed sample or green baseline.
After rebase onto `43a9dbe`, the local wedge pytest lane reports 22 failed, 2864 passed, and 47 skipped.
All other gate lanes pass.
The socket-path failure passes after the short-base correction.
The remaining failures have no completed local baseline comparison.
Do not label them pre-existing or weaken runtime guards to hide them.[^2]

### Process termination observation

The first changed-tree Linux CI run reports one failure, 2914 passed, and 18 skipped in wedge pytest.
The process-group test observes descendant state `R` immediately after termination instead of expected state `Z`.[^8]
The approved test correction polls for up to two seconds with a monotonic deadline.
It retains disappeared-process success, the final zombie-state assertion, and the unchanged 0.5-second runtime timeout.
A still-live descendant fails after the observation deadline.[^9]

## References

[^1]: .github/workflows/validate.yml:3-6,16-60. The workflow runs on pull requests or pushes to main.
[^2]: .context/parallelism/run-plan.md; .context/parallelism/gate-failures.md:43-55. These local evidence files are gitignored.
[^3]: justfile:1-34.
[^4]: .github/scripts/run_gate.py:110-161; pyproject.toml:17-24.
[^5]: .github/scripts/run_gate.py:164-172; CONTRIBUTING.md:60-65.
[^6]: .github/scripts/run_gate.py:69-85,198-212,527-594; .github/scripts/test_run_gate.py:368-408; packages/skillz/tests/skillz_experiments/test_claude.py:2292-2315,2513-2529.
[^7]: packages/wedge/pyproject.toml:37-38; packages/fromargs/pyproject.toml:28-29; uv.lock; packages/wedge/src/wedge/_key.py:137-157.

[^8]: [Linux CI run 38102417849](https://github.com/paulnsorensen/skillz-that-grillz/actions/runs/38102417849); .context/parallelism/linux-ci-failure.log. The local log is gitignored.
[^9]: packages/skillz/tests/skillz_experiments/test_runtime.py:14-32; .context/parallelism/implementation-contract.md:55-64. The user approves the test-only correction and CI rerun.
[^10]: validate.yml pull-request runs 39095534699 to 39102429986, initial attempts; .cheese/ci-optimize/validate-pr/BEFORE.json. The local evidence file is gitignored.

[^11]: [Mergify dequeue report for PR #595](https://github.com/paulnsorensen/skillz-that-grillz/pull/595#issuecomment-6554300944); [failed queue title check](https://github.com/paulnsorensen/skillz-that-grillz/actions/runs/41279938830/job/124769619836).
[^12]: .github/workflows/pr-title.yml; .github/workflows/validate.yml; .github/scripts/test_pr_title_workflow.py. The user approves this narrow queue exception on 2026-11-01.
[^13]: .github/scripts/run_gate.py (`_pin_compiler_root`, `main`, `_environment`); .github/scripts/test_run_gate.py; packages/skillz/tests/skillz_experiments/conftest.py:114-138; decisions/wedge-skill-packaging.md (ADR-014).

[^14]: Local gate investigation, 2026-11-11, PRs #691 and #725. Five controlled sandbox calls accompany six observed marker cycles. All six present states fail the real `check_ancestors`; all six absent states pass. packages/skillz/src/skillz_experiments/harness/_claude/_login.py:250-265.

[^15]: Local `just build` runs for PRs #775 to #778 on 2026-11-29 and 2026-11-30, while other agent gates ran on the same Linux host.
[^16]: [PR #780](https://github.com/paulnsorensen/skillz-that-grillz/pull/780). `test_budget_cap_run.py` took 43.90 s on main run 46322847672 (C tracer) and 6.19 s on PR #780 run 46345864928 (`sysmon`).
[^17]: Workflow `refresh test durations`, runs 42633586060, 43881036994, and 45216877253.
[^18]: [GitHub Docs: Triggering a workflow](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/trigger-a-workflow).

[^19]: [PR #891](https://github.com/paulnsorensen/skillz-that-grillz/pull/891). See `.github/scripts/run_gate.py` and `packages/skillz/tests/skillz_experiments/offload_wheels.py`.

_Source: Approved parallel-build contract, workspace rebase, local verification, Linux CI finding, approved queue-title exception, Linux sandbox-marker reproduction, 2026-11-13 gate-temp fixture regression, and the 2026-11-30 gate and refresh-workflow observations · Updated: 2026-11-30 · Supersedes: immediate descendant-state observation_
