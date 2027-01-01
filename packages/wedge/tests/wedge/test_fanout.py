"""AC-W9: one wedge command builds or bundles every skill under a root.

A consumer with many skills runs one command, wedge runs the skills in
parallel, one skill's failure never stops the others, and an empty root is an
error rather than a silent no-op.
"""

from __future__ import annotations

import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable

import fromargs
import pytest

import wedge._build as wedge_build
import wedge._fanout as wedge_fanout
import wedge._layer_cache as layer_cache
from wedge._build import build_many
from wedge._cli import build_cmd, bundle_cmd
from wedge._fanout import fan_out

SKILLS = Path("skills")


def _second_skill(consumer: Path, name: str = "goodbye") -> Path:
    """A second skill over the same project and source as ``hello``."""
    skill = consumer / SKILLS / name
    skill.mkdir()
    config = (
        (consumer / SKILLS / "hello" / "wedge.toml")
        .read_text()
        .replace('name = "hello"', f'name = "{name}"')
        .replace('source = "hello.py"', 'source = "../hello/hello.py"')
    )
    _ = (skill / "wedge.toml").write_text(config)
    return skill


@pytest.mark.ac("wedge-skill-packaging:AC-W9")
def test_bundle_root_writes_every_skill_and_check_passes(
    tmp_path: Path, copy_consumer: Callable[[Path], Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    consumer = copy_consumer(tmp_path / "consumer")
    second = _second_skill(consumer)
    monkeypatch.chdir(consumer)

    bundled = bundle_cmd(root=[str(SKILLS)], jobs=2)

    assert set(bundled) == {"hello", "goodbye"}
    assert bundled["goodbye"]["path"] == str(second / "scripts" / "goodbye.pyz")
    assert bundle_cmd(root=[str(SKILLS)], check=True) == bundled


@pytest.mark.ac("wedge-skill-packaging:AC-W9")
def test_build_root_writes_every_asset_under_out(
    tmp_path: Path, copy_consumer: Callable[[Path], Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    consumer = copy_consumer(tmp_path / "consumer")
    _ = _second_skill(consumer)
    monkeypatch.chdir(consumer)

    built = build_cmd(root=[str(SKILLS)], out="dist", jobs=2)

    assert set(built) == {"hello", "goodbye"}
    for name, result in built.items():
        path = Path(result["path"])
        assert path.parent == consumer / "dist"
        assert path.name == f"{name}-{result['content_sha256'][:12]}.pyz"
        assert path.is_file()


@pytest.mark.ac("wedge-skill-packaging:AC-W9")
def test_one_broken_skill_fails_the_command_but_not_the_others(
    tmp_path: Path, copy_consumer: Callable[[Path], Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    consumer = copy_consumer(tmp_path / "consumer")
    broken = _second_skill(consumer, "broken")
    _ = (broken / "wedge.toml").write_text('name = "broken"\n')
    monkeypatch.chdir(consumer)

    with pytest.raises(fromargs.CliError) as raised:
        _ = bundle_cmd(root=[str(SKILLS)])

    assert str(SKILLS / "broken") in str(raised.value)
    assert "hello" not in str(raised.value)
    bundle = consumer / SKILLS / "hello" / "scripts" / "hello.pyz"
    assert bundle.is_file(), "the healthy skill was still bundled"


@pytest.mark.ac("wedge-skill-packaging:AC-W9")
@pytest.mark.parametrize("command", [build_cmd, bundle_cmd])
def test_a_root_without_skills_is_an_error(
    tmp_path: Path, command: Callable[..., object], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "empty").mkdir()

    with pytest.raises(fromargs.CliError, match="no \\*/wedge.toml under empty"):
        _ = command(root=["empty"])


@pytest.mark.ac("wedge-skill-packaging:AC-W9")
def test_fan_out_runs_skills_concurrently_and_keeps_input_order(tmp_path: Path) -> None:
    # Both operations wait at one barrier: only a parallel run gets past it.
    barrier = threading.Barrier(2, timeout=5)

    def operation(skill_dir: Path) -> str:
        _ = barrier.wait()
        return skill_dir.name

    outcomes = fan_out([tmp_path / "b", tmp_path / "a"], operation, jobs=2)

    assert [o.value for o in outcomes] == ["b", "a"]
    assert all(o.error is None for o in outcomes)


@pytest.mark.ac("wedge-skill-packaging:AC-W9")
def test_fan_out_with_one_job_uses_one_worker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    limits: list[int] = []

    def executor(*, max_workers: int) -> ThreadPoolExecutor:
        limits.append(max_workers)
        return ThreadPoolExecutor(max_workers=max_workers)

    monkeypatch.setattr(wedge_fanout, "ThreadPoolExecutor", executor)
    items = [tmp_path / name for name in ("b", "a", "c")]
    outcomes = fan_out(items, lambda item: item.name, jobs=1)

    assert limits == [1]
    assert [(o.item, o.value, o.error) for o in outcomes] == [
        (tmp_path / "b", "b", None),
        (tmp_path / "a", "a", None),
        (tmp_path / "c", "c", None),
    ]


@pytest.mark.ac("wedge-skill-packaging:AC-W9")
def test_skills_over_one_project_share_one_site_directory(
    tmp_path: Path, copy_consumer: Callable[[Path], Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    consumer = copy_consumer(tmp_path / "consumer")
    _ = _second_skill(consumer)
    populated: list[Path] = []
    original = layer_cache.cached_layer

    def counting(key: str, populate: Callable[[Path], None]) -> tuple[Path, dict[str, str]]:
        def counted(dest: Path) -> None:
            populated.append(dest)
            populate(dest)

        return original(key, counted)

    monkeypatch.setattr(wedge_build, "cached_layer", counting)

    outcomes = build_many([consumer / SKILLS / "hello", consumer / SKILLS / "goodbye"], tmp_path / "dist")

    assert [o.error for o in outcomes] == [None, None]
    assert len(populated) == 1, "two skills over one project and source populate one site"
    assert {o.value.name for o in outcomes if o.value is not None} == {"hello", "goodbye"}


@pytest.mark.ac("wedge-skill-packaging:AC-W9")
def test_a_site_that_cannot_be_populated_fails_each_skill_that_shares_it(
    tmp_path: Path, copy_consumer: Callable[[Path], Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    consumer = copy_consumer(tmp_path / "consumer")
    _ = _second_skill(consumer)

    def failing(_key: str, _populate: Callable[[Path], None]) -> tuple[Path, dict[str, str]]:
        raise subprocess.CalledProcessError(1, ["uv", "pip", "install"], stderr="index unreachable\n")

    monkeypatch.setattr(wedge_build, "cached_layer", failing)

    outcomes = build_many([consumer / SKILLS / "hello", consumer / SKILLS / "goodbye"], tmp_path / "dist")

    assert [o.error for o in outcomes] == ["uv exited 1: index unreachable"] * 2


@pytest.mark.ac("wedge-skill-packaging:AC-W9")
def test_two_skills_with_one_name_both_fail_and_the_rest_build(
    tmp_path: Path, copy_consumer: Callable[[Path], Path]
) -> None:
    consumer = copy_consumer(tmp_path / "consumer")
    twin = _second_skill(consumer, "hello-twin")
    _ = (twin / "wedge.toml").write_text(
        (twin / "wedge.toml").read_text().replace('name = "hello-twin"', 'name = "hello"')
    )
    other = _second_skill(consumer, "goodbye")

    outcomes = build_many([consumer / SKILLS / "hello", twin, other], tmp_path / "dist")

    assert [o.error for o in outcomes[:2]] == ["duplicate target name 'hello'"] * 2
    assert outcomes[2].error is None and outcomes[2].value is not None
    assert sorted(p.name for p in (tmp_path / "dist").iterdir()) == [outcomes[2].value.path.name]


@pytest.mark.ac("wedge-skill-packaging:AC-W9")
def test_fan_out_reports_a_subprocess_failure_with_its_stderr(tmp_path: Path) -> None:
    def operation(_skill_dir: Path) -> None:
        raise subprocess.CalledProcessError(2, ["uv", "pip"], stderr="no such wheel\n")

    outcomes = fan_out([tmp_path], operation, jobs=1)

    assert outcomes[0].value is None
    assert outcomes[0].error == "uv exited 2: no such wheel"
