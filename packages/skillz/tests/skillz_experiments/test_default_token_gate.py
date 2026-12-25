"""Decide promotion with complete token counts and the frozen cost and quality limits."""
from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import cast

import pytest

from default_token_support import count_field as _count, read_record as _record, rows as _rows, usage as _usage
from fake_provider import search_approval
from skillz_experiments._candidate import Candidate
from skillz_experiments._cases import Case, mapping
from skillz_experiments.run import _session, run
from skillz_experiments.run._phase_record import PhaseRecord
from test_run_search import MODEL, Provider, Search
from test_search_objective import Approver, Drafter, Maker

pytestmark = pytest.mark.usefixtures("host_login")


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
    compare_token_policy(tmp_path, make_target, write_draft, approvals, monkeypatch, count, delta, missing, expected)


def compare_token_policy(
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
        if missing in {"failed-seed", "zero-validation-seed"}:
            # An incomplete seed would not pass baseline approval. Set one historical search slot instead.
            outcomes = phases._state.outcomes  # pyright: ignore[reportPrivateUsage]
            row = next(row for row in outcomes
                       if row.get("arm") == "search" and row.get("split") == "validation" and row.get("repeat") == 1)
            if missing == "failed-seed":
                row.update(status="evaluation-failed", score=0.0, failure="one failed seed repeat")
            else:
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
    gate = mapping(record["gate"])
    search = mapping(record["search"])
    assert gate["verdict"] == expected
    assert _count(record, "calls") <= _count(mapping(record["budget"]), "maximum")
    if missing in {"holdout", "zero-holdout", "zero-holdout-seed"} and delta == 0.0:
        assert "unknown-usage" in cast(list[str], gate["reasons"])
        assert gate["token_delta"] is None
    if expected == "inconclusive" and (count == 0 or missing.startswith("zero-validation")):
        comparisons = _rows(search["comparisons"])
        assert len(comparisons) == 1 and "unknown-usage" in cast(list[str], comparisons[0]["reasons"])
        assert search["retained_seed"] is True
        assert state.holdout_calls == baseline_holdout
    if missing.startswith("failed-"):
        assert sum(row.get("status") == "evaluation-failed" for row in _rows(record["outcomes"])) == 1
        if not delta:
            assert search["retained_seed"] is True
            assert state.holdout_calls == baseline_holdout
