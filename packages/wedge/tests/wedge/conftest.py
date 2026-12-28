"""Shared fixtures for the wedge suite."""

from __future__ import annotations

import fcntl
import hashlib
import shutil
import stat
import tempfile
from pathlib import Path
from typing import Callable
from zipfile import ZIP_DEFLATED, ZipFile

import pytest

import wedge._build as wedge_build
from wedge._build import build

REPO_ROOT = Path(__file__).resolve().parents[4]
FIXTURE_SKILL_DIR = REPO_ROOT / "packages" / "wedge" / "examples" / "skills" / "cheese-cave"
CONSUMER_DIR = REPO_ROOT / "packages" / "wedge" / "examples" / "consumer"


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
    """The committed cheese-cave fixture."""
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


@pytest.fixture
def copy_consumer() -> Callable[[Path], Path]:
    """Factory: copy the consumer example to a directory outside this repo."""

    def _copy(dest: Path) -> Path:
        _ = shutil.copytree(
            CONSUMER_DIR, dest, ignore=shutil.ignore_patterns(".venv", "__pycache__", "*.pyc")
        )
        return dest

    return _copy


def _fixture_wheel(index: Path, name: str) -> str:
    package = index / name
    package.mkdir(parents=True)
    module = name.replace("-", "_")
    dist = f"{module}-1.0.dist-info"
    path = package / f"{module}-1.0-py3-none-any.whl"
    with ZipFile(path, "w") as wheel:
        wheel.writestr(f"{module}/__init__.py", "VALUE = 1\n")
        wheel.writestr(f"{dist}/METADATA", f"Metadata-Version: 2.1\nName: {name}\nVersion: 1.0\n")
        wheel.writestr(f"{dist}/WHEEL", "Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n")
        wheel.writestr(f"{dist}/RECORD", "")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    _ = (package / "index.html").write_text(f'<a href="{path.name}#sha256={digest}">{path.name}</a>\n')
    return f"""
[[package]]
name = "{name}"
version = "1.0"
source = {{ registry = "{index.as_uri()}" }}
wheels = [{{ url = "{path.as_uri()}", hash = "sha256:{digest}" }}]
"""


@pytest.fixture
def group_wheel_installs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> Callable[[Path], list[set[str]]]:
    index = tmp_path / "simple"
    wheels = "".join(_fixture_wheel(index, name) for name in ("base-dep", "extra-dep"))
    monkeypatch.setenv("UV_DEFAULT_INDEX", index.as_uri())
    monkeypatch.setenv("UV_OFFLINE", "1")
    monkeypatch.setenv("UV_CACHE_DIR", str(tmp_path / "fixture-cache"))

    def configure(project: Path) -> list[set[str]]:
        _ = (project / "pyproject.toml").write_text(
            """[project]
name = "group-fixture"
version = "0.0.0"
requires-python = ">=3.11"
dependencies = ["base-dep"]

[dependency-groups]
extra = ["extra-dep"]
"""
        )
        # uv lock emits path entries for a file index. Wedge's frozen input needs URLs and wheel hashes.
        _ = (project / "uv.lock").write_text(
            """version = 1
revision = 5
requires-python = ">=3.11"

[[package]]
name = "group-fixture"
version = "0.0.0"
source = { virtual = "." }
dependencies = [{ name = "base-dep" }]

[package.dev-dependencies]
extra = [{ name = "extra-dep" }]

[package.metadata]
requires-dist = [{ name = "base-dep" }]

[package.metadata.requires-dev]
extra = [{ name = "extra-dep" }]
""" + wheels
        )
        installed: list[set[str]] = []
        original = wedge_build._install_third_party  # pyright: ignore[reportPrivateUsage]

        def record_install(requirements: str, site_dir: Path) -> None:
            original(requirements, site_dir)
            installed.append({
                name for name in ("base_dep", "extra_dep") if (site_dir / name / "__init__.py").is_file()
            })

        monkeypatch.setattr(wedge_build, "_install_third_party", record_install)
        return installed

    return configure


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


@pytest.fixture
def copy_repo_subset() -> Callable[[Path], Path]:
    """Factory: copy the build-input subset into a fresh directory."""
    return _copy_repo_subset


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
