"""Compare two real reviewed baselines, measured only by the local command fixture."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import cast

import pytest

from skillz_experiments._cases import loads_untrusted, mapping
from skillz_experiments._intake import DRAFT_NAME
from skillz_experiments._records import DEVELOPMENT, read, write
from skillz_experiments.harness import Configuration
from skillz_experiments.run import Stop, run
from skillz_experiments.run._compare_development import main
from skillz_experiments.run._record_fields import record_outcomes
from test_bundle import BUNDLE
from test_reviewed_plan import plan_multi_pass

pytestmark = pytest.mark.usefixtures("headroom_off", "cheap_record_writes")
MODULE = "skillz_experiments.run._compare_development"


@pytest.fixture
def pair(tmp_path: Path, make_target: Callable[..., Path], write_draft: Callable[..., list[str]],
         capsys: pytest.CaptureFixture[str]) -> tuple[Path, Path]:
    wrapper = Path(__file__).parent / "fixtures/command_wrapper.py"
    settings, config = tmp_path / "settings.json", tmp_path / "harness.json"
    write(settings, {"mode": "normal", "log": str(tmp_path / "requests.jsonl")})
    write(config, {"schema_version": 1, "adapter": "command", "identity": "protocol-fixture",
                   "command": [sys.executable, str(wrapper), str(settings)]})
    harness = Configuration.load(config, "task-model")
    target, base, candidate = make_target(tmp_path), tmp_path / "run", tmp_path / "candidate"
    (target / "evals/autoimprove.json").unlink()
    _ = write_draft(base)
    candidate.mkdir(mode=0o700)
    _ = shutil.copyfile(base / DRAFT_NAME, candidate / DRAFT_NAME)
    for out in (base, candidate):
        if out == candidate:
            skill = target / "SKILL.md"
            _ = skill.write_text(skill.read_text() + "\nCheck the answer.\n")
        preview = mapping(plan_multi_pass(target, out / DRAFT_NAME, capsys)["preview"])
        review = str(preview["review_hash"])
        with pytest.raises(Stop) as approval:
            _ = run(target, out, "task-model", review=review, adapter="command", configuration=harness)
        assert approval.value.code == "cases-unapproved"
        _ = run(target, out, "task-model", live=True, review=review, adapter="command", configuration=harness,
                approve_cases=str(approval.value.data["case_hash"]),
                approve_budget=int(str(mapping(preview["development"])["calls"])))
    _ = capsys.readouterr()
    return base, candidate


def _args(base: Path, candidate: Path) -> list[str]:
    return [str(base), str(candidate), "--base-seed", str(mapping(read(base / "run.json"))["seed_hash"]),
            "--candidate-seed", str(mapping(read(candidate / "run.json"))["seed_hash"])]


def _installed(pair: tuple[Path, Path]) -> dict[str, object]:
    process = subprocess.run([sys.executable, "-P", "-S", "-m", MODULE, *_args(*pair)], capture_output=True,
                             text=True, env={"PYTHONPATH": str(BUNDLE / "site-packages"), "PATH": os.defpath})
    assert process.returncode == 0, process.stderr
    assert not process.stderr and "fake judge" not in process.stdout and "request-" not in process.stdout
    assert "PRIVATE" not in process.stdout and "holdout" not in process.stdout
    return mapping(loads_untrusted(process.stdout))


def test_private_entrypoint(pair: tuple[Path, Path], tmp_path: Path) -> None:
    def snapshot() -> dict[Path, bytes]:
        return {path: path.read_bytes() for root in pair for path in root.rglob("*") if path.is_file()}

    before, calls = snapshot(), (tmp_path / "requests.jsonl").read_bytes()
    report = _installed(pair)
    assert report["task_tokens"] == {"pairs": 0, "base": None, "candidate": None, "delta": None}
    assert report["counts"] == {
        "both_passed": 12, "both_failed": 0, "fix": 0, "regression": 0, "missing": 0, "unknown": 0}
    assert before == snapshot() and calls == (tmp_path / "requests.jsonl").read_bytes()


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

    report = _installed(pair)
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
    assert report == _compare(_args(*pair), capsys)

    record_outcomes(record).remove(_attempts(record, first)[1])
    _ = _attempts(record, second)[0].pop("criteria")
    _ = _attempts(record, second)[1].pop("loaded")
    _attempts(record, opened)[0]["checks"] = [{"pass": None}]
    write(candidate / "run.json", record)
    incomplete = _compare(_args(*pair), capsys)
    assert incomplete["counts"] == {
        "fix": 2, "regression": 2, "both_passed": 3, "both_failed": 1, "missing": 1, "unknown": 3}
    rows = cast(list[dict[str, object]], incomplete["slots"])
    assert outcomes(opened)[("search", None)] == "unknown"
    assert outcomes(first) == {("search", 0): "both_failed", ("search", 1): "missing"}
    assert outcomes(second) == {("search", 0): "unknown", ("search", 1): "unknown"}


def test_rejects_unverifiable_or_contaminated_inputs(pair: tuple[Path, Path], capsys: pytest.CaptureFixture[str]) -> None:
    args = _args(*pair)
    candidate = pair[1]
    record = read(candidate / "run.json")
    index = read(candidate / DEVELOPMENT)

    def refused(arguments: list[str] = args) -> None:
        assert main(arguments) == 1
        result = capsys.readouterr()
        assert not result.out and result.err == "comparison unavailable\n"

    refused([*args[:-1], args[3]])
    refused([args[1], args[0], *args[2:]])
    for key in ("run_id", "contract_hash", "seed_hash", "target_hash"):
        write(candidate / DEVELOPMENT, index | {key: "PRIVATE"})
        refused()
    empty: dict[str, object] = {}
    for field in ("cases", "identity"):
        write(candidate / DEVELOPMENT, index | {field: empty})
        refused()
    write(candidate / DEVELOPMENT, index)
    write(candidate / "need.json", {"result": "PRIVATE"})
    refused()
    (candidate / "need.json").unlink()
    plan = mapping(record["trial_plan"])
    planned = mapping(plan["cases"])
    case_id = next(iter(planned))
    control = planned | {case_id: mapping(planned[case_id]) | {"control_prompt": "PRIVATE"}}
    changes: dict[str, object] = {
        "plan_mode": "search", "phase": "complete", "engine_hash": "0" * 64,
        "reviewed_plan": "", "reviewed_graders": "0" * 64, "model": "another-model",
        "environment_hash": "0" * 64, "harness": empty, "seed": {"SKILL.md": "changed"},
        "development_started": empty, "exposed": [], "judge": empty, "dataset_hash": "0" * 64,
        "val_policy": "subset", "run_id": "PRIVATE",
        "budget": mapping(record["budget"]) | {"approved": False},
        "partial": True, "selected_cases": ["PRIVATE"], "partial_finished": True, "case_review": record["reviewed_plan"],
        "trial_plan": plan | {"phase": "partial"}, "cases_hash": "0" * 64, "split_seed": 999,
        "harness_options": {"effort": "high"}, "failure_code": "credential-changed",
        "preflight": mapping(record["preflight"]) | {"prerequisites": {"task": {"grader": "failed"}}},
    }
    for key, value in changes.items():
        write(candidate / "run.json", record | {key: value})
        refused()
    for update in ({"repeats": 1}, {"roles": empty}, {"cases": empty}, {"cases": control}):
        write(candidate / "run.json", record | {"trial_plan": plan | update})
        refused()
    harness = mapping(record["harness"])
    for update in ({"effort": "high"}, {"adapter": "other"}, {"fingerprint": "0" * 64}, {"model": "other"}):
        changed = harness | {"task": mapping(harness["task"]) | update}
        write(candidate / "run.json", record | {"harness": changed})
        refused()
    original = record_outcomes(record)
    for update in ({"repeat": False}, {"split": "holdout"}, {"case_id": "PRIVATE"}, {"arm": "replay"},
                   {"candidate_hash": "0" * 64}, {"case_hash": "0" * 64}, {"score": 0},
                   {"decision_counts": {"PRIVATE": 1}}, {"loaded": False}, {"status": "evaluation-failed"}):
        write(candidate / "run.json", record | {"outcomes": [original[0] | update, *original[1:]]})
        refused()
    write(candidate / "run.json", record | {"outcomes": [*original, original[0]]})
    refused()
    write(candidate / "run.json", record)
    name = next(iter(mapping(index["cases"])))
    for update in ({"split": "holdout"}, {"key": "0" * 64}, {"scores": [1]}, {"scores": [True, 1]}):
        cases = mapping(index["cases"]).copy()
        cases[name] = mapping(cases[name]) | update
        write(candidate / DEVELOPMENT, index | {"cases": cases})
        refused()
    _ = (candidate / DEVELOPMENT).write_text('{"cases":{"PRIVATE":1},"cases":{}}')
    refused()
