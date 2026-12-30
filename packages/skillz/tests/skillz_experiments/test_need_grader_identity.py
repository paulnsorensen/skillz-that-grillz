"""Bind the selected grader code before opening a live harness."""
import sys
from pathlib import Path
from typing import cast

import pytest

from _need_skill import FakeNeed, write_json, write_skill
from claude_need import need
from skillz_experiments._cases import CodedError
from skillz_experiments.run import Stop, _need_suite

MODEL = "claude-test-model"


def _set_grader(target: Path, argv: list[str], *, capture: bool = False) -> None:
    kind = {"grader": "judge", "rubric": "Grade the report.", "capture": argv} if capture else {
        "grader": "command", "argv": argv}
    write_json(target / "evals/autoimprove.json", {
        "schema_version": 1, "status": "approved", "skill": "skillz", "invocation": "/skillz", "kinds": {"task": kind}})


@pytest.mark.parametrize("capture", [False, True], ids=["gate", "capture"])
def test_changing_only_the_shell_script_refuses_the_old_approval(tmp_path: Path, capture: bool) -> None:
    target, out, script = write_skill(tmp_path), tmp_path / "run", tmp_path / "grade.sh"
    _ = script.write_text('echo \'{"score": 1}\'\n')
    _set_grader(target, ["/bin/sh", str(script)], capture=capture)
    fake = FakeNeed()
    with pytest.raises(Stop) as preview:
        _ = need(target, out, MODEL, factory=fake.open)
    assert preview.value.code == "cases-unapproved"
    approved = cast(str, preview.value.data["suite_hash"])
    calls = cast(dict[str, int], preview.value.data["estimate"])["calls"]

    _ = script.write_text('echo \'{"score": 0}\'\n')
    with pytest.raises(Stop) as refused:
        _ = need(target, out, MODEL, live=True, approve_cases=approved, approve_budget=calls, factory=fake.open)

    assert refused.value.code == "cases-unapproved"
    assert refused.value.data["suite_hash"] != approved
    assert fake.opened == 0


def test_host_path_shadow_cannot_mask_a_changed_grader(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target, script, shadow = write_skill(tmp_path), tmp_path / "grade.py", tmp_path / "python3"
    _ = script.write_text('print(\'{"score": 1}\')\n')
    _set_grader(target, ["python3", str(script)])
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    original = _need_suite.load(target).identity

    _ = shadow.write_text("#!/bin/sh\nexit 0\n")
    shadow.chmod(0o700)
    monkeypatch.setenv("PATH", str(tmp_path), prepend=":")
    assert _need_suite.load(target).identity == original

    _ = script.write_text('print(\'{"score": 0}\')\n')
    assert _need_suite.load(target).identity != original


@pytest.mark.parametrize("argv", [
    ["skillz-nonexistent-grader"], ["./output/grader"], ["/bin/sh", "-s"],
    ["/usr/bin/env", "sh", "output/grader"], ["python3", "-m", "grader"],
])
def test_unverifiable_command_stops_before_approval(tmp_path: Path, argv: list[str]) -> None:
    target = write_skill(tmp_path)
    _set_grader(target, argv)
    fake = FakeNeed()

    with pytest.raises(CodedError, match="call need again") as refused:
        _ = need(target, tmp_path / "run", MODEL, factory=fake.open)

    assert refused.value.code == "review-changed"
    assert fake.opened == 0


@pytest.mark.skipif(sys.platform != "linux", reason="bubblewrap aliases only apply on Linux")
@pytest.mark.parametrize("script", [False, True], ids=["executable", "script"])
def test_split_sandbox_alias_stops_before_approval(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, script: bool,
) -> None:
    target = write_skill(tmp_path)
    alias = Path("/lib/grade.py" if script else "/bin/sh")
    runtime = Path("/usr") / alias.relative_to("/")
    host_file, sandbox_file = tmp_path / "host", tmp_path / "sandbox"
    _ = host_file.write_text("host grader")
    _ = sandbox_file.write_text("sandbox grader")
    resolve = Path.resolve

    def resolve_split(path: Path, *, strict: bool = False) -> Path:
        if path == alias and script:
            return host_file
        if path == runtime:
            return sandbox_file
        return resolve(path, strict=strict)

    monkeypatch.setattr(Path, "resolve", resolve_split)
    argv = ["/usr/bin/python3", str(alias)] if script else [str(alias), str(host_file)]
    _set_grader(target, argv)
    fake = FakeNeed()

    with pytest.raises(CodedError, match="call need again") as refused:
        _ = need(target, tmp_path / "run", MODEL, factory=fake.open)

    assert refused.value.code == "review-changed"
    assert fake.opened == 0
