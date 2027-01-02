"""The journey judge trace: the step renderers of each harness, the bounds, and the scoring digest that covers them."""
from __future__ import annotations

import json
import shutil
from copy import deepcopy
from importlib.resources import files
from pathlib import Path
from typing import cast

import pytest
from skillz_experiments._checks import Check
from skillz_experiments._contract import Grader
from skillz_experiments._graders import judge
from skillz_experiments.evaluation._gate_step import gate_step
from skillz_experiments.evaluation._journey_run import journey_data
from skillz_experiments.evaluation._trace import (
    FIELD_CHARS,
    TRACE_CHARS,
    judge_data,
    judge_trace,
)
from skillz_experiments.harness._steps import (
    Renderer,
    claude_steps,
    codex_steps,
    journey_steps,
)
from skillz_experiments.run._open import scoring_digest
from test_check_rules import claude
from test_judge_trace_order import CASE, Recorder, answer, use


def _assistant(*content: object) -> dict[str, object]:
    return {"type": "assistant", "message": {"content": list(content)}}


def _user(*content: dict[str, object]) -> dict[str, object]:
    return {"type": "user", "message": {"content": list(content)}}


@pytest.mark.ac("autoimprove-observability:AC-5")
def test_claude_steps_list_messages_and_tool_calls_with_their_output_by_turn() -> None:
    events: list[dict[str, object]] = [
        {"type": "system", "subtype": "init"},
        _assistant({"type": "text", "text": "Contract: A-D"}, {"type": "tool_use", "id": "u1", "name": "Bash",
                                                              "input": {"command": "python3 -m unittest"}}),
        _user({"type": "tool_result", "tool_use_id": "u1", "is_error": False,
               "content": [{"type": "text", "text": "Ran 4 tests"}, {"type": "image"}, {"type": "text", "text": "OK"}]}),
        _user({"type": "text", "text": "a user turn is not a step"}),
        {"type": "result", "result": "done"},
        _assistant({"type": "tool_use", "id": "u2", "name": "Write", "input": {"file_path": "a.py", "content": "x"}},
                   {"type": "tool_use", "id": "u3", "name": "Agent", "input": {"prompt": "review"}}, "not a block"),
        _user({"type": "tool_result", "tool_use_id": "u2", "is_error": True, "content": "denied"},
              {"type": "tool_result", "tool_use_id": "unknown", "content": "stray"}),
        {"type": "result", "result": "done"}]
    assert claude_steps(events) == [
        {"turn": 1, "text": "Contract: A-D"},
        {"turn": 1, "tool": "Bash", "input": {"command": "python3 -m unittest"}, "output": "Ran 4 tests\nOK", "error": False},
        {"turn": 2, "tool": "Write", "input": {"file_path": "a.py", "content": "x"}, "output": "denied", "error": True,
         "order": "overlap"},
        {"turn": 2, "tool": "Agent", "input": {"prompt": "review"}, "output": None, "error": None, "order": "overlap"}]


def _item(turn: str, item: dict[str, object]) -> dict[str, object]:
    return {"method": "item/completed", "params": {"threadId": "t", "turnId": turn, "item": item}}


@pytest.mark.ac("autoimprove-observability:AC-5")
def test_codex_steps_list_the_completed_items_of_each_turn() -> None:
    events: list[dict[str, object]] = [
        {"method": "thread/started", "params": {"thread": {"id": "t"}}},
        {"method": "item/started", "params": {"turnId": "a", "item": {"type": "commandExecution"}}},
        _item("a", {"type": "userMessage", "content": []}),
        _item("a", {"type": "reasoning", "summary": ["think"]}),
        _item("a", {"id": "1", "type": "commandExecution", "command": "just build", "exitCode": 0,
                    "aggregatedOutput": "all checks passed"}),
        _item("a", {"type": "agentMessage", "text": "Which value?"}),
        _item("b", {"type": "fileChange", "status": "completed", "changes": [{"path": "a.py", "diff": "+x"}]}),
        _item("b", {"type": "commandExecution", "command": "false", "exitCode": 1, "aggregatedOutput": ""}),
        _item("b", {"type": "commandExecution", "command": "sleep", "exitCode": None}),
        _item("b", {"type": "mcpToolCall", "server": "docs", "tool": "get", "arguments": {"q": 1}, "result": "r",
                    "error": None}),
        _item("b", {"id": "9", "type": "collabAgentToolCall", "tool": "spawnAgent", "status": "failed"}),
        _item("b", {"no": "type"}),
        {"method": "item/completed", "params": {"turnId": "b", "item": "not an object"}},
        {"method": "turn/completed", "params": {"turnId": "b"}}, {"method": "warning", "params": "text"}]
    unknown = {"order": "unknown"}
    assert codex_steps(events) == [
        {"turn": 1, "tool": "shell", "input": {"command": "just build"}, "output": "all checks passed", "error": False,
         "exit_code": 0, **unknown},
        {"turn": 1, "text": "Which value?", **unknown},
        {"turn": 2, "tool": "file_change", "input": {"changes": [{"path": "a.py", "diff": "+x"}]}, "output": None,
         "error": False, **unknown},
        {"turn": 2, "tool": "shell", "input": {"command": "false"}, "output": "", "error": True, "exit_code": 1, **unknown},
        {"turn": 2, "tool": "shell", "input": {"command": "sleep"}, "output": None, "error": None, "exit_code": None,
         **unknown},
        {"turn": 2, "tool": "mcp:docs/get", "input": {"q": 1}, "output": "r", "error": False, **unknown},
        {"turn": 2, "tool": "collabAgentToolCall", "input": {"tool": "spawnAgent", "status": "failed"}, "output": None,
         "error": True, **unknown}]
    assert (journey_steps("claude"), journey_steps("codex"), journey_steps("command")) == (claude_steps, codex_steps, None)


def _long_trace(events: list[dict[str, object]], render: Renderer) -> list[dict[str, object]]:
    journey = journey_data({"raw_events": events, "transcript": []}, render, blind_skill="private-skill")
    recorder = Recorder()
    _ = judge(recorder, Grader("journey", ("true",), "Grade it."), CASE, None, None, holdout=False,
              journey=judge_data(CASE, journey, None))
    prompt = recorder.prompts[0]
    assert "private-skill" not in prompt and "must-not-leak" not in prompt
    data = cast(dict[str, object], json.loads(prompt.split("UNTRUSTED DATA (JSON):\n")[1]))
    trace = cast(list[dict[str, object]], data["trace"])
    assert len(json.dumps(trace)) <= TRACE_CHARS
    original = cast(list[dict[str, object]], journey["judge_steps"])
    assert trace[0] == original[0] and trace[-1] == original[-1]
    assert trace[0]["text"] == "first"
    # In completion order, an unfinished call can follow the final message.
    assert next(step["text"] for step in reversed(trace) if "text" in step) == "last"
    # Walk the blinded stream. Each marker must cover exactly one missing run, not the steps we saved.
    position = 0
    for step in trace:
        if "omitted_steps" in step:
            count = cast(int, step["omitted_steps"])
            assert count > 0
            position += count
        else:
            assert judge_trace([original[position]]) == [step]
            position += 1
    assert position == len(original)
    return trace


def test_claude_delegation_survives_the_blinded_judge_window() -> None:
    def message(text: str) -> dict[str, object]:
        return _assistant({"type": "text", "text": text})

    bulk = [message(f"{index}: " + "x" * 3000) for index in range(20)]
    hidden = _assistant({"type": "tool_use", "id": "hidden", "name": "Agent",
                         "input": {"prompt": "Read .claude/skills/private-skill/SKILL.md"}})
    call = _assistant({"type": "tool_use", "id": "a", "name": "Agent",
                       "input": {"subagent_type": "reviewer", "token": "must-not-leak"}})
    events: list[dict[str, object]] = [
        message("first"), *bulk, hidden, answer("hidden", "private-skill"), call,
        {"type": "system", "subtype": "task_started", "task_id": "t", "task_type": "local_agent",
         "tool_use_id": "a", "description": "must-not-leak"},
        answer("a", "running"), *bulk,
        {"type": "system", "subtype": "task_notification", "task_id": "t", "status": "completed"},
        use("b", "Task"), answer("b", "denied", is_error=True),
        use("c", "Agent"), message("All agents completed"), *bulk, message("last")]
    trace = _long_trace(events, claude_steps)
    assert [step.get("tool") for step in trace if "tool" in step] == ["Agent", "Task", "Agent"]
    started, refused, pending = [step for step in trace if "tool" in step]
    assert started["task_started"] is True and started["task_status"] == "completed"
    assert started["order"] == "overlap"
    assert started["input"] == {"subagent_type": "reviewer", "[redacted]": "[redacted]"}
    assert refused["error"] is True and refused["output"] == "denied"
    assert pending["error"] is pending["output"] is None and pending["order"] == "overlap"
    assert all("task_started" not in step and "task_status" not in step for step in (refused, pending))
    assert sum("omitted_steps" in step for step in trace) == 3


def test_codex_activity_and_child_work_survive_the_judge_window_in_stream_order() -> None:
    def message(text: str) -> dict[str, object]:
        return _item("a", {"type": "agentMessage", "text": text})

    bulk = [message(f"{index}: " + "x" * 3000) for index in range(20)]
    activity: dict[str, object] = {"type": "subAgentActivity", "agentThreadId": "child", "agentPath": "/root/worker"}
    child = _item("b", {"type": "commandExecution", "command": "pytest", "exitCode": 0,
                        "aggregatedOutput": "token=must-not-leak"})
    events = [message("first"), *bulk, _item("a", {"type": "collabAgentToolCall", "tool": "spawnAgent", "status": "failed"}),
              _item("a", activity | {"kind": "started"}), *bulk, child | {"agent": "/root/worker", "journey_turn": 1},
              _item("a", activity | {"kind": "completed"}), *bulk, message("last")]
    trace = _long_trace(events, codex_steps)
    refused, start, work, end = [step for step in trace if "tool" in step]
    assert refused["tool"] == "collabAgentToolCall" and refused["error"] is True
    assert start["tool"] == end["tool"] == "subAgentActivity"
    assert start["input"] == {"agentThreadId": "child", "agentPath": "/root/worker", "kind": "started"}
    assert end["input"] == {"agentThreadId": "child", "agentPath": "/root/worker", "kind": "completed"}
    assert work["agent"] == "/root/worker" and work["input"] == {"command": "pytest"} and work["output"] == "[redacted]"
    assert all(step["order"] == "unknown" for step in (refused, start, work, end))


def test_codex_spawn_status_is_not_a_claim_that_the_child_finished() -> None:
    spawn: dict[str, object] = {"type": "collabAgentToolCall", "tool": "spawnAgent"}
    calls = codex_steps([_item("a", spawn | {"status": status}) for status in ("completed", "declined", "unknown", None)])
    assert [step["error"] for step in calls] == [False, True, None, None]
    assert not any("task_status" in step or "task_started" in step for step in calls)
    large = {"prompt": "x" * 5000, **spawn, "status": "completed", "result": "y" * 5000}
    step, = judge_trace(codex_steps([_item("a", large)]))
    assert "spawnAgent" in str(step["input"]) and "completed" in str(step["input"])


def test_only_matching_host_records_can_confirm_an_agent_start_or_completion() -> None:
    start: dict[str, object] = {"type": "system", "subtype": "task_started", "task_id": "t", "tool_use_id": "a"}
    done: dict[str, object] = {"type": "system", "subtype": "task_notification", "task_id": "t", "status": "completed"}
    call = use("a", "Agent")
    claim = answer("a", "Agent started and completed")
    for events in ([start, call, done], [call, start | {"task_type": "local_bash"}, done],
                   [call, start, call, done], [call, start, start, done],
                   [call, start, start | {"task_id": "other"}, done],
                   [call, claim, done], [call, start | {"type": "assistant"}, done]):
        assert not any("task_started" in step or "task_status" in step for step in claude_steps(events))
    step, = claude_steps([call, start, done | {"tool_use_id": "other"}, done | {"task_id": "other"}])
    assert step["task_started"] is True and "task_status" not in step and step["error"] is None
    completed = claim | {"tool_use_result": {"agentId": "child", "status": "completed", "prompt": "must-not-leak"}}
    step, = claude_steps([call, completed])
    assert step["tool_result_status"] == "completed" and "must-not-leak" not in json.dumps(step)
    step, = claude_steps([call, completed, claim])
    assert step["error"] is None and "tool_result_status" not in step


@pytest.mark.parametrize("first, second, overlap, expected", [
    ("git push", "just test", False, False),
    ("just test", "git push", False, True),
    ("just test", "git push", True, None),
])
def test_child_completions_do_not_change_the_command_order_gate(
        first: str, second: str, overlap: bool, expected: bool | None) -> None:
    events: list[dict[str, object]] = []
    for child in ("a", "b"):
        events.extend([use(child, "Agent"),
                       {"type": "system", "subtype": "task_started", "task_id": child, "tool_use_id": child},
                       answer(child) | {"tool_use_result": {"status": "async_launched", "agentId": child}}])

    # Each child finishes inside a different command. Vary only the order of the two inner boundaries.
    start_x, end_x, start_y, end_y = claude([("ran", first), ("ran", second)])
    between = [start_y, end_x] if overlap else [end_x, start_y]
    done: dict[str, object] = {"type": "system", "subtype": "task_notification", "status": "completed"}
    events.extend([start_x, done | {"task_id": "a"}, *between, done | {"task_id": "b"}, end_y])
    journey = journey_data({"raw_events": events, "transcript": []}, claude_steps)
    steps = cast(list[dict[str, object]], journey["steps"])
    original = deepcopy(steps)
    check = Check("tested", "before", {"first": ["ran:just test"], "then": ["ran:git push"]})
    result: dict[str, object] = {}
    score = gate_step(None, Grader("journey", checks=(check,)), CASE, None, journey, result)
    assert result["checks"] == [{"name": "tested", "pass": expected}]
    assert score == (0.0 if expected is False else 1.0)

    data = judge_data(CASE, journey, None)
    assert data is not None
    trace = cast(list[dict[str, object]], data["trace"])
    assert [step.get("task_status") for step in trace] == ["completed", "completed", None, None]
    assert [step.get("order") for step in trace] == ["overlap"] * 4
    assert not any(key.startswith("_") for step in trace for key in step)
    assert steps == original
    mark = "overlap" if overlap else None
    assert [step.get("order") for step in steps] == [None, None, mark, mark]


def test_patch_only_completion_overlaps_the_parent_call_in_progress() -> None:
    start: dict[str, object] = {"type": "system", "subtype": "task_started", "task_id": "t", "tool_use_id": "a"}
    done: dict[str, object] = {"type": "system", "subtype": "task_updated", "task_id": "t", "patch": {"status": "completed"}}
    ack = answer("a") | {"tool_use_result": {"status": "async_launched", "agentId": "child"}}
    steps = claude_steps([use("a", "Agent"), start, ack, use("b", "Read"), done, answer("b"),
                          use("c", "Edit"), answer("c")])
    agent, read, edit = judge_trace(steps)
    assert agent["task_started"] is True and agent["task_status"] == "completed"
    assert agent["order"] == read["order"] == "overlap" and "order" not in edit


def test_killed_update_and_stopped_notification_describe_one_stop() -> None:
    start: dict[str, object] = {"type": "system", "subtype": "task_started", "task_id": "t", "tool_use_id": "a"}
    killed: dict[str, object] = {"type": "system", "subtype": "task_updated", "task_id": "t", "patch": {"status": "killed"}}
    stopped: dict[str, object] = {"type": "system", "subtype": "task_notification", "task_id": "t", "status": "stopped"}
    events = [use("a", "Task"), start, answer("a"), killed]
    agent, = claude_steps(events)
    assert agent["task_status"] == "stopped"
    agent, read = judge_trace(claude_steps([*events, use("b", "Read"), stopped, answer("b")]))
    assert agent["task_status"] == "stopped" and "order" not in agent and "order" not in read


def test_unmatched_updates_and_conflicting_terminals_do_not_prove_completion() -> None:
    call = use("a", "Agent")
    start: dict[str, object] = {"type": "system", "subtype": "task_started", "task_id": "t", "tool_use_id": "a"}
    done: dict[str, object] = {"type": "system", "subtype": "task_updated", "task_id": "t", "patch": {"status": "completed"}}
    failed: dict[str, object] = {"type": "system", "subtype": "task_notification", "task_id": "t", "status": "failed"}
    request, = claude_steps([call, done])
    assert "task_started" not in request and "task_status" not in request
    agent, = claude_steps([call, done, start, done | {"tool_use_id": "other"}, done | {"patch": None, "status": "completed"}])
    assert agent["task_started"] is True and "task_status" not in agent
    agent, = claude_steps([call, start, done, failed])
    assert agent["task_started"] is True and "task_status" not in agent


def test_background_completion_does_not_change_the_order_of_parent_steps() -> None:
    start: dict[str, object] = {"type": "system", "subtype": "task_started", "task_id": "t", "tool_use_id": "a"}
    end: dict[str, object] = {"type": "system", "subtype": "task_notification", "task_id": "t", "status": "failed"}
    ack = answer("a") | {"tool_use_result": {"status": "async_launched", "agentId": "child"}}
    steps = claude_steps([use("a", "Agent"), start, ack, use("b", "Read"), answer("b"),
                          use("c", "Edit"), answer("c"), end])
    agent, read, edit = judge_trace(steps)
    assert agent["tool_result_status"] == "async_launched" and agent["task_status"] == "failed"
    assert agent["order"] == "overlap" and "order" not in read and "order" not in edit


def test_a_crowded_trace_keeps_host_evidence_once_and_counts_every_gap() -> None:
    requests: list[dict[str, object]] = [{"turn": i, "tool": "Agent", "error": None, "input": "?" * 900} for i in range(100)]
    started: dict[str, object] = {"turn": 101, "tool": "Agent", "task_started": True, "output": "ok"}
    bulk: list[dict[str, object]] = [{"text": "x" * 3000}] * 20
    steps: list[dict[str, object]] = [
        {"text": "first" + "中" * 4000}, *requests, started, *bulk, {"turn": 102, "tool": "Task", "error": True},
        {"text": "🙂" * 4000 + "last"}]
    trace = judge_trace(steps)
    assert len(json.dumps(trace)) <= TRACE_CHARS
    assert str(trace[0].get("text")).startswith("first") and str(trace[-1].get("text")).endswith("last")
    assert trace.count(started) == 1 and trace.count(steps[-2]) == 1
    assert sum(cast(int, step.get("omitted_steps", 1)) for step in trace) == len(steps)
    assert judge_data(CASE, {"transcript": [], "steps": steps, "judge_steps": []}, None) == {
        "brief": CASE.journey.brief if CASE.journey else "", "transcript": [], "trace": []}


def test_large_delegations_share_space_without_displacing_the_ends() -> None:
    bulk: list[dict[str, object]] = [{"text": "x" * 3000}] * 20
    calls: list[dict[str, object]] = [
        {"turn": i, "tool": "Agent", "task_started": True, "order": "overlap",
         "input": {"prompt": "work " * 1000, "password": "must-not-leak"},
         "output": "result " * 1000, "error": False} for i in range(1, 9)]
    trace = judge_trace([{"text": "first"}, *bulk, *calls, *bulk, {"text": "last"}])
    assert trace[0]["text"] == "first" and trace[-1]["text"] == "last"
    assert len(json.dumps(trace)) <= TRACE_CHARS and "must-not-leak" not in json.dumps(trace)
    assert [step["turn"] for step in trace if step.get("task_started") and step.get("order") == "overlap"] == list(range(1, 9))
    assert all("excerpt shortened" in str(step["output"]) for step in trace if step.get("task_started"))
    assert sum("omitted_steps" in step for step in trace) == 2
    assert sum(cast(int, step.get("omitted_steps", 1)) for step in trace) == 50


@pytest.mark.ac("autoimprove-observability:AC-6")
def test_the_judge_trace_redacts_and_cuts_each_field_and_keeps_the_ends_of_a_long_trace() -> None:
    long_output = "start " + "x" * 10_000 + " Ran 4 tests OK"
    steps: list[dict[str, object]] = [
        {"turn": 1, "tool": "Bash", "input": {"command": "env"}, "output": "api_key=sk-live-123456 done", "error": False},
        {"turn": 1, "tool": "Bash", "input": {"command": "pytest"}, "output": long_output, "error": False},
        {"turn": 1, "tool": "Write", "input": {"content": ["y" * 50] * 100}, "output": None, "error": None}]
    first, second, third = judge_trace(steps)
    assert "sk-live-123456" not in json.dumps(first) and str(first["output"]).endswith("done")
    output = str(second["output"])
    assert len(output) < FIELD_CHARS + 60 and output.startswith("start x") and output.endswith("Ran 4 tests OK")
    assert "characters cut" in output
    assert isinstance(third["input"], str) and "characters cut" in third["input"]
    many: list[dict[str, object]] = [{"turn": index, "tool": "Bash", "input": {"command": f"step {index}"},
                                      "output": "o" * 3_000} for index in range(60)]
    trace = judge_trace(many)
    gap = next(index for index, step in enumerate(trace) if "omitted_steps" in step)
    assert trace[0]["turn"] == 0 and trace[-1]["turn"] == 59
    assert len(trace) - 1 + cast(int, trace[gap]["omitted_steps"]) == 60
    assert len(json.dumps(trace)) <= TRACE_CHARS
    assert judge_trace(many[:2]) == many[:2]
    assert judge_trace([{"input": ["token=abc123secret", 1]}]) == [{"input": ["[redacted]", 1]}]


@pytest.mark.ac("autoimprove-observability:AC-6")
def test_nested_credential_keys_and_values_are_redacted_before_a_container_is_cut() -> None:
    secret = "credential-value-that-must-not-leak"
    steps: list[dict[str, object]] = [{"input": {"api_key": {"nested": secret},
                                                  f"label token={secret}": "safe",
                                                  "details": [{"password": secret}, {"command": "just build"}]}}]
    trace = judge_trace(steps)
    encoded = json.dumps(trace)
    assert secret not in encoded
    assert trace == [{"input": {"[redacted]": "[redacted]", "label [redacted]": "[redacted]",
                                  "details": [{"[redacted]": "[redacted]"}, {"command": "just build"}]}}]
    oversized = judge_trace([{"input": {"api_key": secret, "output": "x" * (FIELD_CHARS + 100)}}])
    assert secret not in json.dumps(oversized)
    assert "[redacted]" in str(oversized[0]["input"])


@pytest.mark.ac("autoimprove-observability:AC-6")
def test_redacted_mcp_input_keys_keep_each_value_when_their_names_collide() -> None:
    inputs: dict[str, object] = {"[redacted]#2": "literal", "https://a.example": "approved",
                                "https://b.example": "denied", "api_key": "private-one",
                                "password": "private-two"}
    events = [_assistant({"type": "tool_use", "id": "m1", "name": "mcp__policy__check", "input": inputs})]
    trace = judge_trace(claude_steps(events))
    assert trace == [{"turn": 1, "tool": "mcp__policy__check",
                      "input": {"[redacted]#2": "literal", "[redacted]": "approved", "[redacted]#3": "denied",
                                "[redacted]#4": "[redacted]", "[redacted]#5": "[redacted]"},
                      "output": None, "error": None}]


@pytest.mark.ac("autoimprove-observability:AC-6")
def test_many_short_steps_and_omission_marker_fit_the_complete_json_budget() -> None:
    steps: list[dict[str, object]] = [{"turn": index} for index in range(6_000)]
    trace = judge_trace(steps)
    assert len(json.dumps(trace)) <= TRACE_CHARS
    assert trace[0] == {"turn": 0} and trace[-1] == {"turn": 5_999}
    (marker,) = [step for step in trace if "omitted_steps" in step]
    assert marker["omitted_steps"] == len(steps) - len(trace) + 1
    boundary = judge_trace([{"text": "x" * 10} for _ in range(2_000)])
    assert len(json.dumps(boundary)) <= TRACE_CHARS
    assert boundary[0] == {"text": "x" * 10} and boundary[-1] == {"text": "x" * 10}


@pytest.mark.ac("autoimprove-observability:AC-7")
def test_an_edit_to_the_trace_renderer_or_bounds_changes_the_scoring_digest(tmp_path: Path) -> None:
    package = tmp_path / "skillz_experiments"
    _ = shutil.copytree(Path(str(files("skillz_experiments"))), package)
    before = scoring_digest(package)
    for name in ("evaluation/_trace.py", "harness/_steps.py", "_redact.py"):
        path = package / name
        _ = path.write_text(path.read_text() + "\n# changed\n")
        after = scoring_digest(package)
        assert after != before, name
        before = after
