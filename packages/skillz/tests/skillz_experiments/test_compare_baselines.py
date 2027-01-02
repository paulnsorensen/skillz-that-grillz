"""Exercise the public comparison on reviewed baselines from the local command harness."""
from __future__ import annotations

import json
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import cast

import pytest

from skillz_experiments._cases import loads_untrusted, mapping
from skillz_experiments._cli import main
from skillz_experiments._intake import DRAFT_NAME
from skillz_experiments._records import DEVELOPMENT, read, write
from skillz_experiments.run._record_fields import record_outcomes
from test_bundle import BUNDLE
from test_compare_development import comparison_args, pair as pair
from test_compare_development_slots import attempts, usage

pytestmark = pytest.mark.usefixtures("headroom_off", "cheap_record_writes")


@pytest.fixture
def write_draft(write_draft: Callable[..., list[str]]) -> Callable[[Path], list[str]]:
    """One mandatory criterion can pass without a fully correct answer."""
    def draft(out: Path) -> list[str]:
        names = write_draft(out)
        path = out / DRAFT_NAME
        rows = cast(list[dict[str, object]], loads_untrusted(path.read_text()))
        for row in rows:
            row["expected"] = {"criteria": [
                {"id": "answer", "text": "THE answer SHALL meet the request.", "must": True},
                {"id": "detail", "text": "THE answer SHALL give one example."}]}
        _ = path.write_text(json.dumps(rows))
        return names

    return draft


def _score_pair(pair: tuple[Path, Path]) -> tuple[str, str]:
    index = mapping(read(pair[0] / DEVELOPMENT)["cases"])
    train, fixed, worse, _ = sorted(name for name, row in index.items() if mapping(row)["split"] == "train")
    for side, out in enumerate(pair):
        record, development = read(out / "run.json"), read(out / DEVELOPMENT)
        for item in record_outcomes(record):
            item.update(task_usage=usage(11), usage=usage(500))
        first, second = attempts(record, train)
        first["task_usage"], second["task_usage"] = usage(9 + 2 * side), usage(13)
        for name, position in ((train, side), (worse if side else fixed, 0), (worse if side else fixed, 1)):
            item = attempts(record, name)[position]
            mandatory = name == train
            score = 0 if mandatory else 0.5
            item.update(score=score, scores={"judge": score})
            mapping(mapping(item["criteria"])["answer" if mandatory else "detail"])["level"] = 1
            row = mapping(mapping(development["cases"])[name])
            cast(list[float], row["scores"])[position] = score
            if mandatory:
                trials = mapping(mapping(record["passes"])["trials"])
                cast(list[str], trials[name])[position] = "fail"
        if side:
            record_outcomes(record).reverse()
        write(out / "run.json", record)
        write(out / DEVELOPMENT, development)
    return str(mapping(index[train])["key"]), str(mapping(index[worse])["key"])


@pytest.mark.ac("gh-915:AC-1")
@pytest.mark.ac("gh-915:AC-3")
@pytest.mark.ac("gh-915:AC-4")
def test_bundled_comparison(pair: tuple[Path, Path], tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    def snapshot() -> dict[Path, bytes]:
        return {path: path.read_bytes() for root in pair for path in root.rglob("*") if path.is_file()}

    args = ["compare", *comparison_args(*pair), "--json"]
    train, worse = _score_pair(pair)
    before, calls = snapshot(), (tmp_path / "requests.jsonl").read_bytes()
    process = subprocess.run([sys.executable, "-I", str(BUNDLE), *args], capture_output=True, text=True)
    assert process.returncode == 0, process.stderr
    assert not process.stderr and all(value not in process.stdout for value in ("fake judge", "request-", "holdout"))
    assert snapshot() == before and calls == (tmp_path / "requests.jsonl").read_bytes()
    report = mapping(loads_untrusted(process.stdout))
    _check_counts(report)
    cases = mapping(report["cases"])
    row = mapping(cases[train])
    assert row["improvements"] == row["regressions"] == 1
    assert row["delta_mean_score"] == 0 and row["delta_mean_task_tokens"] == 1
    assert row["score_difference"] == row["task_tokens_difference"] == "no detectable difference"
    assert mapping(cases[worse])["score_difference"] == "exceeds repeat spread"
    for name, spread in (("base", 4), ("candidate", 2)):
        arm = mapping(row[name])
        assert arm["trials"] == 2 and arm["failed_trials"] == arm["correct"] == 1
        assert arm["mean_score"] == 0.5 and arm["score_spread"] == 1
        assert arm["task_tokens_spread"] == spread
    assert mapping(row["candidate"])["tokens_per_correct"] == 22
    optional = mapping(mapping(cases[worse])["candidate"])
    assert optional["failed_trials"] == optional["correct"] == 0 and optional["tokens_per_correct"] is None
    _check_missing_usage(pair[1], args, report, capsys)


def _check_counts(report: dict[str, object]) -> None:
    total, cases = mapping(report["total"]), mapping(report["cases"])
    assert len(cases) == 6 and len(cast(list[object], report["slots"])) == 12
    assert total["improvements"] == total["regressions"] == 3
    assert total["mandatory_improvements"] == total["mandatory_regressions"] == 1
    assert total["delta_mean_score"] == 0
    for name, cost in (("base", 120), ("candidate", 122)):
        arm = mapping(total[name])
        assert arm["trials"] == arm["usage_trials"] == 12
        assert arm["correct"] == 9 and arm["failed_trials"] == 1 and arm["passed_trials"] == 11
        assert arm["mean_score"] == 10 / 12 and arm["tokens_per_correct"] == cost / 9
        assert arm["task_usage"] == {"input_tokens": cost + 12, "cached_input_tokens": 36, "output_tokens": 24,
                                     "uncached_tokens": cost}


def _check_missing_usage(candidate_dir: Path, args: list[str], report: dict[str, object], capsys: pytest.CaptureFixture[str]) -> None:
    total = mapping(report["total"])
    record = read(candidate_dir / "run.json")
    _ = record_outcomes(record)[0].pop("task_usage")
    write(candidate_dir / "run.json", record)
    assert main(args) == 0
    partial = mapping(loads_untrusted(capsys.readouterr().out))
    totals = mapping(partial["total"])
    candidate = mapping(totals["candidate"])
    assert candidate["usage_trials"] == 11 and candidate["task_usage"] is candidate["tokens_per_correct"] is None
    assert totals["delta_mean_task_tokens"] is None and totals["base"] == total["base"]
    unknown = [row for row in map(mapping, mapping(partial["cases"]).values()) if row["task_tokens_difference"] is None]
    assert len(unknown) == 1 and unknown[0]["score_difference"] is not None
