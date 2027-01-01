from __future__ import annotations

import json
import shlex
import sys
import time
import shutil
import subprocess
from pathlib import Path
from collections.abc import Callable
from typing import TYPE_CHECKING, NoReturn, cast

import pytest

from skillz_experiments._candidate import Candidate
from skillz_experiments._cases import CodedError
from skillz_experiments._cli import main
from skillz_experiments._contract import load_contract, parse
from skillz_experiments.harness import Configuration
from skillz_experiments.harness._command import Command
from skillz_experiments.harness._roles import adapter_class, runs_claude_preflight
from claude_run import run
from skillz_experiments.run._stop import Stop
from skillz_experiments._records import read
from skillz_experiments._budget import Budget, BudgetExhausted
from fake_provider import search_approval

if TYPE_CHECKING:
    from .conftest import JudgedRun


def test_unsandboxed_wrapper_runs_probe_and_never_infers(tmp_path: Path) -> None:
    log = tmp_path / "operations"
    wrapper = tmp_path / "wrapper.py"
    _ = wrapper.write_text(f"""import json,subprocess,sys
from pathlib import Path
request=json.load(sys.stdin)
with Path({str(log)!r}).open('a') as f: f.write(request['operation']+'\\n')
result=subprocess.run(request['argv'],cwd=request['workspace'],capture_output=True,text=True)
print(json.dumps(dict(schema_version=1,operation=request['operation'],
returncode=result.returncode,stdout=result.stdout,stderr=result.stderr)))
""")
    config = tmp_path / "harness.json"
    _ = config.write_text(json.dumps({
        "schema_version": 1, "adapter": "command", "identity": "unsafe-fixture",
        "command": [sys.executable, str(wrapper)],
    }))
    status = main(["self-test", "--model", "offline", "--preflight-only", "--harness-config", str(config)])
    assert status != 0
    assert log.read_text().splitlines() == ["sandbox"]


ROOT = Path(__file__).resolve().parents[4]


def configured(tmp_path: Path, mode: str = "normal") -> tuple[Path, Path, Path]:
    wrapper = tmp_path / "wrapper.py"
    _ = shutil.copyfile(Path(__file__).parent / "fixtures/command_wrapper.py", wrapper)
    settings = tmp_path / "settings.json"
    log = tmp_path / "requests.jsonl"
    _ = settings.write_text(json.dumps({"mode": mode, "log": str(log)}))
    config = tmp_path / "harness.json"
    _ = config.write_text(json.dumps({
        "schema_version": 1, "adapter": "command", "identity": "protocol-fixture",
        "command": [sys.executable, str(wrapper), str(settings)],
    }))
    return config, settings, log


def requests(log: Path) -> list[dict[str, object]]:
    return [cast(dict[str, object], json.loads(line)) for line in log.read_text().splitlines()]


@pytest.mark.parametrize("mode", ["no-discovery", "bad-version"])
def test_protocol_preflight_fails_before_inference(tmp_path: Path, mode: str) -> None:
    config, _, log = configured(tmp_path, mode)
    assert main(["self-test", "--model", "offline", "--preflight-only", "--harness-config", str(config)]) != 0
    assert "infer" not in [item["operation"] for item in requests(log)]


@pytest.mark.parametrize("mode", ["fail", "wrong-schema"])
def test_failed_inference_is_charged_and_recorded(tmp_path: Path, mode: str, make_target: Callable[..., Path], approved_run: Callable[..., dict[str, object]]) -> None:
    config, _, log = configured(tmp_path, mode)
    target, out = make_target(tmp_path), tmp_path / "run"
    with pytest.raises((ValueError, RuntimeError)):
        _ = approved_run(target, out, configuration=Configuration.load(config, "offline"), model="offline")
    record = read(out / "run.json")
    inferred = sum(item["operation"] == "infer" for item in requests(log))
    assert inferred >= 1 and record["calls"] == inferred
    assert record["phase"] == "prepared" and "failure" in record


@pytest.mark.parametrize("change", ["task", "reflection", "judge", "script", "settings"])
def test_resume_rejects_each_frozen_role_or_command_file(tmp_path: Path, change: str, make_target: Callable[..., Path], approved_run: Callable[..., dict[str, object]]) -> None:
    config, settings, log = configured(tmp_path, "fail")
    target, out = make_target(tmp_path), tmp_path / "run"
    with pytest.raises((ValueError, RuntimeError)):
        _ = approved_run(target, out, configuration=Configuration.load(config, "offline"), model="offline")
    before = log.read_text()
    if change == "script":
        with (tmp_path / "wrapper.py").open("a") as script:
            _ = script.write("\n# changed\n")
    elif change == "settings":
        with settings.open("a") as stream:
            _ = stream.write("\n")
    else:
        document = read(config)
        document["roles"] = {change: {"model": "different"}}
        _ = config.write_text(json.dumps(document))
    with pytest.raises(ValueError, match="harness .* differs"):
        _ = run(target, out, "offline", live=True, configuration=Configuration.load(config, "offline"))
    assert log.read_text() == before


@pytest.mark.parametrize("mode", ["timeout", "slow-start"])
def test_timeout_claims_shared_budget_and_stops_process(tmp_path: Path, mode: str, monkeypatch: pytest.MonkeyPatch) -> None:
    config, _, log = configured(tmp_path, mode)
    budget = Budget(20, 0.5)
    adapter = Configuration.load(config, "offline").create("offline", budget, lambda: None)
    claim = budget.claim

    def start_window_then_claim(*, holdout: bool = False, role: str = "task") -> None:
        budget.started = time.monotonic()  # the deadline window opens at the claim, so host load before it cannot spend it
        claim(holdout=holdout, role=role)

    monkeypatch.setattr(budget, "claim", start_window_then_claim)
    try:
        with pytest.raises(BudgetExhausted, match="deadline"):
            _ = adapter.invoke("reflection", schema={"type": "object", "properties": {"x": {"type": "string"}},
                                                    "required": ["x"], "additionalProperties": False})
        assert budget.calls == 1
        # The deadline can stop a child before its first log write on a loaded host.
        operations = [item["operation"] for item in requests(log)] if log.exists() else []
        assert operations in ([], ["infer"])
    finally:
        adapter.close()


def test_command_preflight_says_the_probe_covers_only_the_sandbox_operation(tmp_path: Path) -> None:
    config, _, log = configured(tmp_path)
    adapter = Configuration.load(config, "offline").create("offline", Budget(20, 60), lambda: None)
    try:
        evidence = adapter.preflight()
    finally:
        adapter.close()
    roles = cast(dict[str, dict[str, object]], evidence["roles"])
    assert roles and all(role["isolation"] == "passed" and role["isolation_scope"] == "sandbox operation"
                         for role in roles.values())
    assert evidence["live_calls"] == 0 and "infer" not in [item["operation"] for item in requests(log)]


def test_executable_alias_keeps_invoked_name(tmp_path: Path) -> None:
    executable = tmp_path / "multicall"
    _ = executable.write_text("#!/usr/bin/python3\nimport sys\nfrom pathlib import Path\nprint(Path(sys.argv[0]).name)\n")
    executable.chmod(0o700)
    alias = tmp_path / "selected-harness"
    alias.symlink_to(executable)
    config = tmp_path / "config.json"
    _ = config.write_text(json.dumps({"schema_version": 1, "adapter": "command",
                                     "identity": "alias-test", "command": [str(alias)]}))
    role = Configuration.load(config, "offline").roles["task"]
    result = subprocess.run(role.command, cwd=tmp_path, capture_output=True, text=True, check=True)
    assert result.stdout.strip() == "selected-harness"


def test_writable_candidate_probe_stops_before_inference(tmp_path: Path) -> None:
    config, _, log = configured(tmp_path, "writable-candidate")
    assert main(["self-test", "--model", "offline", "--preflight-only", "--harness-config", str(config)]) != 0
    assert [item["operation"] for item in requests(log)] == ["sandbox"]


@pytest.mark.parametrize("mode", ["normal", "no-trace"])
def test_selected_judge_model_reaches_the_judge_calls_of_an_intake_run(tmp_path: Path, mode: str, make_target: Callable[..., Path], approved_run: Callable[..., dict[str, object]]) -> None:
    config, _, log = configured(tmp_path, mode)
    document = read(config)
    document["roles"] = {"judge": {"model": "judge-model"}}
    _ = config.write_text(json.dumps(document))
    target, out = make_target(tmp_path), tmp_path / "run"
    _ = (target / "evals/autoimprove.json").unlink()
    configuration = Configuration.load(config, "task-model")
    if mode == "no-trace":
        with pytest.raises(Stop) as unscorable:
            _ = approved_run(target, out, model="task-model", configuration=configuration)
        assert unscorable.value.code == "cases-unscorable"
    else:
        assert approved_run(target, out, model="task-model", configuration=configuration)["phase"] == "complete"
    record = read(out / "run.json")
    assert record["judge_model"] == "judge-model"
    inferred = {str(item["model"]) for item in requests(log) if item["operation"] == "infer"}
    assert "task-model" in inferred and ("judge-model" in inferred) == (mode == "normal")


def models_by_schema(log: Path) -> dict[str, set[str]]:
    """Group the models of the `infer` requests by the role that makes them.

    A reply with `criteria` is a judge call, a reply with `result_json` or `matches` is a task call,
    and any other reply schema is a reflection call.
    """
    groups: dict[str, set[str]] = {"judge": set(), "task": set(), "reflection": set()}
    for item in requests(log):
        if item["operation"] == "infer":
            required = cast(list[str], cast(dict[str, object], item["response_schema"])["required"])
            role = ("judge" if "criteria" in required else
                    "task" if {"result_json", "matches"} & set(required) else "reflection")
            groups[role].add(str(item["model"]))
    return groups


@pytest.mark.parametrize(("flag", "judge"), [("judge-model", "judge-model"), (None, "task-model"), ("task-model", "task-model")])
def test_judge_model_routes_the_judge_calls_and_only_those(judged: JudgedRun, flag: str | None, judge: str) -> None:
    result = judged.start(judge_model=flag)
    record = read(judged.out / "run.json")
    roles = cast(dict[str, dict[str, str]], record["harness"])
    assert result["search"] == "not-run"
    assert models_by_schema(judged.log) == {"judge": {judge}, "task": {"task-model"}, "reflection": set()}
    assert {name: role["model"] for name, role in roles.items()} == {
        "task": "task-model", "reflection": "task-model", "judge": judge}
    assert (record["judge_model"], record["judge_model_flag"]) == (judge, flag)


def test_reflection_calls_stay_on_the_task_model(judged: JudgedRun) -> None:
    _ = judged.settings.write_text(json.dumps({"mode": "low-score", "log": str(judged.log)}))
    assert judged.start(judge_model="judge-model")["search"] == "not-run"
    result = run(judged.target, judged.out, "task-model", live=True, search=True,
                 approve_budget=search_approval(judged.target, judged.out, "task-model"))
    assert result["phase"] == "complete"
    assert models_by_schema(judged.log) == {
        "judge": {"judge-model"}, "task": {"task-model"}, "reflection": {"task-model"}}


def test_judge_model_leaves_the_harness_identity_alone_when_it_equals_the_task_model() -> None:
    single = Configuration.single("codex", "task-model")
    assert Configuration.split("codex", "task-model", None).identity() == single.identity()
    assert Configuration.split("codex", "task-model", "task-model").identity() == single.identity()
    split = Configuration.split("codex", "task-model", "judge-model")
    assert {name: role.model for name, role in split.roles.items()} == {
        "task": "task-model", "reflection": "task-model", "judge": "judge-model"}
    assert {role.adapter for role in split.roles.values()} == {"codex"}
    assert "simulator" not in split.roles


@pytest.mark.parametrize(("first", "resume", "differs"), [
    ("judge-model", "other-model", True), ("judge-model", "task-model", True), (None, "judge-model", True),
    ("judge-model", None, False), ("judge-model", "judge-model", False), (None, "task-model", False)])
def test_resume_judge_model_must_match_the_first_run(
        judged: JudgedRun, first: str | None, resume: str | None, differs: bool) -> None:
    with pytest.raises(CodedError) as stopped:
        _ = judged.start(live=False, judge_model=first)
    assert stopped.value.code == "live-required"
    if differs:
        with pytest.raises(CodedError, match="--judge-model") as refused:
            _ = judged.start(judge_model=resume)
        assert refused.value.code == "run-config-differs" and not judged.log.exists()
        return
    assert judged.start(judge_model=resume)["search"] == "not-run"
    kept = first or "task-model"
    assert models_by_schema(judged.log) == {"judge": {kept}, "task": {"task-model"}, "reflection": set()}
    assert read(judged.out / "run.json")["judge_model"] == kept


def test_judge_model_flag_reaches_run_through_the_command_line(
        judged: JudgedRun, capsys: pytest.CaptureFixture[str]) -> None:
    base = ["run", "--target", str(judged.target), "--out", str(judged.out), "--model", "task-model", "--edit", "prose",
            "--harness", "claude", "--approve-cases", judged.case_hash, "--approve-budget", str(judged.calls)]
    assert main([*base, "--judge-model", "judge-model"]) == 1
    assert json.loads(capsys.readouterr().err)["code"] == "live-required"
    assert main([*base, "--judge-model", "other-model", "--live"]) == 1
    error = cast(dict[str, str], json.loads(capsys.readouterr().err))
    assert error["code"] == "run-config-differs" and "--judge-model" in error["error"]
    assert main([*base, "--live"]) == 0
    assert read(judged.out / "run.json")["judge_model"] == "judge-model"


def _no_provider(_model: str, _budget: Budget, _checkpoint: Callable[[], None]) -> NoReturn:
    raise AssertionError("the refusal comes before any provider is built")


@pytest.mark.parametrize("supplied", ["configuration", "factory"])
def test_judge_model_is_refused_with_a_supplied_configuration_or_factory(
        tmp_path: Path, supplied: str, make_target: Callable[..., Path]) -> None:
    config, _, _ = configured(tmp_path)
    with pytest.raises(ValueError, match="--judge-model applies only"):
        _ = run(make_target(tmp_path), tmp_path / "run", "m", judge_model="j",
                configuration=Configuration.load(config, "m") if supplied == "configuration" else None,
                factory=_no_provider if supplied == "factory" else None)


@pytest.mark.parametrize("inside", ["configuration", "script"])
def test_harness_configuration_cannot_enter_candidate_snapshot(tmp_path: Path, inside: str, make_target: Callable[..., Path], approved_run: Callable[..., dict[str, object]]) -> None:
    config, _, log = configured(tmp_path)
    target = tmp_path / "candidate"
    _ = shutil.copytree(make_target(tmp_path / "source"), target)
    if inside == "configuration":
        config = Path(shutil.copyfile(config, target / "harness.json"))
    else:
        script = target / "wrapper.py"
        _ = shutil.copyfile(tmp_path / "wrapper.py", script)
        document = read(config)
        command = cast(list[str], document["command"])
        command[1] = str(script)
        _ = config.write_text(json.dumps(document))
    out = tmp_path / "run"
    with pytest.raises(ValueError, match="outside the candidate"):
        _ = approved_run(target, out, model="offline", configuration=Configuration.load(config, "offline"))
    assert not log.exists()


def test_complete_mixed_roles_parse_without_invoking_codex(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config, _, log = configured(tmp_path)
    command_role = {key: value for key, value in read(config).items() if key != "schema_version"}
    codex = tmp_path / "codex"
    codex_log = tmp_path / "codex.log"
    _ = codex.write_text(f"#!/bin/sh\nprintf 'called\\n' >> {shlex.quote(str(codex_log))}\nexit 99\n")
    codex.chmod(0o700)
    monkeypatch.setenv("PATH", str(tmp_path))
    _ = config.write_text(json.dumps({"schema_version": 1, "roles": {
        "task": {"adapter": "codex", "model": "task-model"},
        "reflection": command_role | {"model": "reflection-model"},
        "judge": {"adapter": "codex", "model": "judge-model"},
    }}))
    configuration = Configuration.load(config, "default")
    assert [role.adapter for role in configuration.roles.values()] == ["codex", "command", "codex"]
    assert [role.model for role in configuration.roles.values()] == ["task-model", "reflection-model", "judge-model"]
    assert not log.exists()
    assert not codex_log.exists()


@pytest.mark.parametrize("mode", ["empty-result", "whitespace-result", "invalid-result"])
def test_invalid_inspection_text_scores_zero_without_aborting(tmp_path: Path, mode: str, make_target: Callable[..., Path], approved_run: Callable[..., dict[str, object]]) -> None:
    config, _, _ = configured(tmp_path, mode)
    out = tmp_path / "run"
    result = approved_run(make_target(tmp_path), out, model="offline",
                          configuration=Configuration.load(config, "offline"))
    assert result["phase"] == "complete"
    outcomes = [item for item in cast(list[dict[str, object]], read(out / "run.json")["outcomes"]) if "score" in item]
    assert outcomes and all(item["score"] == 0 and item["loaded"] for item in outcomes)


def echo_candidate(tmp_path: Path) -> Candidate:
    target = tmp_path / "echo-skill"
    _ = shutil.copytree(ROOT / "packages/skillz/tests/skillz_experiments/fixtures/echo-skill", target)
    _ = (target / "SKILL.md.fixture").rename(target / "SKILL.md")
    return Candidate.capture(target, ["SKILL.md"], load_contract(target))


def test_contract_skill_name_reaches_discover_and_infer(tmp_path: Path) -> None:
    config, _, log = configured(tmp_path)
    adapter = Configuration.load(config, "offline").create("offline", Budget(10, 60, 0), lambda: None)
    candidate = echo_candidate(tmp_path)
    try:
        assert adapter.transports["task"].check_candidate(candidate).passed
        result = adapter.transports["task"].invoke("Echo hello", candidate)
    finally:
        adapter.close()
    sent = {item["operation"]: item for item in requests(log)}
    assert sent["discover"]["skill_name"] == "echo-skill"
    assert str(sent["discover"]["skill_path"]).endswith(".agents/skills/echo-skill")
    assert sent["infer"]["skill_name"] == "echo-skill"
    assert str(sent["infer"]["skill_path"]).endswith(".agents/skills/echo-skill")
    assert cast(dict[str, object], result["answer"])["load_marker"] == candidate.identity


def test_nested_helper_fixture_runs_through_command_adapter(tmp_path: Path) -> None:
    config, _, _ = configured(tmp_path)
    contract = parse({"schema_version": 1, "status": "approved", "skill": "echo-skill",
                      "invocation": "$echo-skill run", "kinds": {"echo": {"grader": "exact-json"}},
                      "helper": {"path": "scripts/echo.py", "input": "fixtures/nested/input.md",
                                 "fixtures": [{"input": "hi", "returncode": 0, "output": {"ok": True}}]}}, "skill")
    files = {"SKILL.md": "---\nname: echo-skill\ndescription: echo\n---\n",
             "scripts/echo.py": "import json\nprint(json.dumps({'ok': True}))\n"}
    candidate = Candidate(files, ("SKILL.md", "scripts/echo.py"), contract)
    adapter = Configuration.load(config, "offline").create("offline", Budget(10, 60, 0), lambda: None)
    try:
        assert adapter.transports["task"].check_candidate(candidate).passed
    finally:
        adapter.close()


@pytest.mark.parametrize("name", ["config", "gemini", ""])
def test_an_unknown_adapter_name_raises_instead_of_becoming_a_command(name: str) -> None:
    with pytest.raises(ValueError, match="unknown adapter"):
        _ = adapter_class(name)
    with pytest.raises(ValueError, match="unknown adapter"):
        _ = runs_claude_preflight(name)
    assert adapter_class("command") is Command
