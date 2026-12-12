"""Build offline Wedge setup archives once, then copy them into private test repositories."""
from __future__ import annotations

import fcntl
import shutil
import stat
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

import wedge._build as wedge_build
from wedge import load_targets
from wedge._key import compute_key


def empty_closure(_project: Path, _groups: object) -> tuple[str, bool]:
    return "", False


def _save_archives(skill: Path, root: Path, saved: Path) -> None:
    # Stage all archives on the same filesystem as the cache so publication is atomic.
    with TemporaryDirectory(dir=root) as scratch, pytest.MonkeyPatch.context() as patch:
        patch.setattr(wedge_build, "_closure_requirements", empty_closure)
        patch.setenv("WEDGE_CACHE", str(Path(scratch) / "cache"))
        staging = Path(scratch) / "archives"
        staging.mkdir()
        for outcome in wedge_build.build_many([skill], Path(scratch) / "built"):
            assert outcome.error is None and outcome.value is not None, outcome.error
            archive = outcome.value.path.rename(staging / f"{outcome.value.name}.pyz")
            archive.chmod(stat.S_IMODE(archive.stat().st_mode) & ~0o222)
        _ = staging.rename(saved)


def copy_setup_archives(skill: Path, root: Path) -> None:
    """Install a writable copy of each fixed empty-closure setup archive."""
    targets = load_targets(skill)
    key = sha256("".join(compute_key(skill, target) for target in targets).encode()).hexdigest()
    root.mkdir(parents=True, exist_ok=True)
    saved = root / key
    with (root / f"{key}.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if not saved.is_dir():
            _save_archives(skill, root, saved)
    scripts = skill / "scripts"
    scripts.mkdir(exist_ok=True)
    for target in targets:
        name = f"{target.name}.pyz"
        source = saved / name
        dest = shutil.copyfile(source, scripts / name)
        dest.chmod(stat.S_IMODE(source.stat().st_mode) | stat.S_IWUSR)
