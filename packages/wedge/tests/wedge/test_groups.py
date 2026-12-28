"""AC-W2: build_many exports each skill's groups and splits sites on them."""

from __future__ import annotations

from pathlib import Path
from typing import Callable
from zipfile import ZipFile

import pytest

from wedge._build import build_many


@pytest.mark.ac("wedge-skill-packaging:AC-W2")
def test_build_many_exports_each_skills_groups_and_splits_sites(
    tmp_path: Path,
    copy_consumer: Callable[[Path], Path],
    group_wheel_installs: Callable[[Path], list[set[str]]],
) -> None:
    project = copy_consumer(tmp_path / "consumer")
    installed = group_wheel_installs(project)
    plain = project / "skills" / "hello"
    extra = plain.with_name("hello-extra")
    extra.mkdir()
    config = (plain / "wedge.toml").read_text() + '\nbytecode = []\n'
    _ = (plain / "wedge.toml").write_text(config)
    _ = (extra / "wedge.toml").write_text(
        config.replace('name = "hello"', 'name = "hello-extra"')
        .replace('source = "hello.py"', 'source = "../hello/hello.py"')
        + '\ngroups = ["extra"]\n'
    )

    outcomes = build_many([plain, extra], tmp_path / "out", jobs=1)

    assert [(o.item, o.error) for o in outcomes] == [(plain, None), (extra, None)]
    assert installed == [{"base_dep"}, {"base_dep", "extra_dep"}]
    for outcome, has_extra in zip(outcomes, (False, True), strict=True):
        assert outcome.value is not None
        with ZipFile(outcome.value.path) as archive:
            assert archive.read("site-packages/base_dep/__init__.py") == b"VALUE = 1\n"
            assert ("site-packages/extra_dep/__init__.py" in archive.namelist()) == has_extra
