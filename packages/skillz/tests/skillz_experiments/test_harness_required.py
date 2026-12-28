"""No host is the default harness, and the option key of a run record names no host."""
from __future__ import annotations

import json
import os
from collections.abc import Callable
from pathlib import Path
from typing import NoReturn, cast

import pytest

from _need_skill import FakeNeed, write_json, write_skill
from skillz_experiments._cases import CodedError
from skillz_experiments._cli import main
from skillz_experiments._intake import intake_contract
from skillz_experiments._records import read, write
from skillz_experiments.harness import BUILTIN_ADAPTERS, Configuration, run_with
from skillz_experiments.harness._roles import ADAPTERS, adapter_class
from skillz_experiments.run import Stop, export, run
from skillz_experiments.run._open import freeze_compatibility
from test_run import Recorder

MODEL = "local-test"
Maker = Callable[..., Path]
Drafter = Callable[..., list[str]]
Approver = Callable[..., tuple[str, int]]


def _error(capsys: pytest.CaptureFixture[str]) -> dict[str, str]:
    return cast(dict[str, str], json.loads(capsys.readouterr().err))


def _refuse(*args: object, **kwargs: object) -> NoReturn:
    raise AssertionError(f"the stop comes before any harness work: {args!r} {kwargs!r}")


@pytest.fixture(autouse=True)
def no_harness_work(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail a test that starts a host check, or that creates the adapters that make model calls."""
    monkeypatch.setattr(Configuration, "create", _refuse)
    for name in BUILTIN_ADAPTERS:
        monkeypatch.setattr(adapter_class(name), "host_checks", _refuse)


def _prepared(target: Path, out: Path, write_draft: Drafter, approvals: Approver, adapter: str) -> dict[str, object]:
    """Give both approvals with one recorded option, then stop at `live-required`. Return the run record."""
    _ = write_draft(out)
    case_hash, calls = approvals(target, out)
    with pytest.raises(Stop) as stopped:
        _ = run(target, out, MODEL, adapter=adapter, effort="high", approve_cases=case_hash, approve_budget=calls)
    assert stopped.value.code == "live-required"
    return read(out / "run.json")


@pytest.mark.ac("autoimprove-harness-neutral:AC-9")
@pytest.mark.parametrize("command, choices", [
    (["run", "--model", MODEL, "--live"], ADAPTERS),
    (["run", "--model", MODEL, "--live", "--effort", "high"], ADAPTERS),
    (["doctor"], BUILTIN_ADAPTERS),
    (["self-test", "--preflight-only", "--model", MODEL], BUILTIN_ADAPTERS),
    (["need", "--model", MODEL, "--live"], ADAPTERS)])
def test_a_command_without_a_harness_stops_and_lists_the_supported_harnesses(
        tmp_path: Path, make_target: Maker, capsys: pytest.CaptureFixture[str], command: list[str],
        choices: tuple[str, ...]) -> None:
    out = tmp_path / "run"
    paths = ["--target", str(make_target(tmp_path)), "--out", str(out)] if command[0] in ("run", "need") else []
    assert main([*command, *paths]) == 1
    error = _error(capsys)
    assert error["code"] == "harness-required" and error["error"].endswith(run_with(choices))
    assert not out.exists()


@pytest.mark.ac("autoimprove-harness-neutral:AC-9")
def test_need_with_a_factory_and_no_harness_stops_before_the_run_directory(tmp_path: Path) -> None:
    out = tmp_path / "run"
    with pytest.raises(CodedError) as caught:
        _ = run.need(write_skill(tmp_path), out, MODEL, factory=_refuse)
    assert caught.value.code == "harness-required" and not out.exists()


@pytest.mark.ac("autoimprove-harness-neutral:AC-9")
def test_need_with_a_configuration_and_no_harness_records_its_task_adapter(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    codex = tmp_path / "bin/codex"
    codex.parent.mkdir()
    _ = codex.write_text("#!/bin/sh\nexit 1\n")
    codex.chmod(0o755)
    monkeypatch.setenv("PATH", f"{codex.parent}:{os.environ['PATH']}")
    target, out, config = write_skill(tmp_path), tmp_path / "run", tmp_path / "harness.json"
    write_json(config, {"schema_version": 1, "adapter": "codex", "model": "configured-model"})
    configuration, fake = Configuration.load(config, MODEL), FakeNeed()
    with pytest.raises(Stop) as stopped:
        _ = run.need(target, out, MODEL, configuration=configuration, factory=fake.open)

    result = run.need(target, out, MODEL, configuration=configuration, factory=fake.open, live=True,
                      approve_cases=cast(str, stopped.value.data["suite_hash"]),
                      approve_budget=cast(dict[str, int], stopped.value.data["estimate"])["calls"])

    assert cast(dict[str, object], result["record"])["harness"] == "codex"


@pytest.mark.ac("autoimprove-harness-neutral:AC-9")
def test_preflight_refuses_both_a_named_harness_and_a_role_file(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    config = tmp_path / "harness.json"
    assert main(["self-test", "--preflight-only", "--model", MODEL, "--harness", "claude", "--harness-config", str(config)]) == 1
    error = _error(capsys)
    assert error["code"] == "usage" and "--harness-config cannot combine with --harness" in error["error"]


@pytest.mark.ac("autoimprove-harness-neutral:AC-9")
@pytest.mark.parametrize("roles, unnamed", [
    ({}, "task, reflection, judge"), ({"task": {"adapter": "claude"}}, "reflection, judge")])
def test_a_role_file_that_names_no_adapter_stops_and_names_each_role(
        tmp_path: Path, make_target: Maker, capsys: pytest.CaptureFixture[str], roles: dict[str, object],
        unnamed: str) -> None:
    config, out = tmp_path / "harness.json", tmp_path / "run"
    _ = config.write_text(json.dumps({"schema_version": 1, "roles": roles}))
    target = str(make_target(tmp_path))
    assert main(["run", "--target", target, "--out", str(out), "--model", MODEL, "--live", "--harness-config", str(config)]) == 1
    error = _error(capsys)
    assert error["code"] == "harness-required" and f"for role {unnamed}," in error["error"]
    assert " or ".join(ADAPTERS) in error["error"] and not out.exists()
    assert main(["plan", "--target", target, "--harness-config", str(config)]) == 1
    findings = cast(list[dict[str, str]], json.loads(capsys.readouterr().out)["findings"])
    assert "harness-required" in {item["code"] for item in findings}


@pytest.mark.ac("autoimprove-harness-neutral:AC-9")
def test_a_resume_without_a_harness_stops_and_keeps_the_record(
        tmp_path: Path, make_target: Maker, write_draft: Drafter, approvals: Approver) -> None:
    target, out = make_target(tmp_path), tmp_path / "run"
    _ = _prepared(target, out, write_draft, approvals, "claude")
    before = (out / "run.json").read_bytes()
    with pytest.raises(CodedError) as caught:
        _ = run(target, out, MODEL, live=True, factory=_refuse)
    assert caught.value.code == "harness-required" and (out / "run.json").read_bytes() == before


@pytest.mark.ac("autoimprove-harness-neutral:AC-9")
@pytest.mark.parametrize("options", [[], ["--effort", "high"]], ids=["no-options", "effort"])
def test_a_finished_run_shows_its_report_without_a_harness(
        tmp_path: Path, make_target: Maker, approved_run: Callable[..., dict[str, object]],
        capsys: pytest.CaptureFixture[str], options: list[str]) -> None:
    target, out = make_target(tmp_path), tmp_path / "run"
    result = approved_run(target, out, factory=Recorder().factory)
    _ = capsys.readouterr()
    assert main(["run", "--target", str(target), "--out", str(out), "--model", MODEL, *options]) == 0
    assert json.loads(capsys.readouterr().out) == json.loads(json.dumps(result))


@pytest.mark.ac("autoimprove-harness-neutral:AC-11")
@pytest.mark.parametrize("adapter", BUILTIN_ADAPTERS)
def test_the_record_and_the_fingerprint_hold_the_options_under_a_neutral_key(
        tmp_path: Path, make_target: Maker, write_draft: Drafter, approvals: Approver, adapter: str) -> None:
    target = make_target(tmp_path)
    record = _prepared(target, tmp_path / "run", write_draft, approvals, adapter)
    freeze_compatibility(record, [], intake_contract(target), None)
    fields = cast(dict[str, dict[str, object]], record["compatibility"])["fields"]
    for holder in (record, fields):
        assert holder["harness_options"] == {"effort": "high"}
        assert [key for key in holder if any(name in key for name in BUILTIN_ADAPTERS)] == []


@pytest.mark.ac("autoimprove-harness-neutral:AC-11")
def test_a_record_with_the_old_option_key_is_refused_and_not_translated(
        tmp_path: Path, make_target: Maker, write_draft: Drafter, approvals: Approver,
        capsys: pytest.CaptureFixture[str]) -> None:
    """Rebuild a schema 6 record: the version before the neutral key, with the options under `claude_options`."""
    target, out = make_target(tmp_path), tmp_path / "run"
    record = _prepared(target, out, write_draft, approvals, "claude")
    options = record.pop("harness_options", None) or record["claude_options"]
    write(out / "run.json", record | {"schema_version": 6, "claude_options": options})
    before = (out / "run.json").read_bytes()
    with pytest.raises(CodedError) as resumed:
        _ = run(target, out, MODEL, adapter="claude", live=True, factory=_refuse)
    with pytest.raises(CodedError) as exported:
        _ = export(out, tmp_path / "export")
    assert resumed.value.code == exported.value.code == "run-schema-old"
    config = tmp_path / "harness.json"
    write(config, {"schema_version": 1})
    _ = capsys.readouterr()
    assert main(["run", "--target", str(target), "--out", str(out), "--model", MODEL,
                 "--live", "--harness-config", str(config)]) == 1
    assert _error(capsys)["code"] == "run-schema-old"
    assert (out / "run.json").read_bytes() == before and not (tmp_path / "export").exists()
