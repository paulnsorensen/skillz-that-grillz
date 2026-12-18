"""Offline search with a failed handoff and a second, repairable checkpoint (gh-814)."""
from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import cast

import pytest
from fake_provider import approved_search
from test_contract import set_contract
from test_graders import JOURNEY_GATE, FakeJudge
from test_journey_kinds import RUBRIC_B, journey_kind, journeys
from test_run_search import MODEL, Provider, Search
from test_search_phases import Proposal, State

from skillz_experiments._candidate import Candidate
from skillz_experiments._cases import Case, Journey, case_criteria, mapping
from skillz_experiments._contract import Grader
from skillz_experiments._graders import judge
from skillz_experiments._intake import DRAFT_NAME
from skillz_experiments._records import read
from skillz_experiments.run import run
from skillz_experiments.run._export_outcome import export_outcome
from skillz_experiments.run._record_fields import journey_progress
from skillz_experiments.search import search
from skillz_experiments.search._journey_progress import Evaluation, JourneyProgress

CHECKS = {
    "handoff": True,
    "routing": True,
    "consent": True,
    "brevity": False,
}


def journey_expected() -> dict[str, object]:
    return {"must": ["preserve the handoff"], "criteria": [
        {"id": name, "text": f"THE agent SHALL preserve {name}.", "must": required}
        for name, required in CHECKS.items()]}


def judged_row(case: Case, levels: tuple[int, ...]) -> dict[str, object]:
    answer = {check.id: {"level": level, "reason": "observed"}
              for check, level in zip(case_criteria(case.expected, case.identifier), levels, strict=True)}
    grader = Grader("journey", ("true",), RUBRIC_B)
    score, verdicts, _ = judge(FakeJudge(answer={"criteria": answer}), grader, case, {}, None, holdout=False)
    return {"score": score, "scores": {"command": 1.0, "judge": score},
            "criteria": {name: {"level": v.level, "met": v.level == 4, "reason": v.reason}
                         for name, v in verdicts.items()}}


@pytest.mark.usefixtures("host_login", "cheap_record_writes")
@pytest.mark.ac("gh-814:AC-1")
@pytest.mark.ac("gh-814:AC-2")
@pytest.mark.ac("gh-814:AC-3")
@pytest.mark.parametrize(("objective", "child", "advances"), [
    (None, (2, 3, 4, 4), False),
    ("journey-progress", (2, 3, 4, 4), True),
    ("journey-progress", (2, 2, 4, 4), False),
    ("journey-progress", (2, 4, 3, 4), False),
    ("journey-progress", (2, 4, 2, 4), False),
    ("journey-progress", None, False),
])
def test_only_a_required_gain_without_a_loss_can_break_a_training_tie(
        tmp_path: Path, make_target: Callable[..., Path], approvals: Callable[..., tuple[str, int]],
        monkeypatch: pytest.MonkeyPatch, objective: str | None, child: tuple[int, ...] | None, advances: bool) -> None:
    target, out = make_target(tmp_path), tmp_path / "run"
    set_contract(target, kinds={"journey": journey_kind(JOURNEY_GATE, RUBRIC_B)})
    out.mkdir(mode=0o700)
    cases = [item | {"max_turns": 2, "expected": journey_expected()} for item in journeys("journey", "j", families=6)]
    _ = (out / DRAFT_NAME).write_text(json.dumps(cases))
    state = Search(target)
    evaluate = Provider.evaluate

    def judged(provider: Provider, candidate: Candidate, case: Case, *, holdout: bool = False,
               checks: object = None) -> dict[str, object]:
        row = evaluate(provider, candidate, case, holdout=holdout, checks=checks)
        levels = child if "improved" in candidate.files["SKILL.md"] else (2, 2, 4, 1)
        if levels is None:
            return row | {"score": 0.0, "status": "gate-failed", "scores": {"command": 0.0, "judge": None}}
        return row | judged_row(case, levels)

    monkeypatch.setattr(Provider, "evaluate", judged)
    result = approved_search(target, out, MODEL, *approvals(target, out), factory=state.factory, objective=objective)
    record = mapping(read(out / "run.json"))
    assert result["phase"] == "complete" and record["objective"] == (objective or "quality")
    assert state.improved_calls > 0 and (state.improved_validated > 0) is advances
    assert mapping(record["search"])["retained_seed"] is True
    assert mapping(record["gate"])["verdict"] == "inconclusive"
    assert mapping(record["gate"])["reasons"] == ["winner-equals-baseline"]
    rows = [row for row in cast(list[dict[str, object]], record["outcomes"]) if row.get("split") in ("train", "validation", "holdout")]
    assert rows and all(row["score"] == export_outcome(row)["score"] == 0 for row in rows)
    assert all("required_levels" not in row for row in rows)
    assert any("required_levels" in prompt for prompt in state.prompts) is (objective is not None)


@pytest.mark.ac("gh-814:AC-1")
@pytest.mark.ac("gh-814:AC-3")
def test_a_required_repair_changes_only_the_training_diagnostic() -> None:
    case = Case("j", "f", "train", "Plan.", {}, journey_expected(), "draft", True, kind="journey", journey=Journey("Plan."))
    parent = judged_row(case, (2, 2, 4, 1))
    repaired = judged_row(case, (2, 3, 4, 4))
    broken = judged_row(case, (2, 4, 2, 4))
    assert parent["score"] == repaired["score"] == broken["score"] == 0.0
    assert journey_progress(case, parent) == {
        "required_levels": {"handoff": 2, "routing": 2, "consent": 4}, "required_progress": 5 / 9}
    assert journey_progress(case, repaired) == {
        "required_levels": {"handoff": 2, "routing": 3, "consent": 4}, "required_progress": 6 / 9}
    assert journey_progress(case, broken)["required_levels"] == {"handoff": 2, "routing": 4, "consent": 2}
    assert journey_progress(replace(case, split="validation"), repaired) == {}
    assert journey_progress(replace(case, split="holdout"), repaired) == {}
    assert journey_progress(replace(case, journey=None), repaired) == {}
    assert export_outcome(repaired)["score"] == 0.0
    assert mapping(mapping(export_outcome(repaired)["criteria"])["routing"])["met"] is False


@pytest.mark.ac("gh-814:AC-2")
def test_unjudged_and_incomplete_rows_never_acquire_partial_credit() -> None:
    case = Case("j", "f", "train", "Plan.", {}, journey_expected(), "draft", True, kind="journey", journey=Journey("Plan."))
    row = judged_row(case, (2, 3, 4, 4))
    incomplete = mapping(row["criteria"]).copy()
    del incomplete["brevity"]
    assert journey_progress(case, row | {"criteria": incomplete}) == {}
    assert journey_progress(case, row | {"status": "evaluation-failed"}) == {}
    assert journey_progress(case, row | {"gate_fault": "timeout"}) == {}
    assert journey_progress(case, row | {"scores": {"command": 0, "judge": 0}}) == {}
    assert journey_progress(case, row | {"scores": {"command": 1, "judge": None}}) == {}
    assert journey_progress(case, row | {"scores": None}) == {}
    optional = replace(case, expected={"criteria": [{"id": "format", "text": "THE agent SHALL use prose."}]})
    assert journey_progress(optional, judged_row(optional, (3,))) == {"required_levels": {}}


@pytest.mark.ac("gh-814:AC-3")
def test_a_graded_success_is_not_rounded_into_a_binary_pass() -> None:
    criteria = [{"id": f"r{i}", "text": f"THE agent SHALL follow rule {i}.", "must": True} for i in range(9)]
    case = Case("j", "f", "train", "Plan.", {}, {"criteria": criteria}, "draft", True,
                kind="journey", journey=Journey("Plan."))
    row = judged_row(case, (4, 3, 3, 3, 3, 3, 3, 3, 3))
    assert round(cast(float, row["score"]), 4) == 0.7037
    assert export_outcome(row)["score"] == row["score"]


@dataclass
class _Batch:
    trajectories: list[dict[str, object]] | None


@dataclass
class _TrainingProposal(Proposal):
    eval_before: Evaluation | None = None
    eval_after: Evaluation | None = None


@pytest.mark.ac("gh-814:AC-1")
@pytest.mark.ac("gh-814:AC-2")
def test_the_whole_batch_must_match_and_keep_every_required_level_on_a_tie() -> None:
    policy, state = JourneyProgress(), State([{"SKILL.md": "seed"}])
    parent: dict[str, object] = {"case_id": "a", "required_levels": {"x": 2, "y": 2}, "required_progress": 1 / 3}
    better: dict[str, object] = {"case_id": "a", "required_levels": {"x": 2, "y": 3}, "required_progress": 1 / 2}
    other: dict[str, object] = {"case_id": "b", "required_levels": {"z": 4}, "required_progress": 1.0}
    tied = _TrainingProposal([0.0, 0.75], [0.0, 0.75], eval_before=_Batch([parent, other]), eval_after=_Batch([better, other]))
    assert policy.should_accept(tied, state)
    regressed: dict[str, object] = other | {"required_levels": {"z": 3}, "required_progress": 2 / 3}
    unjudged: dict[str, object] = {"case_id": "b"}
    for rows in ([better, regressed], [other, better], [better], [better, unjudged]):
        assert not policy.should_accept(replace(tied, eval_after=_Batch(rows)), state)
    assert not policy.should_accept(replace(tied, eval_before=None), state)
    assert not policy.should_accept(_TrainingProposal([0.75], [0.75]), state)
    assert not policy.should_accept(_TrainingProposal([0.0, 0.75], [0.75, 0.0]), state)
    assert policy.should_accept(_TrainingProposal([0.0], [0.75]), state)
    assert not policy.should_accept(_TrainingProposal([0.75], [0.0]), state)


@pytest.mark.ac("gh-814:AC-3")
def test_a_search_cannot_combine_token_and_journey_tie_breaks() -> None:
    with pytest.raises(ValueError, match="cannot be combined"):
        _ = search({"rule": "seed"}, "prose", ["train"], ["validation"], lambda _c, _e: (0.0, {}),
                   lambda _c, _f, _keys: {}, metric_calls=5, cheaper=lambda _p, _c, _ids: True, journey_progress=True)


@pytest.mark.usefixtures("host_login", "cheap_record_writes")
@pytest.mark.ac("gh-814:AC-3")
def test_progress_requires_a_required_training_check_before_either_approval(
        tmp_path: Path, make_target: Callable[..., Path], approvals: Callable[..., tuple[str, int]]) -> None:
    target, out = make_target(tmp_path), tmp_path / "run"
    set_contract(target, kinds={"journey": journey_kind(JOURNEY_GATE, RUBRIC_B)})
    out.mkdir(mode=0o700)
    # A reference to "must:0" tells us where the criterion came from. It does not make the grade mandatory.
    cases = [item | {"max_turns": 2} for item in journeys("journey", "j", families=6)]
    _ = (out / DRAFT_NAME).write_text(json.dumps(cases))
    state = Search(target)
    message = "needs a training journey with a required criterion"
    with pytest.raises(ValueError, match=message):
        _ = run(target, out, MODEL, search=True, objective="journey-progress", factory=state.factory)
    assert not (out / "run.json").exists() and not (out / "cases.json").exists()
    assert (state.search_calls, state.invokes, state.holdout_calls) == (0, 0, 0)

    case_hash, calls = approvals(target, out)
    baseline = run(target, out, MODEL, live=True, approve_cases=case_hash, approve_budget=calls, factory=state.factory)
    assert baseline["search"] == "not-run"
    before = (out / "run.json").read_bytes()
    costs = state.search_calls, state.invokes, state.holdout_calls
    with pytest.raises(ValueError, match=message):
        _ = run(target, out, MODEL, search=True, objective="journey-progress", factory=state.factory)
    assert (out / "run.json").read_bytes() == before
    assert (state.search_calls, state.invokes, state.holdout_calls) == costs
