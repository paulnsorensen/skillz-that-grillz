# Wedge

Wedge packages a `fromargs` CLI as a compressed, directly runnable ZIP `.pyz` for a skill.
It is the CLI in the `skillz-that-grillz` distribution. The `fromargs`
library remains a separate distribution at `packages/fromargs/`.

`wedge bundle` writes one executable archive per CLI at `scripts/<name>.pyz` in the skill directory.
The archive digest covers normalized uncompressed contents, so every host computes the same digest for the same build.

## Runtime and bytecode

Archives run from the ZIP without extraction or runtime cache writes.
The command can still write its requested output.
The runtime requires Python 3.11 or later.
On POSIX, older Python re-executes the newest pinned minor on `PATH`, preserving arguments and isolated mode.
Without a candidate, or on another platform, it exits 3 with a JSON version error.

Default builds contain bytecode for Python 3.11 through 3.15.
Exact compiler patches are 3.11.18, 3.12.16, 3.13.18, 3.14.10, and 3.15.2.
Set `bytecode = ["3.11", "3.15"]` for a subset, or `bytecode = []` for source only.
Unsupported minors fail configuration validation.
Pins and subsets enter the content key.
Cold builds can download pinned compilers through uv; warm builds can use read-only installed compilers.

Each tree holds complete first-party source and bytecode.
Third-party trees hold the static import set, reached literal dynamic imports, and package data.
The full source closure supports unknown cache tags and missing tree submodules.
Stock loaders retain package-resource support, and tracebacks read source lines from the ZIP.
Lazy command imports stay lazy.

Every command takes skill directories as arguments or finds `*/wedge.toml`
under `--root` (default `skills`). A `wedge.toml` in the root itself holds
defaults for every skill beside it. A parent directory with a `SKILL.md` is a
skill, so a CLI directory nested in a skill reads no defaults. Both commands run the
skills in parallel (`--jobs`). Skills that share a project, source, includes,
and groups share one installed site directory. A repository of many skills
over one package downloads its closure once per run.

When `source_paths` is present, each entry selects an explicit relative path under `source`; its path remains in the archive namespace, including package initializers. When it is absent, the complete source tree is selected.

```sh
wedge bundle --root skills              # write scripts/<name>.pyz
wedge bundle --root skills --check      # rebuild and compare; change nothing
wedge build --root skills --out dist    # write dist/<name>-<digest>.pyz
```

For local development, run `uv run --project packages/wedge wedge --help`. Building
requires `uv`.

## Set up a skill in another repository

1. Give the CLI a uv project: a `pyproject.toml` and a committed `uv.lock`.
   The non-dev dependencies of that project go into the archive. Every
   dependency must be a `py3-none-any` wheel without a platform marker.
2. Add `wedge.toml` to the skill directory. All paths are relative to the
   skill directory:

   ```toml
   name = "hello"                    # archive is scripts/hello.pyz
   entry = "hello:main"              # module:function that the archive runs
   source = "hello.py"               # module file or package directory
   project = "../.."                 # directory with pyproject.toml + uv.lock
   include = []                      # optional local packages to vendor
   groups = []                       # optional uv dependency groups to bundle
   ```

   `source` and each `include` entry must be inside `project`. Use `include`
   for a local package that is not on an index. Use `groups` when the CLI's
   dependencies live in a uv dependency group.
3. Pin `wedge` in a small uv project of its own, for example
   `tools/wedge/pyproject.toml`, and commit that directory's `uv.lock`:

   ```toml
   [project]
   name = "wedge-tool"
   version = "0"
   requires-python = ">=3.11"
   dependencies = ["skillz-that-grillz @ git+https://github.com/paulnsorensen/skillz-that-grillz@<sha>#subdirectory=packages/wedge"]
   ```

   Keep it out of the lock of the skill project. `wedge` resolves `fromargs`
   from its checkout, and uv carries that source into any lock that depends
   on `wedge`. That source would replace the `fromargs` wheel in the archive.
4. Write the archives: `uv run --locked --project tools/wedge wedge bundle --root skills`.

The [consumer example](examples/consumer/) shows this layout.

## Check archives in CI

Two pull requests can pass separately while their combined inputs make a
committed archive stale. A merge queue finds that problem before the merge.
Run the check on both `pull_request` and
`merge_group: {types: [checks_requested]}`:

- **Committed archives:** run `wedge bundle --root skills --check`. It rebuilds each archive and does not overwrite the committed one.
- **Archives built only in CI:** build them from the event checkout, then test the generated distribution before merging.

Keep the default checkout of the event. `ref: main` or the head SHA of the pull
request skips the merge-group tree. When a check finds a stale archive, update
the pull request against the current base, run `wedge bundle` with the pinned
`wedge`, commit the result, and queue the pull request again.

### Example: easy-cheese

The [easy-cheese repository](https://github.com/paulnsorensen/easy-cheese) uses
CI-built direct bundles and a separate `dist` branch. These links pin the
implementation inspected on 2026-10-22:

- [Validation workflow](https://github.com/paulnsorensen/easy-cheese/blob/d70e619dc0cda9c4d52140b1689d2e744c51a754/.github/workflows/validate.yml):
  handles `pull_request` and `merge_group`; builds archives, stages skills,
  checks publication with `gh skill publish --dry-run`, and runs each archive's `--help`.
- [Distribution workflow](https://github.com/paulnsorensen/easy-cheese/blob/d70e619dc0cda9c4d52140b1689d2e744c51a754/.github/workflows/publish-dist.yml):
  uses a shared `publish-dist` concurrency group with `cancel-in-progress: false`.
  Each run checks out the latest `main` tip, rather than the triggering commit.
  Manual and hourly runs retry publication when an earlier run fails or a newer pending run replaces it.
- [Distribution publisher](https://github.com/paulnsorensen/easy-cheese/blob/d70e619dc0cda9c4d52140b1689d2e744c51a754/scripts/publish_dist.py):
  puts the source snapshot and all built archives in one `dist` commit.
  Its `Source-Commit` trailer identifies the source. It skips older snapshots,
  rejects divergent history, and uses a non-force push so concurrent writes fail
  rather than overwrite another publication.

This example shows merge-group-ready validation and race-safe distribution,
not proof of queue enforcement. Check your own repository settings before
relying on a queue.

## Optional skill experiments

The installed skill ships `scripts/skillz-experiment.pyz` with pinned GEPA 0.1.4.
Run `python3 /path/to/skillz/scripts/skillz-experiment.pyz --help` from any directory.
For source development, use `uv run --project packages/skillz --extra experiments skillz-experiment --help`.
`main` does not hold the archives. `just build` writes them before the tests run, and the `publish dist` workflow ships them on `dist`.
To build them alone, run `uv run --locked --project packages/wedge wedge bundle skills/skillz`.
The virtual root manifest selects runtime dependencies without bundling wedge tooling.
See [the experiment contract](../../skills/skillz/references/experiments.md) before making live calls.
