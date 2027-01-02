"""`inspect-skill` on a skill collection whose skills share reference files (gh-911)."""
from __future__ import annotations

import json
from pathlib import Path
from typing import cast

import pytest

from skillz_inspect._cli import main

FRONT = "---\nname: cook\n---\n"
Report = tuple[int, dict[str, object]]


def collection(root: Path, body: str) -> Path:
    """Write a repository with the sibling skills `cook` and `cheese`, and return the SKILL.md of `cook`."""
    (root / ".git").mkdir(parents=True)
    _ = (root / "README.md").write_text("readme\n")
    shared = root / "skills/cheese/references"
    shared.mkdir(parents=True)
    _ = (shared.parent / "SKILL.md").write_text("---\nname: cheese\n---\n# cheese\n")
    _ = (shared / "gate.md").write_text("# Gate\n")
    skill = root / "skills/cook/SKILL.md"
    skill.parent.mkdir()
    _ = skill.write_text(FRONT + body)
    return skill


def inspect(path: Path, capsys: pytest.CaptureFixture[str]) -> Report:
    code = main([str(path)])
    captured = capsys.readouterr()
    assert bool(captured.out) != bool(captured.err)
    return code, cast(dict[str, object], json.loads(captured.out or captured.err))


@pytest.mark.ac("gh-911:AC-1")
@pytest.mark.ac("gh-911:AC-2")
def test_links_to_a_sibling_skill_are_facts_with_their_lines(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    body = ("# cook\n[own](references/own.md)\n\nA span `opens\nhere` before [gate](../cheese/references/gate.md#top) and\n"
            + "[the\nskill](../cheese/SKILL.md \"title\").\n\n- [gate](<../cheese/references/gate.md>)\n")
    code, report = inspect(collection(tmp_path, body), capsys)
    assert code == 0, report
    assert report["body_line_count"] == 9 and report["local_link_targets"] == ["references/own.md"]
    assert report["outside_links"] == [
        {"line": 8, "target": "../cheese/references/gate.md"},
        {"line": 10, "target": "../cheese/SKILL.md"},
        {"line": 12, "target": "../cheese/references/gate.md"},
    ]


def test_a_package_without_outside_links_keeps_its_schema_four_keys(tmp_path: Path,
                                                                    capsys: pytest.CaptureFixture[str]) -> None:
    code, report = inspect(collection(tmp_path, "[own](../cook/references/own.md)\n"), capsys)
    assert code == 0 and report["local_link_targets"] == ["../cook/references/own.md"]
    assert "outside_links" not in report


@pytest.mark.ac("gh-911:AC-3")
@pytest.mark.parametrize("target", [
    "../../../outside.md",  # Leaves the repository.
    "../../README.md",  # Leaves the collection, not the repository.
    "../cheese/references/missing.md",
    "../absent/references/gate.md",
    "../notes/gate.md",  # A sibling directory that is not a skill.
    "../cheese/references/linked.md",  # A symlink in the sibling skill.
    "../alias/references/gate.md",  # A symlink to the sibling skill.
    "..",
])
def test_a_link_that_leaves_the_collection_is_refused_by_name(target: str, tmp_path: Path,
                                                              capsys: pytest.CaptureFixture[str]) -> None:
    path = collection(tmp_path / "repo", f"[gate](../cheese/references/gate.md)\n\n[x]({target})\n")
    _ = (tmp_path / "outside.md").write_text("outside\n")
    skills = path.parents[1]
    (skills / "notes").mkdir()
    _ = (skills / "notes/gate.md").write_text("note\n")
    (skills / "cheese/references/linked.md").symlink_to("gate.md")
    (skills / "alias").symlink_to("cheese")
    code, report = inspect(path, capsys)
    assert code == 3
    assert report["error"] == (f"inspect: link escapes package: `{target}` on line 6 "
                               + "is not an existing path in a sibling skill")


@pytest.mark.ac("gh-911:AC-3")
def test_an_absolute_link_to_a_sibling_skill_is_refused(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = collection(tmp_path, f"[gate]({tmp_path}/skills/cheese/references/gate.md)\n")
    code, report = inspect(path, capsys)
    assert code == 3 and f"`{tmp_path}/skills/cheese/references/gate.md` on line 4" in str(report["error"])


@pytest.mark.ac("gh-911:AC-3")
def test_a_skill_that_is_the_repository_root_has_no_sibling_skills(tmp_path: Path,
                                                                   capsys: pytest.CaptureFixture[str]) -> None:
    path = collection(tmp_path, "[gate](../cheese/references/gate.md)\n")
    (path.parent / ".git").mkdir()
    code, report = inspect(path, capsys)
    assert code == 3 and "`../cheese/references/gate.md` on line 4" in str(report["error"])


def test_a_file_outside_a_skill_has_no_sibling_skills(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    skill = collection(tmp_path, "[gate](../cheese/references/gate.md)\n")
    path = skill.rename(skill.with_name("agent.md"))
    assert inspect(path, capsys) == (3, {"error": "inspect: link escapes package", "exit_code": 3})
