"""Compare an experimental repair with the normal validation verdict and untouched confirmation."""
from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import replace
from pathlib import Path
from typing import cast

import pytest
from fake_provider import search_approval
from test_contract import set_contract
from test_graders import JOURNEY_GATE
from test_journey_kinds import RUBRIC_B, journey_kind, journeys
from test_journey_progress import journey_expected, judged_row
from test_run_search import MODEL, Provider, Search

from skillz_experiments._candidate import Candidate
from skillz_experiments._cases import Case, CodedError, Journey, mapping
from skillz_experiments._intake import DRAFT_NAME, load_draft, split_cases
from skillz_experiments._records import read, write
from skillz_experiments._cli import main
from claude_run import run
from skillz_experiments.run import DEFAULT_SEED, Stop
from skillz_experiments.run._continuation import search_objective
from skillz_experiments.run._nomination import check_baseline, check_nomination, nomination


def _case(name: str) -> Case:
    return Case(name, name, "validation", "Plan.", {}, journey_expected(), "draft", True,
                kind="journey", journey=Journey("Plan."))


def _rows(cases: list[Case]) -> list[dict[str, object]]:
    return [judged_row(case, levels) | {"search_candidate": arm, "case_id": case.identifier, "repeat": i,
                                     "arm": "search", "split": case.split}
            for arm, levels in [("seed", (2, 4, 4, 4)), ("child", (4, 4, 4, 4))]
            for case in cases for i in range(2)]


def test_siblings_are_not_two_repairs_and_a_regression_elsewhere_vetoes_the_nomination() -> None:
    a, b, other = _case("a"), _case("b"), _case("c")
    validation = [a, b, other]
    rows = _rows(validation)
    assert nomination(validation, rows, "handoff", "seed", "child")["repaired_families"] == 3
    siblings = [replace(c, family="one") for c in validation]
    assert not nomination(siblings, rows, "handoff", "seed", "child")["eligible"]
    rows[0]["decision_counts"] = {"pass": 1}
    assert nomination(validation, rows, "handoff", "seed", "child")["reason"] == "validation-regression"
    rows[6]["decision_counts"] = {"pass": 1}
    assert nomination(validation, rows, "handoff", "seed", "child")["eligible"]
    rows[6]["decision_counts"] = {"fail": 1}
    assert not nomination(validation, rows, "handoff", "seed", "child")["eligible"]
    rows[6]["decision_counts"] = {"pass": 1}
    rows[-1].update(judged_row(other, (4, 4, 3, 4)))
    assert nomination(validation, rows, "handoff", "seed", "child")["reason"] == "validation-regression"
    rows[-1].update(judged_row(other, (4, 4, 4, 4)))
    rows[-1]["score"] = 0.5
    assert nomination(validation, rows, "handoff", "seed", "child")["reason"] == "incomplete-validation"
    assert not nomination(validation, rows[:-1], "handoff", "seed", "child")["eligible"]
    rows[-1]["repeat"] = 0
    assert not nomination(validation, rows, "handoff", "seed", "child")["eligible"]
    rows[-1].update({"repeat": 1, "gate_fault": True})
    assert not nomination(validation, rows, "handoff", "seed", "child")["eligible"]


def test_only_repeated_misses_count_and_the_target_is_fixed_at_approval() -> None:
    a, b = _case("a"), _case("b")
    train = replace(_case("t"), split="train")
    cases = [train, a, b]
    rows = _rows([a, b])
    record: dict[str, object] = {"seed_hash": "seed", "outcomes": rows}
    check_nomination(cases, "handoff", "quality", "full")
    check_baseline(record, cases, "handoff")
    with pytest.raises(ValueError, match="two validation families"):
        check_nomination([train, a, replace(b, family="a")], "handoff", "quality", "full")
    with pytest.raises(ValueError, match="full validation"):
        check_nomination(cases, "handoff", "quality", "subset")
    with pytest.raises(ValueError, match="training"):
        check_nomination(cases, "missing", "quality", "full")
    with pytest.raises(ValueError, match="every validation"):
        check_nomination([*cases, replace(b, journey=None)], "handoff", "quality", "full")
    rows[0].update(judged_row(a, (4, 4, 4, 4)))
    with pytest.raises(ValueError, match="repeatable"):
        check_baseline(record, cases, "handoff")
    assert not nomination([a, b], rows, "handoff", "seed", "child")["eligible"]
    with pytest.raises(ValueError, match="complete"):
        check_baseline(record | {"outcomes": rows[:0]}, cases, "handoff")
    with pytest.raises(CodedError, match="differs"):
        _ = search_objective({"plan_mode": "search", "nominate_on": "consent"}, None, True, nominate_on="handoff")
    with pytest.raises(ValueError, match="--search"):
        _ = search_objective({}, None, False, nominate_on="handoff")


def _measured(tmp_path: Path, make_target: Callable[..., Path], approvals: Callable[..., tuple[str, int]],
              monkeypatch: pytest.MonkeyPatch, statistics: Mapping[str, float] | None = None, *,
              saturated: bool = False) -> tuple[Path, Path, Search]:
    """Measure a journey baseline whose seed misses the handoff on both repeats of each validation case."""
    target, out = make_target(tmp_path), tmp_path / "run"
    set_contract(target, kinds={"journey": journey_kind(JOURNEY_GATE, RUBRIC_B)})
    out.mkdir(mode=0o700)
    cases = [item | {"max_turns": 2, "expected": journey_expected()} for item in journeys("journey", "j", families=14, size=1)]
    write(out / DRAFT_NAME, cases)
    state = Search(target)
    original = Provider.evaluate
    first: dict[str, str] = {}

    def judged(provider: Provider, candidate: Candidate, case: Case, *, holdout: bool = False,
               checks: object = None) -> dict[str, object]:
        row = original(provider, candidate, case, holdout=holdout, checks=checks)
        if saturated:
            return row | judged_row(case, (4, 4, 4, 4))
        improved = "improved" in candidate.files["SKILL.md"] and case.split != "holdout"
        # One large repair and several small ones do not clear twice the standard error.
        base = 2 if first.setdefault(case.split, case.identifier) == case.identifier else 3
        return row | judged_row(case, (4 if improved else base, 4, 4, 3))

    monkeypatch.setattr(Provider, "evaluate", judged)
    approved, calls = approvals(target, out, statistics=statistics)
    _ = run(target, out, MODEL, live=True, approve_cases=approved, approve_budget=calls, factory=state.factory,
            statistics=statistics)
    return target, out, state


@pytest.mark.ac("gh-811:AC-7")
@pytest.mark.usefixtures("host_login", "cheap_record_writes")
def test_journey_search_without_nomination_warns_once(
        tmp_path: Path, make_target: Callable[..., Path], approvals: Callable[..., tuple[str, int]],
        monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    target, out, _ = _measured(tmp_path, make_target, approvals, monkeypatch)
    warning = "no criterion is nominated; training and validation coverage is not checked"
    assert warning not in capsys.readouterr().err
    args = ["run", "--target", str(target), "--out", str(out), "--harness", "claude", "--model", MODEL, "--search"]
    assert main(args) == 1
    result = capsys.readouterr()
    assert "budget-unapproved" in result.err
    assert result.err.count(warning) == 1
    assert main([*args, "--nominate-on", "handoff"]) == 1
    nominated = capsys.readouterr()
    assert "budget-unapproved" in nominated.err and warning not in nominated.err


@pytest.mark.usefixtures("host_login", "cheap_record_writes")
def test_repeated_repair_can_reach_confirmation_but_cannot_promote_a_holdout_tie(
        tmp_path: Path, make_target: Callable[..., Path], approvals: Callable[..., tuple[str, int]],
        monkeypatch: pytest.MonkeyPatch) -> None:
    target, out, state = _measured(tmp_path, make_target, approvals, monkeypatch)
    budget = search_approval(target, out, MODEL)
    result = run(target, out, MODEL, live=True, search=True, approve_budget=budget, factory=state.factory,
                 nominate_on="handoff")
    assert result["phase"] == "complete"
    record = mapping(read(out / "run.json"))
    assert record["nominate_on"] == "handoff"
    kept = mapping(record["best_validated"])
    assert kept["identity"] != record["seed_hash"]
    assert mapping(kept["comparison"])["verdict"] == "inconclusive"
    comparisons = cast(list[dict[str, object]], mapping(record["search"])["comparisons"])
    assert sum(mapping(c["nomination"])["selected"] is True for c in comparisons) == 1
    assert mapping(record["gate"])["verdict"] == "inconclusive"
    assert "winner-equals-baseline" not in cast(list[str], mapping(record["gate"])["reasons"])


@pytest.mark.ac("gh-747:AC-4")
@pytest.mark.usefixtures("host_login", "cheap_record_writes")
def test_a_nomination_search_runs_on_a_seed_that_stops_a_plain_search_as_gain_unreachable(
        tmp_path: Path, make_target: Callable[..., Path], approvals: Callable[..., tuple[str, int]],
        monkeypatch: pytest.MonkeyPatch) -> None:
    target, out, state = _measured(tmp_path, make_target, approvals, monkeypatch, {"min_gain": 0.5})
    measured = mapping(read(out / "run.json"))
    assert mapping(mapping(measured["headroom"])["attainable"])["state"] == "impossible"
    with pytest.raises(Stop) as plain:
        _ = run(target, out, MODEL, live=True, search=True, approve_budget=10**6, factory=state.factory)
    assert plain.value.code == "cases-gain-unreachable"
    assert (state.proposals, mapping(read(out / "run.json"))) == (0, measured)
    with pytest.raises(Stop) as asked:
        _ = run(target, out, MODEL, search=True, nominate_on="handoff")
    assert asked.value.code == "budget-unapproved"
    budget = cast(dict[str, int], asked.value.data["estimate"])["calls"]
    result = run(target, out, MODEL, live=True, search=True, approve_budget=budget, factory=state.factory,
                 nominate_on="handoff")
    record = mapping(read(out / "run.json"))
    assert (result["phase"], record["nominate_on"]) == ("complete", "handoff")
    assert state.proposals > 0
    assert mapping(mapping(record["headroom"])["attainable"])["state"] == "impossible"
    kept = mapping(record["best_validated"])
    assert kept["identity"] != record["seed_hash"]
    assert mapping(mapping(kept["comparison"])["nomination"])["selected"] is True

@pytest.mark.ac("gh-811:AC-7")
@pytest.mark.usefixtures("host_login", "cheap_record_writes")
def test_saturated_journey_search_still_warns_once(
        tmp_path: Path, make_target: Callable[..., Path], approvals: Callable[..., tuple[str, int]],
        monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    target, out, state = _measured(tmp_path, make_target, approvals, monkeypatch, saturated=True)
    warning = "no criterion is nominated; training and validation coverage is not checked"
    assert warning not in capsys.readouterr().err
    args = ["run", "--target", str(target), "--out", str(out), "--harness", "claude", "--model", MODEL, "--search"]
    for flags in ([], ["--nominate-on", "handoff"]):
        assert main([*args, *flags]) == 1
        result = capsys.readouterr()
        assert "cases-too-easy" in result.err
        assert result.err.count(warning) == (0 if flags else 1)
    assert state.proposals == 0


@pytest.mark.ac("gh-811:AC-6")
@pytest.mark.usefixtures("host_login", "cheap_record_writes")
def test_prepared_baseline_refuses_validation_only_nomination_before_measurement(
        tmp_path: Path, make_target: Callable[..., Path], approvals: Callable[..., tuple[str, int]]) -> None:
    target, out = make_target(tmp_path), tmp_path / "run"
    set_contract(target, kinds={"journey": journey_kind(JOURNEY_GATE, RUBRIC_B)})
    out.mkdir(mode=0o700)
    draft = out / DRAFT_NAME
    cases = [item | {"max_turns": 2, "expected": journey_expected()}
             for item in journeys("journey", "j", families=14, size=1)]
    write(draft, cases)
    validation = {case.identifier for case in split_cases(load_draft(draft), DEFAULT_SEED, None, ("journey",))
                  if case.split == "validation"}
    expected = journey_expected()
    checks = cast(list[dict[str, object]], expected["criteria"])
    train_expected = expected | {"criteria": [check | {"id": "different"} if check["id"] == "handoff" else check
                                               for check in checks]}
    write(draft, [case if case["id"] in validation else case | {"expected": train_expected} for case in cases])
    approved, calls = approvals(target, out)
    state = Search(target)
    with pytest.raises(Stop) as prepared:
        _ = run(target, out, MODEL, approve_cases=approved, approve_budget=calls, factory=state.factory)
    assert prepared.value.code == "live-required"
    before = read(out / "run.json")
    with pytest.raises(ValueError, match="training"):
        _ = run(target, out, MODEL, live=True, search=True, nominate_on="handoff", factory=state.factory)
    assert state.search_calls == state.invokes == state.holdout_calls == 0
    assert read(out / "run.json") == before
    _ = run(target, out, MODEL, live=True, factory=state.factory)
    assert state.search_calls > 0
