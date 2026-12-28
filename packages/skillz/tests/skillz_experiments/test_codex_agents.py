"""A Codex journey follows its sub-agents. The event orders come from Codex 0.180.0 runs against a scripted model."""
from __future__ import annotations

import json
import subprocess
import time
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest

from skillz_experiments._audit import AGENT_INSTRUCTION, TRACE_INSTRUCTION, trace_instruction
from skillz_experiments._budget import Budget, CallTimeout
from skillz_experiments._candidate import Candidate
from skillz_experiments._cases import Case, CodedError
from skillz_experiments._contract import Surface, parse
from skillz_experiments.evaluation._checks import Run
from skillz_experiments.harness import Configuration
from skillz_experiments.harness import _codex_journey as journey
from skillz_experiments.harness._codex import Codex
from skillz_experiments.harness._codex_agents import AgentTree
from skillz_experiments.harness._codex_config import configuration
from skillz_experiments.harness._steps import codex_steps

Event = dict[str, object]


def note(method: str, thread: str, **params: object) -> Event:
    return {"method": method, "params": {"threadId": thread, **params}}


def item(thread: str, turn: str, **fields: object) -> list[Event]:
    return [note(f"item/{stage}", thread, turnId=turn, item=fields) for stage in ("started", "completed")]


def said(thread: str, turn: str, text: str) -> list[Event]:
    return item(thread, turn, id=f"m-{text}", type="agentMessage", text=text)


def activity(thread: str, turn: str, kind: str, child: str, path: str) -> list[Event]:
    return item(thread, turn, id=f"{kind}-{child}", type="subAgentActivity", kind=kind, agentThreadId=child, agentPath=path)


def count(thread: str, turn: str, total: int, last: int = 100) -> Event:
    def tokens(number: int) -> dict[str, int]:
        return {"inputTokens": number, "cachedInputTokens": number // 10, "outputTokens": number // 20}
    return note("thread/tokenUsage/updated", thread, turnId=turn, tokenUsage={"total": tokens(total), "last": tokens(last)})


def begin(thread: str, turn: str) -> list[Event]:
    return [note("thread/status/changed", thread, status={"type": "active"}), note("turn/started", thread, turn={"id": turn})]


def end(thread: str, turn: str, status: str = "completed") -> list[Event]:
    return [note("thread/status/changed", thread, status={"type": "idle"}),
            note("turn/completed", thread, turn={"id": turn, "status": status})]


def worker(turn: str, text: str, total: int) -> list[Event]:
    return [*begin("w", turn), *said("w", turn, text), count("w", turn, total)]


SPAWN = [*activity("root", "r1", "started", "w", "/root/worker"), note("thread/status/changed", "w", status={"type": "idle"})]
ROOT_END = [*said("root", "r1", "answer"), count("root", "r1", 200), *end("root", "r1")]


@contextmanager
def server(tmp_path: Path, *turns: list[Event]) -> Generator[journey.AppServer]:
    """Replay the turns as one stdout stream that stays open, as the app-server does between turns."""
    lines = [line for index, events in enumerate(turns, 1)
             for line in ({"id": index, "result": {"turn": {"id": f"r{index}"}}}, *events)]
    stream = tmp_path / "stream.jsonl"
    _ = stream.write_text("".join(json.dumps(line) + "\n" for line in lines))
    child = subprocess.Popen(["/bin/sh", "-c", 'cat "$1"; exec sleep 60', "sh", str(stream)],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    try:
        yield journey.AppServer(child)
    finally:
        child.kill()
        _ = child.communicate()


def play(app: journey.AppServer, tree: AgentTree, index: int = 1, *, seconds: float = 10) -> tuple[list[Event], str]:
    return journey._turn(app, tree, index, "go", time.monotonic() + seconds)  # pyright: ignore[reportPrivateUsage]


def spent(events: list[Event]) -> object:
    return [cast(dict[str, int], event["usage"])["input_tokens"] for event in events if event["type"] == "turn.completed"]


@pytest.mark.ac("codex-agents:AC-3")
@pytest.mark.ac("codex-agents:AC-4")
def test_a_turn_waits_for_a_sub_agent_that_outlives_the_root_turn_and_counts_its_tokens(tmp_path: Path) -> None:
    tree = AgentTree("root", enabled=True)
    run = item("w", "w1", id="c", type="commandExecution", command="just test", exitCode=0, aggregatedOutput="ok")
    late = activity("root", "r1", "completed", "w", "/root/worker")
    first = [*SPAWN, *ROOT_END, *begin("w", "w1"), *run, *said("w", "w1", "child report"), count("w", "w1", 100),
             late[0], *end("w", "w1")]
    # The last item of the first turn arrives after every thread is idle, so the second turn reads it.
    second = [late[1], *said("root", "r2", "next"), count("root", "r2", 300), *end("root", "r2")]
    with server(tmp_path, first, second) as app:
        events, answer = play(app, tree)
        assert (answer, spent(events)) == ("answer", [300])
        assert not any(event["type"] == "item.completed" for event in events)  # A read by a sub-agent proves no skill load.
        events, answer = play(app, tree, 2)
        assert (answer, spent(events)) == ("next", [100])
        steps = codex_steps(app.raw)
    shown = [(step["turn"], step.get("agent"), step.get("text", step.get("output"))) for step in steps
             if step.get("tool") != "subAgentActivity"]
    assert shown == [(1, None, "answer"), (1, "/root/worker", "ok"), (1, "/root/worker", "child report"), (2, None, "next")]
    assert [text for _, text in Run({}, {}, steps).replies()] == ["answer", "next"]


@pytest.mark.ac("codex-agents:AC-3")
def test_a_turn_waits_for_the_new_turn_of_an_idle_sub_agent(tmp_path: Path) -> None:
    tree = AgentTree("root", enabled=True)
    stream = [*SPAWN, *worker("w1", "one", 100), *end("w", "w1"), *activity("root", "r1", "interacted", "w", "/root/worker"),
              *ROOT_END, *worker("w2", "two", 300), *end("w", "w2")]
    with server(tmp_path, stream) as app:
        events, _ = play(app, tree)
        assert spent(events) == [500]
        assert "two" in [step.get("text") for step in codex_steps(app.raw)]


@pytest.mark.ac("codex-agents:AC-3")
def test_a_message_that_starts_no_turn_ends_the_wait(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(journey, "SETTLE_SECONDS", 0.05)
    stream = [*SPAWN, *worker("w1", "one", 100), *end("w", "w1"),
              *activity("root", "r1", "interacted", "w", "/root/worker"), *ROOT_END]
    with server(tmp_path, stream) as app:
        started = time.monotonic()
        assert spent(play(app, AgentTree("root", enabled=True))[0]) == [300]
        assert time.monotonic() - started < 5


@pytest.mark.ac("codex-agents:AC-3")
@pytest.mark.parametrize("active", [False, True])
def test_a_pending_sub_agent_does_not_hide_the_call_deadline(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, active: bool) -> None:
    followup = activity("root", "r1", "interacted", "w", "/root/worker")
    if active:
        followup = [note("thread/status/changed", "w", status={"type": "active"})]
    monkeypatch.setattr(journey, "SETTLE_SECONDS", 0.05 if active else 5)
    stream = [*SPAWN, *worker("w1", "one", 100), *end("w", "w1"), *followup, *ROOT_END]
    with server(tmp_path, stream) as app, pytest.raises(CallTimeout, match="Codex app-server call timed out"):
        _ = play(app, AgentTree("root", enabled=True), seconds=0.5)


@pytest.mark.ac("codex-agents:AC-3")
def test_an_idle_wait_that_returns_past_the_call_deadline_times_out(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    tree = AgentTree("root", enabled=True)
    tree.notified.add("w")
    # The settle deadline is 12. The read expires, then the caller regains control after 15.
    clock = iter((10.0, 13.0, 16.0))
    monkeypatch.setattr(journey, "SETTLE_SECONDS", 2)
    monkeypatch.setattr(journey, "time", SimpleNamespace(monotonic=lambda: next(clock)))
    with server(tmp_path) as app, pytest.raises(CallTimeout, match="Codex app-server call timed out"):
        _ = journey._next(app, tree, 15)  # pyright: ignore[reportPrivateUsage]


@pytest.mark.ac("codex-agents:AC-3")
def test_a_running_sub_agent_finishes_without_a_separate_idle_status(tmp_path: Path) -> None:
    active = note("thread/status/changed", "w", status={"type": "active"})
    completed = note("turn/completed", "w", turn={"id": "w1", "status": "completed"})
    stream = [*SPAWN, *worker("w1", "one", 100), active, *ROOT_END, completed]
    with server(tmp_path, stream) as app:
        events, answer = play(app, AgentTree("root", enabled=True), seconds=0.5)
    assert (answer, spent(events)) == ("answer", [300])


@pytest.mark.ac("codex-agents:AC-3")
def test_a_nested_sub_agent_holds_the_turn_open(tmp_path: Path) -> None:
    deep = "/root/worker/deep"
    stream = [*SPAWN, *ROOT_END, *begin("w", "w1"), *activity("w", "w1", "started", "d", deep), *said("w", "w1", "one"),
              count("w", "w1", 100), *end("w", "w1"), *begin("d", "d1"), *said("d", "d1", "deep report"), count("d", "d1", 100),
              *end("d", "d1")]
    with server(tmp_path, stream) as app:
        assert spent(play(app, AgentTree("root", enabled=True))[0]) == [400]
        assert codex_steps(app.raw)[-1] == {"turn": 1, "agent": deep, "text": "deep report"}


@pytest.mark.ac("codex-agents:AC-2")
@pytest.mark.ac("codex-agents:AC-5")
@pytest.mark.parametrize("parent_known", [False, True])
def test_an_early_nested_sub_agent_gets_its_announced_path_on_all_steps(tmp_path: Path, parent_known: bool) -> None:
    deep = "/root/worker/deep"
    parent = [*SPAWN, *begin("w", "w1")]
    start: Event = {"method": "thread/started", "params": {"thread": {"id": "d", "parentThreadId": "w"}}}
    early = [start, *begin("d", "d1"), *said("d", "d1", "before announcement")]
    children = [*(parent + early if parent_known else early + parent), *activity("w", "w1", "started", "d", deep),
                *said("d", "d1", "after announcement"), count("d", "d1", 100), *end("d", "d1"),
                count("w", "w1", 100), *end("w", "w1")]
    with server(tmp_path, [*children, *ROOT_END]) as app:
        events, answer = play(app, AgentTree("root", enabled=True))
        steps = codex_steps(app.raw)
    assert (answer, spent(events)) == ("answer", [400])
    assert [(step.get("agent"), step.get("text")) for step in steps if "text" in step] == [
        (deep, "before announcement"), (deep, "after announcement"), (None, "answer")]
    assert [text for _, text in Run({}, {}, steps).replies()] == ["answer"]
    child_start, = [event for event in app.raw if event["method"] == "thread/started"]
    assert (child_start.get("agent"), child_start.get("journey_turn")) == (deep, 1)


@pytest.mark.ac("codex-agents:AC-2")
@pytest.mark.parametrize("fast", [False, True])
def test_a_v1_spawn_call_names_a_thread_whose_first_events_came_earlier(tmp_path: Path, fast: bool) -> None:
    call: Event = {"id": "c", "type": "collabAgentToolCall", "tool": "spawnAgent", "receiverThreadIds": []}
    child = [*worker("w1", "one", 100), *end("w", "w1")]
    named = note("item/completed", "root", turnId="r1", item=call | {"receiverThreadIds": ["w"]})
    stream = [note("item/started", "root", turnId="r1", item=call),
              note("thread/status/changed", "w", status={"type": "idle"}),
              *([*child, named, *ROOT_END] if fast else [named, *ROOT_END, *child])]
    tree = AgentTree("root", enabled=True)
    with server(tmp_path, stream) as app:
        assert spent(play(app, tree)[0]) == [300]
        assert ("agent-1", "one") in [(step.get("agent"), step.get("text")) for step in codex_steps(app.raw)]
    assert tree.names == {"w": "agent-1"}


@pytest.mark.ac("codex-agents:AC-2")
@pytest.mark.parametrize(("enabled", "stream"), [
    (True, [note("thread/status/changed", "stranger", status={"type": "idle"}), *ROOT_END]),
    (False, [note("thread/status/changed", "w", status={"type": "idle"})]),
])
def test_a_thread_that_no_parent_names_stops_the_journey(tmp_path: Path, enabled: bool, stream: list[Event]) -> None:
    with server(tmp_path, stream) as app, pytest.raises(RuntimeError, match="changed the journey thread"):
        _ = play(app, AgentTree("root", enabled=enabled))


@pytest.mark.ac("codex-agents:AC-2")
def test_an_unannounced_nested_start_does_not_resolve_a_foreign_parent(tmp_path: Path) -> None:
    start: Event = {"method": "thread/started", "params": {"thread": {"id": "d", "parentThreadId": "stranger"}}}
    with server(tmp_path, [start, *ROOT_END]) as app, pytest.raises(RuntimeError, match="started another journey thread"):
        _ = play(app, AgentTree("root", enabled=True))


@pytest.mark.ac("codex-agents:AC-4")
@pytest.mark.parametrize(("child", "expected"), [
    ([count("w", "w1", 5_100), *end("w", "w1")], [300]),  # The count holds 5000 tokens of the forked parent history.
    (end("w", "w1", "failed"), [200]),
    (end("w", "w1", "interrupted"), [200]),
    (end("w", "w1"), []),  # A finished turn with no count makes the turn usage unknown, not low.
])
def test_the_turn_usage_counts_only_what_each_sub_agent_reports(
        tmp_path: Path, child: list[Event], expected: list[int]) -> None:
    with server(tmp_path, [*SPAWN, *begin("w", "w1"), *child, *ROOT_END]) as app:
        assert spent(play(app, AgentTree("root", enabled=True))[0]) == expected


@pytest.mark.ac("codex-agents:AC-4")
@pytest.mark.parametrize("followup", [end("w", "w2", "interrupted"), [count("w", "w2", 5_300), *end("w", "w2")]],
                         ids=["interrupted", "first count"])
def test_a_followup_cannot_erase_a_completed_unmetered_child_turn(tmp_path: Path, followup: list[Event]) -> None:
    first = [*SPAWN, *begin("w", "w1"), *end("w", "w1"), *begin("w", "w2"), *followup, *ROOT_END]
    second = [count("root", "r2", 300), *said("root", "r2", "next"), *end("root", "r2")]
    tree = AgentTree("root", enabled=True)
    with server(tmp_path, first, second) as app:
        assert spent(play(app, tree)[0]) == []
        assert spent(play(app, tree, 2)[0]) == []


@pytest.mark.ac("codex-agents:AC-4")
def test_a_later_journey_turn_recovers_usage_with_a_known_baseline(tmp_path: Path) -> None:
    first = [*SPAWN, *worker("w1", "one", 5_100), *end("w", "w1"), *ROOT_END]
    second = [*begin("w", "w2"), *end("w", "w2"), count("root", "r2", 300),
              *said("root", "r2", "next"), *end("root", "r2")]
    third = [*worker("w3", "three", 5_400), *end("w", "w3"), count("root", "r3", 400),
             *said("root", "r3", "last"), *end("root", "r3")]
    tree = AgentTree("root", enabled=True)
    with server(tmp_path, first, second, third) as app:
        assert spent(play(app, tree)[0]) == [300]
        assert spent(play(app, tree, 2)[0]) == []
        assert spent(play(app, tree, 3)[0]) == [500]


@pytest.mark.ac("codex-agents:AC-5")
def test_the_judge_learns_what_an_agent_field_means_only_when_a_step_has_one() -> None:
    steps: list[Event] = [{"turn": 1, "text": "hi"}]
    assert trace_instruction(True, steps) == TRACE_INSTRUCTION
    assert trace_instruction(True, [*steps, {"turn": 1, "agent": "/root/worker", "text": "x"}]) == (
        TRACE_INSTRUCTION + AGENT_INSTRUCTION)


@pytest.mark.ac("codex-agents:AC-1")
@pytest.mark.usefixtures("host_login")
@pytest.mark.parametrize(("tools", "declared"), [(("Agent", "Write"), True), (("Write",), False)])
def test_only_a_task_role_whose_contract_declares_agent_may_start_sub_agents(
        tmp_path: Path, tools: tuple[str, ...], declared: bool) -> None:
    config = tmp_path / "harness.json"
    _ = config.write_text(json.dumps({"schema_version": 1, "adapter": "codex"}))
    session = Configuration.load(config, "m").create("m", Budget(10, 120, 0), lambda: None, None, Surface(tools), {})
    try:
        assert {name: cast(Codex, role).agents for name, role in session.transports.items()} == {
            "task": declared, "reflection": False, "judge": False}
    finally:
        session.close()
    switch = json.dumps(declared)
    settings = configuration(tmp_path / "workspace", Path("/usr/bin/codex"), [], agents=declared)
    assert f"agents.enabled={switch}" in settings and f"features.multi_agent={switch}" in settings


@pytest.mark.ac("codex-agents:AC-6")
@pytest.mark.usefixtures("host_login")
def test_a_task_case_with_a_declared_agent_stops_before_a_call(tmp_path: Path) -> None:
    rules = parse({"schema_version": 1, "status": "approved", "skill": "skill", "invocation": "$skill run",
                   "kinds": {"task": {"grader": "exact-json"}}, "surface": {"tools": ["Agent"]}}, "skill")
    candidate = Candidate({"SKILL.md": "seed"}, ("SKILL.md",), contract=rules)
    case = Case("t1", "f", "train", "Read input.txt.", {"input.txt": "hello"}, {"answer": "hello"}, "test", True,
                kind="task")
    config = tmp_path / "harness.json"
    _ = config.write_text(json.dumps({"schema_version": 1, "adapter": "codex"}))
    budget = Budget(5, 120, 0)
    session = Configuration.load(config, "m").create("m", budget, lambda: None, None, rules.surface, {})
    try:
        with pytest.raises(CodedError, match="only in a journey case") as caught:
            _ = session.transports["task"].invoke(case.request, candidate, case)
    finally:
        session.close()
    assert caught.value.code == "contract-surface-unsupported" and budget.calls_by_role == {}
