"""Default token-phase behavior through the runner and its separate approvals."""
# pyright: reportAny=false, reportPrivateUsage=false, reportPrivateLocalImportUsage=false
from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from skillz_experiments._candidate import NEW_CLI, Candidate
from skillz_experiments._cases import Case, CodedError, digest, mapping
from skillz_experiments._cli import main
from skillz_experiments._intake import DRAFT_NAME
from skillz_experiments.run import Stop, _auto_cli, _export, _open, _session, export, run
from skillz_experiments.run._phase_record import PhaseRecord
from skillz_experiments.search import Edit

from _budget_cap_runs import start
from fake_provider import search_approval
from test_journey_kinds import journeys, task_and_journey, tasks
from test_journey_progress import journey_expected
from test_run_search import MODEL, Provider, Search
from test_search_objective import Approver, Drafter, Maker, _record

pytestmark = pytest.mark.usefixtures("host_login")


@pytest.mark.ac("gh-875:AC-1")
def test_measured_new_search_discloses_token_phase_before_spending(
        tmp_path: Path, make_target: Maker, write_draft: Drafter, approvals: Approver) -> None:
    target, out = make_target(tmp_path), tmp_path / "run"
    _ = write_draft(out, families=6, per_family=2)
    case_hash, calls = approvals(target, out)
    state = Search(target)
    state.extra = {"usage": {"input_tokens": 100, "cached_input_tokens": 0, "output_tokens": 0}}
    before = state.invokes
    with pytest.raises(Stop) as asked:
        _ = run(target, out, MODEL, search=True, live=True, approve_cases=case_hash, approve_budget=calls,
                factory=state.factory, history=False)
    assert asked.value.code == "budget-unapproved"
    assert asked.value.data["objective"] == "quality-then-tokens"
    assert state.invokes == before

    policy = mapping(asked.value.data["default_token_phase"])
    assert (policy.get("status"), policy.get("min_token_saving"), policy.get("max_quality_loss")) == ("planned", 0.03, 0.01)
    assert _record(out)["plan_mode"] == "baseline"
    paid_for_baseline = (state.search_calls, state.holdout_calls, state.invokes)
    with pytest.raises(Stop) as declined:
        _ = run(target, out, MODEL, search=True, live=True, approve_budget=1, factory=state.factory)
    assert declined.value.code == "budget-unapproved"
    assert (state.search_calls, state.holdout_calls, state.invokes) == paid_for_baseline


def _usage(count: int) -> dict[str, int]:
    return {"input_tokens": count + 400, "cached_input_tokens": 400, "output_tokens": 0}


@pytest.mark.ac("gh-875:AC-2")
@pytest.mark.parametrize(("mode", "reason"), [("missing", "lacks complete"), ("partial", "lacks complete"),
                                            ("tiny", "too small"), ("explicit", None), ("null", None),
                                            ("historical", None)])
def test_unqualified_search_keeps_quality(
        tmp_path: Path, make_target: Maker, write_draft: Drafter, approvals: Approver,
        monkeypatch: pytest.MonkeyPatch, mode: str, reason: str | None) -> None:
    target, out = make_target(tmp_path), tmp_path / "run"
    if mode == "null":
        path = target / "evals/autoimprove.json"
        _ = path.write_text(json.dumps(json.loads(path.read_text()) | {"statistics": {"min_token_saving": None}}))
    _ = write_draft(out, families=6, per_family=2)
    case_hash, calls = approvals(target, out)
    state = Search(target)
    evaluate = Provider.evaluate

    def measure(self: Provider, candidate: Candidate, case: Case, *, holdout: bool = False,
                checks: object = None) -> dict[str, object]:
        result = evaluate(self, candidate, case, holdout=holdout, checks=checks)
        if mode != "missing" and not (mode == "partial" and case.split == "validation"):
            result["usage"] = _usage(50_000 if mode == "tiny" else 100)
        return result

    monkeypatch.setattr(Provider, "evaluate", measure)
    _ = run(target, out, MODEL, live=True, approve_cases=case_hash, approve_budget=calls, factory=state.factory)
    if mode == "historical":
        record = _record(out)
        _ = record.pop("auto_tokens_eligible")
        _ = (out / "run.json").write_text(json.dumps(record))
    before = (state.search_calls, state.holdout_calls, state.invokes)
    with pytest.raises(Stop) as asked:
        _ = run(target, out, MODEL, search=True, objective="quality" if mode == "explicit" else None)
    assert asked.value.code == "budget-unapproved"
    assert asked.value.data["objective"] == "quality"
    if reason is None:
        assert "default_token_phase" not in asked.value.data
    else:
        policy = mapping(asked.value.data["default_token_phase"])
        assert policy.get("status") == "skipped" and reason in str(policy.get("reason"))
    assert (state.search_calls, state.holdout_calls, state.invokes) == before


@pytest.mark.ac("gh-875:AC-3")
@pytest.mark.parametrize(("count", "delta", "missing", "expected"), [
    (97, 0.0, "", "promote-cheaper"),
    (98, 0.0, "", "inconclusive"),
    (97, -0.001, "", "inconclusive"),
    (97, 0.0, "holdout", "inconclusive"),
    (97, 0.0, "failed-seed", "inconclusive"),
    (97, 0.0, "failed-challenger", "inconclusive"),
    (97, 0.3, "failed-challenger", "promote"),
    (97, 0.3, "validation", "promote"),
    (97, 0.3, "holdout", "promote"),
])
def test_default_token_policy_requires_full_savings_and_no_observed_loss(
        tmp_path: Path, make_target: Maker, write_draft: Drafter, approvals: Approver,
        monkeypatch: pytest.MonkeyPatch, count: int, delta: float, missing: str, expected: str) -> None:
    _compare_token_policy(tmp_path, make_target, write_draft, approvals, monkeypatch, count, delta, missing, expected)


@pytest.mark.ac("gh-875:AC-3")
@pytest.mark.parametrize(("count", "delta", "missing", "expected"), [
    (0, 0.0, "", "inconclusive"),
    (97, 0.0, "zero-validation", "inconclusive"),
    (80, 0.0, "zero-validation-seed", "inconclusive"),
    (97, 0.0, "zero-holdout", "inconclusive"),
    (80, 0.0, "zero-holdout-seed", "inconclusive"),
    (0, 0.3, "", "promote"),
    (0, 0.0, "explicit", "promote-cheaper"),
])
def test_zero_count_blocks_implicit_savings_only(
        tmp_path: Path, make_target: Maker, write_draft: Drafter, approvals: Approver,
        monkeypatch: pytest.MonkeyPatch, count: int, delta: float, missing: str, expected: str) -> None:
    _compare_token_policy(tmp_path, make_target, write_draft, approvals, monkeypatch, count, delta, missing, expected)


def _compare_token_policy(
        tmp_path: Path, make_target: Maker, write_draft: Drafter, approvals: Approver,
        monkeypatch: pytest.MonkeyPatch, count: int, delta: float, missing: str, expected: str) -> None:
    target, out = make_target(tmp_path), tmp_path / "run"
    _ = write_draft(out, families=6, per_family=2)
    statistics = {"min_token_saving": 0.03, "max_quality_loss": 0.01} if missing == "explicit" else None
    case_hash, calls = approvals(target, out, statistics=statistics)
    state = Search(target)
    state.score_of = lambda skill, _split: 0.4 + delta if "improved" in skill else 0.4
    evaluate = Provider.evaluate
    omit_once: set[str] = set()
    validation_seen: set[str] = set()

    def measure(self: Provider, candidate: Candidate, case: Case, *, holdout: bool = False,
                checks: object = None) -> dict[str, object]:
        result = evaluate(self, candidate, case, holdout=holdout, checks=checks)
        improved = "improved" in candidate.files["SKILL.md"]
        with state.lock:
            if improved and missing == "failed-challenger" and case.split == "validation" and case.identifier not in validation_seen:
                validation_seen.add(case.identifier)
            elif improved and missing == "failed-challenger" and case.split == "validation" and not omit_once:
                omit_once.add(missing)
                raise RuntimeError("one failed validation repeat")
            zero_mode = f"zero-{case.split}" + ("" if improved else "-seed")
            if missing == zero_mode and (improved or holdout) and not omit_once:
                omit_once.add(missing)
                return result | {"usage": _usage(0)}
            if improved and case.split == missing and missing not in omit_once:
                omit_once.add(missing)
                return result
        return result | {"usage": _usage(count if improved else 100)}

    def engine(seed: dict[str, str], _edit: object, _train: list[object], validation: list[object],
               score: Callable[[dict[str, str], object], object], _propose: object,
               *, phases: PhaseRecord, **_options: object) -> str:
        phases.switch("stall")
        if missing == "failed-seed":
            # The baseline pass will not approve a failed measurement. Exercise a failed seed slot in search history.
            failed = next(row for row in phases._state.outcomes
                          if row.get("arm") == "search" and row.get("split") == "validation" and row.get("repeat") == 1)
            failed.update(status="evaluation-failed", score=0.0, failure="one failed seed repeat")
        if missing == "zero-validation-seed":
            row = next(row for row in phases._state.outcomes
                       if row.get("arm") == "search" and row.get("split") == "validation" and row.get("repeat") == 1)
            row["usage"] = _usage(0)
        for case in validation:
            _ = score(seed | {"SKILL.md": seed["SKILL.md"] + "\nUse improved formatting.\n"}, case)
        return "metric-count"

    monkeypatch.setattr(Provider, "evaluate", measure)
    monkeypatch.setattr(_session, "pareto_search", engine)
    _ = run(target, out, MODEL, live=True, approve_cases=case_hash, approve_budget=calls, factory=state.factory,
            repeats=2, statistics=statistics)
    approval = search_approval(target, out, MODEL)
    baseline_holdout = state.holdout_calls
    _ = run(target, out, MODEL, live=True, search=True, approve_budget=approval, factory=state.factory)
    record = _record(out)
    assert record["gate"]["verdict"] == expected
    assert record["calls"] <= record["budget"]["maximum"]
    if missing in {"holdout", "zero-holdout", "zero-holdout-seed"} and delta == 0.0:
        assert "unknown-usage" in record["gate"]["reasons"]
        assert record["gate"]["token_delta"] is None
    if expected == "inconclusive" and (count == 0 or missing.startswith("zero-validation")):
        comparisons = record["search"]["comparisons"]
        assert len(comparisons) == 1 and "unknown-usage" in comparisons[0]["reasons"]
        assert record["search"]["retained_seed"] is True
        assert state.holdout_calls == baseline_holdout
    if missing.startswith("failed-"):
        assert sum(row.get("status") == "evaluation-failed" for row in record["outcomes"]) == 1
        if not delta:
            assert record["search"]["retained_seed"] is True
            assert state.holdout_calls == baseline_holdout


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
    assert interrupted["search_phases"][-1]["phase"] == "tokens"
    state.extra = {"usage": _usage(70)}
    with pytest.raises(CodedError, match="objective"):
        _ = run(target, out, MODEL, live=True, search=True, objective="quality", factory=state.factory)
    _ = run(target, out, MODEL, live=True, factory=state.factory)
    record = _record(out)
    assert resumes == [interrupted["best_validated"]["files"]]
    assert record["estimate"]["default_token_phase"] == interrupted["estimate"]["default_token_phase"]
    assert record["winner_hash"] == interrupted["best_validated"]["identity"]
    assert record["gate"]["verdict"] == "promote"
    assert record["calls"] <= record["budget"]["maximum"]


@pytest.mark.ac("gh-875:AC-2")
def test_underpowered_default_cannot_start_search(
        tmp_path: Path, make_target: Maker, write_draft: Drafter, approvals: Approver) -> None:
    target, out = make_target(tmp_path), tmp_path / "run"
    _ = write_draft(out, families=12, per_family=2)
    case_hash, calls = approvals(target, out)
    state = Search(target)
    state.extra = {"usage": _usage(100)}
    _ = run(target, out, MODEL, live=True, approve_cases=case_hash, approve_budget=calls, factory=state.factory)
    before = (state.search_calls, state.holdout_calls, state.invokes)
    with pytest.raises(Stop) as asked:
        _ = run(target, out, MODEL, search=True)
    assert asked.value.code == "search-underpowered"
    policy = mapping(asked.value.data["default_token_phase"])
    assert policy.get("status") == "skipped"
    assert "budget" in str(policy.get("reason"))
    assert _record(out)["plan_mode"] == "baseline"
    assert (state.search_calls, state.holdout_calls, state.invokes) == before


@pytest.mark.ac("gh-875:AC-1")
@pytest.mark.parametrize("allow_helper", [False, True])
def test_fixed_step_opportunity_respects_edit_mode(
        tmp_path: Path, make_target: Maker, write_draft: Drafter, approvals: Approver, allow_helper: bool) -> None:
    target, out = make_target(tmp_path, helper=True), tmp_path / "run"
    skill = target / "SKILL.md"
    _ = skill.write_text(skill.read_text() + "\nSort the records by identifier.\n")
    _ = write_draft(out, families=6, per_family=2)
    case_hash, calls = approvals(target, out, edit="prose+cli" if allow_helper else "prose")
    state = Search(target)
    state.extra = {"usage": _usage(50_000)}
    with pytest.raises(Stop) as asked:
        _ = run(target, out, MODEL, search=True, live=True, edit="prose+cli" if allow_helper else "prose",
                approve_cases=case_hash, approve_budget=calls, factory=state.factory)
    assert asked.value.code == "budget-unapproved"
    assert asked.value.data["objective"] == ("quality-then-tokens" if allow_helper else "quality")
    policy = mapping(asked.value.data["default_token_phase"])
    assert ("prefer an available fromargs command" if allow_helper else "no editable helper") in str(policy.get("reason"))
    assert _record(out)["edit"] == ("prose+cli" if allow_helper else "prose")


@pytest.mark.ac("gh-875:AC-1")
@pytest.mark.parametrize("edit", [None, "prose+cli"])
def test_fixed_step_without_project_offers_automatic_setup(
        tmp_path: Path, make_target: Maker, write_draft: Drafter, approvals: Approver, edit: Edit | None) -> None:
    target, out = make_target(tmp_path), tmp_path / "run"
    skill = target / "SKILL.md"
    _ = skill.write_text(skill.read_text() + "\nSort the records by identifier.\n")
    _ = write_draft(out, families=6, per_family=2)
    case_hash, calls = approvals(target, out, edit=edit)
    state = Search(target)
    state.extra = {"usage": _usage(50_000)}
    _ = run(target, out, MODEL, live=True, edit=edit, approve_cases=case_hash, approve_budget=calls, factory=state.factory)
    assert not (out / "auto-cli").exists()
    with pytest.raises(Stop) as asked:
        _ = run(target, out, MODEL, search=True, edit=edit)
    assert asked.value.code == "budget-unapproved"
    assert asked.value.data["objective"] == "quality-then-tokens"
    assert all(not (target / name).exists() for name in ("wedge.toml", "pyproject.toml", "uv.lock"))

@pytest.mark.ac("gh-875:AC-7")
@pytest.mark.parametrize("opt_out", ["prose", "quality", "missing-counts", "existing-lock"])
def test_automatic_setup_is_not_required_for_other_searches(
        tmp_path: Path, make_target: Maker, write_draft: Drafter, approvals: Approver, opt_out: str,
        monkeypatch: pytest.MonkeyPatch) -> None:
    target, out = make_target(tmp_path), tmp_path / "run"
    skill = target / "SKILL.md"
    _ = skill.write_text(skill.read_text() + "\nSort the records by identifier.\n")
    lock = target / "uv.lock"
    if opt_out == "existing-lock":
        _ = lock.write_text("unrelated lock\n")
    _ = write_draft(out, families=6, per_family=2)
    edit: Edit | None = "prose" if opt_out == "prose" else None
    objective = "quality" if opt_out == "quality" else None
    case_hash, calls = approvals(target, out, edit=edit)
    state = Search(target)
    if opt_out != "missing-counts":
        state.extra = {"usage": _usage(50_000)}
    _ = run(target, out, MODEL, live=True, edit=edit, approve_cases=case_hash, approve_budget=calls, factory=state.factory)
    with pytest.raises(Stop) as asked:
        _ = run(target, out, MODEL, search=True, objective=objective)
    assert asked.value.code == "budget-unapproved"
    assert asked.value.data["objective"] == "quality"
    assert NEW_CLI not in _record(out)["editable"]
    assert not (out / "auto-cli").exists()
    invoke = Provider.invoke
    schemas: list[dict[str, object]] = []

    def capture(provider: Provider, prompt: str, *, holdout: bool = False,
                schema: dict[str, object] | None = None) -> dict[str, object]:
        if schema is not None and "Return complete component contents." in prompt:
            schemas.append(schema)
        return invoke(provider, prompt, holdout=holdout, schema=schema)

    monkeypatch.setattr(Provider, "invoke", capture)
    approval = search_approval(target, out, MODEL, objective=objective)
    _ = run(target, out, MODEL, live=True, search=True, edit=edit, objective=objective,
            approve_budget=approval, factory=state.factory)
    assert _record(out)["edit"] == "prose"
    assert schemas and all(set(mapping(schema["properties"])) == {"SKILL.md", "@hypothesis", "@notes"} for schema in schemas)
    assert any("Improve only the supplied skill text components." in prompt for prompt in state.prompts)
    assert all("offload_sites" not in prompt for prompt in state.prompts)
    if opt_out == "existing-lock":
        assert lock.read_text() == "unrelated lock\n"


@pytest.mark.ac("gh-875:AC-5")
@pytest.mark.parametrize("code", ["budget-unapproved", "search-underpowered"])
def test_larger_retry_discloses_the_policy_it_executes(
        tmp_path: Path, make_target: Maker, write_draft: Drafter, approvals: Approver, code: str) -> None:
    target, out, _ = start(tmp_path, make_target, write_draft, large=True)
    case_hash, calls = approvals(target, out)
    state = Search(target)
    state.extra = {"usage": _usage(100)}
    _ = run(target, out, MODEL, live=True, approve_cases=case_hash, approve_budget=calls, factory=state.factory)
    state.score_of = lambda skill, _split: 0.8 if "improved" in skill else 0.4
    before = (state.search_calls, state.holdout_calls, state.invokes)
    with pytest.raises(Stop) as asked:
        _ = run(target, out, MODEL, search=True, repeats=3)
    larger = asked.value.data["smallest_approval"]
    assert isinstance(larger, int)
    if code == "search-underpowered":
        with pytest.raises(Stop) as asked:
            _ = run(target, out, MODEL, search=True, approve_budget=larger - 1, repeats=3)
    assert asked.value.code == code
    assert (state.search_calls, state.holdout_calls, state.invokes) == before
    retry = mapping(asked.value.data["retry"])
    assert retry["objective"] == "quality-then-tokens" and retry["approve_budget"] == larger and retry["repeats"] == 3
    policy = mapping(retry["default_token_phase"])
    assert policy["status"] == "planned" and "shared" in str(policy["budget"])
    assert (policy["min_token_saving"], policy["max_quality_loss"]) == (0.03, 0.01)
    assert policy["observed_loss_allowed"] is False
    with pytest.raises(Stop) as impossible:
        _ = run(target, out, MODEL, search=True, repeats=1000)
    assert impossible.value.data.get("smallest_approval") is None and "retry" not in impossible.value.data
    assert (state.search_calls, state.holdout_calls, state.invokes) == before
    _ = run(target, out, MODEL, live=True, search=True, approve_budget=larger, factory=state.factory, repeats=3)
    record = _record(out)
    assert record["estimate"]["default_token_phase"] == policy
    assert record["objective"] == retry["objective"]
    budget = record["budget"]
    assert 0 < record["calls"] - budget["prior_calls"] <= budget["maximum"] <= larger
    assert state.proposals > 0 and state.search_calls > before[0]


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
    real = _session.pareto_search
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
            outcomes = phases._state.outcomes
            winner = mapping(phases._state.record["best_validated"])["identity"]
            row = next(row for row in outcomes if row.get("search_candidate") == winner and row.get("repeat") == 1)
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
        monkeypatch.setattr(_session, "pareto_search", real)
        _ = run(target, out, MODEL, live=True, factory=state.factory)
    else:
        _ = run(target, out, MODEL, live=True, search=True, approve_budget=approval, factory=state.factory)
    record = _record(out)
    stopped = mode in ("switch", "resume")
    assert (record["search"]["stop_trigger"] == "perfect-validated-winner") == stopped
    assert record["winner_hash"] == record["best_validated"]["identity"]
    budget = record["budget"]
    assert 0 < record["calls"] - budget["prior_calls"] <= budget["maximum"]
    if stopped:
        assert record["gate"]["verdict"] == "promote"
        assert state.proposals == (0 if mode == "resume" else 1)
    else:
        assert state.proposals > (0 if mode == "partial" else 1)


_SORT_COMMAND = """import fromargs

app = fromargs.App("sort-records")

@app.default
def sort_records(records: list[str]) -> list[str]:
    return sorted(records)

def main() -> int:
    return app.run()
"""
_ARCHIVE = "scripts/sort-records.pyz"


@pytest.mark.ac("gh-875:AC-7")
@pytest.mark.parametrize("mode", ["ordinary", "multi-pass", "nomination", "journey", "null", "explicit", "prose"])
def test_free_plan_only_offers_conditional_setup_for_eligible_plans(
        tmp_path: Path, make_target: Maker, capsys: pytest.CaptureFixture[str], mode: str) -> None:
    target = make_target(tmp_path)
    skill = target / "SKILL.md"
    _ = skill.write_text(skill.read_text() + "\nSort the records by identifier.\n")
    task_and_journey(target)
    cases = tasks(6)
    flags = ["--kind", "task"]
    if mode in {"journey", "nomination"}:
        cases = journeys("journey", "j", families=7)
        for case in cases:
            case["expected"] = journey_expected()
        flags = ["--kind", "journey"]
    if mode == "nomination":
        flags += ["--nominate-on", "handoff"]
    elif mode == "multi-pass":
        flags += ["--multi-pass"]
    elif mode == "prose":
        flags += ["--edit", "prose"]
    elif mode in {"explicit", "null"}:
        path = target / "evals/autoimprove.json"
        _ = path.write_text(json.dumps(json.loads(path.read_text()) |
                                       {"statistics": {"min_token_saving": 0.03 if mode == "explicit" else None}}))
    draft = tmp_path / DRAFT_NAME
    _ = draft.write_text(json.dumps(cases))
    _ = main(["plan", "--target", str(target), "--draft", str(draft), *flags])
    preview = mapping(mapping(json.loads(capsys.readouterr().out))["preview"])
    editable = preview["editable_files"]
    assert isinstance(editable, list) and "SKILL.md" in editable
    assert mapping(preview["offload"])["sites"]
    if mode == "ordinary":
        assert preview["automatic_cli_setup"] is True
        assert preview["automatic_cli_setup_condition"] == "complete positive seed token counts and separate search approval"
    else:
        assert "automatic_cli_setup" not in preview


@pytest.mark.ac("gh-875:AC-7")
@pytest.mark.parametrize("interrupt_setup", [False, True])
def test_automatic_cli_build_survives_resume_and_export(
        tmp_path: Path, make_target: Maker, write_draft: Drafter, approvals: Approver,
        monkeypatch: pytest.MonkeyPatch, interrupt_setup: bool) -> None:
    target, out = make_target(tmp_path), tmp_path / "run"
    skill = target / "SKILL.md"
    _ = skill.write_text(skill.read_text() + "\nSort the records by identifier.\n")
    _ = write_draft(out, families=6, per_family=2)
    case_hash, calls = approvals(target, out)
    state = Search(target)
    state.extra = {"usage": _usage(50_000)}
    state.score_of = lambda _text, _split: 0.25
    seen: dict[str, bytes] = {}
    evaluate = Provider.evaluate

    def capture(provider: Provider, candidate: Candidate, case: Case, *, holdout: bool = False,
                checks: object = None) -> dict[str, object]:
        result = evaluate(provider, candidate, case, holdout=holdout, checks=checks)
        if _ARCHIVE in candidate.files["SKILL.md"]:
            data = candidate.frozen[_ARCHIVE]
            assert seen.setdefault("holdout" if holdout else "validation", data) == data
            return result | {"usage": _usage(35_000)}
        return result | {"usage": _usage(50_000)}

    def engine(seed: dict[str, str], _edit: Edit, _train: list[object], validation: list[object],
               score: Callable[[dict[str, str], object], object], _propose: object,
               *, phases: PhaseRecord, **_options: object) -> str:
        assert NEW_CLI in seed
        if "validation" in seen:
            return "metric-count"
        phases.open()
        phases.switch("stall")
        value = f'name = "sort-records"\nmodule = {json.dumps(_SORT_COMMAND)}\n'
        proposed = {**seed, NEW_CLI: value,
                    "SKILL.md": seed["SKILL.md"].replace("Sort the records by identifier.", f"Run python3 {_ARCHIVE}.")}
        rejected = score(proposed | {NEW_CLI: value + 'dependencies = ["untrusted"]\n'}, validation[0])
        assert isinstance(rejected, tuple) and rejected[0] == 0.0
        assert "validation" not in seen
        for case in validation:
            _ = score(seed, case)
            observation = score(proposed, case)
            assert isinstance(observation, tuple) and observation[0] == pytest.approx(0.25), observation
        raise CodedError("interrupted", "after the automatic CLI validated")

    monkeypatch.setattr(Provider, "evaluate", capture)
    monkeypatch.setattr(_session, "pareto_search", engine)
    _ = run(target, out, MODEL, live=True, approve_cases=case_hash, approve_budget=calls, factory=state.factory)
    approval = search_approval(target, out, MODEL)
    baseline_calls = _record(out)["calls"]
    project_inode = None
    if interrupt_setup:
        before = (state.search_calls, state.holdout_calls, state.invokes)
        rename = Path.rename

        def stop_after_rename(source: Path, destination: Path | str) -> Path:
            renamed = rename(source, destination)
            if renamed == out / "auto-cli":
                raise InterruptedError("after sealing setup")
            return renamed

        with monkeypatch.context() as interrupted:
            interrupted.setattr(Path, "rename", stop_after_rename)
            with pytest.raises((CodedError, InterruptedError), match="after sealing setup"):
                _ = run(target, out, MODEL, live=True, search=True, approve_budget=approval, factory=state.factory)
        assert _record(out)["plan_mode"] == "baseline"
        with pytest.raises(Stop) as unapproved:
            _ = run(target, out, MODEL, live=True, search=True, factory=state.factory)
        assert unapproved.value.code == "budget-unapproved"
        project = out / "auto-cli"
        artifact = project / "unexpected"
        _ = artifact.write_text("leave this alone")
        with pytest.raises(CodedError, match="unexpected automatic fromargs project artifacts"):
            _ = run(target, out, MODEL, live=True, search=True, approve_budget=approval, factory=state.factory)
        assert artifact.read_text() == "leave this alone"
        artifact.unlink()

        key = project / "layer.key"
        original_key = key.read_bytes()
        key.unlink()
        key.symlink_to(project / "uv.lock")
        with pytest.raises(CodedError, match="layer or key is not a plain artifact"):
            _ = run(target, out, MODEL, live=True, search=True, approve_budget=approval, factory=state.factory)
        assert key.is_symlink()
        key.unlink()
        _ = key.write_bytes(original_key)

        layer_entry = project / "layer" / "unexpected.py"
        _ = layer_entry.write_text("changed layer")
        with pytest.raises(CodedError, match="automatic fromargs layer changed"):
            _ = run(target, out, MODEL, live=True, search=True, approve_budget=approval, factory=state.factory)
        assert layer_entry.read_text() == "changed layer"
        layer_entry.unlink()

        project_inode = project.stat().st_ino
        assert (state.search_calls, state.holdout_calls, state.invokes) == before
    with pytest.raises(CodedError, match="after the automatic CLI validated"):
        _ = run(target, out, MODEL, live=True, search=True, approve_budget=approval, factory=state.factory)
    if project_inode is not None:
        assert (out / "auto-cli").stat().st_ino == project_inode
    assert _record(out)["budget"]["prior_calls"] == baseline_calls
    assert _record(out)["edit"] == "prose+cli"
    with monkeypatch.context() as newer:
        newer.setattr(_open, "engine_hash", lambda: "new engine")
        with pytest.raises(ValueError, match="evaluator differs from the frozen record"):
            _ = run(target, out, MODEL, live=True, factory=state.factory)
    best = _record(out)["best_validated"]["identity"]
    assert _record(out)["best_validated"]["files"].get(NEW_CLI), _record(out)["search"]
    lock = out / "auto-cli" / "uv.lock"
    locked = lock.read_bytes()
    _ = lock.write_bytes(locked + b"\n# changed\n")
    try:
        with pytest.raises(CodedError, match="automatic fromargs project changed"):
            _ = run(target, out, MODEL, live=True, factory=state.factory)
    finally:
        _ = lock.write_bytes(locked)
    _ = run(target, out, MODEL, live=True, factory=state.factory)
    result = _record(out)
    assert result["winner_hash"] == best
    assert result["gate"]["verdict"] == "promote-cheaper"
    assert result["replay"]["reasons"] == [], result["replay"]
    assert seen["validation"] == seen["holdout"]
    archive = tmp_path / "sort.pyz"
    _ = archive.write_bytes(seen["holdout"])
    completed = subprocess.run([sys.executable, str(archive), "--json", "b", "a"], check=True, cwd=tmp_path,
                               env=os.environ | {"SHIV_ROOT": str(tmp_path / "shiv")}, capture_output=True, text=True)
    assert json.loads(completed.stdout) == ["a", "b"]
    destination = tmp_path / "export"
    with monkeypatch.context() as newer:
        newer.setattr(_export, "engine_hash", lambda: "new engine")
        newer.setattr(_auto_cli, "project_files", lambda: {"pyproject.toml": "new project", "uv.lock": "new lock"})
        assert export(out, destination)["patches"] == ["candidate.patch"]
    assert digest({"candidate.patch": (destination / "candidate.patch").read_text()}) == result["replay"]["patch_digest"]
    _ = lock.write_bytes(locked + b"\n# changed after replay\n")
    try:
        with pytest.raises(CodedError, match="automatic fromargs project changed"):
            _ = export(out, tmp_path / "changed-export")
        assert not (tmp_path / "changed-export").exists()
    finally:
        _ = lock.write_bytes(locked)
    replay = out / "replay" / "skill"
    for name in ("wedge.toml", "pyproject.toml", "uv.lock", "src/sort_records/__init__.py"):
        assert (replay / name).is_file() and not (target / name).exists()
    assert not (target / _ARCHIVE).exists()
