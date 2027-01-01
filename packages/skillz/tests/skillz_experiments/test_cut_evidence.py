"""Only the exact fresh observation matrix can describe an instruction cut."""
from __future__ import annotations

from typing import cast

import pytest
from _need_skill import USAGE
from skillz_experiments._cases import Case, CodedError, case_criteria, digest, mapping
from skillz_experiments._contract import Contract, Grader
from skillz_experiments._graders import score_levels
from skillz_experiments.run._cut_evidence import pairs

CONTRACT = Contract("skill", "$skill run", {"task": Grader("judge", rubric="Check the result.")})
CASE = Case("a", "family", "train", "Write.", {}, {"criteria": [
    {"id": "safe", "text": "THE result SHALL retain the data", "must": True},
    {"id": "header", "text": "THE result SHALL have a heading"},
    {"id": "footer", "text": "THE result SHALL have a footer"}]}, "skill", True, kind="task")


def _trials() -> list[dict[str, object]]:
    trials: list[dict[str, object]] = []
    for repeat in (1, 2):
        for arm in ("before", "cut"):
            levels = {"safe": 4, "header": 4, "footer": 3}
            if arm == "cut" and repeat == 2:
                levels.update(header=3, footer=4)
            score = score_levels(case_criteria(CASE.expected, CASE.identifier), levels)
            trials.append({"case_id": "a", "repeat": repeat, "arm": arm,
                           "outcome": {"case_hash": digest("a"), "candidate_hash": arm, "score": score,
                                       "scores": {"judge": score}, "loaded": True, "helper_executed": True,
                                       "criteria": {key: {"level": value} for key, value in levels.items()},
                                       "model": "offline", "cli_version": "1", "task_usage": USAGE, "judge_usage": USAGE}})
    return trials


def test_unchanged_pass_and_mean_cannot_hide_a_lower_check() -> None:
    trials = _trials()
    report = pairs(CONTRACT, [CASE], trials, "before", "cut")
    first, second = cast(list[dict[str, object]], report["pairs"])
    assert not first["regressed"] and second["regressed"] and second["lower_criteria"] == ["header"]
    assert second["before_result"] == second["cut_result"] == "pass" and second["before"] == second["cut"]
    assert report["usage_complete"] is True and report["whole_run_savings"] is None
    assert first["task_tokens"] == first["judge_tokens"] == [25, 25]
    del mapping(trials[0]["outcome"])["judge_usage"]
    assert not pairs(CONTRACT, [CASE], trials, "before", "cut")["usage_complete"]


@pytest.mark.parametrize("fault", ["missing", "duplicate", "wrong-arm", "wrong-case", "bool-repeat"])
def test_incomplete_pair(fault: str) -> None:
    trials = _trials()
    if fault == "missing":
        _ = trials.pop()
    elif fault == "duplicate":
        trials[3] = trials[1]
    else:
        trials[0].update({"wrong-arm": {"arm": "cut"}, "wrong-case": {"case_id": "b"}, "bool-repeat": {"repeat": True}}[fault])
    with pytest.raises(CodedError) as stopped:
        _ = pairs(CONTRACT, [CASE], trials, "before", "cut")
    assert stopped.value.code == "comparison-incomplete"


@pytest.mark.parametrize("bad", [
    {"candidate_hash": "other"}, {"case_hash": "other"}, {"model": "other"}, {"cli_version": "other"},
    {"score": True}, {"score": 1.0}, {"scores": {}}, {"criteria": {}}, {"status": "capture-failed"},
    {"checks": [{"pass": None}]}, {"gate_fault": "invalid-output"}, {"loaded": None},
])
def test_unknown_or_mismatched_evidence(bad: dict[str, object]) -> None:
    trials = _trials()
    mapping(trials[-1]["outcome"]).update(bad)
    with pytest.raises(CodedError) as stopped:
        _ = pairs(CONTRACT, [CASE], trials, "before", "cut")
    assert stopped.value.code == "comparison-incomplete"


def test_unobserved_decision_and_missing_outcome_are_not_results() -> None:
    trials = _trials()
    mapping(trials[0]["outcome"])["decision_counts"] = {"unknown": 1}
    missing: dict[str, object] = {"case_id": "a", "arm": "before", "repeat": 1}
    for row in (trials[0], missing):
        with pytest.raises(CodedError) as stopped:
            _ = pairs(CONTRACT, [CASE], [row, *trials[1:]], "before", "cut")
        assert stopped.value.code == "comparison-incomplete"


def test_activation_failures_need_matching_zeroes() -> None:
    trials = _trials()
    failed = mapping(trials[1]["outcome"])
    failed.update(loaded=False, status="activation-rejected")
    with pytest.raises(CodedError):
        _ = pairs(CONTRACT, [CASE], trials, "before", "cut")
    failed.update(score=0, scores={})
    del failed["criteria"]
    report = pairs(CONTRACT, [CASE], trials, "before", "cut")
    first = cast(list[dict[str, object]], report["pairs"])[0]
    assert first["regressed"] and first["cut_result"] == "fail"


@pytest.mark.parametrize("hybrid", [True, False])
def test_command_evidence_must_match_the_recorded_result(hybrid: bool) -> None:
    grader = Grader("hybrid", ("check",), rubric="Check the result.") if hybrid else Grader("command", ("check",))
    contract = Contract("skill", "$skill run", {"task": grader})
    trials = _trials()
    for row in trials:
        item = mapping(row["outcome"])
        if hybrid:
            mapping(item["scores"])["command"] = 1
        else:
            del item["criteria"]
            item.update(scores={"command": 1}, score=1)
    last = mapping(trials[-1]["outcome"])
    last["scores"] = {"command": 0}
    with pytest.raises(CodedError):
        _ = pairs(contract, [CASE], trials, "before", "cut")
    last["score"] = 0
    if hybrid:
        del last["criteria"]
        last["status"] = "gate-failed"
    rows = cast(list[dict[str, object]], pairs(contract, [CASE], trials, "before", "cut")["pairs"])
    assert rows[-1]["regressed"] and rows[-1]["command_scores"] == [1, 0]
    last["scores"] = {"command": False}
    with pytest.raises(CodedError):
        _ = pairs(contract, [CASE], trials, "before", "cut")
