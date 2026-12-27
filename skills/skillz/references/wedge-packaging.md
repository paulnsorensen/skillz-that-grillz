# Build and install with wedge

Read this before you wedge a CLI in the packaged skill.
These instructions describe the current builder, not a general Python packager.

## Prerequisites and limits

The packaged skill needs a uv project.
That project has a `pyproject.toml` and a committed `uv.lock`.
The non-dev dependencies in that lock form the archive's closure.
A dependency group named in `groups` joins that closure.
A local package that is not on an index, such as fromargs, enters through `include`.

Run the builder from `scripts/wedge.pyz` under the loaded `/skillz` `SKILL.md` directory.
It carries Wedge without Shiv.
The builder also invokes `uv`, so `uv` must be on `PATH`.
Every dependency must be a pure-Python `py3-none-any` wheel without a platform marker.
A compressed universal tag such as `py2.py3-none-any` also passes.
The builder rejects platform wheels and path or URL requirements.
The runtime requires Python 3.11 or later.
On POSIX, an older Python re-executes the newest pinned minor available on `PATH`.
Without that interpreter, it exits 3 with a JSON version error on stderr.
Other platforms return that error without a PATH search.
An installed launcher does not require uv or a project environment.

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
When the layout or a dependency is not supported, ship the CLI unpackaged and state the reason.
Installing the wedge command alone does not create the required project.

## Manifest and source

Copy the bundled manifest. Use the generated source and its `entry`, or copy the Python subcommand template.
Match the target name, source and entry to the actual file. Do not overwrite an existing helper.
Set `repo` explicitly to the release repository as `owner/name`.
The template's placeholder fails validation until you replace it.

```text
packaged-skill/
  SKILL.md
  wedge.toml
  records.py
  scripts/
    records
    records.wedge.json
```

The manifest accepts nine keys: `name`, `entry`, `source`, `source_paths`, `project`, `repo`, `include`, `groups`, and `bytecode`.
It also accepts `[[target]]` tables, described below.
The template sets `name`, `entry`, `source`, `project`, and `repo`.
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

### Start from a skill with no project

Use these steps when the repository has no `pyproject.toml`. No Skillz command runs them for you.
`fromargs.pyz init` writes one script. It creates no project, manifest, or archive.
The steps add `pyproject.toml` and `uv.lock` at the repository root, so get approval for both files first.

Set `SKILLZ` to the directory of the loaded `/skillz` `SKILL.md`, and `SKILL_DIR` to the absolute target skill directory.
Run the commands from the root of the target Git repository. This example puts the skill at `skills/NAME`.

1. Write the starter script, then replace its line counter with the real function.

   ```bash
   python3 -I "$SKILLZ/scripts/fromargs.pyz" init "$SKILL_DIR/line_counts.py" --limit 20
   ```

2. Create the project and lock fromargs. This step needs the network.

   ```bash
   uv init --bare --no-workspace --name my-skills
   uv add 'fromargs>=0.2,<0.3'
   ```

3. Write `$SKILL_DIR/wedge.toml`. Set `repo` to the real repository.

   ```toml
   name = "line-counts"
   entry = "line_counts:main"
   source = "line_counts.py"
   project = "../.."
   repo = "OWNER/NAME"
   ```

4. Build the archive and check it. Direct mode needs no release. The archive is about 10 MB.

   ```bash
   python3 "$SKILLZ/scripts/wedge.pyz" bundle "$SKILL_DIR"
   python3 "$SKILLZ/scripts/wedge.pyz" bundle --check "$SKILL_DIR"
   ```

5. Name `scripts/line-counts.pyz` in the target `SKILL.md`. An `autoimprove` run edits only the helpers that the contract or `SKILL.md` names.
6. Commit `pyproject.toml`, `uv.lock`, `wedge.toml`, the script, and the archive.
7. Confirm that `audit-facts` lists the target as `editable`.

   ```bash
   python3 "$SKILLZ/scripts/skillz-experiment.pyz" audit-facts "$SKILL_DIR"
   ```

The helper now runs with `python3 -I scripts/line-counts.pyz FILE`. It needs no `uv` and no network.
An `autoimprove` run with `--edit prose+cli` can now edit this helper, but it cannot add a second one.

#### Let a run add a new helper

A run adds a helper only when `include` names a fromargs source tree. A locked fromargs dependency does not count.
This limit also applies when fromargs comes from a dependency group.

1. Copy the installed `fromargs` package directory to `vendor/fromargs`, without `__pycache__`.
2. Replace the locked fromargs with its own dependency.
   With both, the build stops with `build source 'fromargs' shadows installed 'fromargs'`.

   ```bash
   uv remove fromargs
   uv add 'cyclopts>=5.3.1,<6'
   ```

3. Add `include = ["../../vendor/fromargs"]` to `wedge.toml`, then build again.
4. Confirm that `preview.offload.new_cli` is `true`.

   ```bash
   python3 "$SKILLZ/scripts/skillz-experiment.pyz" plan --target "$SKILL_DIR" --edit prose+cli
   ```

The run can then also edit the vendored fromargs files. Check the exported patch for changes under `vendor/fromargs`.

### Several CLIs in one skill

Wedge reads one `wedge.toml` per directory, so each extra CLI gets its own directory below the skill.
Place each manifest at `<skill>/<cli>/wedge.toml`, with its source beside it.
Add one `../` to `project` and to each `source` and `include` path.
A nested CLI reads no shared defaults.

A direct-mode manifest can instead hold several CLIs through `[[target]]` tables.
Use either one directory per CLI or `[[target]]` tables; both layouts work.
The root `skills/skillz/wedge.toml` in this repository shows the `[[target]]` layout.
Each table sets `name`, `entry`, `source` or `source_paths`, `include`, `groups`, and optionally `bytecode`.
Keys outside the tables, such as `project` and `repo`, act as defaults for every table.
A table value replaces the default.
Do not set top-level `name` or `entry` beside a `[[target]]` table; wedge rejects that mix.
Target names must differ.
`wedge bundle` writes `scripts/<name>.pyz` for each target, and `bundle --check` checks each one.
`wedge build` also builds every target.
`lock`, `publish` (release mode), and `check` reject `[[target]]` tables.
`publish` skips each target that is a direct bundle.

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
Ship source and manifest with the generated launcher and lock.
In this default mode, the archive belongs in release assets, not version control.
A `.pyz` beside a launcher fails `wedge check`, so never hand-copy one into a launcher skill.
For consumers that cannot fetch at first run, `wedge bundle` and `wedge bundle --check` offer an opt-in direct mode.
That mode commits `scripts/NAME.pyz` and uses no lock or launcher.

## Local verification

Set `WEDGE` to `scripts/wedge.pyz` under the loaded `/skillz` `SKILL.md` directory.
Set `SKILL_DIR` to the absolute packaged skill directory.
Set `OUT_DIR` to a temporary build-output directory.

```bash
python3 "$WEDGE" lock "$SKILL_DIR"
python3 "$WEDGE" build "$SKILL_DIR" --out "$OUT_DIR"
python3 "$WEDGE" check "$SKILL_DIR"
```

For CI, pin wedge in a locked tool project, for example `tools/wedge`, and run `uv run --locked --project tools/wedge wedge …`.
The [wedge action README](https://github.com/paulnsorensen/skillz-that-grillz/blob/main/actions/wedge/README.md) explains that pin.
Run `lock` with the same wedge revision that CI pins.
A different builder can change the archive bytes, and `publish` then rejects the lock digest.

`lock` builds and writes `scripts/NAME` and `scripts/NAME.wedge.json`.
Regenerate both after a manifest, source, fromargs, or dependency-lock change.
Do not edit generated files by hand.

`build` prints JSON keyed by skill name: `{name: {key, content_sha256, path}}`.
It does not update the lock.
Compare `.<name>.content_sha256` with the lock's `content_sha256`.
`check` checks input freshness and generated metadata without building.
It does not prove that the remote archive exists or that the command works.

Copy or install the packaged skill into a separate directory.
Read `.<name>.path` from the `build` output and use it as `BUILT_PYZ`.
Resolve `INSTALLED_SKILL_DIR` from that installation's loaded `SKILL.md`, never the caller's working directory.

From an unrelated working directory, run:

```bash
WEDGE_PYZ="$BUILT_PYZ" python3 "$INSTALLED_SKILL_DIR/scripts/records" counts "$INPUT"
WEDGE_PYZ="$BUILT_PYZ" python3 "$INSTALLED_SKILL_DIR/scripts/records" counts "$INPUT" --full
```

The launcher verifies the local archive against its adjacent committed lock.
An archive with a changed member fails with status 3.
Bytes outside the archive members, such as trailing data, do not change the content digest.
To test rejection, change the content of one member, not the file's tail.
A successful override verifies local packaging, not network publication.

## Distribution and first run

Without `WEDGE_PYZ`, the launcher fetches its content-addressed asset from the repository's rolling `wedge` release.
First use needs network access and a published asset.
Later runs use a verified cache under `WEDGE_CACHE`, or `XDG_CACHE_HOME/wedge`, or `~/.cache/wedge`.
The launcher rejects mismatched archive hashes before execution.
This download cache belongs to the legacy distribution launcher.
Archive execution itself does not extract files or create a runtime cache.

Publication changes remote release state.
Only run it when authorized, using the actual release repository and the merged commit:

```bash
python3 "$WEDGE" publish --root "$SKILLS_ROOT" --repo "$RELEASE_REPO" --target "$COMMIT" --branch "$DEFAULT_BRANCH"
```

`--target` must be the checked-out, merged `HEAD`, which the default branch contains.
`--branch` makes wedge refuse any other commit before it changes release state.
Without `--branch`, that check does not run.

This command discovers skills under the supplied root.
Check its scope before publication.
If the repository has a post-merge publication workflow, use that workflow instead of duplicating it.
The skillz-that-grillz repository already has that workflow.

## Sources

The [wedge implementation](https://github.com/paulnsorensen/skillz-that-grillz/tree/main/packages/wedge/src/wedge) defines the supported builder and launcher.
The [Agent Skills specification](https://agentskills.io/specification) defines portable skill resources and progressive loading.
The [Anthropic engineering guide](https://www.anthropic.com/engineering/equipping-agents-for-the-real-world-with-agent-skills) explains bundled executable code for repeatable work.
