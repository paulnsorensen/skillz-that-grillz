"""The `references.*` checks of `skillz-experiment audit-facts` on a collection whose skills share reference files."""
from __future__ import annotations

import json
from pathlib import Path
from typing import cast

import pytest

from skillz_experiments._cli import main

Check = dict[str, object]
SHARED = "references/gate.md"


def write_skill(package: Path, body: str, references: tuple[str, ...] = ()) -> Path:
    for relative in references:
        target = package / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        _ = target.write_text("# Reference\n")
    package.mkdir(parents=True, exist_ok=True)
    _ = (package / "SKILL.md").write_text(f"---\nname: {package.name}\ndescription: Demo.\n---\n# demo\n\n{body}\n")
    return package


def audit(package: Path, check: str, capsys: pytest.CaptureFixture[str]) -> list[Check]:
    assert main(["audit-facts", str(package)]) == 0
    document = cast(dict[str, list[Check]], json.loads(capsys.readouterr().out))
    return [item for item in document["checks"] if item["id"] == check]


def orphan(package: Path, capsys: pytest.CaptureFixture[str]) -> tuple[object, object]:
    hit, = audit(package, "references.orphan", capsys)
    return hit["status"], hit["detail"]


@pytest.mark.ac("gh-912:AC-1")
@pytest.mark.ac("gh-912:AC-2")
@pytest.mark.parametrize("mention", ["[gate](../cheese/references/gate.md#top)", "`skills/cheese/references/gate.md`",
                                     "`${CLAUDE_SKILL_DIR}/../cheese/references/gate.md`"])
def test_a_reference_that_a_sibling_skill_names_is_no_orphan(mention: str, tmp_path: Path,
                                                             capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / ".git").mkdir()
    package = write_skill(tmp_path / "skills/cheese", "Route.", (SHARED,))
    _ = write_skill(tmp_path / "skills/age", "Review.")
    _ = write_skill(tmp_path / "skills/cook", f"Follow {mention}.")
    assert orphan(package, capsys) == ("pass", "sibling skill `cook` names it")


@pytest.mark.ac("gh-912:AC-3")
@pytest.mark.parametrize("body", [
    "Cook.",
    "Follow `references/gate.md` and `./references/gate.md`.",  # The sibling's own file.
    "Follow `../mold/references/gate.md`.",
    "Follow `../cheese/references/gate.md.bak`.",
])
def test_a_reference_that_no_skill_names_is_an_orphan(body: str, tmp_path: Path,
                                                      capsys: pytest.CaptureFixture[str]) -> None:
    package = write_skill(tmp_path / "cheese", "Route.", (SHARED,))
    sibling = write_skill(tmp_path / "cook", body, ("references/more.md",))
    _ = (sibling / "references/more.md").write_text("Only a reference names ../cheese/references/gate.md.\n")
    (tmp_path / "notes").mkdir()
    _ = (tmp_path / "notes/README.md").write_text("See ../cheese/references/gate.md.\n")
    (tmp_path / "alias").symlink_to("cook")
    assert orphan(package, capsys) == ("fail", "neither SKILL.md nor a sibling SKILL.md names it")


@pytest.mark.ac("gh-912:AC-3")
def test_a_skill_that_is_the_repository_root_has_no_sibling_skills(tmp_path: Path,
                                                                   capsys: pytest.CaptureFixture[str]) -> None:
    package = write_skill(tmp_path / "cheese", "Route.", (SHARED,))
    (package / ".git").mkdir()
    _ = write_skill(tmp_path / "cook", "Follow ../cheese/references/gate.md.")
    assert orphan(package, capsys)[0] == "fail"


def test_an_unreadable_sibling_stops_the_audit_and_is_named(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    package = write_skill(tmp_path / "cheese", "Route.", (SHARED,))
    _ = (write_skill(tmp_path / "cook", "Cook.") / "SKILL.md").write_bytes(b"\xff\xfe")
    assert main(["audit-facts", str(package)]) == 1
    captured = capsys.readouterr()
    assert captured.out == "" and "cook/SKILL.md must be UTF-8 text" in captured.err


@pytest.mark.ac("gh-913:AC-1")
@pytest.mark.parametrize("entry", [
    "Read `references/gate.md` before grading a finding.",
    "Read `references/gate.md` before assembling a fan-out context packet, and its § Evidence before gathering evidence.",
    "Read `references/gate.md` before a sub-agent dispatch.",
    "When a run stops, open [the gate](references/gate.md).",
    "Read the [Go](references/go.md) or [gate](references/gate.md) catalog\n  only when the diff needs it.",
    "Use `references/gate.md` for the capability matrix.",
])
def test_an_entry_that_states_its_trigger_as_a_sentence_passes(entry: str, tmp_path: Path,
                                                               capsys: pytest.CaptureFixture[str]) -> None:
    package = write_skill(tmp_path / "cook", f"## References\n\n- {entry}", (SHARED,))
    hit, = audit(package, "references.read-trigger", capsys)
    assert hit["status"] == "pass"


@pytest.mark.ac("gh-913:AC-2")
@pytest.mark.ac("gh-913:AC-3")
@pytest.mark.parametrize("entry", [
    "`references/when.md`",
    "[When to stop](references/when.md)",
    "`references/when.md` is the generated command inventory.",
    "`references/when.md` — notes for the run.",
    "`references/when.md` lists the rules for a stop.",
    "See `references/when.md`. The run stops before the merge.",
])
def test_an_entry_without_a_condition_fails_and_names_an_accepted_form(entry: str, tmp_path: Path,
                                                                       capsys: pytest.CaptureFixture[str]) -> None:
    package = write_skill(tmp_path / "cook", f"## References\n\n- {entry}", ("references/when.md",))
    hit, = audit(package, "references.read-trigger", capsys)
    assert (hit["status"], hit["line"]) == ("fail", 9)
    assert hit["detail"] == ("`references/when.md` entry has no read trigger; "
                             + "one accepted form is: Read `references/when.md` when CONDITION")
