# Build and install with wedge

Read this before you wedge a CLI in the packaged skill.
These instructions describe the current builder, not a general Python packager.

## Prerequisites and limits

The packaged skill needs a uv project.
That project has a `pyproject.toml` and a committed `uv.lock`.
The non-dev dependencies in that lock form the archive's closure.
A dependency group named in `groups` joins that closure.
A local package that is not on an index, such as fromargs, enters through `include`.

Unless CI pins wedge, run the builder from `scripts/wedge.pyz` under the loaded `/skillz` `SKILL.md` directory.
It carries Wedge without Shiv.
The builder also invokes `uv`, so `uv` must be on `PATH`.
Every dependency must be a pure-Python `py3-none-any` wheel without a platform marker.
A compressed universal tag such as `py2.py3-none-any` also passes.
The builder rejects platform wheels and path or URL requirements.
The runtime requires Python 3.11 or later.
On POSIX, an older Python re-executes the newest pinned minor available on `PATH`.
Without that interpreter, it exits 3 with a JSON version error on stderr.
Other platforms return that error without a PATH search.
An installed archive does not require uv or a project environment.

### ZIP execution and bytecode

Wedge archives run directly from their ZIP files without extraction or cache writes.
Only the requested command output needs write access.
The default build adds bytecode trees for Python 3.11 through 3.15.
Exact compiler pins are 3.11.18, 3.12.16, 3.13.18, 3.14.10, and 3.15.2.
Cold builds can use the network to download these compilers through uv.
Warm builds can use an installed compiler from a read-only installation root.

Set `bytecode = ["3.11", "3.15"]` to select those two trees.
Set `bytecode = []` to build a source-only archive.
An unsupported minor is a configuration error.
The pins and selected subset enter the content key.

Each tree retains complete first-party source and bytecode, including files read through `importlib.resources`.
Third-party trees contain the static import set, reached literal dynamic imports, and package data, but no source files.
A separate source tree retains the full dependency closure.
Unknown interpreter tags and missing tree submodules fall back to source through stock import loaders.
Tracebacks read source lines from the ZIP.
Lazy command imports stay lazy.

Do not add unrelated dependencies to a shared project to make packaging pass.
Do not change the `packages/fromargs` closure of the skillz-that-grillz repository.
For unsupported builds, follow § 4 of the offload reference. A fromargs helper can share the portable runtime.
Installing the wedge command alone does not create the required project.

## Manifest and source

Copy the bundled manifest. Use the generated source and its `entry`, or copy the Python subcommand template.
Match the target name, source and entry to the actual file. Do not overwrite an existing helper.

```text
packaged-skill/
  SKILL.md
  wedge.toml
  records.py
  scripts/
    records.pyz
```

The manifest accepts eight keys: `name`, `entry`, `source`, `source_paths`, `project`, `include`, `groups`, and `bytecode`.
It also accepts `[[target]]` tables, described below.
The template sets `name`, `entry`, `source`, and `project`.
`entry = "records:main"` names the callable in `records.py`.
Every path resolves relative to the packaged skill, not the working directory.
`project` names the directory with `pyproject.toml` and `uv.lock`.
`source` and each `include` entry must resolve inside `project`.
Choose a single module file or an importable package directory, not its generic `src` parent.
Use `source_paths` only to select paths below a `source` directory.
Build inputs and source paths cannot contain symlinks.

The template sets `project = "../.."`, which suits a skill at `skills/NAME` in a repository root project.
Change it when the project sits elsewhere.
Wedge only when fromargs resolves. Supply it in one of two ways:

- Add `fromargs` to that project's dependencies and commit the updated `uv.lock`. This is a dependency write; name it in the approval question.
- Vendor a local fromargs source tree with `include`, for example `include = ["../../src/fromargs"]`.

Use `groups` when the CLI dependencies sit in a uv dependency group other than `dev`.
Shared defaults for many skills may sit in a `wedge.toml` in their parent directory.
A parent directory that holds a `SKILL.md` is a skill, so it gives no shared defaults.

### Several CLIs in one skill

Wedge reads one `wedge.toml` per directory, so each extra CLI gets its own directory below the skill.
Place each manifest at `<skill>/<cli>/wedge.toml`, with its source beside it.
Add one `../` to `project` and to each `source` and `include` path.
A nested CLI reads no shared defaults.

One manifest can instead hold several CLIs through `[[target]]` tables.
Use either one directory per CLI or `[[target]]` tables; both layouts work.
The root `skills/skillz/wedge.toml` in this repository shows the `[[target]]` layout.
Each table sets `name`, `entry`, `source` or `source_paths`, `include`, `groups`, and optionally `bytecode`.
Keys outside the tables, such as `project`, act as defaults for every table.
A table value replaces the default.
Do not set top-level `name` or `entry` beside a `[[target]]` table; wedge rejects that mix.
Target names must differ.
`wedge bundle` writes `scripts/<name>.pyz` for each target, and `bundle --check` checks each one.
`wedge build` also builds every target.

Code can also reuse one third-party install across builds through the public `wedge` facade.
`populate_site_layer` installs the locked closure once and may use the network.
`open_site_layer` reopens that layer later and refuses changed inputs.
`resolve_target` and `stage_sources` stage the first-party files of one target, with an optional overlay of edited files.
`build_from_layer` creates an isolated site view, compiles selected trees, and writes a canonical ZIP.
Compiler discovery can use the network on a cold build.
The layer key covers the wedge format version, the `uv.lock` digest, the groups, and the target Python.
First-party source never enters the layer, and a build leaves the layer unchanged.
The output matches a fresh `build` byte for byte.

The skillz experiment runner also generates targets. Its `@new-cli` component appends one `[[target]]` table to the `wedge.toml` of a candidate.
The generated table sets `groups = []` and builds from the site layer of the project with no groups.
The experiments reference describes the component.

Keep reusable source inside the packaged skill when possible.
Ship source, manifest, and archive together.
Never hand-copy a helper archive. Build it with `wedge bundle`, so `bundle --check` can compare it with its source.
The shared fromargs runtime is a dependency, not a build of the helper.

## Local verification

Set `WEDGE` to `scripts/wedge.pyz` under the loaded `/skillz` `SKILL.md` directory.
Set `SKILL_DIR` to the absolute packaged skill directory.

```bash
python3 "$WEDGE" bundle "$SKILL_DIR"
python3 "$WEDGE" bundle "$SKILL_DIR" --check
```

Local builds and CI must use the same wedge revision.
A different builder can change the archive contents, and `bundle --check` then reports a stale archive.
When CI pins wedge, build with that pinned revision instead of `$WEDGE`.
Run `bundle --check` with the same pinned revision. Replace `tools/wedge` with the tool project that CI uses:

```bash
uv run --locked --project tools/wedge wedge bundle "$SKILL_DIR"
uv run --locked --project tools/wedge wedge bundle "$SKILL_DIR" --check
```

`bundle` builds each CLI and writes the executable `scripts/NAME.pyz`.
It prints JSON keyed by CLI name: `{name: {key, content_sha256, path}}`.
Run it again after a manifest, source, fromargs, or dependency-lock change.

`bundle --check` builds again and compares the content digest, the shebang, and the executable permission.
It changes no file, and it fails on a missing, stale, or invalid archive.
The check does not prove that the command works.
Do not tell users that the command works until the installed run below passes.
If the user skips that run, report only the check result and name the missing run.
Bytes outside the archive members, such as trailing data, do not change the content digest.

Copy or install the packaged skill into a separate directory.
Resolve `INSTALLED_SKILL_DIR` from that installation's loaded `SKILL.md`, never the caller's working directory.

For the installed run, use an unrelated working directory:

```bash
python3 "$INSTALLED_SKILL_DIR/scripts/records.pyz" counts "$INPUT"
python3 "$INSTALLED_SKILL_DIR/scripts/records.pyz" counts "$INPUT" --full
```

## Distribution

The archive ships inside the skill, so the first run needs no network access.
Commit `scripts/NAME.pyz`, or build it in the workflow that publishes the skill.
When the repository commits the archive, run `wedge bundle --root <skills directory> --check` in CI.

For CI, pin wedge in a locked tool project, for example `tools/wedge`, and run `uv run --locked --project tools/wedge wedge …`.
The [wedge README](https://github.com/paulnsorensen/skillz-that-grillz/blob/main/packages/wedge/README.md) explains that pin.

## Sources

The [wedge implementation](https://github.com/paulnsorensen/skillz-that-grillz/tree/main/packages/wedge/src/wedge) defines the supported builder.
The [Agent Skills specification](https://agentskills.io/specification) defines portable skill resources and progressive loading.
The [Anthropic engineering guide](https://www.anthropic.com/engineering/equipping-agents-for-the-real-world-with-agent-skills) explains bundled executable code for repeatable work.
