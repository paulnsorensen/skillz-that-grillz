"""Resume the frozen token phase and stop after a perfect winner."""
from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from default_token_support import count_field as _count, read_record as _record, rows as _rows, usage as _usage
from fake_provider import search_approval
from skillz_experiments._candidate import Candidate
from skillz_experiments._cases import Case, CodedError, mapping
from skillz_experiments._records import write
from claude_run import run
from skillz_experiments.run import _session
from skillz_experiments.run._phase_record import PhaseRecord
from skillz_experiments.search import search as pareto_search
from test_run_search import MODEL, Provider, Search
from test_search_objective import Approver, Drafter, Maker

pytestmark = pytest.mark.usefixtures("host_login")


@pytest.mark.ac("gh-875:AC-4")
def test_resume_keeps_quality_winner_and_frozen_policy(
        tmp_path: Path, make_target: Maker, write_draft: Drafter, approvals: Approver,
        monkeypatch: pytest.MonkeyPatch) -> None:
    target, out = make_target(tmp_path), tmp_path / "run"
    _ = write_draft(out, families=6, per_family=2)
    case_hash, calls = approvals(target, out)
    state = Search(target)
    state.extra = {"usage": _usage(100)}
    state.score_of = lambda skill, _split: 0.8 if "improved" in skill else 0.2
    resumes: list[dict[str, str]] = []

    def engine(seed: dict[str, str], _edit: object, _train: list[object], validation: list[object],
               score: Callable[[dict[str, str], object], object], _propose: object,
               *, phases: PhaseRecord, **_options: object) -> str:
        resumed = phases.current == "tokens"
        if resumed:
            resumes.append(seed)
        suffix = "\nUse worker tools.\n" if resumed else "\nUse improved formatting.\n"
        for case in validation:
            _ = score(seed | {"SKILL.md": seed["SKILL.md"] + suffix}, case)
        if not resumed:
            phases.switch("stall")
            raise CodedError("interrupted", "after the default phase switch")
        return "metric-count"

    monkeypatch.setattr(_session, "pareto_search", engine)
    _ = run(target, out, MODEL, live=True, approve_cases=case_hash, approve_budget=calls, factory=state.factory)
    approval = search_approval(target, out, MODEL)
    with pytest.raises(CodedError, match="after the default phase switch"):
        _ = run(target, out, MODEL, live=True, search=True, approve_budget=approval, factory=state.factory)
    interrupted = _record(out)
    assert _rows(interrupted["search_phases"])[-1]["phase"] == "tokens"
    state.extra = {"usage": _usage(70)}
    with pytest.raises(CodedError, match="objective"):
        _ = run(target, out, MODEL, live=True, search=True, objective="quality", factory=state.factory)
    _ = run(target, out, MODEL, live=True, factory=state.factory)
    record = _record(out)
    winner = mapping(interrupted["best_validated"])
    assert resumes == [winner["files"]]
    assert mapping(record["estimate"])["default_token_phase"] == mapping(interrupted["estimate"])["default_token_phase"]
    assert record["winner_hash"] == winner["identity"]
    assert mapping(record["gate"])["verdict"] == "promote"
    assert _count(record, "calls") <= _count(mapping(record["budget"]), "maximum")


@pytest.mark.ac("gh-875:AC-4")
@pytest.mark.parametrize("mode", ["switch", "resume", "partial", "perfect-train", "explicit"])
def test_perfect_nonseed_winner_needs_no_more_proposals(
        tmp_path: Path, make_target: Maker, write_draft: Drafter, approvals: Approver,
        monkeypatch: pytest.MonkeyPatch, mode: str) -> None:
    target, out = make_target(tmp_path), tmp_path / "run"
    _ = write_draft(out, families=6, per_family=2)
    statistics = {"min_token_saving": 0.03, "max_quality_loss": 0.01} if mode == "explicit" else None
    case_hash, calls = approvals(target, out, statistics=statistics)
    state = Search(target)
    state.extra = {"usage": _usage(100)}
    state.score_of = lambda skill, split: (
        (0.8 if mode == "perfect-train" and split == "validation" else 1.0) if "improved" in skill else 0.4)
    failed_case: list[object] = []
    evaluate = Provider.evaluate

    def measure(self: Provider, candidate: Candidate, case: Case, *, holdout: bool = False,
                checks: object = None) -> dict[str, object]:
        result = evaluate(self, candidate, case, holdout=holdout, checks=checks)
        if failed_case and case.identifier == failed_case[0] and "improved" in candidate.files["SKILL.md"]:
            raise RuntimeError("validation repeat still fails")
        return result

    def interrupt(seed: dict[str, str], _edit: object, _train: list[object], validation: list[object],
                  score: Callable[[dict[str, str], object], object], _propose: object,
                  *, phases: PhaseRecord, **_options: object) -> str:
        for case in validation:
            _ = score(seed | {"SKILL.md": seed["SKILL.md"] + "\nUse improved formatting.\n"}, case)
        if mode == "partial":
            # Record one interrupted repeat; production has no API for injecting a failed observation.
            phase_state = phases._state  # pyright: ignore[reportPrivateUsage]
            winner = mapping(phase_state.record["best_validated"])["identity"]
            row = next(row for row in phase_state.outcomes if row.get("search_candidate") == winner and row.get("repeat") == 1)
            row.update(status="evaluation-failed", score=0.0, failure="one failed repeat")
            failed_case.append(row["case_id"])
        phases.switch("stall")
        raise CodedError("interrupted", "after a perfect winner")

    _ = run(target, out, MODEL, live=True, approve_cases=case_hash, approve_budget=calls,
            factory=state.factory, statistics=statistics)
    approval = search_approval(target, out, MODEL)
    if mode in ("resume", "partial"):
        monkeypatch.setattr(Provider, "evaluate", measure)
        monkeypatch.setattr(_session, "pareto_search", interrupt)
        with pytest.raises(CodedError, match="after a perfect winner"):
            _ = run(target, out, MODEL, live=True, search=True, approve_budget=approval, factory=state.factory)
        monkeypatch.setattr(_session, "pareto_search", pareto_search)
        _ = run(target, out, MODEL, live=True, factory=state.factory)
    else:
        _ = run(target, out, MODEL, live=True, search=True, approve_budget=approval, factory=state.factory)
    record = _record(out)
    stopped = mode in ("switch", "resume")
    assert (mapping(record["search"])["stop_trigger"] == "perfect-validated-winner") == stopped
    assert record["winner_hash"] == mapping(record["best_validated"])["identity"]
    budget = mapping(record["budget"])
    assert 0 < _count(record, "calls") - _count(budget, "prior_calls") <= _count(budget, "maximum")
    if stopped:
        assert mapping(record["gate"])["verdict"] == "promote"
        assert state.proposals == (0 if mode == "resume" else 1)
    else:
        assert state.proposals > (0 if mode == "partial" else 1)


@pytest.mark.ac("gh-875:AC-4")
@pytest.mark.parametrize("tampering", ["threshold", "missing", "frozen", "both", "both-missing", "loss"])
def test_resume_refuses_invalid_implicit_token_policy_before_opening_provider(
        tmp_path: Path, make_target: Maker, write_draft: Drafter, approvals: Approver,
        monkeypatch: pytest.MonkeyPatch, tampering: str) -> None:
    target, out = make_target(tmp_path), tmp_path / "run"
    _ = write_draft(out, families=6, per_family=2)
    case_hash, calls = approvals(target, out)
    state = Search(target)
    state.extra = {"usage": _usage(100)}
    state.score_of = lambda _skill, _split: 0.4

    def interrupt(*_args: object, **_kwargs: object) -> str:
        raise CodedError("interrupted", "after approving the default phase")

    monkeypatch.setattr(_session, "pareto_search", interrupt)
    _ = run(target, out, MODEL, live=True, approve_cases=case_hash, approve_budget=calls, factory=state.factory)
    approval = search_approval(target, out, MODEL)
    with pytest.raises(CodedError, match="after approving the default phase"):
        _ = run(target, out, MODEL, live=True, search=True, approve_budget=approval, factory=state.factory)
    record = _record(out)
    estimate = mapping(record["estimate"])
    fields = mapping(mapping(record["compatibility"])["fields"])
    approved = mapping(fields["default_token_phase"])
    policy = mapping(estimate["default_token_phase"])
    if tampering == "threshold":
        policy["min_token_saving"] = 0.01
    elif tampering == "missing":
        del estimate["default_token_phase"]
    elif tampering == "frozen":
        del fields["default_token_phase"]
    elif tampering == "both":
        policy["min_token_saving"] = approved["min_token_saving"] = 0.01
    elif tampering == "both-missing":
        del estimate["default_token_phase"]
        del fields["default_token_phase"]
    else:
        policy["observed_loss_allowed"] = True
    write(out / "run.json", record)

    def forbidden_factory(*_args: object) -> Provider:
        pytest.fail("invalid policy reached provider construction")

    with pytest.raises(CodedError, match="default token policy") as error:
        _ = run(target, out, MODEL, live=True, factory=forbidden_factory)
    assert error.value.code == "run-record-tampered"
