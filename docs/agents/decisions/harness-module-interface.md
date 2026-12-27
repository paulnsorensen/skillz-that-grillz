# Harness module interface decisions

These records explain the planned shape of the experiment harness code in `packages/skillz/src/skillz_experiments/`. The approved spec is `specs/harness-module-realign.md` in the durable cheese corpus. It refactors PR 217 (sandboxed experiment runs across harnesses).

## Records

### ADR-001: Land the realign, the interface, and the witness as three stacked PRs  [status: accepted]

- **Context:** PR 217 was built on base 432afa5. Main then moved `skillz_experiments` to `packages/skillz` (#213) and changed the bundle flow (#215). The PR already had two review rounds.
- **Decision:** Rebase PR 217 onto main and force-push it (layer 1). Put the interface refactor in a second PR on the PR 217 branch (layer 2). Put the Gemini trace witness in a third PR on the layer 2 branch (layer 3).
- **Consequences:** Each diff is reviewable by itself. Layer 2 does not change behavior. Layer 3 is the only contract change. The force-push makes the old PR 217 review comments outdated.

### ADR-002: The harness slice owns the adapter contract  [status: accepted]

- **Context:** The `Transport` protocol and the credential kinds lived in the grading module `_evaluator`. `_doctor` read `ClaudeCode` internals. About nine `adapter == "claude" | "codex"` and `isinstance` branches sat outside the adapters.
- **Decision:** Create `skillz_experiments/harness/` with an `__init__.py` barrel as the only import surface. Move `Transport` into the slice. The four credential kinds go to the leaf module `harness/_check.py`, beside `credential_row`, so the adapters and `_transport` import them without a cycle. Tests may import slice internals for monkeypatch handles and for types the barrel omits. The barrel exports no credential constants, `Check`, or `HarnessName`. Claude stop codes sit behind `stop_kind`, which the barrel exports. Each adapter (`ClaudeCode`, `Codex`, `Command`) owns its host checks, credential kind, and capabilities. Outside code has no adapter-name or `isinstance` branches. `_evaluator` declares its own narrow protocol for the members `evaluate` uses and imports nothing from `harness`, which keeps the dependency one-way (`harness` → `_evaluator`). The Gemini reference wrapper goes to its own `skillz_experiments/wrapper/` slice. The shared Seatbelt `command_profile` is sandbox policy, so it lives in `harness/_seatbelt.py`, and the wrapper imports it through the harness barrel. `harness` never imports `wrapper`. `_protocol` stays shared between the two slices.
- **Alternatives rejected:** A shared `_transport` kernel outside the slice (it contradicts the user's choice). An adapter registry (three static adapters do not need one). A Seatbelt kernel outside both slices (the profile is adapter sandbox policy, and the barrel already gives the wrapper a one-way path).

#### Codex writable Git paths

The Codex adapter validates writable Git paths before every live launch. It creates real `.git` directories in the workspace and task TMPDIR. It rejects symlinks and other non-directories before it grants write access. The real directories prevent sandbox commands from replacing empty mount roots with aliases to protected `.agents` content. Pure configuration formatting creates nothing, including for synthetic fingerprint paths.[^codex-git-roots]

An empty TMPDIR `.git` directory does not establish a Git repository. AC-1 requires Git discovery to fail from fresh temporary subdirectories, not the absence of a `.git` ancestor. The user approves this clarification. The Linux regression uses the real Codex CLI without model calls. It checks both empty roots, unchanged protected content, and successful normal Git initialization. macOS mount behavior remains unverified.[^codex-git-tests]

[^codex-git-roots]: `packages/skillz/src/skillz_experiments/harness/_codex.py:135-154,204-209`; `packages/skillz/src/skillz_experiments/harness/_isolation.py:16-40`.
[^codex-git-tests]: `docs/agents/criteria/gh-305.md:7`; `packages/skillz/tests/skillz_experiments/test_codex_tmpdir.py:50-61,141-219`; PR #690 guard and contract approvals.

### ADR-003: A runner-side witness gates helper credit for command harnesses  [status: accepted]

- **Context:** A command harness reports its own trace. The Gemini wrapper accepts any printed `{` line as a tool event, so a model can earn helper credit without running the helper.
- **Decision:** For command harnesses, the runner stages a stub at each helper path. The stub writes a ledger line with a per-call nonce, the argv, and the exit code, then runs the real helper with `runpy`. Helper credit needs a matching ledger entry. Otherwise the run is `activation-rejected`. The run record gains `helper_witnessed`. `claude` and `codex` keep their CLI-stream traces with no stub.
- **Limits:** The stub runs inside the sandbox, so a model that deliberately forges ledger lines is not stopped. The witness stops accidental and lazy false credit. If the sandbox blocks the ledger write, the gate fails closed.

### ADR-004: The wrapper slice registers its own commands; the CLI names no vendor  [status: accepted]

- **Context:** `_cli.py` imported the Gemini wrapper by name and declared `harness-wrapper gemini` with the Gemini image in its signature. The wrapper is a reference program for the generic `command` harness, not an adapter. The core never depends on it. A sliced-bread review (issue 266) flagged the vendor name in the composition root.
- **Decision:** Choose option 2. The CLI creates the `harness-wrapper` group. The `wrapper` barrel exports `register(group)`, which adds one command for each reference wrapper to that group. The wrapper slice does not import the CLI framework at runtime. `_cli.py` calls `register` and contains no `gemini` name. A layout test fails when `_cli.py` contains the name `gemini` or imports anything from the wrapper slice other than the barrel and `register`. The package-wide facade test fails when any module outside the wrapper slice reaches a private wrapper submodule. A second layout test imports the wrapper barrel in a fresh interpreter and fails when `fromargs` or `cyclopts` is loaded.
- **Alternatives rejected:** A second entry point or `.pyz` (option 1). It adds a tracked 5 MB bundle, a wedge target, and a second command to ship. It also ends the one-bundle-is-its-own-wrapper recipe (`harness-recipes.md`). No change (option 3). It leaves the vendor name in the composition root.
- **Consequences:** The command line is unchanged: `skillz-experiment harness-wrapper gemini`. The CLI still lists the group. A user who wants no wrapper command needs option 1 later; the `register` seam makes that move small.

### ADR-005: Each adapter declares its capabilities as one data value  [status: accepted]

- **Context:** The capabilities sat in three class variables, a `hasattr(cls, "converse")` probe, and a step-renderer map keyed by adapter name. The stop messages named a harness by hand, and they disagreed: the evaluator said `claude` for a journey case, and the run said `claude or codex`.
- **Decision:** `harness/_capabilities.py` defines a frozen `Capabilities` value: surface tools, capture, conversation, step dialect, and run options. Each adapter class declares one as `capabilities`. `_roles.supporting(feature)` lists the adapters with a feature, and `run_with(names)` renders the fix. The barrel exports both. Each capability stop message renders its fix from them, also the role-option stop of a role file. The evaluator names no harness. `Harness.evaluate` stops before the evaluator runs: a journey case on a task role without conversation stops with `journey-unsupported`, and a capture kind on a judge role without capture stops with `contract-capture-unsupported`. A test renders the capability table in `skills/skillz/references/experiment-harness.md` from the code and fails on a difference.
- **Decision (preflight count):** A declared capability does not size the preflight. `Configuration.claude_preflight_calls` counts the roles that `ClaudeCode` serves (`_roles.runs_claude_preflight`), because that class makes the `PREFLIGHT_CALLS` live checks. A future adapter that declares `capture` claims no Claude preflight calls.
- **Decision (effort, 2026-12-27):** `efforts` and `sandbox_options` replace the one `run_options` field, because Codex takes an effort but neither sandbox option. `efforts` holds the accepted values. `Configuration.options(adapter, value)` is the one check of an option for an adapter: for a role file, the `run` flags, and a run record. Each Codex model supports its own subset of the values, so the Codex preflight reads `codex debug models` and stops before a model call. The run record keeps the key `claude_options` for every adapter, so that the compatibility fingerprint of a Claude run keeps its fields.
- **Alternatives rejected:** Keep the class variables and fix only the strings (the next adapter repeats the drift). An adapter registry (ADR-002 still holds: three static adapters need none). A generated docs table (a test pin is enough for three rows and keeps the docs hand-edited). A `preflight_calls` field in `Capabilities` (it is a cost of one class, not a feature that a stop message names).
- **Consequences:** A new adapter states its capabilities in one place. The command adapter protocol is unchanged. The barrel no longer exports `has_claude_sandbox` or `refuses_claude_options`; this is an intentional change of the internal module interface. A change to harness code changes the engine hash, so a run that an earlier runner froze does not resume.

_Source: PR #690 review, approved guard fix, and model-free Linux regression; harness-neutrality audit of 2026-11-29; PR #775 reviews · Updated: 2026-11-30_
