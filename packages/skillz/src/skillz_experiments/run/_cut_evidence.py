"""Check the fresh trial matrix before reporting any differences. Never read a saved baseline."""
from __future__ import annotations

from collections.abc import Sequence
from typing import cast

from skillz_experiments._cases import Case, CodedError, case_criteria, digest, mapping
from skillz_experiments._contract import Contract
from skillz_experiments.evaluation import task_tokens
from skillz_experiments.run._baseline_pass import BASELINE_REPEATS
from skillz_experiments.run._multi_pass import development_pass
from skillz_experiments.run._record_fields import criterion_levels, judged_levels


def _invalid() -> CodedError:
    return CodedError("comparison-incomplete", "the attempts are incomplete or do not match; keep the original and inspect the private record")


def _checked(row: dict[str, object], case: Case, repeat: int, arm: str, snapshot: str, contract: Contract) -> dict[str, object]:
    if not isinstance(row.get("outcome"), dict):
        raise _invalid()
    item = mapping(row["outcome"])
    score, status = item.get("score"), item.get("status")
    if (row.get("case_id") != case.identifier or row.get("arm") != arm
            or type(row.get("repeat")) is not int or row["repeat"] != repeat
            or item.get("case_hash") != digest(case.identifier) or item.get("candidate_hash") != snapshot
            or type(score) not in (float, int) or not 0 <= cast(float, score) <= 1
            or not isinstance(item.get("loaded"), bool) or not isinstance(item.get("helper_executed"), bool)
            or not isinstance(item.get("scores"), dict) or item.get("checks") or item.get("gate_fault")
            or any(value is not None and not isinstance(value, str) for value in (item.get("model"), item.get("cli_version")))):
        raise _invalid()
    scores = mapping(item["scores"])
    if not (item["loaded"] and item["helper_executed"]):
        if status != "activation-rejected" or score or scores:
            raise _invalid()
        return item
    grader = contract.grader(case.kind)
    if grader.argv:
        command = scores.get("command")
        if type(command) not in (float, int) or not 0 <= cast(float, command) <= 1:
            raise _invalid()
        if grader.type == "command":
            if status is not None or score != command:
                raise _invalid()
            return item
        if command == 0:
            if status != "gate-failed" or score or scores.get("judge") is not None:
                raise _invalid()
            return item
    if status is not None or judged_levels(case_criteria(case.expected, case.identifier), item) is None:
        raise _invalid()
    return item


def pairs(contract: Contract, cases: Sequence[Case], trials: list[dict[str, object]], before: str, cut: str) -> dict[str, object]:
    """The pool preserves job order. Require both observations for each case, repeat and version."""
    if len(trials) != len(cases) * BASELINE_REPEATS * 2:
        raise _invalid()
    rows = iter(trials)
    left: dict[str, list[dict[str, object]]] = {}
    right: dict[str, list[dict[str, object]]] = {}
    observed: set[tuple[object, object]] = set()
    for case in cases:
        for index in range(1, BASELINE_REPEATS + 1):
            for arm, snapshot, measured in (("before", before, left), ("cut", cut, right)):
                item = _checked(next(rows), case, index, arm, snapshot, contract)
                observed.add((item.get("model"), item.get("cli_version")))
                measured.setdefault(case.identifier, []).append(item)
    if len(observed) != 1:
        raise _invalid()
    grades = [development_pass(contract, cases, measured, saving=None) for measured in (left, right)]
    if any(grade["unknown"] for grade in grades):
        raise _invalid()
    old, new = (cast(dict[str, list[str]], grade["trials"]) for grade in grades)
    changes: list[dict[str, object]] = []
    complete = True
    for name in sorted(left):
        for i, (a, b) in enumerate(zip(left[name], right[name], strict=True)):
            levels, other = criterion_levels(a), criterion_levels(b)
            lost = sorted(key for key in levels.keys() & other.keys() if other[key] < levels[key])
            tokens = [task_tokens({"usage": item.get("task_usage")}) for item in (a, b)]
            judges = [task_tokens({"usage": item.get("judge_usage")}) for item in (a, b)]
            if not all(tokens) or any(item.get("criteria") and not judges[j] for j, item in enumerate((a, b))):
                complete = False
            commands = [cast(float | None, mapping(item["scores"]).get("command")) for item in (a, b)]
            regressed = (old[name][i] == "pass" and new[name][i] != "pass" or bool(lost)
                         or cast(float, b["score"]) < cast(float, a["score"]) or (commands[0] or 0) > (commands[1] or 0))
            changes.append({"case_id": name, "repeat": i + 1, "before": a["score"], "cut": b["score"],
                            "before_result": old[name][i], "cut_result": new[name][i], "regressed": regressed,
                            "status": [a.get("status"), b.get("status")], "command_scores": commands,
                            "lower_criteria": lost, "task_tokens": tokens, "judge_tokens": judges})
    return {"pairs": changes, "usage_complete": complete, "whole_run_savings": None}
