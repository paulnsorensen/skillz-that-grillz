# Changelog

This file records the notable changes to the `fromargs` distribution.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
The project uses [Semantic Versioning](https://semver.org/spec/v2.0.0.html).
A `0.x` minor release can contain breaking changes.

The `publish fromargs` workflow reads the section for the tagged version.
It uses that section as the GitHub release notes.
To release, move the `Unreleased` entries into a new version section with the date.
Then set the same version in `packages/fromargs/pyproject.toml`.
When the minor version changes, also bump the `fromargs` range in the root `pyproject.toml`, `packages/skillz/pyproject.toml`,
and the `_HEADER` dependency line in `packages/fromargs/src/fromargs/_cli.py`.
Then relock, and push a `fromargs-v<version>` tag after the release commit merges.

## [Unreleased]

### Added

- `fromargs init [OUT]` writes a runnable line counter or wraps a typed function from `--handler FILE`.
  It does not execute the input or overwrite files.

## [0.2.1] - 2026-10-25

### Changed

- An unexpected exception now writes its traceback file to a private per-user directory under the temp root.
  On POSIX the directory is `fromargs-<uid>`; `fromargs` refuses a symlink there and removes group and other permission bits.
  The directory keeps only the newest 20 traceback files, so an older path from the envelope can disappear.
  Before, each failure left a new `fromargs-*.traceback` file in the shared temp root, without a limit.

### Fixed

- Quote repair now splits an option merged with its value, such as `"--count 3"`.
  Before, `run()` rejected that token as an unknown option at exit 2.
  The repair still skips free-text `str` and path options.
- `App.command` and `App.group` raise `ValueError` for a name that is already registered.
  Before, they raised `cyclopts.CommandCollisionError`, which is not a `ValueError`.
  `App.default` already raised `ValueError` for a second default handler.

## [0.2.0] - 2026-10-04

### Changed

- **Breaking:** require Cyclopts 5 (`cyclopts>=5,<6`).
  Cyclopts 5 removes the v4 fuzzy command fallback.
  A command name that differs only in dashes, underscores, or case no longer resolves.
  It reports an `Unknown command ... Did you mean` error with exit code 2.
- **Breaking:** `CliError` accepts only an `int` `exit_code` from 2 to 255.
  It raises a dedicated `Exception` subclass for 0, 1, an out-of-range code, a `bool`, or a non-`int` code.
  Cyclopts reports a `ValueError` or `TypeError` as bad input at exit 2.
  The dedicated subclass is neither, so a bad code in a converter or validator exits 1 with a traceback.
- **Breaking:** `App`, `App.group`, and `App.command` raise `ValueError` for the
  Cyclopts options that `run()` never honors: `error_formatter`, `result_action`,
  `suppress_keyboard_interrupt`, `print_error`, `exit_on_error`, `help_on_error`,
  and `error_console`.
- A `set` or `frozenset` result prints as a sorted JSON list. Before, it exited 1.
- A `bytes` or iterator result raises `TypeError` with a message that names the fix.
- **Breaking:** `SystemExit` and `KeyboardInterrupt` no longer propagate from `App.run()`.
  `run()` catches them while it parses, runs the handler, and prints the result.
  `sys.exit(n)` sets the exit status with an error line.
  An `int` outside 1 to 255 reports `exited with status <code>` at exit code 1.
  `KeyboardInterrupt` reports exit code 130.
- The `--json` and `--full` flags are literal. Put them after `--` to pass them as data.
- `fromargs` keeps the traceback file after the process exits.

### Fixed

- A converter or validator exception other than `ValueError`, `TypeError`, or
  `AssertionError` now reports the exit code 1 error line with a `traceback` path.
  Before, it escaped `App.run()`. Cyclopts still reports those three types as usage errors at exit code 2.
  A quote-split repair candidate that raises such an exception counts as rejected.
- **Breaking:** A `default_parameter` that a command inherits from its app or group now gets
  the reserved `--json`/`--full` check. A reserved flag now raises `ValueError` at registration.
- `--version` resolves the caller's distribution when Python lists it twice
  (for example under `uv run --with`), and under `python -m pkg.cli`.
- A leading `--json` or `--full` no longer hides a nested command's custom
  `end_of_options_delimiter`.

## [0.1.0] - 2026-09-26

### Added

- `fromargs.App`, which composes one `cyclopts.App` and registers commands
  with `@app.command`, `@app.default`, and `app.group(name)`.
- Forced JSON output: a non-`None` return value prints as one JSON document
  on stdout. `None` means exit 0 with no stdout.
- One JSON error line on stderr for every error:
  `{"error": <message>, "exit_code": <n>}`.
- `fromargs.CliError` (exit code 2) and `fromargs.contract_error` (exit code 3).
- An unexpected handler exception reports exit code 1 with a `traceback` file path.
- The global `--json` (no-op) and `--full` (no truncation) flags.
- `limit=n` on `@app.command` and `@app.default` to truncate a sequence result.
- A verified quote-split repair for a shell-merged option value.
- `--version` resolution for the calling distribution, not for `fromargs`.
- Async handlers through `asyncio.run` when the effective backend is asyncio.

[Unreleased]: https://github.com/paulnsorensen/skillz-that-grillz/compare/fromargs-v0.2.1...HEAD
[0.2.1]: https://github.com/paulnsorensen/skillz-that-grillz/compare/fromargs-v0.2.0...fromargs-v0.2.1
[0.2.0]: https://github.com/paulnsorensen/skillz-that-grillz/compare/fromargs-v0.1.0...fromargs-v0.2.0
[0.1.0]: https://github.com/paulnsorensen/skillz-that-grillz/releases/tag/fromargs-v0.1.0
