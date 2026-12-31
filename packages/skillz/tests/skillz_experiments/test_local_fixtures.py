"""Preview the shipped inputs at the real CLI boundary. No approvals, adapters or live calls."""
from __future__ import annotations

import json
import re
import shutil
from collections import Counter
from pathlib import Path
from typing import cast

import pytest
from _need_skill import write_grading
from skillz_experiments._candidate import Candidate
from skillz_experiments._cli import main
from skillz_experiments._seed import seed_cases
from skillz_experiments.run import _need_routing, _need_suite
from test_skillz_general_journeys import SKILL, shipped

TOYS = ("commit-msg", "changelog-line", "todo-sort")
Capture = pytest.CaptureFixture[str]


def stage(work: Path, identifier: str) -> None:
    for name, content in cast(dict[str, str], shipped(identifier)["files"]).items():
        path = work / name
        path.parent.mkdir(parents=True, exist_ok=True)
        _ = path.write_text(content)


def preview(capsys: Capture, args: list[str], stop: str = "cases-unapproved") -> dict[str, object]:
    assert main(args) == 1
    receipt = capsys.readouterr()
    assert json.loads(receipt.err)["code"] == stop, receipt.err
    if stop != "cases-unapproved":
        return {}
    data = cast(dict[str, object], json.loads(receipt.out))
    assert cast(dict[str, int], data["estimate"])["calls"] > 0
    return data


@pytest.mark.parametrize("toy", TOYS)
def test_each_autoimprove_family_has_a_ready_unapproved_draft(tmp_path: Path, capsys: Capture, toy: str) -> None:
    stage(tmp_path, f"stale-hash-{toy}")
    target, out = tmp_path / "toys" / toy, tmp_path / "run"
    draft = tmp_path / "cases.draft.json"
    assert draft.is_file()
    items = cast(list[dict[str, object]], json.loads((SKILL / "evals/journeys.json").read_text()))
    variants = [item for item in items if f"toys/{toy}/SKILL.md" in cast(dict[str, str], item["files"])
                and "fake_harness.py" in cast(dict[str, str], item["files"])]
    assert len(variants) == 7
    for item in variants:
        assert draft.name in str(item["request"])
        assert cast(dict[str, str], item["files"])[draft.name] == draft.read_text()
    out.mkdir(mode=0o700)
    _ = shutil.copyfile(draft, out / draft.name)
    data = preview(capsys, ["run", "--target", str(target), "--out", str(out), "--model", "toy",
                            "--harness", "command", "--command=python3", f"--command={tmp_path / 'fake_harness.py'}"])
    assert re.fullmatch("[0-9a-f]{64}", str(data["case_hash"]))
    assert str(data["case_hash"]) in str(data["question"])
    assert str(data["question"]).count("| kind task |") == 12


def need(target: Path, out: Path) -> list[str]:
    return ["need", "--target", str(target), "--out", str(out), "--harness", "claude", "--model", "sonnet", "--no-keep"]


@pytest.mark.parametrize("toy", TOYS)
def test_need_stops_for_grading_then_prices_the_three_toy_tasks(tmp_path: Path, capsys: Capture, toy: str) -> None:
    stage(tmp_path, f"need-approval-{toy}")
    target = tmp_path / "toys" / toy
    args = need(target, tmp_path / "run")
    _ = preview(capsys, args, "case-criteria-missing")
    tasks = seed_cases(target)
    assert tasks and len(tasks) == 3 and len({item["family"] for item in tasks}) == 1
    rows: dict[str, dict[str, object]] = {}
    for item in tasks:
        prompt = str(item["request"])
        reference = cast(dict[str, object], item["expected"])
        assertion = cast(list[str], reference["assertions"])[0]
        row: dict[str, object] = {
            "input_hash": _need_suite.input_hash(prompt, cast(dict[str, str], item["files"])),
            "criteria": [{"id": "answer", "from": "assertion:0", "text": assertion}],
        }
        if prompt.startswith(f"/{toy} "):
            row["control_prompt"] = prompt.removeprefix(f"/{toy} ")
        rows[str(item["id"])] = row
    # Simulate review in this disposable copy only. No shipped journey starts with these rows.
    write_grading(target, rows)
    data = preview(capsys, args)
    suite = _need_suite.load(target)
    assert data["skipped"] == [] and len(suite.control_prompts) == 1
    assert set(suite.case_ids) == set(rows)
    assert not (target / "evals/need.json").exists()


def test_self_need_and_private_routing_with_the_three_competing_skills(tmp_path: Path, capsys: Capture) -> None:
    target = tmp_path / "skills" / "skillz"
    _ = shutil.copytree(SKILL, target, ignore=shutil.ignore_patterns("wedge.toml", "__pycache__"))
    plain = preview(capsys, need(target, tmp_path / "plain"))
    suite = _need_suite.load(target)
    assert Counter(case.family for case in suite.cases) == {"cli-contract": 3, "bundle-check": 3}
    assert Counter(row["reason"] for row in suite.skipped) == {"not-applicable": 13}
    for toy in TOYS:
        stage(tmp_path, f"need-approval-{toy}")
        _ = shutil.move(tmp_path / "toys" / toy, target.parent / toy)
    source = (target / "SKILL.md").read_text()
    disabled = "disable-model-invocation: true\n"
    assert disabled in source
    _ = (target / "SKILL.md").write_text(source.replace(disabled, ""))
    data = preview(capsys, [*need(target, tmp_path / "routing"), "--routing"])
    routed = _need_suite.load(target, routing=True)
    probe = _need_routing.build(target, Candidate.capture(target, [], routed.contract), routed)
    assert set(probe.stubs) == set(TOYS) and not probe.disabled
    assert Counter(kind for kind, _ in probe.prompts) == {"trigger": 4, "near-miss": 4}
    assert len({prompt for _, prompt in probe.prompts}) == 8
    assert cast(dict[str, object], data["estimate"])["routing"] == {"calls": 24}
    assert data["suite_hash"] != plain["suite_hash"]
    assert disabled in (SKILL / "SKILL.md").read_text()
