"""Read one development case through the real command, without a provider."""
from __future__ import annotations

import os
import json
import subprocess
import sys
import tempfile
from collections.abc import Callable
from io import StringIO
from threading import Lock
from pathlib import Path
from typing import cast

import pytest
from typing_extensions import override

from skillz_experiments._candidate import Candidate
from skillz_experiments._cases import Case, digest, mapping
from skillz_experiments._cli import main
from skillz_experiments._contract import parse
from skillz_experiments._records import SCHEMA_VERSION, read, write
from skillz_experiments.evaluation import CheckMemo, evaluate
from test_graders import FakeJudge, FakeTask
from test_run import split_ids
from test_run_search import Provider, Search, run_search

SEED = digest("seed")
WINNER = digest("winner")


@pytest.fixture
def saved_run(tmp_path: Path) -> dict[str, object]:
    contract = {"schema_version": 1, "status": "approved", "skill": "demo", "invocation": "demo",
                "kinds": {"task": {"grader": "judge", "rubric": "Judge correctness."}}}
    parsed = parse(contract, "fixture")
    cases = {"schema_version": 1, "cases": [
        {"id": "demo", "family": "one", "kind": "task", "split": "validation"},
        {"id": "hidden", "family": "two", "kind": "task", "split": "holdout"},
    ]}
    common = {"case_id": "demo", "case_hash": digest("demo"), "split": "validation", "arm": "search", "repeat": 0}
    outcomes = [common | {"candidate_hash": candidate, "search_candidate": candidate, "scores": {"judge": score},
                          "criteria": {"correctness": {"level": level, "met": level == 4, "reason": reason}}}
                for candidate, score, level, reason in ((SEED, 0.0, 1, "seed reason"),
                                                        (WINNER, 1.0, 4, "see https://example.test/private"))]
    record: dict[str, object] = {
        "schema_version": SCHEMA_VERSION, "dataset_hash": digest(cases), "contract": parsed.data(),
        "contract_source": "fixture", "contract_hash": parsed.identity,
        "seed_hash": SEED, "winner_hash": WINNER, "outcomes": outcomes,
    }
    write(tmp_path / "cases.json", cases)
    write(tmp_path / "run.json", record)
    return record


@pytest.mark.ac("gh-306:AC-1")
@pytest.mark.usefixtures("saved_run")
def test_saved_replay_shows_only_selected_arm(tmp_path: Path,
                                              capsys: pytest.CaptureFixture[str]) -> None:
    before = {file.name: file.read_bytes() for file in tmp_path.iterdir()}
    args = ["replay", str(tmp_path), "--case", "demo", "--arm", "winner", "--json"]
    assert main(args) == 0
    report = mapping(cast(object, json.loads(capsys.readouterr().out)))
    assert report["live_calls"] == 0 and report["arm"] == "winner"
    trials = cast(list[dict[str, object]], report["trials"])
    assert trials == [{"repeat": 0, "judge_score": 1.0, "commands": None, "answer": None, "changed_outputs": None}]
    assert main(args + ["--judge-detail"]) == 0
    output = capsys.readouterr().out
    assert "correctness" in output and "[redacted]" in output
    assert "example.test" not in output and "seed reason" not in output
    assert {file.name: file.read_bytes() for file in tmp_path.iterdir()} == before


@pytest.mark.ac("gh-306:AC-1")
def test_replay_uses_seed_identity_for_development_baseline(
        tmp_path: Path, saved_run: dict[str, object], capsys: pytest.CaptureFixture[str]) -> None:
    rows = cast(list[dict[str, object]], saved_run["outcomes"])
    rows.append({"arm": "baseline", "case_id": "demo", "case_hash": digest("demo"), "candidate_hash": SEED,
                 "split": "validation", "repeat": 1, "score": 1.0})
    write(tmp_path / "run.json", saved_run)
    assert main(["replay", str(tmp_path), "--case", "demo", "--arm", "seed", "--json", "--judge-detail"]) == 0
    trials = cast(list[dict[str, object]], mapping(cast(object, json.loads(capsys.readouterr().out)))["trials"])
    assert [trial["judge_score"] for trial in trials] == [0.0, None]
    assert trials[1]["criteria"] is None


@pytest.mark.ac("gh-306:AC-2")
@pytest.mark.parametrize(("fault", "message"), [
    ("holdout", "requires one known development case"),
    ("journey", "requires an ordinary task case"),
    ("dataset", "dataset differs"),
    ("contract", "contract differs"),
    ("candidate", "outcome identity differs"),
    ("case", "outcome identity differs"),
    ("split", "outcome split differs"),
    ("arm", "no frozen identity"),
    ("missing-trial", "no stored outcome"),
    ("duplicate", "ambiguous stored repeat"),
    ("malformed", "invalid stored judge score"),
    ("rerun", "rerun"),
])
def test_replay_refuses_before_disclosing_details(
        tmp_path: Path, saved_run: dict[str, object], capsys: pytest.CaptureFixture[str],
        monkeypatch: pytest.MonkeyPatch, fault: str, message: str) -> None:
    diagnostics = tmp_path / "diagnostics"
    diagnostics.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(diagnostics))
    case = "hidden" if fault == "holdout" else "demo"
    args = ["replay", str(tmp_path), "--case", case, "--arm", "winner", "--judge-detail", "--json"]
    rows = cast(list[dict[str, object]], saved_run["outcomes"])
    if fault in ("dataset", "contract"):
        saved_run[f"{fault}_hash"] = digest("different")
    elif fault == "journey":
        contract = mapping(saved_run["contract"])
        mapping(contract["kinds"])["task"] = {"grader": "journey", "argv": ["not-a-command"], "rubric": "Test."}
        saved_run["contract_hash"] = digest(contract)
    elif fault in ("candidate", "case"):
        rows[1][f"{fault}_hash"] = digest("different")
    elif fault == "split":
        rows[1]["split"] = "holdout"
    elif fault == "arm":
        del saved_run["winner_hash"]
    elif fault == "missing-trial":
        _ = rows.pop()
    elif fault == "duplicate":
        rows.append(rows[1] | {"scores": {"judge": 0.5}})
    elif fault == "malformed":
        rows[1]["scores"] = {"judge": "https://example.test/private"}
    elif fault == "rerun":
        args.append("--rerun")
    write(tmp_path / "run.json", saved_run)
    assert main(args) != 0
    stdout, stderr = capsys.readouterr()
    assert stdout == ""
    assert message in stderr
    assert "example.test" not in stderr and "seed reason" not in stderr
    assert len(stderr.splitlines()) == 1
    assert set(mapping(cast(object, json.loads(stderr)))) == {"error", "exit_code"}
    assert list(diagnostics.iterdir()) == []


@pytest.mark.ac("gh-306:AC-2")
@pytest.mark.parametrize(("filename", "version", "message"), [
    ("run.json", True, "unsupported run record schema"),
    ("run.json", float(SCHEMA_VERSION), "unsupported run record schema"),
    ("cases.json", True, "dataset differs"),
    ("cases.json", 1.0, "dataset differs"),
])
def test_replay_refuses_noninteger_schema(
        tmp_path: Path, saved_run: dict[str, object], capsys: pytest.CaptureFixture[str],
        filename: str, version: object, message: str) -> None:
    path = tmp_path / filename
    malformed = read(path) | {"schema_version": version}
    write(path, malformed)
    if filename == "cases.json":
        write(tmp_path / "run.json", saved_run | {"dataset_hash": digest(malformed)})
    before = {file.name: file.read_bytes() for file in tmp_path.iterdir()}
    assert main(["replay", str(tmp_path), "--case", "demo", "--arm", "winner", "--judge-detail", "--json"]) == 3
    stdout, stderr = capsys.readouterr()
    assert not stdout and message in stderr
    assert {file.name: file.read_bytes() for file in tmp_path.iterdir()} == before


@pytest.mark.ac("gh-306:AC-2")
@pytest.mark.parametrize(("options", "message"), [
    (["--arm", "https://example.test/private"], "--arm must be seed or winner"),
    (["--arm", "winner", "--https://example.test/private"], "invalid replay arguments"),
])
@pytest.mark.usefixtures("saved_run")
def test_replay_argument_errors_do_not_echo_values(
        tmp_path: Path, capsys: pytest.CaptureFixture[str], options: list[str], message: str) -> None:
    assert main(["--json", "replay", str(tmp_path), "--case", "demo", *options]) != 0
    stdout, stderr = capsys.readouterr()
    assert stdout == ""
    assert len(stderr.splitlines()) == 1
    assert message in stderr and "example.test" not in stderr


@pytest.mark.ac("gh-306:AC-2")
def test_replay_refuses_bad_json_without_writing_or_pruning_diagnostics(
        tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "diagnostics"
    directory = root / f"fromargs-{os.getuid()}"
    directory.mkdir(parents=True, mode=0o700)
    for index in range(21):
        _ = (directory / f"fromargs-{index}.traceback").write_text("existing synthetic diagnostic")
    monkeypatch.setattr(tempfile, "tempdir", str(root))
    run = tmp_path / "sensitive-directory"
    run.mkdir()
    _ = (run / "run.json").write_text('{"private": "https://example.test/private"')
    before = _snapshot(tmp_path)
    assert main(["replay", str(run), "--case", "demo", "--arm", "winner"]) == 3
    stdout, stderr = capsys.readouterr()
    assert not stdout and len(stderr.splitlines()) == 1
    assert json.loads(stderr) == {"error": "run.json must contain a valid JSON object", "exit_code": 3}
    assert _snapshot(tmp_path) == before


class _BrokenOutput(StringIO):
    @override
    def write(self, s: str, /) -> int:
        raise OSError("synthetic private output failure")


@pytest.mark.ac("gh-306:AC-2")
@pytest.mark.usefixtures("saved_run")
def test_replay_output_failure_leaves_diagnostics_unchanged(
        tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "diagnostics"
    directory = root / (f"fromargs-{os.getuid()}" if hasattr(os, "getuid") else "fromargs")
    directory.mkdir(parents=True, mode=0o700)
    for index in range(21):
        _ = (directory / f"fromargs-{index}.traceback").write_text("existing synthetic diagnostic")
    monkeypatch.setattr(tempfile, "tempdir", str(root))
    before = _snapshot(tmp_path)
    with monkeypatch.context() as patch:
        patch.setattr(sys, "stdout", _BrokenOutput())
        status = main(["--full", "replay", str(tmp_path), "--case", "demo", "--arm", "winner", "--json"])
    assert status == 1
    assert _snapshot(tmp_path) == before
    stdout, stderr = capsys.readouterr()
    assert not stdout and len(stderr.splitlines()) == 1
    assert json.loads(stderr) == {"error": "cannot write replay output", "exit_code": 1}


@pytest.mark.ac("gh-306:AC-2")
@pytest.mark.parametrize("missing", [True, False], ids=["absent", "null"])
def test_replay_refuses_unnumbered_validation(
        tmp_path: Path, saved_run: dict[str, object], capsys: pytest.CaptureFixture[str], missing: bool) -> None:
    rows = cast(list[dict[str, object]], saved_run["outcomes"])
    rows[1]["repeat"] = None
    if missing:
        del rows[1]["repeat"]
    rows.append(rows[1] | {"scores": {"judge": 0.5}})
    write(tmp_path / "run.json", saved_run)
    assert main(["replay", str(tmp_path), "--case", "demo", "--arm", "winner"]) == 3
    stdout, stderr = capsys.readouterr()
    assert not stdout
    assert json.loads(stderr) == {"error": "validation outcome requires a numbered repeat", "exit_code": 3}


def test_replay_help(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["replay", "--help"]) == 0
    stdout, stderr = capsys.readouterr()
    assert "--arm" in stdout and "--case" in stdout and not stderr

@pytest.mark.ac("gh-306:AC-1")
def test_replay_keeps_distinct_seed_observations(
        tmp_path: Path, saved_run: dict[str, object], capsys: pytest.CaptureFixture[str]) -> None:
    rows = cast(list[dict[str, object]], saved_run["outcomes"])
    manifest = read(tmp_path / "cases.json")
    cases = cast(list[dict[str, object]], manifest["cases"])
    cases[0]["split"] = "train"
    saved_run["dataset_hash"] = digest(manifest)
    seed = rows[0] | {"split": "train"}
    saved_run["winner_hash"] = SEED
    saved_run["outcomes"] = [
        seed | {"repeat": 1, "scores": {"judge": 0.75}},
        seed,
        seed | {"arm": "baseline", "scores": {"judge": 1.0}},
        {k: v for k, v in seed.items() if k != "repeat"},
        {k: v for k, v in seed.items() if k != "repeat"} | {"scores": {"judge": 0.5}},
    ]
    write(tmp_path / "cases.json", manifest)
    write(tmp_path / "run.json", saved_run)
    assert main(["replay", str(tmp_path), "--case", "demo", "--arm", "winner"]) == 0
    trials = cast(list[dict[str, object]], mapping(cast(object, json.loads(capsys.readouterr().out)))["trials"])
    assert [(row["repeat"], row["judge_score"]) for row in trials] == [(0, 0.0), (0, 1.0), (1, 0.75), (None, 0.0), (None, 0.5)]


@pytest.fixture
def runner_record(
        tmp_path: Path, make_target: Callable[..., Path], write_draft: Callable[..., list[str]],
        approvals: Callable[..., tuple[str, int]], monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Search, list[str]]:
    target, out = make_target(tmp_path), tmp_path / "run"
    contract = target / "evals" / "autoimprove.json"
    rules = read(contract)
    rules["kinds"] = {"task": {"grader": "judge", "rubric": "Judge correctness."}}
    write(contract, rules)
    _ = write_draft(out)
    case_hash, calls = approvals(target, out)
    evaluations: list[str] = []
    lock = Lock()

    def score(provider: Provider, candidate: Candidate, case: Case, *, holdout: bool = False,
              checks: object = None) -> dict[str, object]:
        assert isinstance(checks, CheckMemo)
        task = FakeTask()
        level = 4 if "improved" in candidate.files["SKILL.md"] else 1
        judge = FakeJudge(answer={"criteria": {"answer": {"level": level, "reason": "See https://example.test/private"}}})
        task.budget = judge.budget = provider.budget
        result = evaluate(task, judge, candidate, case, holdout=holdout, checks=checks)
        with lock:
            evaluations.append(case.identifier)
        return result

    monkeypatch.setattr(Provider, "evaluate", score)
    state = Search(target)
    _ = run_search(target, out, state, case_hash, calls)
    return out, state, evaluations


def _snapshot(directory: Path) -> dict[Path, tuple[int, int, bytes | None]]:
    return {path.relative_to(directory): (path.stat().st_mode, path.stat().st_mtime_ns,
                                         path.read_bytes() if path.is_file() else None)
            for path in directory.rglob("*")}


@pytest.mark.usefixtures("host_login")
@pytest.mark.ac("gh-306:AC-1")
@pytest.mark.ac("gh-306:AC-2")
def test_replay_reads_actual_runner_records_without_work(
        runner_record: tuple[Path, Search, list[str]], capsys: pytest.CaptureFixture[str],
        monkeypatch: pytest.MonkeyPatch) -> None:
    out, provider, evaluations = runner_record
    before = _snapshot(out)
    counts = len(evaluations), provider.invokes
    assert all(count > 0 for count in counts)
    record = read(out / "run.json")
    assert record["seed_hash"] != record["winner_hash"]
    case, hidden = split_ids(out, "validation")[0], split_ids(out, "holdout")[0]

    def no_process(*_args: object, **_kwargs: object) -> None:
        pytest.fail("replay started a subprocess")

    monkeypatch.setattr(subprocess, "Popen", no_process)
    _ = capsys.readouterr()
    for arm, score in (("seed", 0.0), ("winner", 1.0)):
        args = ["replay", str(out), "--case", case, "--arm", arm, "--judge-detail"]
        assert main(args) == 0
        stdout, stderr = capsys.readouterr()
        assert not stderr and "example.test" not in stdout and "[redacted]" in stdout
        report = mapping(cast(object, json.loads(stdout)))
        assert (report["case"], report["arm"], report["live_calls"]) == (case, arm, 0)
        trials = cast(list[dict[str, object]], report["trials"])
        assert [(row["repeat"], row["judge_score"]) for row in trials] == [(0, score), (1, score)]
        assert all(row[key] is None for row in trials for key in ("commands", "answer", "changed_outputs"))
    assert main(["replay", str(out), "--case", hidden, "--arm", "winner", "--judge-detail"]) != 0
    stdout, stderr = capsys.readouterr()
    assert not stdout and "requires one known development case" in stderr
    assert (len(evaluations), provider.invokes) == counts
    assert _snapshot(out) == before
