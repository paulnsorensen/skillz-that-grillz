# The fromargs contract

Read this before implementing or changing a command.
Reuse a matching command first. Do not create a second parser for an existing helper.

## Start a single command

After approval, set `SKILLZ` to the directory containing this skill's `SKILL.md`.
Pick one **new** output file in an existing directory. Use a snake_case name.
The bundled command needs no install. With the new fromargs CLI installed, `fromargs init` does the same job.

```bash
python3 -I "$SKILLZ/scripts/fromargs.pyz" init "$SKILL_DIR/line_counts.py" --limit 20
python3 -I "$SKILLZ/scripts/fromargs.pyz" run "$SKILL_DIR/line_counts.py" --help
python3 -I "$SKILLZ/scripts/fromargs.pyz" run "$SKILL_DIR/line_counts.py" "$INPUT" --minimum 2 --full
```

The starter counts nonempty lines. It has **no subcommand**. Change the typed handler, not the parser.
For a named subcommand such as `counts PATH`, use `@app.command` as in `assets/records.py` instead.
`init` adds dependency metadata, a default command and a `main` entry point. It does not install or build anything.
Review the script before `run`. It executes Python with the caller's permissions. It does not install dependencies.
Use the Skillz archive during development only. For delivery, follow § 4 of the offload reference.

### Wrap a function you already wrote

Save this as `pick.py`. Give it a small JSON object such as `{"ship":["threshold","boundary"],"other":["excluded"]}`.
The caller supplies an explicitly approved key. The helper does not choose one.

```python
import json
from pathlib import Path

import fromargs


def pick(path: Path, *, key: str) -> list[str]:
    """Return all evidence for one selected key in input order."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("expected an object")
        if key not in data:
            raise fromargs.CliError("unknown key")
        rows = data[key]
        if not isinstance(rows, list) or not all(isinstance(row, str) for row in rows):
            raise ValueError("expected a list of strings")
    except (OSError, ValueError) as exc:
        raise fromargs.contract_error(exc, context="cannot read evidence") from exc
    return rows
```

```bash
python3 -I "$SKILLZ/scripts/fromargs.pyz" init "$SKILL_DIR/selected.py" --handler pick.py
python3 -I "$SKILLZ/scripts/fromargs.pyz" run "$SKILL_DIR/selected.py" findings.json --key ship
```

Expect `["threshold","boundary"]`, never `"excluded"`. An empty evidence list returns `[]`.
An unknown key exits 2. Invalid input exits 3. Test both. Repeat the success and compare the results.
Omit `--limit` for a handoff. Do not truncate evidence that the next skill needs.

Use one undecorated synchronous function with typed parameters and a return type.
Only standard library and fromargs imports may precede it.
Do not use `app`, `fromargs`, `main`, `__name__`, or `SystemExit` as the handler name or bind them with imports,
including `from` imports. The only exception is an import that binds the `fromargs` package to the name `fromargs`,
such as `import fromargs`.
Supply plain UTF-8 Python up to 256 KiB, without inline script metadata or variadic arguments.
The generator checks syntax, not behavior. It never executes the input. Review the code before running it.
Use the returned `entry` for packaging. Test through the final invocation from outside the skill directory.

## Inputs and execution

Create `fromargs.App("name", help="...")`.
Use `@app.default` for one command. Register named subcommands with `@app.command` or `@app.command(limit=n)`.
Use `app.run(argv)` to return an integer process status.
A source entry point uses `raise SystemExit(main())`; `main()` returns `app.run()`.

A handler returns data, not an exit status or preformatted JSON.
An integer handler result becomes JSON data and still exits successfully.
Use `None` for successful commands with no stdout.

Use explicit arguments for paths and domain options.
The parser handles types; the handler still validates semantic constraints.
Prefer the standard library and existing helpers.
Do not add a second argument parser.

### Let the handler decide fixed routes

Pass the original shorthand and only the trusted state the rule needs. Let the handler apply the default.

- **Do:** Suppose `A7` means `show A7`. In `plan A7 --catalog PATH`, the handler checks the exact entry and its readiness.
  Return `{"next":"show","id":"A7"}` if ready, `ask` for an ambiguous request or `blocked` for an unavailable entry.
- **Avoid:** `plan --next show --id A7` only formats the model's decision as JSON. The model still does the lookup.

An explicit user choice, such as the approved key above, remains an input.
Count the cost of supplying state. Copying the catalog into the call instead of passing its path can erase the savings.

## Output and errors

| Event | stdout | stderr | Status |
| --- | --- | --- | --- |
| Non-`None` return | One JSON document | Optional truncation note | 0 |
| `None` return | Empty | Empty | 0 |
| Parse failure or default `CliError(message)` | Empty | JSON error | 2 |
| `contract_error(exc, context=...)` | Empty | JSON error | 3 |
| Unexpected failure | Empty | JSON error, with traceback path when available | 1 |

JSON stdout can span multiple lines.
Parse it as one document, not JSON Lines.
Each error is one JSON line containing `error` and `exit_code`.
Plain `note:` lines can also appear on stderr.
Do not assume the entire stderr stream is JSON.

Catch expected boundary failures narrowly.
Use `CliError` for correctable user constraints and `contract_error` for failed external input contracts.
Do not catch every exception and return an empty successful result.

## Global flags and bounded results

`--json` is an accepted no-op; output is already JSON.
`--full` disables decorator truncation.
Both flags are reserved and stripped before parsing, except after the end-of-options marker.
Do not declare either flag in a handler.

`limit=n` truncates only a top-level non-string sequence.
It does not truncate mappings, nested lists, or strings.
For example, `{"rows": many_rows}` remains unbounded.
Return `many_rows` directly or implement an explicit bounded mapping contract.

A decorator limit bounds output, not input reads, memory, or computation.
Specify separate resource controls when the workload requires them.
There are no automatic `--schema`, `--fields`, or `--json-input` interfaces.

## Determinism and repairs

Use explicit sorting and stable tie-breaks before truncation.
Define case handling, normalization, duplicate rules, and empty results.
Do not rely on filesystem enumeration order, locale defaults, random values, or wall-clock time.

Self-healing repairs only a uniquely verified shell-merged argument.
It does not guess ambiguous values or split free-text strings and paths.
Write correct invocations; treat repair notes as diagnostics, not a workflow dependency.

## In-run edits

During an experiment run with `--edit prose+cli`, an edit to a wedged Python source keeps these rules.
The edit can change the command-line interface of a script. Every caller and every `SKILL.md` or reference mention must change to match.
Use one fromargs parser. Return JSON errors on stderr. Exit with code 2 for a usage error and code 3 for a failed input contract. Write only results to stdout.
A non-Python helper keeps its language.
A Python helper may be a stdlib `argparse` helper only when the skill has no `wedge.toml` that can build a fromargs target.
To add a fromargs target in a run, use the `@new-cli` component; the experiments reference describes it.

## Worked example

Input → Output: `gouda\nbrie\nedam\nbrie\n` → counts sorted by frequency and value.

With the template copied into a target skill, run it in the target's uv project.
Set `TARGET_PROJECT` to the project that has fromargs as a locked dependency.
In the skillz-that-grillz repository only, use `$REPO_ROOT`.

```bash
uv run --locked --project "$TARGET_PROJECT" python "$SKILL_DIR/records.py" counts "$INPUT"
uv run --locked --project "$TARGET_PROJECT" python "$SKILL_DIR/records.py" counts "$INPUT" --full
uv run --locked --project "$TARGET_PROJECT" python "$SKILL_DIR/records.py" counts "$INPUT" --minimum 0
```

The first call returns brie and edam, plus a truncation note.
The second returns all three values.
The third exits 2 with no stdout.
An empty file returns `[]`; an unreadable or invalid UTF-8 file exits 3.

Without a build project, put the source in the target's `scripts/` directory.
Install the shared runtime there once. Keep the reported SHA-256 with the delivery record.
Test from outside the target. The installed skill needs Python 3.11 or later, not Skillz or uv.

```bash
python3 -I "$SKILLZ/scripts/fromargs.pyz" runtime "$SKILL_DIR/scripts"
python3 -I "$SKILL_DIR/scripts/fromargs.pyz" run "$SKILL_DIR/scripts/records.py" counts "$INPUT"
```

## Sources

The [fromargs README](https://github.com/paulnsorensen/skillz-that-grillz/blob/main/packages/fromargs/README.md) defines the library contract.
The [Agent Skills script guide](https://agentskills.io/skill-creation/using-scripts) explains explicit inputs, concise help, bounded output, and actionable errors.
