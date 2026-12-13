"""The setup fixtures reuse real Wedge archives without sharing a test's files."""
from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from zipfile import ZipFile

import pytest

import wedge._archive as wedge_archive
from wedge._zipapp import write_archive

from test_new_cli import make_world
from test_press_new_cli import make_world as make_press_world
from test_wedge_targets import ALPHA_SOURCE, BETA_SOURCE, WEDGE_TOML
from wedge_setup import copy_setup_archives

pytestmark = pytest.mark.usefixtures("host_login")


def test_identical_worlds_build_once_and_get_private_archives(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, make_target: Callable[..., Path]) -> None:
    writes: list[str] = []

    def write(site_dir: Path, entry: str, out_path: Path, trees: dict[str, Path] | None = None) -> None:
        writes.append(out_path.name)
        write_archive(site_dir, entry, out_path, trees)

    monkeypatch.setattr(wedge_archive, "write_archive", write)
    caller_cache = tmp_path / "caller-cache"
    monkeypatch.setenv("WEDGE_CACHE", str(caller_cache))
    first_path = tmp_path / "first"
    second_path = tmp_path / "second"
    first_path.mkdir()
    second_path.mkdir()
    cache = tmp_path / "archives"
    first = make_world(first_path, make_target, cache)
    archive = first.skill / "scripts/alpha.pyz"
    expected = archive.read_bytes()
    _ = archive.write_bytes(b"changed")
    _ = (first.base / "alpha/__init__.py").write_text("changed")
    second = make_press_world(second_path, make_target, cache)
    second_archive = second.skill / "scripts/alpha.pyz"
    assert archive.read_bytes() == b"changed"
    assert second_archive.read_bytes() == expected
    (saved,) = cache.glob("*/alpha.pyz")
    assert saved.stat().st_mode & 0o222 == 0
    assert not saved.samefile(archive) and not saved.samefile(second_archive)
    assert not caller_cache.exists()
    with ZipFile(second_archive) as built:
        assert b'print("alpha")' in built.read("site-packages/alpha/__init__.py")
    assert writes == ["alpha.pyz"]


def test_setup_archives_follow_source_and_lock_changes(tmp_path: Path, make_target: Callable[..., Path]) -> None:
    cache = tmp_path / "archives"
    world = make_world(tmp_path, make_target, cache, outside=True, include="other")
    archive = world.skill / "scripts/alpha.pyz"
    original = archive.read_bytes()
    new_source = 'def main() -> None:\n    print("edited")\n'
    _ = (world.base / "alpha/__init__.py").write_text(new_source)
    copy_setup_archives(world.skill, cache)
    assert archive.read_bytes() != original
    with ZipFile(archive) as built:
        assert built.read("site-packages/alpha/__init__.py") == new_source.encode()
        assert built.read("site-packages/other/__init__.py") == b"VERSION = 1\n"

    edited = archive.read_bytes()
    lock = world.base / "uv.lock"
    _ = lock.write_text(lock.read_text() + "\n# different lock\n")
    copy_setup_archives(world.skill, cache)
    assert archive.read_bytes() == edited
    assert sum(item.is_dir() for item in cache.iterdir()) == 3


def _two_target_skill(root: Path, make_target: Callable[..., Path]) -> Path:
    skill = make_target(root)
    _ = (skill / "wedge.toml").write_text(WEDGE_TOML)
    project = root / "proj"
    (project / "beta").mkdir(parents=True)
    _ = (project / "pyproject.toml").write_text('[project]\nname = "proj"\nversion = "0"\n')
    _ = (project / "uv.lock").write_text("lock\n")
    _ = (project / "alpha.py").write_text(ALPHA_SOURCE)
    _ = (project / "beta/__init__.py").write_text(BETA_SOURCE)
    return skill


def test_concurrent_setups_build_one_shared_set(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, make_target: Callable[..., Path]) -> None:
    writes: list[str] = []

    def write(site_dir: Path, entry: str, out_path: Path, trees: dict[str, Path] | None = None) -> None:
        writes.append(out_path.name)
        write_archive(site_dir, entry, out_path, trees)

    monkeypatch.setattr(wedge_archive, "write_archive", write)
    skills: list[Path] = []
    for name in ("first", "second"):
        (tmp_path / name).mkdir()
        skills.append(_two_target_skill(tmp_path / name, make_target))
    cache = tmp_path / "archives"
    ready = Barrier(2)

    def setup(skill: Path) -> None:
        _ = ready.wait(timeout=5)
        copy_setup_archives(skill, cache)

    with ThreadPoolExecutor(max_workers=2) as pool:
        for pending in [pool.submit(setup, skill) for skill in skills]:
            pending.result()
    assert sorted(writes) == ["alpha.pyz", "beta.pyz"]
    for filename in ("alpha.pyz", "beta.pyz"):
        first, second = (skill / "scripts" / filename for skill in skills)
        assert first.read_bytes() == second.read_bytes()
        assert not first.samefile(second)


def test_failed_setup_does_not_publish_a_partial_set(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, make_target: Callable[..., Path]) -> None:
    skill = _two_target_skill(tmp_path, make_target)

    writes: list[str] = []

    def fail_beta(site_dir: Path, entry: str, out_path: Path, trees: dict[str, Path] | None = None) -> None:
        if out_path.name == "beta.pyz":
            raise OSError("cannot write beta")
        write_archive(site_dir, entry, out_path, trees)
        writes.append(out_path.name)

    cache = tmp_path / "archives"
    with monkeypatch.context() as patch:
        patch.setattr(wedge_archive, "write_archive", fail_beta)
        with pytest.raises(AssertionError, match="cannot write beta"):
            copy_setup_archives(skill, cache)
    assert writes == ["alpha.pyz"]
    assert not list(cache.glob("*/"))
    assert not (skill / "scripts/alpha.pyz").exists()

    copy_setup_archives(skill, cache)
    for filename, member, source in (
        ("alpha.pyz", "alpha.py", ALPHA_SOURCE), ("beta.pyz", "beta/__init__.py", BETA_SOURCE),
    ):
        with ZipFile(skill / "scripts" / filename) as built:
            assert built.read(f"site-packages/{member}") == source.encode()
