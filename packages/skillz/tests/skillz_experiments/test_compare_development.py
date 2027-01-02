"""Compare two real reviewed baselines, measured only by the local command fixture."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from skillz_experiments._cases import loads_untrusted, mapping
from skillz_experiments._intake import DRAFT_NAME
from skillz_experiments._records import read, write
from skillz_experiments.harness import Configuration
from skillz_experiments.run import Stop, run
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
        preview = mapping(plan_multi_pass(target, out / DRAFT_NAME, capsys, "--model", "task-model",
                                          "--harness-config", str(config))["preview"])
        review = str(preview["review_hash"])
        with pytest.raises(Stop) as approval:
            _ = run(target, out, "task-model", review=review, adapter="command", configuration=harness)
        assert approval.value.code == "cases-unapproved"
        _ = run(target, out, "task-model", live=True, review=review, adapter="command", configuration=harness,
                approve_cases=str(approval.value.data["case_hash"]),
                approve_budget=int(str(mapping(preview["development"])["calls"])))
    _ = capsys.readouterr()
    return base, candidate


def comparison_args(base: Path, candidate: Path) -> list[str]:
    return [str(base), str(candidate), "--base-seed", str(mapping(read(base / "run.json"))["seed_hash"]),
            "--candidate-seed", str(mapping(read(candidate / "run.json"))["seed_hash"])]


def installed_report(pair: tuple[Path, Path]) -> dict[str, object]:
    process = subprocess.run([sys.executable, "-P", "-S", "-m", MODULE, *comparison_args(*pair)], capture_output=True,
                             text=True, env={"PYTHONPATH": str(BUNDLE / "site-packages"), "PATH": os.defpath})
    assert process.returncode == 0, process.stderr
    assert not process.stderr and "fake judge" not in process.stdout and "request-" not in process.stdout
    assert "PRIVATE" not in process.stdout and "holdout" not in process.stdout
    return mapping(loads_untrusted(process.stdout))


def test_private_entrypoint(pair: tuple[Path, Path], tmp_path: Path) -> None:
    def snapshot() -> dict[Path, bytes]:
        return {path: path.read_bytes() for root in pair for path in root.rglob("*") if path.is_file()}

    before, calls = snapshot(), (tmp_path / "requests.jsonl").read_bytes()
    report = installed_report(pair)
    assert report["task_tokens"] == {"pairs": 0, "base": None, "candidate": None, "delta": None}
    assert report["counts"] == {
        "both_passed": 12, "both_failed": 0, "fix": 0, "regression": 0, "missing": 0, "unknown": 0}
    assert before == snapshot() and calls == (tmp_path / "requests.jsonl").read_bytes()
