"""A quality-then-tokens run switches from its quality phase to its token phase and scores tokens afterwards."""
# pyright: reportPrivateUsage=false, reportAny=false, reportExplicitAny=false
from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

import pytest

from skillz_experiments.run import _session, run
from fake_provider import search_approval
from test_run_search import MODEL, Search
from test_search_objective import TOKENS, _record

pytestmark = pytest.mark.usefixtures("host_login", "cheap_record_writes")

Maker = Callable[..., Path]
Drafter = Callable[..., list[str]]
Approver = Callable[..., tuple[str, int]]


@pytest.mark.ac("skillz-quality-then-tokens:AC-4")
@pytest.mark.ac("skillz-quality-then-tokens:AC-13")
def test_a_quality_phase_that_stalls_switches_and_the_token_phase_feedback_carries_the_token_score(
        tmp_path: Path, make_target: Maker, write_draft: Drafter, approvals: Approver,
        monkeypatch: pytest.MonkeyPatch) -> None:
    target, out = make_target(tmp_path), tmp_path / "run"
    _ = write_draft(out, families=6, per_family=2)
    case_hash, calls = approvals(target, out, statistics=TOKENS)
    state = Search(target)
    state.extra = {"usage": {"input_tokens": 1000, "cached_input_tokens": 0, "output_tokens": 0}}
    baseline = run(target, out, MODEL, live=True, approve_cases=case_hash, approve_budget=calls,
                   factory=state.factory, statistics=TOKENS)
    assert baseline["search"] == "not-run"
    phases: list[str] = []
    token_feedback: list[dict[str, object]] = []
    real = _session.pareto_search  # pyright: ignore[reportPrivateLocalImportUsage]

    def spy(*args: Any, **kwargs: Any) -> Any:
        evaluate = cast(Callable[[dict[str, str], object], tuple[float, dict[str, object]]], args[4])
        phased = kwargs["phases"]

        def recording(components: dict[str, str], example: object) -> tuple[float, dict[str, object]]:
            result = evaluate(components, example)
            phases.append(phased.current)
            if phased.current == "tokens":
                token_feedback.append(result[1])
            return result
        return real(args[0], args[1], args[2], args[3], recording, args[5], **kwargs)

    monkeypatch.setattr(_session, "pareto_search", spy)
    result = run(target, out, MODEL, live=True, search=True, approve_budget=search_approval(target, out, MODEL),
                 factory=state.factory)
    record = _record(out)
    entries = cast(list[dict[str, Any]], record["search_phases"])
    assert result["phase"] == "complete" and [entry["phase"] for entry in entries] == ["quality", "tokens"]
    assert entries[1]["switch_reason"] in ("stall", "idle", "half-allowance")
    searched = [item for item in cast(list[dict[str, Any]], record["outcomes"]) if item.get("arm") == "search"]
    assert len(searched) > entries[1]["began"]
    assert "quality" in phases and "tokens" in phases and token_feedback
    assert any("neg_tokens_if_held" in cast(dict[str, object], item.get("scores", {})) for item in token_feedback)
