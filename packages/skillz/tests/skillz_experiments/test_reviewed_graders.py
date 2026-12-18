"""Exercise reviewed grader identity and its proof boundary."""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path
from typing import cast

import pytest

from skillz_experiments._cases import CodedError, mapping
from skillz_experiments._cli import main
from skillz_experiments._records import grader_fingerprint, read, write
from test_case_proof_cli import SCRIPT, proof_target

pytestmark = pytest.mark.usefixtures("host_login", "cheap_record_writes")
Capture = pytest.CaptureFixture[str]


def plan_review(target: Path, draft: Path, capsys: Capture, *, code: int = 0) -> dict[str, object]:
    actual = main(["plan", "--multi-pass", "--target", str(target), "--draft", str(draft)])
    result = capsys.readouterr()
    assert actual == code, result.err or result.out
    report = mapping(cast(object, json.loads(result.out)))
    assert report["ok"] is (code == 0)
    return report


def test_plan_rejects_grader_that_changes_during_proof_checks(tmp_path: Path, capsys: Capture) -> None:
    target, draft = proof_target(tmp_path)
    cases = cast(list[dict[str, object]], json.loads(draft.read_text()))
    for case in cases:
        case["proof"] = cases[0]["proof"]
    write(draft, cases)
    script = tmp_path / "grader"
    _ = script.write_text(SCRIPT + "with Path(__file__).open('a') as stream:\n    stream.write('# changed\\n')\n")
    path = target / "evals/autoimprove.json"
    contract = read(path)
    mapping(contract["kinds"])["task"] = {"grader": "command", "argv": [sys.executable, str(script)]}
    write(path, contract)
    report = plan_review(target, draft, capsys, code=1)
    assert "command grader changed during proof checks" in str(report["findings"])
    assert "review_hash" not in mapping(report["preview"])


@pytest.mark.parametrize(("mode", "small"), [
    ("executable", False), ("script", False), ("path", False), ("internal", False),
    ("warnings", False), ("xoption", False),
    ("executable", True), ("script", True), ("path", True), ("internal", True),
])
def test_plan_confines_relative_grader_paths(
        tmp_path: Path, capsys: Capture, monkeypatch: pytest.MonkeyPatch, mode: str, small: bool) -> None:
    target, draft = proof_target(tmp_path)
    cases = cast(list[dict[str, object]], json.loads(draft.read_text()))
    log = tmp_path / "grader-runs"
    source = (f"#!{sys.executable}\n" + SCRIPT + f"with Path({str(log)!r}).open('a') as stream:\n"
              + "    stream.write('scored\\n')\n")
    script = tmp_path / "proof-grader"
    _ = script.write_text(source)
    script.chmod(0o700)
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    if small:
        cases = cases[:1]
    for case in cases:
        case["proof"] = cases[0]["proof"]
        if mode == "internal":
            mapping(case["files"]).update({"grader.py": source, "sub/input.txt": "input"})
    write(draft, cases)
    if mode == "path":
        monkeypatch.setenv("PATH", "..", prepend=os.pathsep)
        argv = [script.name]
    elif mode == "executable":
        argv = ["../proof-grader"]
    elif mode in {"script", "warnings", "xoption"}:
        flags = {"script": ["-I"], "warnings": ["-IWignore"], "xoption": ["-IX", "utf8"]}[mode]
        argv = [sys.executable, *flags, "../proof-grader"]
    else:
        argv = [sys.executable, "-I", "sub/../grader.py"]
    path = target / "evals/autoimprove.json"
    contract = read(path)
    mapping(contract["kinds"])["task"] = {"grader": "command", "argv": argv}
    write(path, contract)
    internal = mode == "internal"
    report = plan_review(target, draft, capsys, code=int(small or not internal))
    findings = str(report["findings"])
    if small:
        assert "cases-too-few" in findings
    assert ("review-changed" in findings) is not internal
    assert ("review_hash" in mapping(report["preview"])) is (internal and not small)
    assert log.exists() is internal


def test_python_grader_fingerprint_does_not_read_unrelated_arguments(tmp_path: Path) -> None:
    missing = str(tmp_path / "not-a-script")
    commands = {"inline": (sys.executable, "-c", "pass", missing), "module": (sys.executable, "-m", "example", missing),
                "grouped_inline": (sys.executable, "-Icpass", missing),
                "grouped_module": (sys.executable, "-Im", "example", missing),
                "relative": (sys.executable, "relative-script", missing), "stdin": (sys.executable, "-", missing)}
    assert grader_fingerprint(commands) is not None


@pytest.mark.parametrize("special", ["fifo", "missing"])
def test_script_fingerprint_refuses_unreadable_inputs_without_contents(tmp_path: Path, special: str) -> None:
    script = tmp_path / "private-file"
    if special == "fifo":
        os.mkfifo(script)
    with pytest.raises(CodedError, match="cannot verify command grader for task") as refused:
        _ = grader_fingerprint({"task": (sys.executable, str(script))})
    assert refused.value.code == "review-changed"
    assert str(script) not in str(refused.value)


def test_no_commands_have_no_fingerprint() -> None:
    assert grader_fingerprint({}) is None
