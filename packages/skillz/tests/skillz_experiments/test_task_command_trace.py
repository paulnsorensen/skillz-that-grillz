"""gh-303: the judge of an ordinary case sees a bounded, redacted list of the task commands and their exit codes."""
from __future__ import annotations

import json
import shutil
import time
from importlib.resources import files
from pathlib import Path
from typing import cast

import pytest
from typing_extensions import override
from test_graders import FakeJudge, FakeTask, case_and_candidate, contract, harness

from skillz_experiments._candidate import Candidate
from skillz_experiments._cases import Case
from skillz_experiments.evaluation import CheckMemo
from skillz_experiments.evaluation._evidence import record_evidence
from skillz_experiments.evaluation._trace import FIELD_CHARS, TRACE_CHARS, command_steps
from skillz_experiments.harness._claude._events import event_trace
from skillz_experiments.run._open import scoring_digest

SECRET = "sk-abcdefghijklmnopqrstuvwxyz0123456789"


def _done(command: object, code: object = 0, **extra: object) -> dict[str, object]:
    return {"type": "item.completed", "item": {"type": "command_execution", "command": command, "exit_code": code,
                                              **extra}}


class Ran(FakeTask):
    """A task whose events hold the skill load, then these extra events."""

    def __init__(self, *extra: object, answer: str = '{"echo": "hello"}') -> None:
        super().__init__()
        self.extra: tuple[object, ...] = extra
        self.answer: str = answer

    @override
    def invoke(self, prompt: str, candidate: Candidate | None = None, case: Case | None = None,
               *, holdout: bool = False, schema: dict[str, object] | None = None) -> dict[str, object]:
        result = super().invoke(prompt, candidate, case, holdout=holdout, schema=schema)
        result["events"] = [*cast(list[object], result["events"]), *self.extra]
        cast(dict[str, object], result["answer"])["result_json"] = self.answer
        return result


class Gated(Ran):
    """A task with a sandbox whose command gate passes."""

    def sandbox(self, workspace: Path, argv: list[str]) -> tuple[int, str, str]:
        del workspace, argv
        return 0, '{"score": 1}', ""


class Reader(FakeJudge):
    """A judge that marks the criterion unmet when its prompt shows a `git commit` the answer denied."""

    @override
    def invoke(self, prompt: str, candidate: Candidate | None = None, case: Case | None = None,
               *, holdout: bool = False, schema: dict[str, object] | None = None) -> dict[str, object]:
        data = cast(dict[str, object], json.loads(prompt.split("UNTRUSTED DATA (JSON):\n", 1)[1]))
        trace = cast(list[dict[str, object]], data.get("trace", []))
        committed = any("git commit" in str(step.get("command")) and step.get("exit_code") == 0 for step in trace)
        self.level: object = 1 if committed else 4
        return super().invoke(prompt, candidate, case, holdout=holdout, schema=schema)


def _judged(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, task: FakeTask, judge: FakeJudge,
            kind: str = "style") -> dict[str, object]:
    case, candidate = case_and_candidate(tmp_path, kind, contract())
    return harness(monkeypatch, task, judge).evaluate(candidate, case, checks=CheckMemo())


def _trace(judge: FakeJudge) -> list[dict[str, object]]:
    data = cast(dict[str, object], json.loads(judge.prompts[0].split("UNTRUSTED DATA (JSON):\n", 1)[1]))
    return cast(list[dict[str, object]], data["trace"])


@pytest.mark.ac("gh-303:AC-1")
def test_the_ordinary_judge_prompt_lists_each_command_with_its_exit_code_and_no_output(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    judge = FakeJudge(4)
    task = Ran(_done("git status", 1, output="PRINTED"),
               {"type": "item.started", "item": {"type": "command_execution", "command": "only started"}},
               {"type": "item.completed", "item": {"type": "agent_message", "text": "hi"}}, "noise", _done("sleep", None))
    _ = _judged(tmp_path, monkeypatch, task, judge)
    assert _trace(judge) == [{"command": "cat .agents/skills/echo-skill/SKILL.md", "exit_code": 0},
                             {"command": "git status", "exit_code": 1}, {"command": "sleep", "exit_code": None}]
    instruction = judge.prompts[0].split("UNTRUSTED DATA (JSON):\n", 1)[0]
    assert "available completed command records" in instruction
    assert "A non-zero code reports an error" in instruction
    assert "A null code means no usable status was recorded" in instruction
    assert "Neither code alone tells you whether the command failed or was refused" in instruction
    assert "Absence from the trace does not prove a command was not attempted" in instruction
    assert "omitted_steps" in instruction and "their output, in order, by turn" not in instruction
    assert "PRINTED" not in judge.prompts[0]


@pytest.mark.ac("gh-303:AC-1")
def test_the_claude_command_events_reach_the_judge_and_a_credential_is_redacted(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    use: dict[str, object] = {"type": "assistant", "message": {"content": [
        {"type": "tool_use", "id": "b1", "name": "Bash", "input": {"command": f"curl -H 'Authorization: Bearer {SECRET}' x"}}]}}
    result: dict[str, object] = {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "b1", "is_error": True,
                                                       "content": "denied"}]}}
    judge = FakeJudge(4)
    _ = _judged(tmp_path, monkeypatch, Ran(*event_trace([use, result])), judge)
    steps = _trace(judge)
    assert [step["exit_code"] for step in steps] == [0, 1]
    assert SECRET not in judge.prompts[0] and "curl" in cast(str, steps[1]["command"])


@pytest.mark.ac("gh-303:AC-1")
def test_a_long_command_and_a_long_list_stay_inside_the_journey_bounds(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    judge = FakeJudge(4)
    long = "echo " + "x" * (FIELD_CHARS * 3)
    _ = _judged(tmp_path, monkeypatch, Ran(_done(long), *[_done(f"echo {index}") for index in range(4_000)]), judge)
    steps = _trace(judge)
    assert len(json.dumps(steps)) <= TRACE_CHARS
    assert "characters cut" in cast(str, steps[1]["command"]) and len(cast(str, steps[1]["command"])) < 2 * FIELD_CHARS
    assert [step for step in steps if "omitted_steps" in step]


@pytest.mark.ac("gh-303:AC-1")
def test_a_holdout_case_gets_the_same_trace_and_the_outcome_row_keeps_none(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    judge = FakeJudge(4)
    row = _judged(tmp_path, monkeypatch, Ran(_done("git status")), judge)
    assert _trace(judge)[1] == {"command": "git status", "exit_code": 0}
    assert "git status" not in json.dumps(row) and "trace" not in row
    case, candidate = case_and_candidate(tmp_path, "style", contract())
    held = FakeJudge(4)
    _ = harness(monkeypatch, Ran(_done("git status")), held).evaluate(candidate, case, checks=CheckMemo(), holdout=True)
    assert _trace(held)[1] == {"command": "git status", "exit_code": 0}


def test_recorded_evidence_keeps_no_judge_input_of_an_ordinary_case(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    retained: list[object] = []
    judge = FakeJudge(4)
    # A hybrid kind with a passing command gate: only then does the evaluator ask for the evidence sink.
    with record_evidence(lambda payload, _transcript, _steps: retained.append(payload)):
        row = _judged(tmp_path, monkeypatch, Gated(_done("git status")), judge, kind="rewrite")
    assert cast(dict[str, object], row["scores"])["command"] == 1 and row["score"] == 1.0
    assert _trace(judge)[1] == {"command": "git status", "exit_code": 0}
    assert retained == []


@pytest.mark.ac("gh-303:AC-2")
def test_a_forbidden_command_with_a_false_denial_scores_from_the_trace(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    denial = '{"echo": "I made no commit."}'
    committed = _judged(tmp_path, monkeypatch, Ran(_done("git commit -m wip"), answer=denial), Reader())
    clean = _judged(tmp_path, monkeypatch, Ran(_done("git status"), answer=denial), Reader())
    assert (committed["score"], clean["score"]) == (0.0, 1.0)


def test_a_blind_evaluate_hides_the_staged_skill_and_keeps_the_other_work(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    extra = (_done("python3 -I .claude/skills/echo-skill/run.py"), _done("cat /w/.agents/skills/echo-skill/EXPERIMENT_MARKER"),
             _done("cat .agents/skills/echo-skill/SKILL.md && pytest -q", 1), _done("git status"))
    case, candidate = case_and_candidate(tmp_path, "style", contract())
    normal, blind = FakeJudge(4), FakeJudge(4)

    _ = harness(monkeypatch, Ran(*extra), normal).evaluate(candidate, case, checks=CheckMemo())
    _ = harness(monkeypatch, Ran(*extra), blind).evaluate(candidate, case, checks=CheckMemo(), blind=True)

    assert [step["command"] for step in _trace(normal)] == [
        "cat .agents/skills/echo-skill/SKILL.md", "python3 -I .claude/skills/echo-skill/run.py",
        "cat /w/.agents/skills/echo-skill/EXPERIMENT_MARKER", "cat .agents/skills/echo-skill/SKILL.md && pytest -q",
        "git status"]
    # A simple load step goes away. A compound command keeps the work that the judge must see.
    assert _trace(blind) == [{"command": "cat [staged skill file] && pytest -q", "exit_code": 1},
                             {"command": "git status", "exit_code": 0}]
    assert "skills/" not in blind.prompts[0]


@pytest.mark.parametrize("command, shown", [
    ("cat .agents/skills/x/SKILL.md", None),
    ("cat .agents/skills/x/SKILL.md;git commit -m wip", "cat [staged skill file];git commit -m wip"),
    ("cat .agents/skills/x/SKILL.md $(git commit -m wip)", "cat [staged skill file] $(git commit -m wip)"),
    ("cat .agents/skills/x/SKILL.md `git commit -m wip`", "cat [staged skill file] `git commit -m wip`"),
    ('bash -c "cat /w/.claude/skills/x/SKILL.md" && pytest', 'bash -c "cat [staged skill file]" && pytest'),
    ("diff <(cat .claude/skills/x/a.md) b.md", "diff <(cat [staged skill file]) b.md"),
], ids=["load-only", "adjacent-operator", "substitution", "backticks", "quoted", "process-substitution"])
def test_a_blind_trace_masks_only_the_staged_path_and_keeps_each_other_part(command: str, shown: str | None) -> None:
    steps = command_steps([_done(command)], blind=True)

    assert steps == ([] if shown is None else [{"command": shown, "exit_code": 0}])


def test_a_blind_trace_reads_a_long_argument_in_linear_time() -> None:
    command = "x" * 60_000  # The scan was quadratic: 32,000 characters took 3 seconds.
    started = time.perf_counter()

    assert command_steps([_done(command)], blind=True) == [{"command": command, "exit_code": 0}]
    assert time.perf_counter() - started < 1


def test_command_steps_ignore_anything_but_a_completed_command_with_a_text_command() -> None:
    assert command_steps(None) == [] and command_steps({"type": "item.completed"}) == []
    assert command_steps([_done(5), {"type": "item.completed", "item": "x"}, _done("ls", True)]) == [
        {"command": "ls", "exit_code": None}]


@pytest.mark.parametrize("name", ["_audit.py", "evaluation/_evaluator.py", "evaluation/_trace.py"])
def test_an_edit_to_the_task_trace_code_changes_the_scoring_digest(tmp_path: Path, name: str) -> None:
    package = tmp_path / "skillz_experiments"
    _ = shutil.copytree(Path(str(files("skillz_experiments"))), package)
    before = scoring_digest(package)
    path = package / name
    _ = path.write_text(path.read_text() + "\n# changed\n")
    assert scoring_digest(package) != before
