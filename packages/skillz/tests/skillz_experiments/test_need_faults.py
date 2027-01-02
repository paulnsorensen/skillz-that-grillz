"""`need` under faults: an interrupt, a reused directory, a rejected candidate, a second error, and the CLI version."""
from __future__ import annotations

import json
from pathlib import Path
from threading import Event, Lock
from typing import cast, final

import pytest
from typing_extensions import override

from _need_skill import FakeNeed, entry, grading, write_grading, write_json, write_skill
from claude_need import need
from skillz_experiments._candidate import Candidate
from skillz_experiments._cases import Case, CodedError
from skillz_experiments.evaluation import CheckMemo, CheckResult
from skillz_experiments.run import Stop, _need, _need_suite, _need_trials

MODEL = "claude-test-model"


def approvals(target: Path, out: Path, **arguments: object) -> dict[str, object]:
    with pytest.raises(Stop) as stopped:
        _ = need(target, out, MODEL, factory=FakeNeed().open, **arguments)  # pyright: ignore[reportArgumentType]
    data = stopped.value.data
    return {"approve_cases": data["suite_hash"], "approve_budget": cast(dict[str, int], data["estimate"])["calls"]}


def measured(target: Path, out: Path, fake: FakeNeed, **arguments: object) -> dict[str, object]:
    return need(target, out, MODEL, live=True, factory=fake.open, **approvals(target, out), **arguments)  # pyright: ignore[reportArgumentType]


def stored(out: Path) -> dict[str, object]:
    return cast(dict[str, object], json.loads((out / "need.json").read_text()))


@final
class Gated(FakeNeed):
    """The first or the second call to start runs on. Each other call blocks until the run sets its `failed` event."""

    def __init__(self, release: Event, *, free: int, raising: int | None = None) -> None:
        super().__init__()
        self.release, self.free, self.raising = release, free, raising
        self.started, self.blocked, self.done = 0, Event(), Event()
        self._count = Lock()

    @override
    def _answer(self, arm: str, case: Case, sent: str) -> dict[str, object]:
        with self._count:
            self.started += 1
            turn = self.started
        if turn == self.raising:
            raise CodedError("isolation-failed", "the second call stops here")
        if turn != self.free:
            if turn == 3:
                self.blocked.set()
            assert self.release.wait(timeout=30)  # A slow host must not let a gated call run on before the release.
        return super()._answer(arm, case, sent)


def released(monkeypatch: pytest.MonkeyPatch) -> Event:
    """Return an event that `run_trials` sets together with its own `failed` event."""
    release = Event()

    class Releasing(Event):
        @override
        def set(self) -> None:
            super().set()
            release.set()

    monkeypatch.setattr(_need_trials, "Event", Releasing)
    return release


def trials_of(tmp_path: Path, harness: FakeNeed, rows: list[dict[str, object]]) -> None:
    target = write_skill(tmp_path, [entry("c1"), entry("c2")])
    suite = _need_suite.load(target)
    _need_trials.run_trials(harness, Candidate.capture(target, [], suite.contract), suite, rows, CheckMemo())


@pytest.mark.ac("gh-933:AC-4")
def test_an_error_in_a_worker_starts_no_later_trial_and_keeps_the_finished_one(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    harness = Gated(released(monkeypatch), free=0, raising=2)
    rows: list[dict[str, object]] = []

    with pytest.raises(CodedError, match="the second call stops here"):
        trials_of(tmp_path, harness, rows)

    assert (harness.started, len(rows)) == (2, 1)


@pytest.mark.ac("gh-933:AC-4")
def test_an_interrupted_wait_starts_no_later_trial_and_keeps_the_finished_ones(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    harness = Gated(released(monkeypatch), free=1)
    rows: list[dict[str, object]] = []

    def interrupted(_futures: object) -> None:
        assert harness.blocked.wait(timeout=5)  # Call 1 finished, and calls 2 and 3 are in flight.
        raise KeyboardInterrupt

    monkeypatch.setattr(_need_trials, "wait", interrupted)

    with pytest.raises(KeyboardInterrupt):
        trials_of(tmp_path, harness, rows)

    assert (harness.started, len(rows)) == (3, 3)


@final
class Voided(FakeNeed):
    """The skill trial raises. A control trial waits for the run to stop, then reports that it touched a skill."""

    def __init__(self, release: Event) -> None:
        super().__init__(control={"score": None, "status": "control-contaminated", "touched": []})
        self.release, self.entered = release, Event()

    @override
    def _answer(self, arm: str, case: Case, sent: str) -> dict[str, object]:
        if arm == "skill":
            assert self.entered.wait(timeout=30)  # The control trial is in flight before the run stops.
            raise CodedError("isolation-failed", "the skill trial stops here")
        self.entered.set()
        assert self.release.wait(timeout=30)
        return super()._answer(arm, case, sent)


@pytest.mark.ac("gh-933:AC-41")
def test_a_voided_control_trial_does_not_run_again_after_the_run_stops(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    harness = Voided(released(monkeypatch))
    rows: list[dict[str, object]] = []

    with pytest.raises(CodedError, match="the skill trial stops here"):
        trials_of(tmp_path, harness, rows)

    assert [call[0] for call in harness.calls] == ["control"]
    assert [row["status"] for row in rows] == ["control-contaminated"]


@final
class LateFirst(FakeNeed):
    """The first submitted trial fails, but only after the second one failed."""

    def __init__(self, release: Event) -> None:
        super().__init__()
        self.release, self.entered = release, Event()

    @override
    def _answer(self, arm: str, case: Case, sent: str) -> dict[str, object]:
        if arm == "skill":
            self.entered.set()
            assert self.release.wait(timeout=5)
            raise CodedError("isolation-failed", "the later error")
        assert self.entered.wait(timeout=5)
        raise CodedError("isolation-failed", "the first error")


@pytest.mark.ac("gh-933:AC-4")
def test_two_failed_trials_raise_the_error_that_came_first(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(CodedError, match="the first error"):
        trials_of(tmp_path, LateFirst(released(monkeypatch)), [])


@pytest.mark.parametrize("changed", ["model", "harness", "effort", "suite", "skill"])
def test_a_complete_directory_returns_its_result_only_to_the_same_request(tmp_path: Path, changed: str) -> None:
    target, out = write_skill(tmp_path, prompts={"c1": "Write it."}), tmp_path / "run"
    _ = measured(target, out, FakeNeed())
    before, fake, model = stored(out), FakeNeed(), MODEL
    arguments: dict[str, object] = {"factory": fake.open}
    if changed == "model":
        model = "claude-other-model"
    elif changed == "harness":
        arguments["adapter"] = "codex"
    elif changed == "effort":
        arguments = {"effort": "high"}  # A factory takes no --effort.
    elif changed == "suite":
        rows = grading(target)
        rows["c1"]["control_prompt"] = "Write it again."
        write_grading(target, rows)
    else:
        with (target / "SKILL.md").open("a") as skill:
            _ = skill.write("One more rule.\n")

    with pytest.raises(CodedError) as error:
        _ = need(target, out, model, **arguments)  # pyright: ignore[reportArgumentType]

    assert error.value.code == "run-directory-in-use"
    assert "holds another `need` run" in str(error.value)
    assert changed in str(error.value).split("these differ: ")[1].split(";")[0].split(", ")
    assert fake.opened == 0 and stored(out) == before


@final
class Rejected(FakeNeed):
    def __init__(self, kind: str) -> None:
        super().__init__()
        self.kind, self.preflights = kind, 0

    @override
    def check_candidate(self, candidate: object) -> CheckResult:
        del candidate
        return CheckResult(False, "the frontmatter is broken", self.kind)  # pyright: ignore[reportArgumentType]

    @override
    def preflight(self, recorded: dict[str, object] | None = None) -> dict[str, object]:
        self.preflights += 1
        return super().preflight(recorded)


@pytest.mark.parametrize("kind, code", [
    ("fail", "baseline-contract-rejected"), ("timeout", "baseline-check-timeout")])
def test_a_rejected_candidate_stops_as_a_baseline_does_before_any_call(tmp_path: Path, kind: str, code: str) -> None:
    out, fake = tmp_path / "run", Rejected(kind)

    with pytest.raises(Stop) as stopped:
        _ = measured(write_skill(tmp_path), out, fake)

    assert stopped.value.code == code and stopped.value.data["detail"] == "the frontmatter is broken"
    assert "resume" not in cast(str, stopped.value.data["next"])
    assert (fake.calls, fake.preflights, fake.closed) == ([], 0, 1)
    assert stored(out)["error"] == code


@final
class BrokenClose(FakeNeed):
    @override
    def close(self) -> None:
        raise RuntimeError("close failed")


def test_a_close_error_does_not_replace_the_first_error(tmp_path: Path) -> None:
    out = tmp_path / "run"

    with pytest.raises(CodedError, match="the fake stops here"):
        _ = measured(write_skill(tmp_path), out, BrokenClose(fail_after=0))

    assert stored(out)["error"] == "isolation-failed"


@final
class CodedClose(FakeNeed):
    def __init__(self, code: str) -> None:
        super().__init__()
        self.code = code

    @override
    def close(self) -> None:
        raise CodedError(self.code, "the login changed")


@pytest.mark.ac("gh-933:AC-4")
@pytest.mark.parametrize("code", ["credential-refreshed", "credential-rotated"])
def test_a_close_notice_keeps_the_finished_result(tmp_path: Path, code: str) -> None:
    out = tmp_path / "run"

    result = measured(write_skill(tmp_path), out, CodedClose(code), keep=False)

    assert result["phase"] == "complete" and stored(out) == result
    assert result["close_warning"] == {"code": code, "message": "the login changed"}


def test_a_terminal_close_error_fails_the_run(tmp_path: Path) -> None:
    out = tmp_path / "run"

    with pytest.raises(CodedError, match="the login changed"):
        _ = measured(write_skill(tmp_path), out, CodedClose("credential-changed"))

    assert (stored(out)["phase"], stored(out)["error"]) == ("failed", "credential-changed")


@pytest.mark.ac("gh-933:AC-4")
def test_an_error_in_the_report_keeps_the_paid_trials(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    out = tmp_path / "run"

    def broken(*_: object) -> str:
        raise RuntimeError("the report failed")

    monkeypatch.setattr(_need, "render", broken)

    with pytest.raises(RuntimeError, match="the report failed"):
        _ = measured(write_skill(tmp_path), out, FakeNeed())

    assert (stored(out)["phase"], stored(out)["error"]) == ("failed", "RuntimeError")
    assert len(cast(list[object], stored(out)["trials"])) == 4


@pytest.mark.ac("gh-933:AC-18")
@pytest.mark.parametrize("rejection", [{"status": "activation-rejected"}, {}], ids=["judged", "exact-json"])
def test_a_skill_trial_that_skipped_the_helper_is_a_failed_presence_control(
        tmp_path: Path, rejection: dict[str, object]) -> None:
    fake = FakeNeed(skill={"score": 0.0, "loaded": True, "helper_executed": False} | rejection)

    result = measured(write_skill(tmp_path), tmp_path / "run", fake)

    rows = cast(list[dict[str, object]], result["trials"])
    assert [(row["status"], row["score"]) for row in rows if row["arm"] == "skill"] == [("helper-skipped", None)] * 2
    record = cast(dict[str, object], result["record"])
    assert record["controls"] == {"presence": {"passed": 0, "total": 2}, "absence": {"passed": 2, "total": 2},
                                  "grading": {"passed": 2, "total": 2}}
    assert (record["answer"], record["reason"]) == ("unclear", "a presence control failed in 1 of 1 family")
    assert fake.blind == [True, True]  # The judge of each skill trial does not see the load step.


@pytest.mark.parametrize("fault", [{"gate_fault": "timeout"}, {"gate_fault": "invalid-output"}, {"status": "capture-failed"}],
                         ids=["gate-timeout", "gate-output", "capture"])
def test_a_trial_whose_grader_reached_no_verdict_has_no_score(tmp_path: Path, fault: dict[str, object]) -> None:
    result = measured(write_skill(tmp_path), tmp_path / "run", FakeNeed(control={"score": 0.0} | fault))

    rows = [row for row in cast(list[dict[str, object]], result["trials"]) if row["arm"] == "control"]
    assert [(row["status"], row["score"]) for row in rows] == [("grader-failed", None)] * 2
    assert [row["fault"] for row in rows] == [next(iter(fault.values()))] * 2
    record = cast(dict[str, object], result["record"])
    assert cast(dict[str, object], record["controls"])["grading"] == {"passed": 2, "total": 4}
    assert (record["answer"], record["reason"]) == ("unclear", "a grading control failed in 1 of 1 family")


def built_in(monkeypatch: pytest.MonkeyPatch, fake: FakeNeed) -> None:
    """Run the built-in harness path with no supplied factory, and give it `fake` in place of a real harness."""
    def selected(configuration: object, _target: Path) -> object:
        return configuration

    def opened(*_: object) -> FakeNeed:
        return fake

    monkeypatch.setattr(_need, "select_install", selected)
    monkeypatch.setattr(_need, "_open", opened)


def judged_by(target: Path, out: Path, judge: str | None) -> dict[str, object]:
    with pytest.raises(Stop) as stopped:
        _ = need(target, out, MODEL, judge_model=judge)
    calls = cast(dict[str, int], stopped.value.data["estimate"])["calls"]
    return need(target, out, MODEL, judge_model=judge, live=True,
                      approve_cases=cast(str, stopped.value.data["suite_hash"]), approve_budget=calls)


@pytest.mark.ac("gh-933:AC-19")
@pytest.mark.parametrize("judge, recorded", [("claude-judge", "claude-judge"), (None, MODEL)],
                         ids=["named", "follows-model"])
def test_the_judge_model_is_part_of_the_identity_of_a_run(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, judge: str | None, recorded: str) -> None:
    target, out = write_skill(tmp_path), tmp_path / "run"
    built_in(monkeypatch, FakeNeed())

    result = judged_by(target, out, judge)

    assert cast(dict[str, object], result["record"])["judge_model"] == recorded
    assert need(target, out, MODEL, judge_model=judge) == result
    with pytest.raises(CodedError, match="these differ: judge;") as error:
        _ = need(target, out, MODEL, judge_model="claude-other-judge")
    assert error.value.code == "run-directory-in-use"


@pytest.mark.ac("gh-933:AC-18")
@pytest.mark.parametrize("adapter, skill, control, fact, recorded", [
    ("claude", None, None, None, None),
    ("claude", "2.0.1", "2.0.0", None, "2.0.0+2.0.1"),
    ("claude", None, None, "codex-cli 9", None),
    ("codex", None, None, "codex-cli 9", "codex-cli 9"),
], ids=["unreported", "trials", "codex-judge-only", "codex"])
def test_the_record_holds_the_host_cli_version_only_when_the_adapter_reports_it(
        tmp_path: Path, adapter: str, skill: str | None, control: str | None, fact: str | None,
        recorded: str | None) -> None:
    fake = FakeNeed(skill={"cli_version": skill} if skill else None,
                    control={"cli_version": control} if control else None)
    if fact:
        fake.run_facts = {"codex_version": fact}

    result = measured(write_skill(tmp_path), tmp_path / "run", fake, adapter=adapter)

    assert cast(dict[str, object], result["record"])["cli_version"] == recorded


@pytest.mark.ac("gh-933:AC-20")
@pytest.mark.parametrize("earlier, current, listed", [
    ("1.0", None, False), (None, "1.0", False), ("1.0", "2.0", True)])
def test_the_cli_version_differs_only_when_both_records_hold_one(
        tmp_path: Path, earlier: str | None, current: str | None, listed: bool) -> None:
    target = write_skill(tmp_path)

    def run(name: str, model: str, version: str | None) -> dict[str, object]:
        replaced: dict[str, object] = {"model": model}
        if version:
            replaced["cli_version"] = version
        return measured(target, tmp_path / name, FakeNeed(skill=replaced))

    first = run("first", "claude-old", earlier)["record"]
    write_json(target / "evals/need.json", {"version": 1, "records": [first]})

    comparison = cast(dict[str, object], run("second", "claude-new", current)["comparison"])

    assert ("cli-version" in cast(list[str], comparison["differs"])) is listed
