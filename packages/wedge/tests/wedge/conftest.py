"""Shared fixtures for the wedge suite."""

from __future__ import annotations

import fcntl
import os
import shutil
import stat
import tempfile
from pathlib import Path
from typing import Callable, TypedDict
from zipfile import ZIP_DEFLATED, ZipFile

import pytest

from wedge._build import build

REPO_ROOT = Path(__file__).resolve().parents[4]
FIXTURE_SKILL_DIR = REPO_ROOT / "packages" / "wedge" / "examples" / "skills" / "cheese-cave"
CONSUMER_DIR = REPO_ROOT / "packages" / "wedge" / "examples" / "consumer"


class FakeGh(TypedDict):
    store: Path
    repo: str


@pytest.fixture(autouse=True)
def private_layer_cache(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Give each test its own wedge cache, so no test reads or writes the user's cache or another test's."""
    cache = tmp_path_factory.mktemp("wedge-cache")
    monkeypatch.setenv("WEDGE_CACHE", str(cache))
    return cache

@pytest.fixture
def repo_root() -> Path:
    """The checkout this test session runs from."""
    return REPO_ROOT


@pytest.fixture(scope="session")
def fixture_skill_dir() -> Path:
    """The committed cheese-cave fixture; already ``wedge lock``-ed."""
    return FIXTURE_SKILL_DIR


@pytest.fixture(scope="session")
def archive_once() -> Callable[[Path, Callable[[Path], Path]], Path]:
    def prepare(root: Path, build_archive: Callable[[Path], Path]) -> Path:
        root.mkdir(exist_ok=True)
        archive = root / "cheese-cave.pyz"
        with (root / "build.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if not archive.is_file():
                with tempfile.TemporaryDirectory(dir=root) as directory:
                    built = build_archive(Path(directory))
                    built.chmod(stat.S_IMODE(built.stat().st_mode) & ~0o222)
                    _ = built.replace(archive)
        return archive

    return prepare


@pytest.fixture(scope="session")
def cheese_cave_archive(
    pytestconfig: pytest.Config,
    tmp_path_factory: pytest.TempPathFactory,
    fixture_skill_dir: Path,
    archive_once: Callable[[Path, Callable[[Path], Path]], Path],
) -> Path:
    """Share one read-only archive, not its build cache, across local pytest workers."""
    worker_base = tmp_path_factory.getbasetemp()
    run_base = worker_base.parent if hasattr(pytestconfig, "workerinput") else worker_base

    def build_archive(scratch: Path) -> Path:
        with pytest.MonkeyPatch.context() as patch:
            patch.setenv("WEDGE_CACHE", str(scratch / "cache"))
            return build(fixture_skill_dir, scratch / "out").path

    return archive_once(run_base / "cheese-cave-archive", build_archive)


@pytest.fixture
def built_pyz(tmp_path: Path, cheese_cave_archive: Path) -> Path:
    archive = tmp_path / cheese_cave_archive.name
    _ = shutil.copy(cheese_cave_archive, archive)
    archive.chmod(stat.S_IMODE(archive.stat().st_mode) | stat.S_IWUSR)
    return archive


@pytest.fixture(scope="session")
def consumer_dir() -> Path:
    """The committed consumer-repo example; its skills are ``wedge lock``-ed."""
    return CONSUMER_DIR


@pytest.fixture
def copy_consumer() -> Callable[[Path], Path]:
    """Factory: copy the consumer example to a directory outside this repo."""

    def _copy(dest: Path) -> Path:
        _ = shutil.copytree(
            CONSUMER_DIR, dest, ignore=shutil.ignore_patterns(".venv", "__pycache__", "*.pyc")
        )
        return dest

    return _copy


def _copy_repo_subset(dest: Path) -> Path:
    """Copy only the build-input files, at the same relative layout, into
    ``dest`` so a test can exercise a second, independent checkout path."""
    # The workspace root holds the one uv.lock; uv needs every member's pyproject.toml.
    for name in ("pyproject.toml", "uv.lock", "packages/fromargs/pyproject.toml", "packages/wedge/pyproject.toml"):
        (dest / name).parent.mkdir(parents=True, exist_ok=True)
        _ = shutil.copy2(REPO_ROOT / name, dest / name)
    _ = shutil.copytree(
        REPO_ROOT / "packages" / "fromargs" / "src" / "fromargs",
        dest / "packages" / "fromargs" / "src" / "fromargs",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    skill_dir = dest / "packages" / "wedge" / "examples" / "skills" / "cheese-cave"
    skill_dir.mkdir(parents=True)
    example_dir = dest / "packages" / "fromargs" / "examples"
    example_dir.mkdir(parents=True)
    _ = shutil.copy2(
        REPO_ROOT / "packages" / "fromargs" / "examples" / "cheese_cave.py",
        example_dir / "cheese_cave.py",
    )
    _ = shutil.copy2(FIXTURE_SKILL_DIR / "wedge.toml", skill_dir / "wedge.toml")
    return skill_dir


def _copy_locked_fixture(dest: Path) -> Path:
    """``_copy_repo_subset`` plus the committed lock and launcher."""
    skill_dir = _copy_repo_subset(dest)
    _ = shutil.copytree(FIXTURE_SKILL_DIR / "scripts", skill_dir / "scripts")
    return skill_dir


@pytest.fixture
def copy_repo_subset() -> Callable[[Path], Path]:
    """Factory: copy the build-input subset into a fresh directory."""
    return _copy_repo_subset


@pytest.fixture
def copy_locked_fixture() -> Callable[[Path], Path]:
    """Factory: ``copy_repo_subset`` plus the committed lock and launcher."""
    return _copy_locked_fixture


RewritePyz = Callable[..., Path]


def _rewrite_pyz(
    source: Path,
    dest: Path,
    *,
    level: int = 1,
    replace: dict[str, bytes] | None = None,
    extra: dict[str, bytes] | None = None,
) -> Path:
    """Rewrite ``source`` at another deflate level, optionally changing members.

    With no ``replace`` or ``extra`` the result has other compressed bytes but
    the same contents, as another zlib build would produce.
    """
    original = source.read_bytes()
    shebang, separator, _ = original.partition(b"\n")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(source) as archive, dest.open("wb") as output:
        _ = output.write(shebang + separator)
        with ZipFile(output, "w", ZIP_DEFLATED, compresslevel=level) as target:
            for info in archive.infolist():
                data = (replace or {}).get(info.filename, archive.read(info))
                info.compress_type = ZIP_DEFLATED
                target.writestr(info, data, compresslevel=level)
            for name, data in (extra or {}).items():
                target.writestr(name, data)
    return dest


@pytest.fixture
def rewrite_pyz() -> RewritePyz:
    """Factory: recompress a .pyz, optionally replacing or adding members."""
    return _rewrite_pyz


_FAKE_GH_SOURCE = """#!/usr/bin/env python3
# Fake `gh` CLI for wedge publish tests. Understands only the subset of
# `gh release ...` invocations wedge._publish uses. Every call is appended
# to <store>/calls.log. State lives in <store>/state.json, mutated under an
# flock so concurrent fake-gh processes race the same way the real GitHub
# API does: exactly one caller wins a create or a no-clobber upload.

import fcntl
import hashlib
import json
import os
import re
import sys
from pathlib import Path


def _store():
    path = os.environ["WEDGE_FAKE_GH_STORE"]
    return Path(path)


def _log(args):
    with open(_store() / "calls.log", "a") as handle:
        handle.write(json.dumps(args) + "\\n")


def _sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _with_lock(fn):
    store = _store()
    with open(store / "state.lock", "a+") as lock_file:
        fcntl.flock(lock_file, fcntl.LOCK_EX)
        try:
            state_path = store / "state.json"
            state = json.loads(state_path.read_text()) if state_path.is_file() else {}
            result = fn(state)
            state_path.write_text(json.dumps(state))
            return result
        finally:
            fcntl.flock(lock_file, fcntl.LOCK_UN)


def _flag(args, name):
    if name in args:
        idx = args.index(name)
        if idx + 1 < len(args):
            return args[idx + 1]
    return None


def main():
    args = sys.argv[1:]
    _log(args)
    if args[:1] == ["api"]:
        # repos/<owner>/<name>/compare/<base>...<head> --jq .status, answered
        # from state[repo]["branches"][base]: the shas on that branch, tip last.
        match = re.fullmatch(r"repos/([^/]+/[^/]+)/compare/([^.]+)[.]{3}(.+)", args[1])
        if match is None or _flag(args, "--jq") != ".status":
            print(f"fake gh: unsupported api call {args}", file=sys.stderr)
            sys.exit(1)
        api_repo, base, head = match.groups()
        base = base.removeprefix("refs/heads/")

        def op(state):
            return list(state.get(api_repo, {}).get("branches", {}).get(base, []))

        history = _with_lock(op)
        if head not in history:
            print("ahead")
        elif head == history[-1]:
            print("identical")
        else:
            print("behind")
        sys.exit(0)
    if args[:1] != ["release"]:
        print(f"fake gh: unsupported command {args}", file=sys.stderr)
        sys.exit(1)
    sub = args[1] if len(args) > 1 else None
    repo = _flag(args, "--repo")

    if sub == "view":
        tag = args[2]
        want_json = "--json" in args

        def op(state):
            return state.get(repo, {}).get(tag)

        release = _with_lock(op)
        if release is None:
            sys.exit(1)
        if want_json:
            assets = [
                {"name": name, "digest": f"sha256:{info['sha256']}"}
                for name, info in release["assets"].items()
            ]
            print(json.dumps({"assets": assets}))
        sys.exit(0)

    if sub == "create":
        tag = args[2]

        def op(state):
            repo_state = state.setdefault(repo, {})
            if tag in repo_state:
                raise FileExistsError(tag)
            repo_state[tag] = {"assets": {}}

        try:
            _with_lock(op)
        except FileExistsError:
            print(f"release {tag} already exists", file=sys.stderr)
            sys.exit(1)
        sys.exit(0)

    if sub == "upload":
        tag = args[2]
        asset_path = Path(args[3])
        name = asset_path.name
        sha256 = _sha256(asset_path)

        def op(state):
            release = state.setdefault(repo, {}).setdefault(tag, {"assets": {}})
            if name in release["assets"]:
                raise FileExistsError(name)
            assets_dir = _store() / "assets"
            assets_dir.mkdir(exist_ok=True)
            dest = assets_dir / f"{len(release['assets'])}-{name}"
            dest.write_bytes(asset_path.read_bytes())
            release["assets"][name] = {"sha256": sha256, "path": str(dest)}

        try:
            _with_lock(op)
        except FileExistsError:
            print(f"asset {name} already exists", file=sys.stderr)
            sys.exit(1)
        sys.exit(0)

    if sub == "download":
        tag = args[2]
        pattern = _flag(args, "--pattern")
        dest_dir = Path(_flag(args, "--dir"))

        def op(state):
            release = state.get(repo, {}).get(tag, {"assets": {}})
            return release["assets"].get(pattern)

        info = _with_lock(op)
        if info is None:
            print(f"asset {pattern} not found", file=sys.stderr)
            sys.exit(1)
        dest_dir.mkdir(parents=True, exist_ok=True)
        (dest_dir / pattern).write_bytes(Path(info["path"]).read_bytes())
        sys.exit(0)

    print(f"fake gh: unsupported subcommand {sub}", file=sys.stderr)
    sys.exit(1)


if __name__ == "__main__":
    main()
"""


@pytest.fixture
def fake_gh(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, object]:
    """A ``gh`` on ``PATH`` backed by a temp-dir release/asset store."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    store = tmp_path / "gh-store"
    store.mkdir()
    script = bin_dir / "gh"
    _ = script.write_text(_FAKE_GH_SOURCE)
    mode = script.stat().st_mode
    _ = script.chmod(mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)
    _ = monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    _ = monkeypatch.setenv("WEDGE_FAKE_GH_STORE", str(store))
    return {"store": store, "repo": "paulnsorensen/skillz-that-grillz"}
