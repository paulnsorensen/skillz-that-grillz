# wedge consumer example

This directory has the layout that a repository outside `skillz-that-grillz` uses with [wedge](../../README.md).
It has its own `pyproject.toml` and `uv.lock` and is not a member of this repository's uv workspace.

- `skills/hello/wedge.toml` points `project` at this directory.
- `skills/hello/hello.py` is a stdlib-only CLI.
- `wedge bundle --root skills` writes `skills/hello/scripts/hello.pyz`. This repository ignores that file.
  A consumer commits it, or publishes it with the skill.
