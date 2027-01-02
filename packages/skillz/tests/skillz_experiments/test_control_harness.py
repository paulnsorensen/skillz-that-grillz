"""`Harness.control` on a fake Claude and a fake Codex: isolation, the contamination scan, and the capability stop."""
from __future__ import annotations

import json
import os
import sys
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from typing import cast

import pytest

from in_process_claude import in_process_claude
from skillz_experiments._budget import Budget
from skillz_experiments._candidate import Candidate
from skillz_experiments._cases import Case, CodedError
from skillz_experiments._contract import Contract, Grader, Surface
from skillz_experiments.evaluation import CheckMemo
from skillz_experiments.harness import Configuration, Harness, _codex
from skillz_experiments.harness._claude import ClaudeCode, _transport
from skillz_experiments.harness._codex import Codex
from skillz_experiments.harness._control import _skill_touches  # pyright: ignore[reportPrivateUsage]
from skillz_experiments.harness._discovery import valid_listing

pytestmark = pytest.mark.usefixtures("host_login", "claude_in_process")

RULES = Contract("skillz", "/skillz", {"inspection": Grader("exact-json")})
CASE = Case(identifier="c1", family="look", split="train", request="Return {}.", files={"fixture.md": "data"},
            expected={}, provenance="test", provider_approved=True)
SEED = Candidate({"SKILL.md": "---\nname: skillz\ndescription: probe\n---\nbody\n"}, ("SKILL.md",), contract=RULES)


@contextmanager
def claude_session(tmp_path: Path, mode: str, surface: Surface | None = None) -> Generator[tuple[Harness, Path]]:
    executable = in_process_claude(tmp_path, mode)
    config = tmp_path / "harness.json"
    _ = config.write_text(json.dumps({"schema_version": 1, "adapter": "claude", "command": [str(executable)]}))
    session = Configuration.load(config, "claude-test-model").create("claude-test-model", Budget(10, 120, 0), lambda: None,
                                                                     None, surface, SEED.files)
    try:
        yield session, executable
    finally:
        session.close()


def model_calls(executable: Path) -> list[dict[str, object]]:
    lines = executable.with_name("claude.log").read_text().splitlines()
    rows = [cast(dict[str, object], json.loads(line)) for line in lines]
    return [row for row in rows if "--model" in cast(list[str], row["argv"])]


def control(session: Harness) -> dict[str, object]:
    return session.control(CASE, contract=RULES, checks=CheckMemo())


def schema_of(command: list[str]) -> dict[str, object]:
    if "--json-schema" not in command:
        return {}
    return cast(dict[str, object], json.loads(command[command.index("--json-schema") + 1]))


@pytest.mark.ac("gh-933:AC-6")
def test_the_control_call_gets_the_files_tools_sandbox_and_grader_of_the_skill_call(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    contract = Contract("skillz", "/skillz", {"task": Grader("judge", rubric="Grade the named week.")},
                        surface=Surface(tools=("WebFetch",)))
    criterion = {"id": "c-week", "text": "THE answer SHALL name the week"}
    case = replace(CASE, kind="task", expected={"expected_output": "A report.", "criteria": [criterion]})
    seed = Candidate(SEED.files, ("SKILL.md",), contract=contract)
    seen: list[tuple[list[str], dict[str, str], str]] = []
    real = _transport.model_call  # pyright: ignore[reportPrivateLocalImportUsage]

    def recording(*args: object, **kwargs: object) -> object:
        command, workspace = cast(list[str], args[1]), cast(Path, kwargs["cwd"])
        if "result_json" in cast(dict[str, object], schema_of(command).get("properties", {})):
            files = {path.relative_to(workspace).as_posix(): path.read_text() for path in workspace.rglob("*")
                     if path.is_file() and not path.relative_to(workspace).parts[0].startswith(".")}
            settings = Path(command[command.index("--settings") + 1]).read_text()
            seen.append((command, files, settings.replace(str(workspace.resolve().parent), "<run>")
                         .replace(str(workspace.parent), "<run>")))
        return real(*args, **kwargs)  # pyright: ignore[reportArgumentType]

    monkeypatch.setattr(_transport, "model_call", recording)
    with claude_session(tmp_path, "ok", contract.surface) as (session, executable):
        _ = session.evaluate(seed, case, checks=CheckMemo())
        _ = session.control(case, contract=contract, checks=CheckMemo())
    (skill_command, skill_files, skill_settings), (command, files, settings) = seen
    assert files == skill_files and files["fixture.md"] == "data"
    assert settings == skill_settings
    for flag in ("--tools", "--setting-sources", "--model"):
        assert command[command.index(flag) + 1] == skill_command[skill_command.index(flag) + 1]
    assert "WebFetch" in command[command.index("--tools") + 1].split(",")
    assert "--mcp-config" not in command
    calls = model_calls(executable)
    judged = [call for call in calls if "criteria" in cast(dict[str, object], schema_of(cast(list[str], call["argv"]))["properties"])]
    skill_judge, control_judge = judged
    assert schema_of(cast(list[str], skill_judge["argv"])) == schema_of(cast(list[str], control_judge["argv"]))
    for judge in judged:
        prompt = cast(str, judge["prompt"])
        assert "Grade the named week." in prompt and criterion["text"] in prompt
    skill_call, control_call = (call for call in calls if call not in judged)
    assert ".claude/skills/skillz/SKILL.md" in cast(dict[str, str], skill_call["staged"])
    assert ".claude/skills/skillz/SKILL.md" not in cast(dict[str, str], control_call["staged"])


@pytest.mark.ac("gh-933:AC-5")
def test_the_claude_control_call_stages_no_skill_companion_or_agent(tmp_path: Path) -> None:
    with claude_session(tmp_path, "control") as (session, executable):
        result = control(session)
    [call] = model_calls(executable)
    assert set(cast(dict[str, str], call["staged"])) <= {".claude/skills"}
    assert "load_marker" not in cast(list[str], call["argv"])[cast(list[str], call["argv"]).index("--json-schema") + 1]
    assert "SKILL.md" not in cast(str, call["prompt"])
    assert result["score"] == 1.0 and "status" not in result
    assert result["cost_usd"] == 0.25 and result["model"] == "claude-observed"


def test_the_skill_arm_reports_the_cost_and_model_and_keeps_its_keys(tmp_path: Path) -> None:
    with claude_session(tmp_path, "billed") as (session, _):
        result = session.evaluate(SEED, CASE, checks=CheckMemo())
    assert result["cost_usd"] == 0.25 and result["model"] == "claude-observed"
    assert result["usage"] == {"input_tokens": 35, "cached_input_tokens": 20, "cache_creation_tokens": 5, "output_tokens": 7}


def test_a_skill_call_that_did_not_load_the_skill_keeps_its_cost_and_model(tmp_path: Path) -> None:
    with claude_session(tmp_path, "billed-missing-skill") as (session, _):
        result = session.evaluate(SEED, CASE, checks=CheckMemo())
    assert result["loaded"] is False
    assert (result.get("cost_usd"), result.get("model")) == (0.25, "claude-observed")

def test_a_call_that_reports_no_cost_adds_no_key(tmp_path: Path) -> None:
    with claude_session(tmp_path, "ok") as (session, _):
        result = control(session)
    assert "cost_usd" not in result and "model" not in result


@pytest.mark.ac("gh-933:AC-7")
def test_a_claude_control_call_that_lists_a_skill_stops(tmp_path: Path) -> None:
    with claude_session(tmp_path, "foreign-skill") as (session, _):
        with pytest.raises(CodedError, match="personal-intruder") as caught:
            _ = control(session)
    assert caught.value.code == "isolation-failed"


@pytest.mark.ac("gh-933:AC-7")
def test_a_declared_companion_in_a_control_init_event_stops(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with claude_session(tmp_path, "surface-skill") as (session, _):
        task = cast(ClaudeCode, session.transports["task"])
        monkeypatch.setattr(task, "declared", replace(task.declared, skills=frozenset({"helper-skill"})))
        with pytest.raises(CodedError, match="helper-skill") as caught:
            _ = control(session)
    assert caught.value.code == "isolation-failed"


@pytest.mark.ac("gh-933:AC-8")
@pytest.mark.parametrize("mode", ["control-skill-tool", "ok"])
def test_a_claude_control_trace_that_touches_a_skill_has_no_score(tmp_path: Path, mode: str) -> None:
    # `control-skill-tool` calls the Skill tool. `ok` reads `.agents/skills/skillz/SKILL.md` with Bash.
    with claude_session(tmp_path, mode) as (session, _):
        result = control(session)
    assert result["status"] == "control-contaminated" and result["score"] is None


def item(**fields: object) -> list[dict[str, object]]:
    return [{"type": "item.completed", "item": fields}]


@pytest.mark.ac("gh-933:AC-8")
@pytest.mark.parametrize("events, touches", [
    (item(type="tool_use", tool="Skill", input={"skill": "pdf"}), 1),
    (item(type="tool_use", tool="Read", input={"file_path": "/h/.claude/skills/x/SKILL.md"}), 1),
    (item(type="command_execution", command="ls\nskills/x"), 1),
    (item(type="file_change", changes=[{"path": "skills/x/a.md"}]), 1),
    (item(type="mcp_tool_call", tool="fetch", arguments={"url": "skills/y"}), 1),
    (item(type="command_execution", command="ls", aggregated_output="skills/"), 0),
    (item(type="agent_message", text="see skills/x"), 0),
    (item(type="tool_use", tool="StructuredOutput", input={"result_json": "skills/"}), 0),
    (item(type="command_execution", command="cat my-skills/a upskills/b skills.md"), 0),
    (item(type="command_execution", command="cat fixtures.skills/input.json"), 0),
])
def test_the_scan_counts_skill_calls_and_skill_paths_in_tool_inputs(events: list[dict[str, object]], touches: int) -> None:
    assert len(_skill_touches(events)) == touches


@pytest.mark.ac("gh-933:AC-8")
@pytest.mark.parametrize("events, touches", [
    (item(type="tool_use", tool="Write", input={"file_path": "notes.md", "content": "see skills/x"}), 0),
    (item(type="tool_use", tool="Edit", input={"file_path": "a.md", "old_string": "skills/", "new_string": "skills/y"}), 0),
    (item(type="file_change", changes=[{"path": "a.md", "content": "skills/x"}]), 0),
    (item(type="command_execution", command="ls .claude/skills"), 1),
    (item(type="tool_use", tool="Bash", input={"command": "ls .agents/skills && true"}), 1),
    (item(type="tool_use", tool="Glob", input={"pattern": "*", "path": ".claude/skills"}), 1),
    (item(type="tool_use", tool="Read", input={"file_path": ".agents/skills/x/SKILL.md"}), 1),
    (item(type="command_execution", command="ls reskills/ && echo skills"), 0),
    (item(type="tool_use", tool="Grep", input={"pattern": "skills/", "path": "."}), 0),
    (item(type="tool_use", tool="Glob", input={"pattern": ".claude/skills/*"}), 1),
], ids=["written-content", "edit-strings", "change-content", "claude-dir", "agents-dir", "glob-dir", "read-file",
        "other-words", "grep-content-pattern", "glob-file-pattern"])
def test_the_scan_reads_path_and_command_inputs_only(events: list[dict[str, object]], touches: int) -> None:
    assert len(_skill_touches(events)) == touches


@pytest.mark.ac("gh-933:AC-40")
@pytest.mark.parametrize("events, touched", [
    (item(type="tool_use", tool="Skill", input={"skill": "pdf"}), {"tool": "Skill", "input": "pdf"}),
    (item(type="tool_use", tool="Read", input={"file_path": "/h/.claude/skills/x/SKILL.md"}),
     {"tool": "Read", "input": "/h/.claude/skills/x/SKILL.md"}),
    (item(type="command_execution", command="ls .claude/skills"), {"tool": "command_execution", "input": "ls .claude/skills"}),
    (item(type="command_execution", command="ls skills/ password=hunter2"),
     {"tool": "command_execution", "input": "ls skills/ [redacted]"}),
    (item(type="command_execution", command="ls skills/ " + "x" * 300), {"tool": "command_execution", "input": "ls skills/ " + "x" * 189}),
], ids=["skill-tool", "path", "command", "redacted", "bounded"])
def test_the_scan_names_the_tool_and_the_input_of_each_touch(events: list[dict[str, object]], touched: dict[str, str]) -> None:
    assert _skill_touches(events) == [touched]


@pytest.mark.ac("gh-933:AC-40")
def test_the_scan_keeps_at_most_five_touches() -> None:
    assert len(_skill_touches(item(type="command_execution", command="ls skills/") * 7)) == 5


@pytest.mark.ac("gh-933:AC-40")
def test_a_contaminated_control_trial_holds_what_it_touched(tmp_path: Path) -> None:
    with claude_session(tmp_path, "control-skill-tool") as (session, _):
        result = control(session)
    touched = cast(list[dict[str, str]], result["touched"])
    assert [touch["tool"] for touch in touched] == ["Skill"]


@pytest.mark.ac("gh-933:AC-15")
def test_control_on_an_adapter_without_the_capability_makes_no_call(tmp_path: Path) -> None:
    log = tmp_path / "called"
    wrapper = tmp_path / "wrapper.py"
    _ = wrapper.write_text(f"open({str(log)!r}, 'w').close()\n")
    config = tmp_path / "harness.json"
    _ = config.write_text(json.dumps({"schema_version": 1, "adapter": "command", "identity": "fixture",
                                      "command": [sys.executable, str(wrapper)]}))
    session = Configuration.load(config, "m").create("m", Budget(10, 120, 0), lambda: None)
    try:
        with pytest.raises(CodedError) as caught:
            _ = control(session)
    finally:
        session.close()
    assert caught.value.code == "control-unsupported"
    assert str(caught.value).endswith("run with --harness claude or codex")
    assert not log.exists()


def listing(workspace: Path, *names: str) -> dict[str, object]:
    skills = [{"name": name, "enabled": True} for name in names]
    return {"data": [{"cwd": str(workspace), "errors": [], "skills": skills}]}


@pytest.mark.ac("gh-933:AC-7")
def test_a_control_listing_is_valid_only_with_no_skill(tmp_path: Path) -> None:
    assert valid_listing(listing(tmp_path), tmp_path, None)
    assert not valid_listing(listing(tmp_path, "intruder"), tmp_path, None)
    assert not valid_listing(listing(tmp_path), tmp_path, "skillz")


@pytest.mark.ac("gh-933:AC-7")
@pytest.mark.parametrize("names, stops", [((), False), (("intruder",), True)])
def test_the_codex_control_call_proves_an_empty_skill_listing_before_the_call(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, names: tuple[str, ...], stops: bool) -> None:
    if Path("/etc/codex/skills").exists():
        pytest.skip("admin skill roots stop the Codex transport")
    fake = tmp_path / "codex"
    _ = fake.write_text("#!/bin/sh\nexit 1\n")
    fake.chmod(0o755)
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex-home"))
    calls: list[str] = []

    def discovered(command: list[str], workspace: Path, environment: object, timeout: float, skill: str | None) -> bool:
        del command, environment, timeout
        return valid_listing(listing(workspace, *names), workspace, skill)

    def attempts(self: Codex, prompt: str, *_rest: object) -> dict[str, object]:
        del self
        calls.append(prompt)
        return {}

    monkeypatch.setattr(_codex, "discover", discovered)
    def prepared(*_: object) -> None:
        return None

    monkeypatch.setattr(_codex, "prepare_codex_git", prepared)
    monkeypatch.setattr(Codex, "_attempts", attempts)
    codex = Codex("m", Budget(10, 120, 0), lambda: None, str(fake))
    try:
        if stops:
            with pytest.raises(CodedError) as caught:
                _ = codex.invoke("ask", None, CASE)
            assert caught.value.code == "isolation-failed"
        else:
            _ = codex.invoke("ask", None, CASE)
    finally:
        codex.close()
    assert calls == ([] if stops else ["ask"])
    assert codex.budget.calls == len(calls)


# A `codex` that answers the skill discovery of `app-server` and one `exec` call. Each `exec` call adds a line to `log`.
FAKE_CODEX = """#!/usr/bin/python3
import json, sys
if sys.argv[1] == "app-server":
    for line in sys.stdin:
        message = json.loads(line)
        if message.get("id") == 0:
            print(json.dumps({"id": 0, "result": {}}), flush=True)
        elif message.get("id") == 1:
            [cwd] = message["params"]["cwds"]
            listed = [{"cwd": cwd, "errors": [], "skills": SKILLS}]
            print(json.dumps({"id": 1, "result": {"data": listed}}), flush=True)
else:
    open(LOG, "a").write(sys.argv[1] + "\\n")
    sys.stdin.read()
    open(sys.argv[sys.argv.index("--output-last-message") + 1], "w").write(json.dumps({"result_json": "{}"}))
    usage = {"input_tokens": 30, "cached_input_tokens": 10, "output_tokens": 5}
    print(json.dumps({"type": "turn.completed", "usage": usage}))
"""


@pytest.mark.ac("gh-933:AC-7")
@pytest.mark.parametrize("skills, stops", [([], False), ([{"name": "intruder", "enabled": True}], True)],
                         ids=["scored", "isolation-failed"])
def test_a_codex_control_call_is_scored_only_with_an_empty_skill_listing(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, skills: list[dict[str, object]], stops: bool) -> None:
    if Path("/etc/codex/skills").exists():
        pytest.skip("admin skill roots stop the Codex transport")
    host, log, fake = tmp_path / "host-codex", tmp_path / "codex.log", tmp_path / "bin/codex"
    host.mkdir()
    _ = (host / "auth.json").write_text("{}")
    fake.parent.mkdir()
    _ = fake.write_text(FAKE_CODEX.replace("SKILLS", repr(skills)).replace("LOG", repr(str(log))))
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{fake.parent}:{os.environ['PATH']}")
    monkeypatch.setenv("CODEX_HOME", str(host))
    session = Configuration.split("codex", "m", None, Configuration.options("codex", {}, flags=True)).create("m", Budget(10, 120, 0), lambda: None)
    try:
        if stops:
            with pytest.raises(CodedError) as caught:
                _ = control(session)
            assert caught.value.code == "isolation-failed" and not log.exists()
        else:
            result = control(session)
            assert result["score"] == 1.0 and "status" not in result
            assert log.read_text() == "exec\n"
    finally:
        session.close()
