"""Review a mixed suite and reach case approval through the installed runner."""
from __future__ import annotations

from pathlib import Path
from typing import cast

import pytest

from skillz_experiments._cli import main
from skillz_experiments._cases import loads_untrusted, mapping
from skillz_experiments._intake import DRAFT_NAME
from skillz_experiments._records import approval_digest, read, write
from test_bundle import run_installed
from test_contract import echo_skill, set_contract
from test_journey_kinds import RUBRIC_B, ZERO_GATE, journeys, tasks

Capture = pytest.CaptureFixture[str]


def plan_multi_pass(target: Path, draft: Path, capture: Capture, *args: str, success: bool = True) -> dict[str, object]:
    code = main(["plan", "--multi-pass", "--target", str(target), "--draft", str(draft), *args])
    result = capture.readouterr()
    assert code == (0 if success else 1), result.err or result.out
    report = mapping(loads_untrusted(result.out))
    assert report["ok"] is success
    return report


def _suite(tmp_path: Path) -> tuple[Path, Path]:
    target = echo_skill(tmp_path)
    command = ["python3", "-I", "-c", ZERO_GATE]
    set_contract(target, kinds={"task": {"grader": "command", "argv": command},
                                "journey": {"grader": "journey", "argv": command, "rubric": RUBRIC_B}})
    out = tmp_path / "run"
    out.mkdir(mode=0o700)
    write(out / DRAFT_NAME, tasks(6) + journeys("journey", "j", families=6))
    return target, out


def _settings(tmp_path: Path) -> tuple[str, ...]:
    # Resolve a real, fail-closed executable. Approval stops before any harness call.
    config = tmp_path / "offline.json"
    write(config, {"schema_version": 1, "adapter": "claude", "command": ["false"]})
    return "--model", "offline", "--harness-config", str(config)


def _approval(tmp_path: Path, target: Path, out: Path, *flags: str) -> dict[str, object]:
    stop = run_installed(tmp_path, "run", "--target", str(target), "--out", str(out), *_settings(tmp_path), *flags)
    assert stop.returncode == 1 and mapping(loads_untrusted(stop.stderr))["code"] == "cases-unapproved", stop.stderr
    assert not (out / "run.json").exists()
    return mapping(loads_untrusted(stop.stdout))


def test_review_command_and_journey_without_examples(tmp_path: Path) -> None:
    target, out = _suite(tmp_path)
    args = ("--target", str(target), "--draft", str(out / DRAFT_NAME), "--edit", "prose")
    plan = run_installed(tmp_path, "plan", "--multi-pass", *args, *_settings(tmp_path))
    report = mapping(loads_untrusted(plan.stdout))
    codes = {row["code"] for row in cast(list[dict[str, object]], report["findings"])}
    assert (plan.returncode, report["ok"]) == (0, True), codes
    review = mapping(report["preview"])["review_hash"]
    assert isinstance(review, str) and len(review) == 64
    checked = run_installed(tmp_path, "validate", *args)
    validation = mapping(loads_untrusted(checked.stdout))
    assert checked.returncode == 0 and validation["ok"] and validation["findings"] == []
    assert _approval(tmp_path, target, out, "--reviewed-plan", review)["reviewed_plan"] == review


def test_a_changed_rubric_requires_fresh_case_approval(tmp_path: Path) -> None:
    target, out = _suite(tmp_path)
    before = _approval(tmp_path, target, out)
    path = target / "evals/autoimprove.json"
    contract = read(path)
    mapping(mapping(contract["kinds"])["journey"])["rubric"] = "Check the order of the handoff."
    write(path, contract)
    after = _approval(tmp_path, target, out, "--approve-cases", str(before["case_hash"]))
    assert before["case_hash"] != after["case_hash"]


def test_existing_suite_identity(tmp_path: Path) -> None:
    target, out = _suite(tmp_path)
    validation = run_installed(tmp_path, "validate", "--target", str(target), "--draft", str(out / DRAFT_NAME))
    contract = mapping(mapping(loads_untrusted(validation.stdout))["contract"])
    # Recorded with the packaged runner at 7d40cb8d, before removing grader examples.
    frozen = "c4a0abf4ddf844e507fcb63dcdb9a314a2827bac447b9302c247baba181f738f"
    assert _approval(tmp_path, target, out)["case_hash"] == approval_digest({"cases": frozen, "contract": contract["hash"]})
    assert contract["hash"] == "256031d09b3ccaf33c6db155b4fed1cd1b0817a81eafe46ccb7dd8adc7c15fae"


@pytest.mark.parametrize("changed", ["case", "contract"])
def test_review_refuses_changed_inputs_before_approval(tmp_path: Path, capsys: Capture, changed: str) -> None:
    target, out = _suite(tmp_path)
    draft = out / DRAFT_NAME
    flags = _settings(tmp_path)
    plan = plan_multi_pass(target, draft, capsys, "--edit", "prose", *flags)
    review = str(mapping(plan["preview"])["review_hash"])
    if changed == "case":
        cases = cast(list[dict[str, object]], loads_untrusted(draft.read_text()))
        cases[0]["request"] = "Answer a different question."
        write(draft, cases)
    else:
        path = target / "evals/autoimprove.json"
        contract = read(path)
        mapping(mapping(contract["kinds"])["journey"])["rubric"] = "Check the order of the handoff."
        write(path, contract)
    code = main(["run", "--target", str(target), "--out", str(out), *flags, "--reviewed-plan", review])
    result = capsys.readouterr()
    assert code == 1 and mapping(loads_untrusted(result.err))["code"] == "review-changed", result.err
    assert not (out / "run.json").exists()


@pytest.mark.ac("gh-920:AC-1")
@pytest.mark.ac("gh-920:AC-2")
def test_plan_shows_measurement_coverage_without_a_review_or_host(tmp_path: Path) -> None:
    target, _ = _suite(tmp_path)
    result = run_installed(tmp_path, "plan", "--target", str(target), "--kind", "journey", "--edit", "prose", "--seed", "42",
                           "--model", "sonnet", "--judge-model", "opus", "--harness", "claude", "--effort", "medium")
    assert result.returncode == 0, result.stderr
    preview = mapping(mapping(loads_untrusted(result.stdout))["preview"])
    assert preview["measurement"] == {"model": "sonnet", "judge_model": "opus", "harness": "claude", "effort": "medium"}
    assert "review_hash" not in preview
    assert preview["review_hash_covers"] == dict.fromkeys(
        ("--model", "--judge-model", "--harness", "--harness-config", "--effort", "--command", "--sandbox-read", "--sandbox-seconds"), False)


@pytest.mark.ac("gh-920:AC-2")
@pytest.mark.parametrize(("flag", "replacement"), [
    ("--model", "haiku"), ("--judge-model", "sonnet"), ("--harness", "codex"), ("--effort", "low"),
])
def test_measurement_drift_stops_before_approval(tmp_path: Path, capsys: Capture, flag: str, replacement: str) -> None:
    target, out = _suite(tmp_path)
    flags = ["--model", "sonnet", "--judge-model", "opus", "--harness", "claude", "--effort", "medium"]
    preview = mapping(plan_multi_pass(target, out / DRAFT_NAME, capsys, *flags)["preview"])
    assert mapping(preview["review_hash_covers"])[flag] is True
    flags[flags.index(flag) + 1] = replacement
    code = main(["run", "--target", str(target), "--out", str(out), *flags, "--reviewed-plan", str(preview["review_hash"])])
    result = capsys.readouterr()
    assert code == 1 and mapping(loads_untrusted(result.err))["code"] == "review-changed", result.err
    assert not (out / "run.json").exists()


@pytest.mark.ac("gh-920:AC-2")
@pytest.mark.parametrize("argument", ["settings.json", "--settings=settings.json", "CONFIG=settings.json"])
def test_command_review_binds_relative_arguments_before_approval(
        tmp_path: Path, capsys: Capture, monkeypatch: pytest.MonkeyPatch, argument: str) -> None:
    target, out = _suite(tmp_path)
    first, second = tmp_path / "first", tmp_path / "second"
    for directory in (first, second):
        directory.mkdir()
        write(directory / "settings.json", {"setting": directory.name})
    monkeypatch.chdir(first)
    flags = ("--kind", "task", "--model", "offline", "--harness", "command", "--command", "/bin/false", f"--command={argument}")
    preview = mapping(plan_multi_pass(target, out / DRAFT_NAME, capsys, *flags)["preview"])
    assert mapping(preview["review_hash_covers"])["--command"] is True
    assert all(private not in str(preview["measurement"]) for private in (str(first), "/bin/false", "settings.json"))
    args = ["run", "--target", str(target), "--out", str(out), *flags, "--reviewed-plan", str(preview["review_hash"])]
    for directory, stop in ((first, "cases-unapproved"), (second, "review-changed")):
        monkeypatch.chdir(directory)
        assert main(args) == 1
        assert mapping(loads_untrusted(capsys.readouterr().err))["code"] == stop
        assert not (out / "run.json").exists()


@pytest.mark.ac("gh-920:AC-2")
def test_absolute_commands_do_not_need_the_original_directory_or_an_install(
        tmp_path: Path, capsys: Capture, monkeypatch: pytest.MonkeyPatch) -> None:
    target, out = _suite(tmp_path)
    flags = ("--kind", "task", "--harness", "command", "--command", str(tmp_path / "absent"),
             "--command=--quiet", f"--command=-r{tmp_path / 'settings.json'}")
    preview = mapping(plan_multi_pass(target, out / DRAFT_NAME, capsys, *flags)["preview"])
    monkeypatch.chdir(tmp_path)
    other = mapping(plan_multi_pass(target, out / DRAFT_NAME, capsys, *flags)["preview"])
    assert preview["review_hash"] == other["review_hash"]


@pytest.mark.ac("gh-297:AC-18")
@pytest.mark.parametrize(("flags", "error"), [
    (("--harness", "command", "--command", "/bin/false"), "journey-unsupported"),
    (("--harness", "codex"), "contract-capture-unsupported"),
])
def test_direct_adapter_cannot_review_unsupported_cases(
        tmp_path: Path, capsys: Capture, flags: tuple[str, ...], error: str) -> None:
    target, out = _suite(tmp_path)
    draft = out / DRAFT_NAME
    if error == "contract-capture-unsupported":
        set_contract(target, kinds={"task": {"grader": "judge", "rubric": "Grade each criterion.", "capture": ["/bin/true"]}})
        expected = {"criteria": [{"id": "echo", "text": "THE response SHALL contain hello."}]}
        write(draft, [case | {"expected": expected} for case in tasks(6)])
    assert "review_hash" in mapping(plan_multi_pass(target, draft, capsys)["preview"])
    report = plan_multi_pass(target, draft, capsys, *flags, success=False)
    assert any(row["code"] == error for row in cast(list[dict[str, object]], report["findings"]))
    preview = mapping(report["preview"])
    assert "review_hash" not in preview and not any(mapping(preview["review_hash_covers"]).values())


@pytest.mark.ac("gh-920:AC-1")
@pytest.mark.ac("gh-920:AC-2")
def test_role_file_review_preserves_approvals_and_catches_in_place_changes(tmp_path: Path, capsys: Capture) -> None:
    target, out = _suite(tmp_path)
    flags = _settings(tmp_path)
    path = Path(flags[-1])
    config = read(path) | {"roles": {"judge": {"model": "other", "effort": "medium"}}}
    write(path, config)
    preview = mapping(plan_multi_pass(target, out / DRAFT_NAME, capsys, *flags)["preview"])
    assert mapping(preview["review_hash_covers"])["--harness-config"] is True
    roles = mapping(mapping(preview["measurement"])["roles"])
    assert mapping(roles["task"])["model"] == "offline"
    assert roles["judge"] == {"adapter": "claude", "model": "other", "effort": "medium"}
    args = ["run", "--target", str(target), "--out", str(out), *flags, "--reviewed-plan", str(preview["review_hash"])]
    assert main(args) == 1
    approval = capsys.readouterr()
    assert "cases-unapproved" in approval.err
    args += ["--approve-cases", str(mapping(loads_untrusted(approval.out))["case_hash"])]
    assert main(args) == 1
    assert "budget-unapproved" in capsys.readouterr().err
    write(path, config | {"command": ["true"]})
    assert main(args) == 1
    assert "review-changed" in capsys.readouterr().err
    assert not (out / "run.json").exists()


@pytest.mark.ac("gh-920:AC-2")
def test_review_normalizes_defaults_and_pins_missing_choices(tmp_path: Path, capsys: Capture) -> None:
    target, out = _suite(tmp_path)

    def review(*args: str) -> str:
        return str(mapping(plan_multi_pass(target, out / DRAFT_NAME, capsys, *args)["preview"])["review_hash"])

    flags = ("--model", "sonnet", "--harness", "claude")
    assert review(*flags) == review(*flags, "--judge-model", "sonnet")
    assert review(*flags) != review(*flags, "--sandbox-seconds", "30")
    assert review(*flags) != review(*flags, "--sandbox-read", str(tmp_path))
    assert review(*flags) != review()


@pytest.mark.ac("gh-920:AC-1")
@pytest.mark.parametrize("flags", [("--harness", "claude"), ("--judge-model", "opus"), ("--effort", "medium")])
def test_plan_rejects_mixed_role_and_flag_settings(tmp_path: Path, capsys: Capture, flags: tuple[str, str]) -> None:
    target, out = _suite(tmp_path)
    report = plan_multi_pass(target, out / DRAFT_NAME, capsys, *_settings(tmp_path), *flags, success=False)
    assert "review_hash" not in mapping(report["preview"])
    assert any(row["code"] == "usage" for row in cast(list[dict[str, object]], report["findings"]))
