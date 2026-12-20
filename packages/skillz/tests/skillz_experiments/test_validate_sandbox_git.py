"""Validate warns about Git forms that fail when a case rebuilds a repository under the Claude Code sandbox."""
from __future__ import annotations

import json
from pathlib import Path
from typing import cast

import pytest

from skillz_experiments._cases import Fixture, Journey
from skillz_experiments._intake import DraftCase
from skillz_experiments.proof._git_forms import git_form_findings
from test_case_proof_cli import _validate, proof_target  # pyright: ignore[reportPrivateUsage]

CODES = ("sandbox-git-config", "sandbox-git-hooks", "sandbox-git-add-all")
FAILING = ("git init -q -b main\ngit config user.email fixture@example.com\n"
           + "printf '#!/bin/sh\\nexit 0\\n' > .git/hooks/pre-commit\ngit add -A\ngit commit -qm seed\n")
WORKING = ("git init -q -b main\ngit config --global user.email fixture@example.com\n"
           + "git config --global core.hooksPath githooks\nchmod +x githooks/pre-commit\n"
           + "git add notes.txt githooks/pre-commit\ngit commit -qm seed\n")


def _case(request: str = "Run the skill.", files: dict[str, Fixture] | None = None, brief: str | None = None,
          origin: tuple[str, str] | None = None) -> DraftCase:
    return DraftCase("repo-case", "repo", "journey" if brief else "task", request, "skill", files or {}, None,
                     Journey(brief) if brief else None, proof_origin=origin)


def _codes(case: DraftCase) -> list[str]:
    return [str(item["code"]) for item in git_form_findings([case])]


@pytest.mark.ac("gh-717:AC-1")
@pytest.mark.ac("gh-717:AC-2")
@pytest.mark.ac("gh-717:AC-3")
@pytest.mark.ac("gh-717:AC-4")
@pytest.mark.ac("gh-717:AC-5")
def test_packaged_validate_warns_with_a_remedy_and_keeps_the_contract_valid(tmp_path: Path) -> None:
    target, draft = proof_target(tmp_path)
    _ = (target / "evals/proofs/a-1/pass/output/answer.txt").write_text("pass\n")
    cases = cast(list[dict[str, object]], json.loads(draft.read_text()))
    cast(dict[str, str], cases[3]["files"])["restore-repo.sh"] = FAILING
    cast(dict[str, str], cases[4]["files"])["restore-repo.sh"] = WORKING
    _ = draft.write_text(json.dumps(cases))
    code, report = _validate(target, draft, "--edit", "prose")
    findings = cast(list[dict[str, object]], report["findings"])
    found = {str(item["code"]): item for item in findings if item["code"] in CODES}
    assert code == 0 and report["ok"] is True, [item for item in findings if item["severity"] == "error"]
    assert sorted(found) == sorted(CODES)
    assert {(item["severity"], item["file"], item["pointer"]) for item in found.values()} == {("warning", str(draft), "/3")}
    assert all(cast(dict[str, object], item["data"])["case_id"] == "b-0" for item in found.values())
    assert "fixture restore-repo.sh" in str(found["sandbox-git-config"]["message"])
    assert "`git config --global`" in str(found["sandbox-git-config"]["fix"])
    assert "`core.hooksPath`" in str(found["sandbox-git-hooks"]["fix"])
    assert "stage each path by name" in str(found["sandbox-git-add-all"]["fix"])


@pytest.mark.ac("gh-717:AC-1")
@pytest.mark.ac("gh-717:AC-2")
@pytest.mark.ac("gh-717:AC-3")
@pytest.mark.parametrize(("case", "code"), [
    (_case(files={"setup.sh": "git init\ngit config user.email a@example.com\n"}), "sandbox-git-config"),
    (_case("Run `git init`, then `git config user.name Fixture`."), "sandbox-git-config"),
    (_case(files={"setup.sh": "git init repo\ngit -C repo config core.hooksPath hooks\n"}), "sandbox-git-config"),
    (_case(files={"setup.sh": "git init\ncp hook.sh .git/hooks/pre-commit\n"}), "sandbox-git-hooks"),
    (_case(files={"setup.sh": "git init && git add .\n"}), "sandbox-git-add-all"),
    (_case(files={"setup.sh": "git init\ngit add \\\n  --all\n"}), "sandbox-git-add-all"),
    (_case("Commit the work.", brief="Say that you ran git init and then git add -A."), "sandbox-git-add-all"),
])
def test_each_failing_form_warns(case: DraftCase, code: str) -> None:
    assert _codes(case) == [code]


@pytest.mark.ac("gh-717:AC-4")
@pytest.mark.parametrize("case", [
    _case(files={"setup.sh": WORKING}),
    _case(files={"setup.sh": "git init -q && git config user.email a@example.com\n"}),
    _case(files={"setup.sh": "git init\ngit config --get user.email\n"}),
    _case(files={"setup.sh": "git init\ngit config --file shared.cfg core.hooksPath githooks\n"}),
    _case(files={"setup.sh": "git config user.email a@example.com\ncp hook .git/hooks/pre-commit\ngit add -A\n"}),
    _case(files={"setup.sh": {"base64": "Z2l0IGluaXQKZ2l0IGFkZCAtQQo="}}),
])
def test_a_working_form_or_a_case_without_git_init_stays_quiet(case: DraftCase) -> None:
    assert _codes(case) == []


@pytest.mark.ac("gh-717:AC-1")
def test_a_finding_names_the_case_entry_and_each_source_once() -> None:
    case = _case("Run `git config user.email a@example.com`.", {"setup.sh": "git init\ngit config user.name A\n"},
                 origin=("evals/journeys.json", "/2/proof"))
    [found] = git_form_findings([case])
    assert (found["file"], found["pointer"]) == ("evals/journeys.json", "/2")
    assert cast(dict[str, object], found["data"])["sources"] == ["request", "fixture setup.sh"]


@pytest.mark.ac("gh-717:AC-4")
@pytest.mark.parametrize("case", [
    _case(files={"setup.sh": "git init\ngit -c user.email=a@example.com commit -qm seed\n"}),
    _case(files={"setup.sh": "git init\nGIT_AUTHOR_EMAIL=a@example.com git commit -qm seed\n"}),
    _case(files={"setup.sh": "git init\nThen run git config --global user.name Fixture.\n"}),
    _case(files={"setup.sh": "git init\ngit config --get-all user.name\n"}),
])
def test_a_per_command_override_or_a_global_config_in_prose_stays_quiet(case: DraftCase) -> None:
    assert _codes(case) == []


@pytest.mark.ac("gh-717:AC-1")
@pytest.mark.ac("gh-717:AC-3")
@pytest.mark.parametrize(("text", "code"), [
    ("git init\r\ngit config user.email a@example.com\r\n", "sandbox-git-config"),
    ("git init\ngit add -- .\n", "sandbox-git-add-all"),
    ("git init\ngit config --local user.name A\n", "sandbox-git-config"),
    ("git init\necho seeded\ngit config user.name A\n", "sandbox-git-config"),
    ("git init\r\ngit add \\\r\n  --all\r\n", "sandbox-git-add-all"),
    ("git init\ngit config alias.l list\n", "sandbox-git-config"),
    ("git init\ngit config user.name get\n", "sandbox-git-config"),
])
def test_edge_spellings_of_a_failing_form_still_warn(text: str, code: str) -> None:
    assert _codes(_case(files={"setup.sh": text})) == [code]
