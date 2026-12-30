# Architecture gate decisions

These records explain the slice guard (`.github/scripts/check_slices.py`) and the depth ratchet (`.github/scripts/check_depth.py`).
Both tools read `slices.toml` through `.github/scripts/slice_map.py`.
They are Python ports of two prototypes in paulnsorensen/sliced-bread-architecture: sliced-bread-guard (PR 69) and sliced-bread-depth-ratchet (PR 71).

## Records

### ADR-001: Port the guard and the ratchet to a Python `ast` backend  [status: accepted]

- **Context:** Both upstream prototypes support TypeScript only. The guard uses dependency-cruiser, and the ratchet uses the TypeScript compiler API. This repository has only Python source.
- **Decision:** Keep the upstream rule IDs, metric keys, file formats, and commands. Replace the backend with the standard library `ast` and `tokenize` modules. The tools are scripts in `.github/scripts/`, like `check_architecture.py`, and `just build` runs them as the lanes `slice-guard`, `slice-guard-tests`, `depth-ratchet`, and `depth-ratchet-tests`.
- **Consequences:** No Node toolchain enters the gate. The guard has no `detect`, `generate`, `wire`, or `prove` command: the gate wiring is in `run_gate.py`, and the test suites plant one violation per rule, which replaces `prove`.

### ADR-002: The slice map covers the `src/` trees of every workspace package  [status: accepted]

- **Context:** `[policy] roots` decides the SB-04 inventory. AGENTS.md lets a test import slice internals.
- **Decision:** The roots are the four `packages/*/src` trees. Each workspace package is a slice with its `__init__.py` as the crust. The six `skillz_experiments` slices are slices. The `skillz_experiments` root modules are two spine nodes: `skillz-core` (the `KERNEL` modules of `test_layout.py` plus the root modules that they import) and `skillz-app` (the CLI modules that import the slices). Tests are outside the roots, so SB-05 has no Python counterpart.
- **Consequences:** A new root module fails SB-04 until a human maps it in `slices.toml`. A new `packages/*/src` tree that `[policy] roots` does not list is an input error (exit 2). The inventory walk does not follow symlinks, so a symlinked directory or `.py` file under a root fails SB-04. The guard overlaps `test_layout.py` and `check_architecture.py`; those checks stay, and the overlap is intentional. The adoption baseline `sbguard-baseline.json` is empty, because the tree had no violation.

### ADR-003: The depth ratchet runs in `block` mode  [status: accepted]

- **Context:** sliced-bread-architecture ADR-003 makes numeric thresholds advisory. The upstream ratchet defaults to `report` and lets a repository opt in to `block` in its baseline.
- **Decision:** The owner opted in: `depth-ratchet.json` sets `"mode": "block"`. A block compares a slice only with its own baseline. The 200-statement and 50% size-aware rule stays advisory.
- **Consequences:** A change that makes a slice shallower fails `just build`. A human raises a cap only for a deliberate trade-off and says why in the PR. `check_depth.py diff-baseline --base <ref>` lists each loosening for the reviewer.

#### PR 691 merge exception

The owner approves `run.M09.public_surface` increasing from 10 to 11 on 2026-11-10.[^pr-691-surface]
The merged facade retains the used `watch` and `frozen_targets` exports.
The watcher CLI uses `watch`; validation uses `frozen_targets`.[^pr-691-callers]
All other depth limits stay unchanged.

### ADR-004: Python metric definitions differ from the TypeScript definitions  [status: accepted]

- **Context:** The upstream metrics depend on TypeScript syntax and on a dead-code reachability graph.
- **Decision:** A logical statement is an `ast.stmt` inside a function body, without nested `def` or `class` lines and docstrings; a lambda counts 1. Complexity adds `if`, ternary, loops, `except`, non-wildcard `case` and its guard, each extra boolean operand, each comprehension `for` and `if`, and each parameter default. M09 counts the names of a literal `__all__` (an `Assign` or `AnnAssign`), else the public top-level names. A crust that computes `__all__`, or that names it in any other statement (such as `+=` or `.extend`), is an input error. M12 counts imports and attribute uses through the crust module from files in other nodes. Dead internal code stays in the denominators, because the Vulture lane removes dead code.
- **Consequences:** Measurement version 1 holds these definitions. A definition change increments `MEASUREMENT_VERSION`, and `check` then refuses the old baseline until a human re-baselines.

### ADR-005: SB-07 reads the baseline at the base commit  [status: accepted]

- **Context:** SB-07 fails when the guard baseline grows or is deleted. It needs the base commit.
- **Decision:** `check --base auto` uses `$GATE_BASE`, else `HEAD^1` in GitHub Actions, else the merge base with `origin/main`. The CI gate job checks out with `fetch-depth: 2`; in a pull request run, `HEAD^1` of the merge commit is the base branch tip.
- **Consequences:** A clone without `origin/main` must set `GATE_BASE`. The guard is an input error (exit 2) when it cannot find the base. A base without `slices.toml` marks the adoption change, which may add the baseline.

### ADR-006: Allow one run planning export and one public-surface cap change  [status: accepted]

- **Context:** The shared preview needs a public run planning seam. M09 counts facade exports, not methods on an exported class.[^free-plan-m09]
- **Decision:** F-17 permits `run.plan` and raises only `run.M09.public_surface` from 11 to 12.[^free-plan-guard-choice]
- **Alternatives:** Hide or remove existing exports to fit the cap. This changes existing interfaces.
- **Consequences:** Keep existing exports and every other guard unchanged. F-18 permits offline parsing, not another guard change.
- **Consequences:** This allowance applies to the pinned base only. It does not permit another increase.

[^free-plan-m09]: .github/scripts/check_depth.py:125-158,212-220 at 47cf6e548d6d90a58107338da99f91ea4fdc3058; ADR-004 on this page.
[^free-plan-guard-choice]: User decisions F-17 and F-18, Mold session 2026-11-11. Compared main fdacc3a65a399131ec68ab1b340e8662b49f711a. Reviewed original contract: `specs/skillz-free-plan.md`, SHA256 `ca378af4abc15df71fd305946848477730565a975ba59513b8865a0cc11de645`.

### ADR-007: The proof slice has one export and no facade logic  [status: accepted]

- **Context:** #657 adds one dedicated slice for offline case proof. Its approved facade is a single function re-export.
- **Decision:** Map only `proof/` as a new slice and allow only the app-to-proof edge. Set the initial proof depth baseline to one public name and zero crust statements, complexity, and unused exports. No existing cap increases.
- **Consequences:** The slice guard and depth ratchet enforce the new seam. The facade stays free of function bodies.

### ADR-008: Allow one run review export and one public-surface cap change  [status: accepted]

- **Context:** The command `skillz-experiment review` needs `run.review`, because the CLI uses only the `run` facade. `run` was at its cap of 12 names. No other package code calls `run.compare`, but `experiments.md` documents it, and ADR-014 of `skillz-autoimprove.md` makes it a part of the facade.
- **Decision:** Add `review` and raise only `run.M09.public_surface` from 12 to 13.[^review-surface]
- **Alternatives:** Replace `compare` with `review` (ADR-006 rejected a removal that only makes room, and `compare` is documented). Use another slice (each one is at its cap) or a new slice (it needs a slice map entry for one function). Change the ratchet (it counts the names correctly, and a raise with a reason is its normal path).
- **Consequences:** `run` keeps zero crust statements and complexity. Every other cap is unchanged. This allowance covers `review` only.

[^pr-691-surface]: User approval, 2026-11-10: “Approve the limit increase to 11”; `depth-ratchet.json:46-52`; PR #691.
[^pr-691-callers]: `packages/skillz/src/skillz_experiments/run/__init__.py:1-11`; `packages/skillz/src/skillz_experiments/_cli.py`; `packages/skillz/src/skillz_experiments/_validate.py:23,146`.
[^review-surface]: User decision, 2026-12-27: “if the depth ratchet makes sense to raise, then raise it”; PR #922.
