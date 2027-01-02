# Offload fixed work to a CLI

Use Find before recommending an offload in `improve` or `wedge`.
For approved edits to existing helpers without an offload, use only [Verify helpers with pytest](#verify-helpers-with-pytest).

**Iron law:** no CLI without an explicit behavior contract and a verified invocation line.

## 1. Find

Look for repeated parses, validations, counts, filters, sorts, projections and decisions with fixed rules.
A bundled script without an output contract is also a candidate.
Keep ambiguous language, judgment and user choices in prose.
Reuse an existing command when it already satisfies the contract.

**Who decides the route?** When input and state determine the next step, consider a tested rule.
Pass the original bounded input, not a route the model chose.
Read only the trusted state the rule needs. Keep secrets out of arguments and output.
Apply the explicit grammar and defaults, look up exact matches and check preconditions.
Return only the next action (`next`), a question (`ask`), or a reason to stop (`blocked`).
A route neither grants permission nor proves success. Keep approvals, side effects and result verification separate.

**Is it cheaper?** Estimate net token cost separately for common cases and exceptions.
Count the loaded instructions, model work and raw output the change removes.
Subtract the cost of the command, state collection and transfer, output, extra tool calls and their wrappers.
Weight the estimates by request frequency when known. Otherwise, report each estimate separately.
Decline a token-only offload if it breaks even, costs more or just formats a decision the model still makes.
Shorter prose or JSON is only a proxy. Claim savings only from measured total tokens on comparable completed runs.
Report quality separately. Verify that the helper ran before you credit it with savings.
Loading the skill or getting the right answer does not prove that the helper ran.

## 2. Contract

Write seven fields before you edit: command, inputs, output shape, ordering with tie-breaks, empty result, errors, and side effects.
Name the prose that stays and the target line that will call the command.

## 3. Implement

Use fromargs by default. Decide how to deliver the CLI before you choose a fallback (§ 4).
Read the fromargs contract. For one new command, use the bundled `scripts/fromargs.pyz init`.
Pass `--handler FILE.py` to wrap one typed function. Otherwise replace the starter's line counter.
For named subcommands, adapt `assets/records.py`. Both paths supply PEP 723 dependency metadata.

1. Keep the CLI noninteractive with explicit inputs and concise generated help.
2. Validate domain constraints, not only argument types.
3. Sort results explicitly, including tie-breaks.
4. Return data from handlers; let fromargs serialize it.
5. Return a top-level sequence when decorator truncation is appropriate.
6. Use a bounded default. Document how callers request complete output.
7. Keep diagnostics off stdout.
8. For writes, define authorization, preview behavior, and retry safety before you implement them.

The `records.py` template counts nonempty, stripped UTF-8 lines.
It sorts by descending count, then by case-sensitive value.
Its output limit does not bound input size or computation.
For large inputs, define and test a separate resource limit.

If the user rules out fromargs or no delivery path supports it, use stdlib `argparse` with `python3 -I`.
A shell pipeline over existing binaries is also acceptable.
Keep the same contract: one JSON document on stdout, and one JSON error line on stderr.
Use exit status 2 for a usage error and 3 for a failed input contract.

Inside an experiment run (`--edit prose+cli`), fromargs stays the default for each wedged Python source.
The run can change the command-line interface of a script. Every caller and every `SKILL.md` or reference mention must change to match.
Only two cases keep a different helper:

- A non-Python helper, such as a shell script, keeps its language.
- A Python helper may be a stdlib `argparse` helper only when the skill has no `wedge.toml` that can build a fromargs target.

The `@new-cli` component is the in-run way to add a fromargs target.
The experiments reference describes `@new-cli`.

## 4. Deliver

By default, wedge each supported CLI. Honor explicit constraints without asking users to opt out.
Check these requirements before proposing delivery:

- The target repository has a uv project with `pyproject.toml` and a committed `uv.lock`.
- The build host has `uv` on `PATH`. The installed archive needs Python 3.11 or later, not `uv`.
- Every dependency is a pure-Python wheel without a platform marker.
- No dependency is a path or URL requirement.
- fromargs resolves: it is in the project's `pyproject.toml` and `uv.lock`, or the manifest vendors it through `include`.

A dependency write changes the target's `pyproject.toml` or `uv.lock`.
Name each change and get approval before editing either file. Selecting a candidate does not authorize dependency writes.
Wedge each CLI from its own directory, as `<skill>/<cli>/wedge.toml`; the wedge packaging reference shows the layout.

A CLI that runs an external binary through a subprocess can still be wedged.
Read the wedge packaging reference before you create a manifest or run the builder.
Then run `wedge bundle`, and verify the installed path.

If a custom build is blocked, ship the reviewed Python source and one shared runtime per skill.
Use this path for helpers that import only fromargs and the standard library.
Name the runtime and every external binary the helper calls in the delivery plan.
To install a new runtime, the file system that holds `scripts/` must support hard links.
Check that each binary runs on the target host. In an existing `scripts/` directory, run:
`python3 -I "$SKILLZ/scripts/fromargs.pyz" runtime "$SKILL_DIR/scripts"`.
Record the SHA-256. The command reuses identical bytes and refuses a different file.
Track both files in Git, even if Git ignores archives. An experiment stops when `SKILL.md` names a runtime that is missing or that Git ignores.
The check reads `SKILL.md` only. It accepts the path relative to the skill directory, also after `./`, `$SKILL_DIR/` or `$CLAUDE_SKILL_DIR/`.
The variable can have braces, and a double quote can close before the slash.
Test the delivered pair without Skillz, uv, network access or installed packages.

“Do not bundle” rules out both a custom build and shipping the runtime.
For this constraint or extra dependencies, use PEP 723 only if the host supports uv and the user permits dependencies.
If the user requires the standard library, or no supported delivery remains, use the fallback in § 3.
Write each call site in the target `SKILL.md` relative to its skill directory, as the table shows.
The wired step tells the agent to resolve that path against the loaded skill directory (§ 5).

| CLI | Invocation line | Host needs |
| --- | --- | --- |
| Shared runtime | `python3 -I scripts/fromargs.pyz run scripts/<name>.py` | Python 3.11 or later and any binaries the helper calls |
| Unpackaged fromargs | `uv run --script scripts/<name>.py` | `uv`; network or prepared cache |
| `argparse` | `python3 -I scripts/<name>.py` | Python 3.11 or later |
| Shell | `bash scripts/<name>.sh` | the binaries it runs |

For unpackaged fromargs, the PEP 723 block pins `fromargs>=0.2,<0.3` and every other dependency.
State the specific blocker or user constraint that prevented packaging.

Do not silently copy shared libraries or change shared dependencies.
Do not claim that installing wedge creates the required project.
In this repository, do not change the `packages/fromargs` closure to make packaging pass.

### Prove the delivered CLI

1. For a wedged CLI, build a local archive before running tests.
2. Follow [Verify helpers with pytest](#verify-helpers-with-pytest). Compare repeated outputs for the same input.
3. Test default truncation and `--full` separately.
4. For a wedged CLI, run the installed `scripts/<name>.pyz`, not the source file.
5. For a wedged CLI, change the source and confirm that `wedge bundle --check` reports a stale archive. Then restore the source.
6. Run the project's canonical gate and inspect the final diff.

### Verify helpers with pytest

Use these steps after approval. Skip them when the change has no helper.
These steps test helper behavior, not the skill's instructions.

1. Name the test prerequisites: Python with pytest, the helper's usual runtime, and any local build, archive, or cache.
   Prepare them before the test run, not during it.
   For `uv run --script`, use a prepared cache and set `UV_OFFLINE=1` when the test runs the helper.
   For a wedged CLI, run the archive that `wedge bundle` built.
   For the shared runtime, run `python3 -I scripts/fromargs.pyz run scripts/<name>.py` with the delivered runtime.
2. Save tests in `<skill>/tests/test_<helper>.py`. Use a valid Python module name. Do not add `tests/__init__.py`.
   If it already exists, use a unique filename such as `test_<skill>_<helper>.py`.
   Otherwise two packages can load the same test module and hide a failure.
   Resolve the helper path from the test file. Run the documented command from a temporary directory outside the source checkout.
   Check output and exit status for valid, empty, and invalid input where applicable.
   For routing, test defaults, exact matches, ambiguous input and failed preconditions. Check that planning causes no side effects.
   Use local inputs. Do not use models, credentials, or network access.
3. Run pytest on only the new or changed test files in the approved scope.
   Report pass, fail, and skip counts separately from live eval results.
   If a prerequisite is missing, name it and say how to provide it, including pytest itself.
   If the helper cannot run offline after preparation, report it as blocked and say what must change.
   If an intended test fails, skips, or does not run, report the cause and the fix. Do not claim verification.
4. Inspect the target repository's CI, even if local verification was blocked. Follow each relevant job through scripts or task runners to its test command.
   Check triggers, path filters, working directories, and pytest discovery settings against the saved test paths.
5. Report CI coverage separately from test results. Cite the workflow, job, and resolved command when available:
   - **Covered:** The job selects these tests when the skill changes. This does not prove that CI passed.
   - **Missing:** No job selects them. Name the exclusion or state that no CI exists.
   - **Unverified:** You cannot tell. Name the missing evidence, such as an external workflow or collection log.
6. Print the CI command for the project's actual skills root. Include the runtime and preparation steps.
   For missing coverage, propose the smallest change to an existing job, or a test step if there is no job.
   Ask for separate approval before changing CI.

For example, save this as `tests/test_cli.py` for a standard-library helper that counts input lines:

```python
import subprocess
from pathlib import Path


def test_counts_lines(tmp_path: Path) -> None:
    helper = Path(__file__).resolve().parents[1] / "scripts/cli.py"
    result = subprocess.run(
        ["python3", "-I", str(helper)],
        input="a\nb\n",
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
        timeout=10,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "2\n"
```

For a trusted `skills/` root, run this command in Bash from the project root:

```bash
python -m pytest --import-mode=importlib skills/*/tests
```

Bash expands the test directories on each run. With plain test directories, pytest can collect the same filename under different skills.
Use the actual path, such as `.agents/skills/*/tests`, if the root differs. CI does not need Skillz.

## 5. Wire

Replace the prose step with the invocation line and the output contract.
Show the path relative to the target's `SKILL.md`.
Add one sentence that tells the agent to resolve `scripts/` against the loaded skill directory, not the shell working directory.
State when to run the command and the recovery action for each error status.
Keep judgment in prose. Remove the rules that the helper now applies.
Tell the agent to run the CLI, not to read its source on each use.

## Red flags

Stop when you see a hand-copied helper archive, a handler-owned `--full`, or an assumed dependency installation.

| Rationalization | Why it fails | Required action |
| --- | --- | --- |
| "Copy the archive; it already runs." | Nothing ties a hand-copied `.pyz` to its source, so nobody can verify or rebuild it. | Keep the source and manifest in the skill, and run `wedge bundle`. |
| "The handler needs a full flag." | fromargs reserves `--full` and `--json`. | Use decorator limits and the global flags. |
| "The parser makes it deterministic." | Types do not define domain validation or ordering. | Validate constraints and sort explicitly. |
| "A mapping containing rows is bounded." | Decorator limits do not truncate nested sequences. | Return a top-level sequence or bound the mapping explicitly. |
| "Wedge can package any Python project." | Its builder needs a uv project with `uv.lock` and a pure-Python wheel closure. | State the blocker and follow § 4. |

## Completion report

Report the extracted behavior, the command contract, the delivery, and the changed files.
Report the verification results.
When the run did not wedge, report the reason.
For a wedged CLI, report the results of `wedge bundle --check` and of the installed run.
