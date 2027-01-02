"""A reviewed run must use the roles and options the author saw."""
from __future__ import annotations

import sys
from dataclasses import replace
from pathlib import Path
from typing import Never

import pytest

from skillz_experiments._cli import main
from skillz_experiments._cases import CodedError, loads_untrusted, mapping
from skillz_experiments._intake import DRAFT_NAME
from skillz_experiments._records import read, write
from skillz_experiments.harness import ClaudeOptions, Configuration
from skillz_experiments.run import Stop, run
from test_reviewed_plan import Capture, offline_hosts, plan_multi_pass, review_settings, review_suite


@pytest.mark.ac("gh-920:AC-1")
@pytest.mark.ac("gh-920:AC-2")
def test_role_file_review_preserves_approvals_and_catches_in_place_changes(tmp_path: Path, capsys: Capture) -> None:
    target, out = review_suite(tmp_path)
    flags = review_settings(tmp_path)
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
@pytest.mark.parametrize("split", [False, True])
def test_supplied_builtins_review_the_effective_roles(
        tmp_path: Path, capsys: Capture, monkeypatch: pytest.MonkeyPatch, split: bool) -> None:
    target, out = review_suite(tmp_path)
    offline_hosts(tmp_path, monkeypatch)
    flags = ["--model", "m", "--harness", "claude"]
    options = ClaudeOptions(effort="medium") if split else None
    if split:
        flags.extend(["--judge-model", "judge", "--effort", "medium"])
    preview = mapping(plan_multi_pass(target, out / DRAFT_NAME, capsys, *flags)["preview"])
    same = Configuration.split("claude", "m", "judge", options) if split else Configuration.single("claude", "m")
    changed = [Configuration.single("claude", "other"), Configuration.split("claude", "m", "different", options),
               Configuration.split("claude", "m", "judge" if split else None, ClaudeOptions(effort="low")),
               Configuration(same.roles)]
    for supplied in [same, *changed]:
        with pytest.raises(CodedError) as stopped:
            _ = run(target, out, "m", adapter="claude", configuration=supplied, review=str(preview["review_hash"]))
        assert stopped.value.code == ("cases-unapproved" if supplied is same else "review-changed")
        assert not (out / "run.json").exists()


@pytest.mark.ac("gh-920:AC-2")
@pytest.mark.parametrize("change", ["replace", "mutate", "measurement"])
def test_stale_measurement_cannot_approve_different_roles(
        tmp_path: Path, capsys: Capture, monkeypatch: pytest.MonkeyPatch, change: str) -> None:
    target, out = review_suite(tmp_path)
    offline_hosts(tmp_path, monkeypatch)
    preview = mapping(plan_multi_pass(target, out / DRAFT_NAME, capsys, "--model", "m", "--harness", "claude")["preview"])
    supplied = Configuration.single("claude", "m")
    if change == "replace":
        supplied = replace(supplied, roles=Configuration.split("claude", "m", "different").roles)
    elif change == "mutate":
        supplied.roles["judge"] = replace(supplied.roles["judge"], options=ClaudeOptions(effort="low"))
    else:
        supplied = replace(Configuration.split("claude", "m", "different"), measurement=supplied.measurement)
    with pytest.raises(CodedError) as stopped:
        _ = run(target, out, "m", adapter="claude", configuration=supplied, review=str(preview["review_hash"]))
    assert stopped.value.code == "review-changed"
    assert not (out / "run.json").exists()


@pytest.mark.ac("gh-920:AC-2")
@pytest.mark.parametrize("factory_preparation", [False, True])
@pytest.mark.parametrize("change", ["same", "judge", "effort", "stale"])
def test_first_resume_checks_the_prepared_builtin_before_creating_a_provider(
        tmp_path: Path, capsys: Capture, monkeypatch: pytest.MonkeyPatch, factory_preparation: bool, change: str) -> None:
    def offline_factory(*_args: object) -> Never:
        raise CodedError("provider-reached", "stop before creating any transport")

    target, out = review_suite(tmp_path)
    factory = offline_factory if factory_preparation else None
    if factory_preparation:
        (tmp_path / "python3").symlink_to(sys.executable)
        monkeypatch.setenv("PATH", str(tmp_path))  # The grader is available but no host is installed.
    else:
        offline_hosts(tmp_path, monkeypatch)
    preview = mapping(plan_multi_pass(target, out / DRAFT_NAME, capsys, "--model", "m", "--harness", "claude")["preview"])
    review = str(preview["review_hash"])
    with pytest.raises(Stop) as approval:
        _ = run(target, out, "m", adapter="claude", review=review, factory=factory)
    assert approval.value.code == "cases-unapproved"
    details = approval.value.data
    with pytest.raises(Stop) as prepared:
        _ = run(target, out, "m", adapter="claude", review=review, live=False, factory=factory,
                approve_cases=str(details["case_hash"]), approve_budget=int(str(mapping(details["estimate"])["calls"])))
    assert prepared.value.code == "live-required"

    if factory_preparation:
        offline_hosts(tmp_path, monkeypatch)
    judge = "different" if change in ("judge", "stale") else "m"
    options = ClaudeOptions(effort="low") if change == "effort" else None
    supplied = Configuration.split("claude", "m", judge, options)
    if change == "stale":
        supplied = replace(Configuration.single("claude", "m"), roles=supplied.roles)
    with pytest.raises(CodedError) as resumed:
        _ = run(target, out, "m", adapter="claude", review=review, live=True, factory=offline_factory,
                configuration=supplied)
    assert resumed.value.code == ("provider-reached" if change == "same" else "harness-changed")
    assert read(out / "run.json")["calls"] == 0
