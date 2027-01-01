"""AC-W8: wedge works in a consumer repository outside this uv workspace.

The consumer example has its own ``pyproject.toml`` and ``uv.lock`` and a
stdlib-only CLI. The test copies it outside this checkout and drives the
``wedge`` CLI there, as a consumer workflow does.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Callable, cast

import pytest

SKILL = Path("skills") / "hello"


def _wedge(cwd: Path, *args: str) -> dict[str, str]:
    result = subprocess.run(
        [sys.executable, "-c", "import wedge; wedge.main()", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    return cast(dict[str, dict[str, str]], json.loads(result.stdout))["hello"]


@pytest.mark.ac("wedge-skill-packaging:AC-W8")
def test_consumer_bundles_checks_and_runs_outside_this_repo(
    tmp_path: Path, copy_consumer: Callable[[Path], Path]
) -> None:
    consumer = copy_consumer(tmp_path / "consumer")

    bundled = _wedge(consumer, "bundle", "--root", "skills")
    assert bundled["path"] == str(consumer / SKILL / "scripts" / "hello.pyz")
    assert _wedge(consumer, "bundle", "--root", "skills", "--check") == bundled
    assert _wedge(consumer, "bundle", str(SKILL)) == bundled

    built = _wedge(consumer, "build", "--root", "skills", "--out", "dist")
    assert (built["key"], built["content_sha256"]) == (bundled["key"], bundled["content_sha256"])
    assert built["path"] == str(consumer / "dist" / f"hello-{built['content_sha256'][:12]}.pyz")

    for archive in (bundled["path"], built["path"]):
        run = subprocess.run(
            [sys.executable, "-I", archive, "cave"],
            capture_output=True,
            text=True,
            cwd="/",
            env={"PATH": "/usr/bin:/bin"},
        )
        assert run.returncode == 0, run.stderr
        assert json.loads(run.stdout) == {"greeting": "hello, cave"}
