"""Check that multi-pass approval binds human sign-offs before spending."""
from __future__ import annotations

from pathlib import Path
from collections.abc import Callable

import pytest

from skillz_experiments._budget import Budget
from skillz_experiments._cases import CodedError, loads_untrusted, mapping
from skillz_experiments._cli import main
from skillz_experiments._intake import DRAFT_NAME
from skillz_experiments._records import write
from claude_run import run
from skillz_experiments.run import Stop
from test_reviewed_plan import Capture, plan_multi_pass
from test_contract import echo_skill
from test_journey_kinds import tasks
from test_run_search import MODEL, Provider, Search

pytestmark = pytest.mark.usefixtures("host_login", "cheap_record_writes")


@pytest.mark.ac("gh-818:AC-3")
def test_review_requires_a_human_signoff_for_every_scored_manual_case(
        tmp_path: Path, capsys: Capture) -> None:
    target = echo_skill(tmp_path)
    draft = tmp_path / DRAFT_NAME
    cases = tasks(6)
    write(draft, cases)
    code = main(["plan", "--multi-pass", "--target", str(target), "--draft", str(draft)])
    report = mapping(loads_untrusted(capsys.readouterr().out))
    assert "review_hash" not in mapping(report["preview"])
    assert code == 1
    assert "case-human-review-missing" in str(report["findings"])
    assert str(cases[0]["id"]) in str(report["findings"])
    for case in cases:
        case["human_review"] = "Synthetic reviewer checked the reference."
    out = tmp_path / "run"
    out.mkdir(mode=0o700)
    draft = out / DRAFT_NAME
    write(draft, cases)
    review = str(mapping(plan_multi_pass(target, draft, capsys)["preview"])["review_hash"])
    state = Search(target)
    with pytest.raises(Stop) as approval:
        _ = run(target, out, MODEL, review=review, factory=state.factory)
    assert approval.value.code == "cases-unapproved"
    approved = str(approval.value.data["case_hash"])
    calls = int(str(mapping(approval.value.data["estimate"])["calls"]))
    for changed in (cases[0] | {"human_review": "Different synthetic review."},
                    {key: value for key, value in cases[0].items() if key != "human_review"}):
        write(draft, [changed, *cases[1:]])
        if "human_review" not in changed:
            missing = plan_multi_pass(target, draft, capsys, success=False)
            assert "review_hash" not in mapping(missing["preview"])
        with pytest.raises(CodedError) as refused:
            _ = run(target, out, MODEL, live=True, approve_cases=approved, approve_budget=calls,
                    review=review, factory=state.factory)
        assert refused.value.code == "review-changed"
        assert not (out / "run.json").exists()
    assert state.search_calls == state.invokes == state.holdout_calls == 0

@pytest.mark.ac("gh-818:AC-3")
@pytest.mark.parametrize("signoff", ["Different synthetic sign-off.", None])
@pytest.mark.parametrize("repeat_review", [False, True])
def test_prepared_review_rechecks_the_required_signoff_before_resume(
        tmp_path: Path, capsys: Capture, monkeypatch: pytest.MonkeyPatch,
        signoff: str | None, repeat_review: bool) -> None:
    target, out = echo_skill(tmp_path), tmp_path / "run"
    out.mkdir(mode=0o700)
    draft = out / DRAFT_NAME
    cases = [case | {"human_review": "Synthetic sign-off."} for case in tasks(6)]
    write(draft, cases)
    preview = mapping(plan_multi_pass(target, draft, capsys, "--kind", "echo", "--seed", "33")["preview"])
    review = str(preview["review_hash"])
    state = Search(target)
    with pytest.raises(Stop) as approval:
        _ = run(target, out, MODEL, kinds=("echo",), seed=33, review=review, factory=state.factory)
    assert approval.value.code == "cases-unapproved"
    with pytest.raises(Stop) as prepared:
        _ = run(target, out, MODEL, kinds=("echo",), seed=33, review=review, factory=state.factory,
                approve_cases=str(approval.value.data["case_hash"]),
                approve_budget=int(str(mapping(approval.value.data["estimate"])["calls"])))
    assert prepared.value.code == "live-required"
    assert "Synthetic sign-off." not in (out / "cases.json").read_text()

    opened: list[bool] = []
    factory = state.factory

    def remember_open(model: str, budget: Budget, checkpoint: Callable[[], None]) -> Provider:
        opened.append(True)
        return factory(model, budget, checkpoint)

    monkeypatch.setattr(state, "factory", remember_open)
    changed = {key: value for key, value in cases[0].items() if key != "human_review"}
    write(draft, [changed if signoff is None else changed | {"human_review": signoff}, *cases[1:]])
    with pytest.raises(CodedError) as refused:
        _ = run(target, out, MODEL, live=True, review=review if repeat_review else None, factory=state.factory)
    assert refused.value.code == "review-changed"
    assert not opened
    assert state.search_calls == state.invokes == state.holdout_calls == 0

    write(draft, cases)
    report = run(target, out, MODEL, live=True, factory=state.factory)
    assert opened and state.search_calls > 0
    draft.unlink()
    assert run(target, out, MODEL, factory=state.factory) == report
