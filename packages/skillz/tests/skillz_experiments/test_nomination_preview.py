"""Show which required IDs span independent development families before measuring a baseline."""
from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import cast

import pytest

from skillz_experiments._cases import loads_untrusted, mapping
from skillz_experiments._cli import main
from skillz_experiments._intake import DRAFT_NAME
from skillz_experiments._records import write
from test_journey_kinds import journeys, task_and_journey, tasks
from test_journey_progress import journey_expected
from test_multi_pass_proofs import Capture, plan_multi_pass

ARGS = ("--kind", "journey", "--seed", "20261006", "--edit", "prose")


def _preview(target: Path, draft: Path, capsys: Capture, *args: str) -> dict[str, object]:
    report = plan_multi_pass(target, draft, capsys, *ARGS, *args, success=False)
    assert "case-proof-missing" in str(report)
    preview = mapping(report["preview"])
    assert "review_hash" not in preview
    return preview


@pytest.mark.ac("gh-811:AC-1")
def test_count_families_not_siblings_before_proofs(
    tmp_path: Path, make_target: Callable[..., Path], capsys: Capture,
) -> None:
    target = make_target(tmp_path)
    task_and_journey(target)
    draft = tmp_path / DRAFT_NAME
    cases = journeys("journey", "j", families=7)
    write(draft, cases + tasks(6))
    before = _preview(target, draft, capsys)
    rows = cast(list[dict[str, str]], before["assignments"])
    splits = {row["family"]: row["split"] for row in rows if row["kind"] == "journey"}
    first = min(family for family, split in splits.items() if split == "validation")
    for case in cases:
        family = str(case["family"])
        split = splits[family]
        names = ["reserved"] if split == "holdout" else ["handoff", f"{split}-only", "one"]
        case["expected"] = {"must": ["preserve the handoff"], "criteria": [
            {"id": name, "text": f"THE agent SHALL check {name}.",
             "must": name != "one" or split == "train" or family == first} for name in names]}
    write(draft, cases + tasks(6))
    after = _preview(target, draft, capsys)
    assert after["assignments"] == before["assignments"]
    assert after["development"] == before["development"]
    assert after["nomination"] == {
        "required_families": {
            "handoff": {"train": 2, "validation": 2},
            "one": {"train": 2, "validation": 1},
            "train-only": {"train": 2, "validation": 0},
            "validation-only": {"train": 0, "validation": 2},
        },
        "validation_without_required": 0,
        "covered_ids": ["handoff"],
        "gaps": {
            "one": "insufficient independent families",
            "train-only": "train-only",
            "validation-only": "validation-only",
        },
    }


@pytest.mark.ac("gh-811:AC-2")
def test_optional_only_validation_cases_prevent_nomination(
    tmp_path: Path, make_target: Callable[..., Path], capsys: Capture,
) -> None:
    target = make_target(tmp_path)
    task_and_journey(target)
    draft = tmp_path / DRAFT_NAME
    cases = journeys("journey", "j", families=7)
    for case in cases:
        if str(case["id"]).endswith("-1"):
            case["expected"] = journey_expected()
    write(draft, cases + tasks(6))
    result = mapping(_preview(target, draft, capsys)["nomination"])
    assert result["validation_without_required"] == 2
    assert result["required_families"] == {
        name: {"train": 2, "validation": 2} for name in ("handoff", "routing", "consent")}
    assert result["covered_ids"] == []
    assert result["gaps"] == {}


@pytest.mark.ac("gh-811:AC-2")
def test_scored_validation_tasks_prevent_nomination(
    tmp_path: Path, make_target: Callable[..., Path], capsys: Capture,
) -> None:
    target = make_target(tmp_path)
    task_and_journey(target)
    draft = tmp_path / DRAFT_NAME
    # Pair one journey and one task in each family, regardless of the split.
    cases = journeys("journey", "j", families=7, size=1)
    paired_tasks = tasks(7)[::2]
    for case, task in zip(cases, paired_tasks, strict=True):
        case["expected"] = journey_expected()
        task["family"] = case["family"]
    write(draft, cases + paired_tasks)
    result = mapping(_preview(target, draft, capsys, "--kind", "task")["nomination"])
    assert result["required_families"] == {
        name: {"train": 2, "validation": 2} for name in ("handoff", "routing", "consent")}
    assert result["validation_without_required"] == 2
    assert result["covered_ids"] == []


@pytest.mark.ac("gh-811:AC-4")
def test_gaps_name_the_missing_side_and_stay_stable_across_runs(
    tmp_path: Path, make_target: Callable[..., Path], capsys: Capture,
) -> None:
    target = make_target(tmp_path)
    task_and_journey(target)
    draft = tmp_path / DRAFT_NAME
    cases = journeys("journey", "j", families=7)
    write(draft, cases + tasks(6))
    rows = cast(list[dict[str, str]], _preview(target, draft, capsys)["assignments"])
    splits = {row["family"]: row["split"] for row in rows if row["kind"] == "journey"}
    for case in cases:
        names = ["reserved"] if splits[str(case["family"])] == "holdout" else ["handoff", "train-only"]
        if splits[str(case["family"])] == "validation":
            names = ["handoff", "validation-only"]
        case["expected"] = {"must": ["preserve the handoff"], "criteria": [
            {"id": name, "text": f"THE agent SHALL check {name}.", "must": True} for name in names]}
    write(draft, cases + tasks(6))
    first = _preview(target, draft, capsys)
    second = _preview(target, draft, capsys)
    assert second["assignments"] == first["assignments"]
    assert second["nomination"] == first["nomination"]
    gaps = mapping(mapping(first["nomination"])["gaps"])
    assert gaps == {"train-only": "train-only", "validation-only": "validation-only"}


@pytest.mark.ac("gh-811:AC-5")
def test_infeasible_design_reports_no_covered_ids(
    tmp_path: Path, make_target: Callable[..., Path], capsys: Capture,
) -> None:
    target = make_target(tmp_path)
    task_and_journey(target)
    draft = tmp_path / DRAFT_NAME
    cases = journeys("journey", "j", families=7)
    write(draft, cases + tasks(6))
    rows = cast(list[dict[str, str]], _preview(target, draft, capsys)["assignments"])
    splits = {row["family"]: row["split"] for row in rows if row["kind"] == "journey"}
    only = min(family for family, split in splits.items() if split == "train")
    for case in cases:
        names = ["alpha", "beta"] if case["family"] == only else ["optional"]
        case["expected"] = {"must": ["preserve the handoff"], "criteria": [
            {"id": name, "text": f"THE agent SHALL check {name}.", "must": name != "optional"} for name in names]}
    write(draft, cases + tasks(6))
    first = _preview(target, draft, capsys)
    assert _preview(target, draft, capsys) == first
    result = mapping(first["nomination"])
    assert result["covered_ids"] == []
    assert result["gaps"] == {"alpha": "train-only", "beta": "train-only"}

@pytest.mark.ac("gh-811:AC-3")
def test_no_nomination_preview_for_task_only_or_plain_plans(
    tmp_path: Path, make_target: Callable[..., Path], write_draft: Callable[..., list[str]], capsys: Capture,
) -> None:
    target, out = make_target(tmp_path), tmp_path / "run"
    _ = write_draft(out)
    draft = out / DRAFT_NAME
    task_plan = plan_multi_pass(target, draft, capsys)
    assert "nomination" not in mapping(task_plan["preview"])

    task_and_journey(target)
    write(draft, journeys("journey", "j", families=7) + tasks(6))
    assert main(["plan", "--target", str(target), "--draft", str(draft), *ARGS]) == 0
    plain = mapping(loads_untrusted(capsys.readouterr().out))
    assert "nomination" not in mapping(plain["preview"])
    assert not (out / "run.json").exists()
