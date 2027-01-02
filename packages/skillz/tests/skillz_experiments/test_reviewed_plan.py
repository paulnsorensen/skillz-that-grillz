"""Check which cases and settings a multi-pass plan covers."""
from __future__ import annotations

from pathlib import Path
from typing import cast

import pytest

from skillz_experiments._cli import main
from skillz_experiments._cases import loads_untrusted, mapping
from skillz_experiments._intake import DRAFT_NAME
from skillz_experiments._records import read, write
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


def review_suite(tmp_path: Path, *, capture: bool = False) -> tuple[Path, Path]:
    target = echo_skill(tmp_path)
    command = ["python3", "-I", "-c", ZERO_GATE]
    set_contract(target, kinds={"task": {"grader": "command", "argv": command},
                                "journey": {"grader": "journey", "argv": command, "rubric": RUBRIC_B,
                                            **({"capture": ["/bin/true"]} if capture else {})}})
    out = tmp_path / "run"
    out.mkdir(mode=0o700)
    write(out / DRAFT_NAME, tasks(6) + journeys("journey", "j", families=6))
    return target, out


def review_settings(tmp_path: Path) -> tuple[str, ...]:
    # Resolve a real, fail-closed executable. Approval stops before any harness call.
    config = tmp_path / "offline.json"
    write(config, {"schema_version": 1, "adapter": "claude", "command": ["false"]})
    return "--model", "offline", "--harness-config", str(config)


@pytest.mark.parametrize("changed", ["case", "contract"])
def test_review_refuses_changed_inputs_before_approval(tmp_path: Path, capsys: Capture, changed: str) -> None:
    target, out = review_suite(tmp_path)
    draft = out / DRAFT_NAME
    flags = review_settings(tmp_path)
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


@pytest.mark.ac("gh-920:AC-2")
@pytest.mark.parametrize(("flag", "replacement"), [
    ("--model", "haiku"), ("--judge-model", "sonnet"), ("--harness", "codex"), ("--effort", "low"),
])
def test_measurement_drift_stops_before_approval(tmp_path: Path, capsys: Capture, flag: str, replacement: str) -> None:
    target, out = review_suite(tmp_path)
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
    target, out = review_suite(tmp_path)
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
    target, out = review_suite(tmp_path)
    flags = ("--kind", "task", "--model", "offline", "--harness", "command", "--command", str(tmp_path / "absent"),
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
    target, out = review_suite(tmp_path)
    draft = out / DRAFT_NAME
    if error == "contract-capture-unsupported":
        set_contract(target, kinds={"task": {"grader": "judge", "rubric": "Grade each criterion.", "capture": ["/bin/true"]}})
        expected = {"criteria": [{"id": "echo", "text": "THE response SHALL contain hello."}]}
        write(draft, [case | {"expected": expected} for case in tasks(6)])
    supported = plan_multi_pass(target, draft, capsys, "--model", "offline", "--harness", "claude")
    assert "review_hash" in mapping(supported["preview"])
    report = plan_multi_pass(target, draft, capsys, "--model", "offline", *flags, success=False)
    assert any(row["code"] == error for row in cast(list[dict[str, object]], report["findings"]))
    preview = mapping(report["preview"])
    assert "review_hash" not in preview and not any(mapping(preview["review_hash_covers"]).values())


@pytest.mark.ac("gh-920:AC-2")
def test_review_normalizes_defaults_and_pins_options(tmp_path: Path, capsys: Capture) -> None:
    target, out = review_suite(tmp_path)

    def review(*args: str) -> str:
        return str(mapping(plan_multi_pass(target, out / DRAFT_NAME, capsys, *args)["preview"])["review_hash"])

    flags = ("--model", "sonnet", "--harness", "claude")
    assert review(*flags) == review(*flags, "--judge-model", "sonnet")
    assert review(*flags) != review(*flags, "--sandbox-seconds", "30")
    assert review(*flags) != review(*flags, "--sandbox-read", str(tmp_path))
    assert review(*flags) != review("--model", "sonnet", "--harness", "codex")


@pytest.mark.ac("gh-920:AC-1")
@pytest.mark.parametrize("flags", [("--harness", "claude"), ("--judge-model", "opus"), ("--effort", "medium")])
def test_plan_rejects_mixed_role_and_flag_settings(tmp_path: Path, capsys: Capture, flags: tuple[str, str]) -> None:
    target, out = review_suite(tmp_path)
    report = plan_multi_pass(target, out / DRAFT_NAME, capsys, *review_settings(tmp_path), *flags, success=False)
    assert "review_hash" not in mapping(report["preview"])
    assert any(row["code"] == "usage" for row in cast(list[dict[str, object]], report["findings"]))


@pytest.mark.ac("gh-297:AC-18")
@pytest.mark.parametrize("role_file", [False, True])
@pytest.mark.parametrize("action", ["plan", "run"])
def test_implicit_journey_capture_stops_before_review_or_approval(
        tmp_path: Path, capsys: Capture, monkeypatch: pytest.MonkeyPatch, role_file: bool, action: str) -> None:
    target, out = review_suite(tmp_path, capture=True)
    flags = ("--model", "offline", "--harness", "codex")
    if role_file:
        config = tmp_path / "roles.json"
        write(config, {"schema_version": 1, "adapter": "claude", "roles": {"judge": {"adapter": "codex"}}})
        flags = ("--model", "offline", "--harness-config", str(config))
    if action == "plan":
        report = plan_multi_pass(target, out / DRAFT_NAME, capsys, *flags, success=False)
        findings = cast(list[dict[str, object]], report["findings"])
        assert any(item["code"] == "contract-capture-unsupported" for item in findings)
        preview = mapping(report["preview"])
        assert "review_hash" not in preview and not any(mapping(preview["review_hash_covers"]).values())
    else:
        offline_hosts(tmp_path, monkeypatch)
        assert main(["run", "--target", str(target), "--out", str(out), *flags]) == 1
        assert mapping(loads_untrusted(capsys.readouterr().err))["code"] == "contract-capture-unsupported"
        assert not (out / "run.json").exists()


def offline_hosts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for adapter in ("codex", "claude"):
        (tmp_path / adapter).symlink_to("/bin/false")
    monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin:/bin")


@pytest.mark.ac("gh-297:AC-18")
@pytest.mark.parametrize("selection", ["task", "absent", "pending", "compatible"])
def test_capture_only_required_for_scored_journeys(
        tmp_path: Path, capsys: Capture, monkeypatch: pytest.MonkeyPatch, selection: str) -> None:
    target, out = review_suite(tmp_path, capture=True)
    if selection == "absent":
        write(out / DRAFT_NAME, tasks(6))
    if selection == "pending":
        path = target / "evals/autoimprove.json"
        contract = read(path)
        kinds = mapping(contract["kinds"])
        kinds["trigger"] = kinds.pop("journey")
        write(path, contract)
        write(out / DRAFT_NAME, tasks(6) + journeys("trigger", "j"))
    flags = ["--model", "offline", "--harness", "claude" if selection == "compatible" else "codex"]
    if selection == "task":
        flags.extend(["--kind", "task"])
    monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin:/bin")
    preview = mapping(plan_multi_pass(target, out / DRAFT_NAME, capsys, *flags)["preview"])
    offline_hosts(tmp_path, monkeypatch)
    assert main(["run", "--target", str(target), "--out", str(out), *flags, "--reviewed-plan", str(preview["review_hash"])]) == 1
    assert mapping(loads_untrusted(capsys.readouterr().err))["code"] == "cases-unapproved"
    assert not (out / "run.json").exists()


@pytest.mark.ac("gh-297:AC-18")
def test_named_task_does_not_need_capture_for_another_case(
        tmp_path: Path, capsys: Capture, monkeypatch: pytest.MonkeyPatch) -> None:
    target, out = review_suite(tmp_path, capture=True)
    offline_hosts(tmp_path, monkeypatch)
    preview = mapping(plan_multi_pass(target, out / DRAFT_NAME, capsys)["preview"])
    assignments = cast(list[dict[str, object]], preview["assignments"])
    task = next(item["id"] for item in assignments if item["kind"] == "task" and item["split"] == "train")
    assert main(["run", "--target", str(target), "--out", str(out), "--model", "m", "--harness", "codex", "--case", str(task)]) == 1
    assert mapping(loads_untrusted(capsys.readouterr().err))["code"] == "cases-unapproved"
    assert not (out / "run.json").exists()


@pytest.mark.ac("gh-920:AC-2")
@pytest.mark.parametrize("selection", ["neither", "model", "harness", "role-file"])
def test_sizing_without_run_settings_is_not_a_review(tmp_path: Path, capsys: Capture, selection: str) -> None:
    target, out = review_suite(tmp_path)
    flags: dict[str, tuple[str, ...]] = {"neither": (), "model": ("--model", "offline"), "harness": ("--harness", "claude")}
    if selection == "role-file":
        path = tmp_path / "roles.json"
        write(path, {"schema_version": 1, "adapter": "claude", "model": "every-role"})
        flags[selection] = ("--harness-config", str(path))
    report = plan_multi_pass(target, out / DRAFT_NAME, capsys, *flags[selection])
    preview = mapping(report["preview"])
    assert mapping(preview["development"])["calls"] and preview["command_cases"]
    assert "review_hash" not in preview and not any(mapping(preview["review_hash_covers"]).values())
    findings = cast(list[dict[str, object]], report["findings"])
    warning = next(item for item in findings if item["code"] == "review-settings-missing")
    assert warning["severity"] == "warning"
    assert ("--model" in str(warning["fix"])) is (selection != "model")
    assert ("--harness or --harness-config" in str(warning["fix"])) is (selection in ("neither", "model"))
