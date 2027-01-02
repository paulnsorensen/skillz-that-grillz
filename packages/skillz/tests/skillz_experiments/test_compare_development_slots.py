"""Compare the outcome of each development slot regardless of order."""
from __future__ import annotations

from pathlib import Path
from typing import cast

import pytest
from skillz_experiments._cases import loads_untrusted, mapping
from skillz_experiments._records import DEVELOPMENT, read, write
from skillz_experiments.run._compare_development import main
from skillz_experiments.run._record_fields import record_outcomes
from test_compare_development import comparison_args, installed_report, pair as pair

pytestmark = pytest.mark.usefixtures("headroom_off", "cheap_record_writes")


def _compare(args: list[str], capture: pytest.CaptureFixture[str]) -> dict[str, object]:
    assert main(args) == 0
    result = capture.readouterr()
    assert not result.err and "PRIVATE" not in result.out
    return mapping(loads_untrusted(result.out))


def _attempts(record: dict[str, object], name: str) -> list[dict[str, object]]:
    return sorted((item for item in record_outcomes(record) if item["case_id"] == name),
                  key=lambda row: int(str(row.get("repeat", 0))))


def _usage(tokens: int) -> dict[str, int]:
    return {"input_tokens": tokens, "cached_input_tokens": 3, "output_tokens": 2}


def test_pair_by_slot_not_order_or_average(pair: tuple[Path, Path], capsys: pytest.CaptureFixture[str]) -> None:
    index = mapping(mapping(read(pair[0] / DEVELOPMENT))["cases"])
    train, fixed, worse, opened = sorted(name for name, row in index.items() if mapping(row)["split"] == "train")
    first, second = sorted(name for name, row in index.items() if mapping(row)["split"] == "validation")
    for side, out in enumerate(pair):
        record = mapping(read(out / "run.json"))
        development = mapping(read(out / DEVELOPMENT))
        trials = mapping(mapping(record["passes"])["trials"])
        for item in record_outcomes(record):
            item.update(usage=_usage(500), judge_latency_seconds=500, latency_seconds=None)
            _ = item.pop("task_usage")
        for name, slot in ((train, side), (first, 0), (worse if side else fixed, 0)):
            failed = _attempts(record, name)[slot]
            failed.update(score=0, scores={"judge": 0}, criteria={"answer": {"level": 1, "reason": "PRIVATE"}})
            cast(list[str], trials[name])[slot] = "fail"
            case = mapping(mapping(development["cases"])[name])
            cast(list[int], case["scores"])[slot] = 0
        left, right = _attempts(record, train)
        left.update(task_usage=_usage(10 - side), latency_seconds=True if side else 9)
        right.update(task_usage=_usage(2 if side else 8), latency_seconds=2 + side)
        write(out / "run.json", record)
        write(out / DEVELOPMENT, development)

    report = installed_report(pair)
    assert report["counts"] == {
        "fix": 2, "regression": 2, "both_passed": 7, "both_failed": 1, "missing": 0, "unknown": 0}
    assert report["task_tokens"] == {"pairs": 1, "base": 9, "candidate": 8, "delta": -1}
    assert report["latency_seconds"] == {"pairs": 1, "base": 2, "candidate": 3, "delta": 1}
    rows = cast(list[dict[str, object]], report["slots"])

    def outcomes(name: str) -> dict[tuple[object, object], object]:
        return {(row["arm"], row["repeat"]): row["result"] for row in rows if row["key"] == mapping(index[name])["key"]}

    assert outcomes(train) == {("search", None): "fix", ("baseline", 1): "regression"}
    assert outcomes(fixed) == {("search", None): "fix", ("baseline", 1): "both_passed"}
    assert outcomes(worse) == {("search", None): "regression", ("baseline", 1): "both_passed"}
    fix = next(row for row in rows if row["result"] == "fix")
    assert fix["base"] == {"loaded": True, "helper_executed": None, "decision_counts": None,
                           "delivery": "fail", "verdict": "fail"}
    candidate = pair[1]
    record = mapping(read(candidate / "run.json"))
    record_outcomes(record).reverse()
    cast(list[str], record["exposed"]).reverse()
    write(candidate / "run.json", record)
    development = mapping(read(candidate / DEVELOPMENT))
    development["cases"] = dict(reversed(mapping(development["cases"]).items()))
    write(candidate / DEVELOPMENT, development)
    assert report == _compare(comparison_args(*pair), capsys)

    record_outcomes(record).remove(_attempts(record, first)[1])
    _ = _attempts(record, second)[0].pop("criteria")
    _ = _attempts(record, second)[1].pop("loaded")
    _attempts(record, opened)[0]["checks"] = [{"pass": None}]
    write(candidate / "run.json", record)
    incomplete = _compare(comparison_args(*pair), capsys)
    assert incomplete["counts"] == {
        "fix": 2, "regression": 2, "both_passed": 3, "both_failed": 1, "missing": 1, "unknown": 3}
    rows = cast(list[dict[str, object]], incomplete["slots"])
    assert outcomes(opened)[("search", None)] == "unknown"
    assert outcomes(first) == {("search", 0): "both_failed", ("search", 1): "missing"}
    assert outcomes(second) == {("search", 0): "unknown", ("search", 1): "unknown"}
