"""The /skillz skill's bundled wedge.pyz builds a skill without a wedge project."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import cast

import pytest

from wedge import build_from_layer, load_targets, populate_site_layer, resolve_target, stage_sources
from wedge._digest import content_sha256

_SKILLZ_DIR = Path(__file__).resolve().parents[4] / "skills" / "skillz"


def test_wedge_package_has_no_shiv_dependency(repo_root: Path) -> None:
    bundle = cast(dict[str, dict[str, list[str]]], tomllib.loads((repo_root / "pyproject.toml").read_text()))
    library = cast(dict[str, dict[str, list[str]]], tomllib.loads((repo_root / "packages" / "wedge" / "pyproject.toml").read_text()))
    assert "wedge" not in bundle["dependency-groups"]
    assert not any(dep.startswith("shiv") for dep in library["project"]["dependencies"])


def _base_python() -> str:
    """Use an interpreter outside this venv to prove the archive is self-contained."""
    return getattr(sys, "_base_executable", sys.executable)


@pytest.fixture
def wedge_pyz(tmp_path: Path) -> Path:
    target = next(target for target in load_targets(_SKILLZ_DIR) if target.name == "wedge")
    paths = resolve_target(_SKILLZ_DIR, target)
    layer = populate_site_layer(paths.project, target.groups, tmp_path / "layer")
    sources = stage_sources(paths, tmp_path / "sources")
    return build_from_layer(layer, sources, target, tmp_path / "wedge-cli")


@pytest.mark.ac("gh-581:AC-11")
def test_bundled_wedge_builds_a_skill_under_an_interpreter_without_shiv(
    wedge_pyz: Path, fixture_skill_dir: Path, built_pyz: Path, tmp_path: Path
) -> None:
    assert list(wedge_pyz.parent.iterdir()) == [wedge_pyz]
    base = _base_python()
    uv = shutil.which("uv")
    assert uv is not None
    directory = subprocess.run([uv, "python", "dir"], check=True, capture_output=True, text=True).stdout.strip()
    compiler_root = Path(directory)
    assert compiler_root.is_absolute(), directory
    out_dir = tmp_path / "out"

    result = subprocess.run(
        [base, "-I", str(wedge_pyz), "build", str(fixture_skill_dir), "--out", str(out_dir)],
        capture_output=True,
        text=True,
        cwd=tmp_path,
        env={
            "PATH": os.pathsep.join([str(Path(uv).absolute().parent), "/usr/bin", "/bin"]),
            "HOME": str(tmp_path / "home"),
            "UV_PYTHON_INSTALL_DIR": str(compiler_root),
            "UV_PYTHON_INSTALL_BIN": "0",
        },
    )

    assert result.returncode == 0, result.stderr
    manifest = cast(dict[str, dict[str, object]], json.loads(result.stdout))
    built = Path(cast(str, manifest["cheese-cave"]["path"]))
    assert built.is_file()
    assert manifest["cheese-cave"]["content_sha256"] == content_sha256(built_pyz)
