"""The archives that a skill runs: refuse a capture that lacks one, and read the own wedge targets that stay frozen (gh-695).

Each own `.pyz` stays frozen built bytes, so the plan reads only the target names of the skill's own `wedge.toml`.
It needs no shared defaults from a parent `wedge.toml` and no source path, so it also works on a copy of the skill.
"""
from __future__ import annotations

import re
import tomllib
from pathlib import Path
from typing import TypedDict, cast

from wedge import bundle_path

from skillz_experiments._candidate import NAMES_RUNTIME, SHARED_RUNTIME, Candidate
from skillz_experiments._cases import CodedError
from skillz_experiments._contract import Contract
from skillz_experiments._records import sibling_trees


def _names(path: Path) -> list[str]:
    """Return the target names of the `wedge.toml` at `path`: one top-level `name`, or one per `[[target]]` table."""
    try:
        table = cast(dict[str, object], tomllib.loads(path.read_text(encoding="utf-8")))
    except (ValueError, OSError) as error:
        raise CodedError("wedge-config-invalid", f"{path} is not a valid wedge config: {error}") from None
    raw = table.get("target", [table])
    tables = cast(list[object], raw) if isinstance(raw, list) else []
    names = [cast(dict[str, object], item).get("name") for item in tables if isinstance(item, dict)]
    if not names or len(names) != len(tables) or not all(
            isinstance(name, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", name) for name in names):
        raise CodedError("wedge-config-invalid", f"{path} is not a valid wedge config: each target needs a safe name")
    return cast(list[str], names)


class FrozenTargets(TypedDict):
    """The `TargetPlan` fields of a plan that reads no wedge config: why each target is frozen, and its `.pyz` bytes."""

    reasons: dict[str, str]
    built: dict[str, bytes]


def _missing(file: Path) -> bool:
    return file.is_symlink() or not file.is_file()


def _built_names(root: Path, label: str = "") -> list[str]:
    """Return the own target names of the skill at `root`. Stop when a `.pyz` is missing. `label` leads each path in the message."""
    if not (root / "wedge.toml").is_file():
        return []
    names = _names(root / "wedge.toml")
    for name in names:
        if _missing(bundle_path(root, name)):
            raise CodedError("target-not-built", f"{label}{bundle_path(Path(), name).as_posix()} is missing; "
                             + "run `wedge bundle` for the skill, then run again")
    return names


def check_archives(target: Path, contract: Contract) -> None:
    """Stop with `target-not-built` unless the skill and each companion hold every archive that they run.

    Capture cannot see a missing file, so a run would pay to measure a skill that cannot work. An own target needs its
    `.pyz`. A SKILL.md that names the shared runtime needs that file.
    """
    companions = contract.surface.companions if contract.surface is not None else ()
    for root, label in [(target, ""), *((path, f"../{name}/") for path, name in sibling_trees(target, companions))]:
        _ = _built_names(root, label)
        guide = root / "SKILL.md"
        # A companion guide that is not UTF-8 must not stop the check. The runtime name is ASCII.
        if (_missing(root / SHARED_RUNTIME) and guide.is_file()
                and NAMES_RUNTIME.search(guide.read_text(encoding="utf-8", errors="replace"))):
            raise CodedError("target-not-built", f"{label}{SHARED_RUNTIME} is missing, and SKILL.md names it; "
                             + "run `python3 -I \"$SKILLZ/scripts/fromargs.pyz\" runtime scripts` in the skill, then run again")


def capture_built(target: Path, contract: Contract) -> Candidate:
    """Capture `target` after `check_archives`."""
    check_archives(target, contract)
    return Candidate.capture(target, [], contract)


def frozen_targets(skill_root: Path, edit: str) -> FrozenTargets:
    """Return why each own target stays frozen under `edit`, and its built `.pyz` bytes; both are {} without a `wedge.toml`.

    Raise `wedge-config-invalid` when `wedge.toml` is not TOML or a target has no name, and `target-not-built`
    when the `.pyz` of a target is missing.
    """
    root = skill_root.resolve()
    names = _built_names(root)
    return {"reasons": {name: f"--edit {edit} keeps every own target frozen" for name in names},
            "built": {bundle_path(Path(), name).as_posix(): bundle_path(root, name).read_bytes() for name in names}}
