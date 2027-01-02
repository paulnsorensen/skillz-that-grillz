"""A skill that lacks an archive it runs stops before the approval question, not after paid calls."""
from __future__ import annotations

import json
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import cast

import pytest

from _need_skill import write_skill
from skillz_experiments._cases import CodedError
from skillz_experiments._cli import main
from skillz_experiments._contract import load_contract
from skillz_experiments.harness import Configuration
from skillz_experiments.run._edit_plan import plan_edit
from skillz_experiments.run._prose_targets import capture_built

RUNTIME = "scripts/fromargs.pyz"
CALL = f"Run `python3 -I {RUNTIME} run scripts/tags.py counts DIR`.\n"
ARCHIVE = b"PK\x03\x04\x00"


def _add(path: Path, text: str) -> None:
    _ = path.write_text(path.read_text() + text)


def _stop(command: list[str], target: Path, out: Path, capsys: pytest.CaptureFixture[str]) -> dict[str, object]:
    assert main([*command, "--target", str(target), "--out", str(out), "--model", "offline", "--harness", "claude"]) == 1
    return cast(dict[str, object], json.loads(capsys.readouterr().err))


def _need(target: Path, out: Path, capsys: pytest.CaptureFixture[str]) -> dict[str, object]:
    return _stop(["need"], target, out, capsys)


@pytest.fixture(autouse=True)
def _no_harness(monkeypatch: pytest.MonkeyPatch) -> None:
    def opened(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("a harness opened before the archive check")

    monkeypatch.setattr(Configuration, "create", opened)


@pytest.mark.parametrize(("declared", "fix"), [(True, "wedge bundle"), (False, "runtime scripts")])
def test_need_asks_for_approval_only_with_every_archive(
        tmp_path: Path, capsys: pytest.CaptureFixture[str], declared: bool, fix: str) -> None:
    target = write_skill(tmp_path)
    if declared:
        _ = (target / "wedge.toml").write_text('name = "fromargs"\n')
    else:
        _add(target / "SKILL.md", CALL)
    missing = _need(target, tmp_path / "missing", capsys)
    assert missing["code"] == "target-not-built"
    assert RUNTIME in str(missing["error"]) and fix in str(missing["error"])
    (target / "scripts").mkdir()
    _ = (target / RUNTIME).write_bytes(ARCHIVE)
    assert _need(target, tmp_path / "built", capsys)["code"] == "cases-unapproved"


@pytest.mark.parametrize(("prefix", "code"), [
    ("${CLAUDE_SKILL_DIR}/", "target-not-built"), ('"$SKILL_DIR/', "target-not-built"), ("${SKILL_DIR}/", "target-not-built"),
    ("$CLAUDE_SKILL_DIR/", "target-not-built"), ('"$SKILL_DIR"/', "target-not-built"), ('"${CLAUDE_SKILL_DIR}"/', "target-not-built"),
    ("$SKILLZ/", "cases-unapproved"), ('"$SKILLZ"/', "cases-unapproved"), ("other/", "cases-unapproved"),
])
def test_a_path_from_the_skill_directory_names_the_runtime(
        tmp_path: Path, capsys: pytest.CaptureFixture[str], prefix: str, code: str) -> None:
    target = write_skill(tmp_path)
    _add(target / "SKILL.md", CALL.replace(RUNTIME, prefix + RUNTIME))
    assert _need(target, tmp_path / "out", capsys)["code"] == code


def test_capture_keeps_an_ignored_archive_of_an_incomplete_wedge_config(tmp_path: Path, make_target: Callable[..., Path]) -> None:
    """A copied skill can lack the parent `wedge.toml` that completes its own one."""
    target = make_target(tmp_path)
    _ = (target / "wedge.toml").write_text('name = "records"\n')
    (target / "scripts").mkdir(exist_ok=True)
    _ = (target / "scripts/records.pyz").write_bytes(ARCHIVE)
    _ = (tmp_path / ".gitignore").write_text("*.pyz\n")
    _ = subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    assert capture_built(target, load_contract(target)).frozen == {"scripts/records.pyz": ARCHIVE}


@pytest.mark.parametrize("declared", [True, False])
def test_a_companion_needs_its_archive_too(tmp_path: Path, make_target: Callable[..., Path], declared: bool) -> None:
    target = make_target(tmp_path, surface={"companions": ["../sibling"]})
    sibling = tmp_path / "sibling"
    (sibling / "scripts").mkdir(parents=True)
    _ = (sibling / "SKILL.md").write_text("---\nname: sibling\ndescription: s\n---\n" + ("" if declared else CALL))
    if declared:
        _ = (sibling / "wedge.toml").write_text('name = "fromargs"\n')
    with pytest.raises(CodedError, match=f"../sibling/{RUNTIME} is missing") as caught:
        _ = plan_edit(target, load_contract(target), "prose")
    assert caught.value.code == "target-not-built"
    _ = (sibling / RUNTIME).write_bytes(ARCHIVE)
    assert ARCHIVE in plan_edit(target, load_contract(target), "prose").seed.frozen.values()


def test_a_companion_guide_that_is_not_utf8_still_names_the_runtime(tmp_path: Path, make_target: Callable[..., Path]) -> None:
    target = make_target(tmp_path, surface={"companions": ["../sibling"]})
    sibling = tmp_path / "sibling"
    sibling.mkdir()
    _ = (sibling / "SKILL.md").write_bytes(b"---\nname: sibling\ndescription: caf\xe9\n---\n" + CALL.encode())
    with pytest.raises(CodedError, match=f"../sibling/{RUNTIME} is missing") as caught:
        _ = capture_built(target, load_contract(target))
    assert caught.value.code == "target-not-built"
