"""The journey judge trace marks the steps whose order it cannot prove, and authors gate order on raw events (gh-859)."""
from __future__ import annotations

import json
import random
import subprocess
import sys
from pathlib import Path

import pytest

from skillz_experiments import _audit
from skillz_experiments._cases import Case, Journey
from skillz_experiments._contract import Grader
from skillz_experiments._graders import command, judge
from skillz_experiments.evaluation._trace import FIELD_CHARS, TRACE_CHARS, judge_trace
from skillz_experiments.harness._steps import claude_steps, codex_steps

Events = list[dict[str, object]]
CASE = Case("j1", "f1", "train", "/go", {}, {"must": ["order"], "criteria": [
    {"id": "order", "text": "THE agent SHALL load the skill before it edits."}]}, "synthetic", True,
            kind="journey", journey=Journey("Load the skill before editing."))


class Recorder:
    def __init__(self) -> None:
        self.prompts: list[str] = []

    def invoke(self, prompt: str, *, holdout: bool = False, schema: dict[str, object] | None = None) -> dict[str, object]:
        del holdout, schema
        self.prompts.append(prompt)
        return {"answer": {"criteria": {"order": {"level": 4, "reason": "ok"}}}}


def prompt_of(steps: list[dict[str, object]]) -> str:
    recorder = Recorder()
    _ = judge(recorder, Grader("journey", ("true",), "Grade it."), CASE, {"text": "done"}, None, holdout=False,
              journey={"trace": judge_trace(steps)})
    return recorder.prompts[0]


def use(identifier: str, name: str) -> dict[str, object]:
    return {"type": "assistant", "message": {"role": "assistant", "content": [
        {"type": "tool_use", "id": identifier, "name": name, "input": {}}]}}


def answer(identifier: str, content: object = "ok", **extra: object) -> dict[str, object]:
    return {"type": "user", "message": {"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": identifier, "content": content, **extra}]}}


def item(method: str, identifier: object, command: str, *, turn: str = "t1") -> dict[str, object]:
    return {"method": method, "params": {"turnId": turn, "item": {
        "id": identifier, "type": "commandExecution", "command": command, "exitCode": 0, "aggregatedOutput": ""}}}


CLAUDE_WRONG: Events = [use("a", "Skill"), use("b", "Edit"), answer("a"), answer("b")]
CLAUDE_RIGHT: Events = [use("a", "Skill"), answer("a"), use("b", "Edit"), answer("b")]
CODEX_WRONG: Events = [item("item/started", "a", "load"), item("item/started", "b", "edit"),
                       item("item/completed", "a", "load"), item("item/completed", "b", "edit")]
CODEX_RIGHT: Events = [item("item/started", "a", "load"), item("item/completed", "a", "load"),
                       item("item/started", "b", "edit"), item("item/completed", "b", "edit")]
# A command gate over the raw Claude events: the load result must arrive before the edit is requested.
ORDER_GATE = ("import json, pathlib\n"
              "loaded = edited = None\n"
              "for index, line in enumerate(pathlib.Path('trace/events.jsonl').read_text().splitlines()):\n"
              "    for block in json.loads(line)['message']['content']:\n"
              "        if block.get('tool_use_id') == 'a':\n"
              "            loaded = index\n"
              "        if block.get('name') == 'Edit':\n"
              "            edited = index\n"
              "print(json.dumps({'score': int(loaded is not None and edited is not None and loaded < edited)}))\n")


class Sandboxed:
    """A task transport that runs the gate argv in the grading workspace, as a task sandbox would."""

    def sandbox(self, workspace: Path, argv: list[str]) -> tuple[int, str, str]:
        run = subprocess.run(argv, cwd=workspace, capture_output=True, text=True, timeout=30, check=False)
        return run.returncode, run.stdout, run.stderr


def gate_score(events: Events | None) -> float:
    """Run the order gate through the command grader, which writes the raw events to `trace/events.jsonl`."""
    return command(Sandboxed(), (sys.executable, "-I", "-c", ORDER_GATE), CASE, {}, events)[0]


def orders(steps: list[dict[str, object]]) -> list[object]:
    return [step.get("order") for step in steps]


@pytest.mark.ac("gh-859:AC-1")
def test_a_claude_call_that_overlaps_a_skill_load_changes_the_judge_prompt() -> None:
    wrong, right = claude_steps(CLAUDE_WRONG), claude_steps(CLAUDE_RIGHT)
    assert orders(wrong) == ["overlap", "overlap"]
    assert orders(right) == [None, None]
    assert prompt_of(wrong) != prompt_of(right)
    assert '"order": "overlap"' in prompt_of(wrong)


@pytest.mark.ac("gh-859:AC-1")
def test_a_claude_call_with_no_result_leaves_every_later_step_overlapping() -> None:
    steps = claude_steps([use("a", "Skill"), use("b", "Edit"), answer("b")])
    assert orders(steps) == ["overlap", "overlap"]


@pytest.mark.ac("gh-859:AC-1")
@pytest.mark.parametrize("result", [answer("s", [{"type": "tool_reference", "tool_name": "Skill"}]),
                                    answer("s", is_error="yes")])
def test_a_claude_result_that_does_not_render_still_closes_the_call(result: dict[str, object]) -> None:
    steps = claude_steps([use("s", "ToolSearch"), result, *CLAUDE_RIGHT])
    assert orders(steps) == [None, None, None]
    assert (steps[0]["output"], steps[0]["error"]) == (None, None)


@pytest.mark.ac("gh-859:AC-1")
def test_a_claude_step_inside_an_open_call_is_marked_overlap() -> None:
    """The documented limit: the steps of a subagent run inside its `Agent` call, so none has a proven order."""
    steps = claude_steps([use("p", "Agent"), *CLAUDE_RIGHT, answer("p")])
    assert orders(steps) == ["overlap", "overlap", "overlap"]


@pytest.mark.ac("gh-859:AC-1")
def test_codex_items_whose_started_events_overlap_change_the_judge_prompt() -> None:
    wrong, right = codex_steps(CODEX_WRONG), codex_steps(CODEX_RIGHT)
    assert orders(wrong) == ["overlap", "overlap"]
    assert orders(right) == [None, None]
    assert prompt_of(wrong) != prompt_of(right)


@pytest.mark.ac("gh-859:AC-1")
def test_a_codex_item_with_no_started_event_is_marked_unknown() -> None:
    steps = codex_steps([event for event in CODEX_RIGHT if event["method"] == "item/completed"])
    assert orders(steps) == ["unknown", "unknown"]
    assert '"order": "unknown"' in prompt_of(steps)


@pytest.mark.ac("gh-859:AC-1")
@pytest.mark.parametrize("identifier", [["broken"], {"id": "broken"}])
@pytest.mark.parametrize("method", ["item/started", "item/completed"])
def test_a_codex_item_with_an_unusable_id_cannot_prove_order(identifier: object, method: str) -> None:
    start = identifier if method == "item/started" else "a"
    end = identifier if method == "item/completed" else "a"
    steps = codex_steps([item("item/started", start, "load"), item("item/completed", end, "load"),
                         item("item/completed", "a", "edit", turn="t2")])
    assert [(step["turn"], step.get("order")) for step in steps] == [(1, "unknown"), (2, "unknown")]
    assert '"order": "unknown"' in prompt_of(steps)


@pytest.mark.ac("gh-859:AC-1")
def test_a_codex_start_from_an_earlier_turn_cannot_prove_order() -> None:
    steps = codex_steps([item("item/started", "a", "load"),
                         item("item/completed", "a", "edit", turn="t2"),
                         item("item/started", "a", "check", turn="t3"),
                         item("item/completed", "a", "check", turn="t3")])
    assert orders(steps) == ["unknown", None]


@pytest.mark.ac("gh-859:AC-1")
def test_unknown_wins_over_overlap_for_a_codex_item_with_no_started_event() -> None:
    steps = codex_steps([item("item/started", "a", "load"), item("item/completed", "x", "nostart"),
                         item("item/completed", "a", "load")])
    assert [(step["input"], step.get("order")) for step in steps] == [
        ({"command": "nostart"}, "unknown"), ({"command": "load"}, "overlap")]


@pytest.mark.ac("gh-859:AC-1")
def test_the_order_marks_equal_a_comparison_of_every_pair_of_spans() -> None:
    """The renderer marks the steps in one sorted pass. This test compares every pair of spans instead."""
    rng = random.Random(859)
    marks: set[object] = set()
    for _ in range(40):
        tokens = [str(number) for number in range(rng.randint(1, 10))] * 2
        rng.shuffle(tokens)
        seen: set[str] = set()
        opened: dict[str, int] = {}
        spans: dict[str, tuple[int, int]] = {}
        events: Events = []
        for name in tokens:
            if name in seen:
                spans[name] = (opened.get(name, len(events)), len(events))
                events.append(item("item/completed", name, name))
            elif rng.random() < 0.8:
                opened[name] = len(events)
                events.append(item("item/started", name, name))
            seen.add(name)
        expected = [
            "unknown" if name not in opened
            else "overlap" if any(other != name and start <= spans[other][1] and spans[other][0] <= end for other in spans)
            else None
            for name, (start, end) in spans.items()]
        assert orders(codex_steps(events)) == expected
        marks.update(expected)
    assert marks == {"unknown", "overlap", None}


@pytest.mark.ac("gh-859:AC-2")
def test_a_raw_event_command_gate_rejects_the_wrong_order_and_accepts_the_control() -> None:
    assert gate_score(CLAUDE_WRONG) == 0.0
    assert gate_score(CLAUDE_RIGHT) == 1.0
    assert gate_score(None) == 0.0


@pytest.mark.ac("gh-859:AC-3")
def test_the_omission_note_appears_only_when_steps_were_omitted() -> None:
    short: list[dict[str, object]] = [
        {"tool": "Read", "input": {"path": str(index)}, "output": "x", "error": False} for index in range(15)]
    long: list[dict[str, object]] = [
        {"tool": "Read", "input": {"path": str(index)}, "output": "x" * 2000, "error": False} for index in range(36)]
    kept, cut = judge_trace(short), judge_trace(long)
    assert not any("omitted_steps" in step for step in kept)
    assert any("omitted_steps" in step for step in cut)
    assert _audit.OMISSION_INSTRUCTION not in prompt_of(short)
    assert _audit.OMISSION_INSTRUCTION in prompt_of(long)


@pytest.mark.ac("gh-859:AC-4")
def test_the_experiments_reference_puts_a_required_order_in_a_check_and_a_strict_one_in_a_gate_file() -> None:
    root = next(parent for parent in Path(__file__).resolve().parents if (parent / "skills/skillz").is_dir())
    text = (root / "skills/skillz/references/experiments.md").read_text(encoding="utf-8")
    assert "Put a required order, such as loading a skill before an edit or a fixed handoff sequence, in a `before` check." in text
    assert "When an unproven order must fail the case, put the order in a gate file." in text
    assert "reads the raw events in `trace/events.jsonl`" in text


def test_the_experiments_reference_states_the_completion_order_of_the_claude_trace() -> None:
    """The calls are requested as open, a, b. They end as b, a, and `open` gets no result."""
    steps = claude_steps([use("open", "Agent"), use("a", "Skill"), use("b", "Edit"), answer("b"), answer("a"),
                          {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": "done"}]}}])
    assert [step.get("tool", step.get("text")) for step in steps] == ["Edit", "Skill", "done", "Agent"]
    root = next(parent for parent in Path(__file__).resolve().parents if (parent / "skills/skillz").is_dir())
    text = (root / "skills/skillz/references/experiments.md").read_text(encoding="utf-8")
    assert "The trace lists each Claude or Codex step at its completion position, not at its request position." in text
    assert "The trace lists that call after every completed step." in text
    assert "When a rule needs the request order of Claude calls, put it in a gate file." in text
    assert "The trace shows the request position of a Claude step" not in text


@pytest.mark.ac("gh-859:AC-5")
def test_the_trace_limits_and_a_fully_ordered_trace_do_not_change() -> None:
    assert (FIELD_CHARS, TRACE_CHARS) == (4000, 48000)
    assert json.dumps(judge_trace(claude_steps(CLAUDE_RIGHT))) == json.dumps([
        {"turn": 1, "tool": "Skill", "input": {}, "output": "ok", "error": False},
        {"turn": 1, "tool": "Edit", "input": {}, "output": "ok", "error": False}])
    assert json.dumps(judge_trace(codex_steps(CODEX_RIGHT))) == json.dumps([
        {"turn": 1, "tool": "shell", "input": {"command": name}, "output": "", "error": False, "exit_code": 0}
        for name in ("load", "edit")])
