"""The journey judge trace marks the steps whose order it cannot prove, and authors gate order on raw events (gh-859)."""
from __future__ import annotations

from pathlib import Path
from typing import cast

import pytest

from skillz_experiments import _audit
from skillz_experiments._cases import Case
from skillz_experiments._contract import Grader
from skillz_experiments._graders import judge
from skillz_experiments.evaluation._trace import FIELD_CHARS, TRACE_CHARS, judge_trace
from skillz_experiments.harness._steps import claude_steps, codex_steps

Events = list[dict[str, object]]
CASE = Case("j1", "f1", "train", "/go", {}, {"must": ["order"], "criteria": [
    {"id": "order", "text": "THE agent SHALL load the skill before it edits."}]}, "synthetic", True)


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


def answer(identifier: str) -> dict[str, object]:
    return {"type": "user", "message": {"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": identifier, "content": "ok"}]}}


def item(method: str, identifier: str, command: str) -> dict[str, object]:
    return {"method": method, "params": {"turnId": "t1", "item": {
        "id": identifier, "type": "commandExecution", "command": command, "exitCode": 0, "aggregatedOutput": ""}}}


CLAUDE_WRONG: Events = [use("a", "Skill"), use("b", "Edit"), answer("a"), answer("b")]
CLAUDE_RIGHT: Events = [use("a", "Skill"), answer("a"), use("b", "Edit"), answer("b")]
CODEX_WRONG: Events = [item("item/started", "a", "load"), item("item/started", "b", "edit"),
                       item("item/completed", "a", "load"), item("item/completed", "b", "edit")]
CODEX_RIGHT: Events = [item("item/started", "a", "load"), item("item/completed", "a", "load"),
                       item("item/started", "b", "edit"), item("item/completed", "b", "edit")]


def load_before_edit(events: Events) -> bool:
    """A command gate over the raw Claude events: the load result must arrive before the edit is requested."""
    loaded = edited = None
    for index, event in enumerate(events):
        message = cast(dict[str, list[dict[str, object]]], event["message"])
        for block in message["content"]:
            if block.get("tool_use_id") == "a":
                loaded = index
            if block.get("name") == "Edit":
                edited = index
    return loaded is not None and edited is not None and loaded < edited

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


@pytest.mark.ac("gh-859:AC-2")
def test_a_raw_event_command_gate_rejects_the_wrong_order_and_accepts_the_control() -> None:
    assert not load_before_edit(CLAUDE_WRONG)
    assert load_before_edit(CLAUDE_RIGHT)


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
def test_the_experiments_reference_puts_required_order_in_the_command_gate() -> None:
    root = next(parent for parent in Path(__file__).resolve().parents if (parent / "skills/skillz").is_dir())
    text = (root / "skills/skillz/references/experiments.md").read_text(encoding="utf-8")
    assert "Put a required order, such as loading a skill before an edit or a fixed handoff sequence, in the command gate." in text
    assert "reads the raw events in `trace/events.jsonl`" in text


@pytest.mark.ac("gh-859:AC-5")
def test_the_trace_limits_and_a_fully_ordered_trace_do_not_change() -> None:
    assert (FIELD_CHARS, TRACE_CHARS) == (4000, 48000)
    steps = claude_steps(CLAUDE_RIGHT)
    assert steps == [
        {"turn": 1, "tool": "Skill", "input": {}, "output": "ok", "error": False},
        {"turn": 1, "tool": "Edit", "input": {}, "output": "ok", "error": False}]
    assert codex_steps(CODEX_RIGHT)[0] == {
        "turn": 1, "tool": "shell", "input": {"command": "load"}, "output": "", "error": False, "exit_code": 0}
