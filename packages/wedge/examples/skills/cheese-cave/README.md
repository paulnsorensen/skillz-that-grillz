---
name: cheese-cave
description: Example wedge fixture. Tracks wheels of cheese as they ripen through a self-healing fromargs CLI, bundled into a single .pyz.
---

# cheese-cave

An example skill for `wedge`. `wedge.toml` names the CLI source and the project whose `uv.lock` pins its dependencies.
The `.pyz` is build output, so Git ignores it.

## Use

Build the archive from the repository root, then run it from any directory:

```bash
uv run --locked --project packages/wedge wedge bundle packages/wedge/examples/skills/cheese-cave
packages/wedge/examples/skills/cheese-cave/scripts/cheese-cave.pyz wheels list
packages/wedge/examples/skills/cheese-cave/scripts/cheese-cave.pyz age brie --weeks "2 --dry-run"
```
