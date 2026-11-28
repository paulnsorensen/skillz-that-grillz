"""The search objective refusals come before any write, and each prose token stop carries the warning (gh-757)."""
from __future__ import annotations

from pathlib import Path
from typing import cast

import pytest

from skillz_experiments.run import run
from skillz_experiments.run._continuation import PROSE_TOKENS_WARNING

from _budget_cap_runs import start
from test_run_search import MODEL, Search
from test_search_objective import (
    TOKENS, Approver, Drafter, Maker, _measured, _record, _stop)  # pyright: ignore[reportPrivateUsage]

pytestmark = pytest.mark.usefixtures("host_login", "cheap_record_writes")


@pytest.mark.ac("gh-757:AC-2")
def test_a_fresh_token_search_without_min_token_saving_stops_before_the_approvals_and_any_write(
        tmp_path: Path, make_target: Maker, write_draft: Drafter, approvals: Approver) -> None:
    target, out = make_target(tmp_path), tmp_path / "run"
    _ = write_draft(out)
    case_hash, calls = approvals(target, out)
    state = Search(target)
    given = {"live": True, "approve_cases": case_hash, "approve_budget": calls, "factory": state.factory}
    refusals = (("--objective tokens needs min_token_saving", {"search": True, "objective": "tokens"}),
                ("--objective applies only to a --search call", {"objective": "quality"}),
                ("--objective must be quality or tokens", {"search": True, "objective": "cost"}))
    for message, flags in refusals:
        with pytest.raises(ValueError, match=message):
            _ = run(target, out, MODEL, **given, **flags)  # pyright: ignore[reportArgumentType]
        assert not (out / "run.json").exists() and not (out / "cases.json").exists()
    assert state.invokes == 0
    # The same directory proceeds once the statistics hold the saving: the approvals come next.
    asked = _stop(target, out, objective="tokens", statistics=TOKENS)
    assert asked.code == "cases-unapproved" and asked.data["statistics"]["min_token_saving"] == 0.3  # pyright: ignore[reportIndexIssue]


@pytest.mark.ac("gh-757:AC-11")
def test_a_prose_token_search_warns_in_the_underpowered_stop(
        tmp_path: Path, make_target: Maker, write_draft: Drafter, approvals: Approver) -> None:
    target, out, _state = _measured(tmp_path, make_target, write_draft, approvals, families=12, statistics=TOKENS)
    assert _record(out)["edit"] == "prose"
    stopped = _stop(target, out, objective="tokens")
    assert stopped.code == "search-underpowered" and stopped.data["objective_warning"] == PROSE_TOKENS_WARNING
    assert "objective_warning" not in _stop(target, out).data


@pytest.mark.ac("gh-757:AC-11")
def test_a_prose_token_search_warns_in_the_raised_cap_budget_stop(
        tmp_path: Path, make_target: Maker, write_draft: Drafter, approvals: Approver) -> None:
    target, out, _case_hash = start(tmp_path, make_target, write_draft, large=True)
    case_hash, calls = approvals(target, out, statistics=TOKENS)
    baseline = run(target, out, MODEL, live=True, approve_cases=case_hash, approve_budget=calls, statistics=TOKENS,
                   factory=Search(target).factory)
    assert baseline["search"] == "not-run" and _record(out)["edit"] == "prose"
    stopped = _stop(target, out, objective="tokens", repeats=3)
    assert stopped.code == "budget-unapproved" and cast(int, stopped.data["smallest_approval"]) > calls
    assert stopped.data["objective_warning"] == PROSE_TOKENS_WARNING
    assert "objective_warning" not in _stop(target, out, repeats=3).data
