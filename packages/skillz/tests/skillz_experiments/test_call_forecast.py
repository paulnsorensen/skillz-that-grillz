"""The expected call count beside the approved ceiling, and the cost drivers that a baseline report holds."""
from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple, cast

import pytest

from claude_run import run
from in_process_claude import MARKER
from skillz_experiments._cases import mapping
from skillz_experiments._records import read, write
from skillz_experiments.harness import Configuration
from skillz_experiments.harness._claude import ClaudeCode
from skillz_experiments.run import Stop
from test_journey import fake_claude

MODEL = "claude-test-model"
GATE = ["python3", "-I", "-c", 'import json;print(json.dumps({"score": 1}))']
PREFLIGHT, TRIALS, MAX_TURNS = 6, 2, 5
SHORTEST, TWO_TURNS, WORST = 3, 5, 2 * MAX_TURNS + 1

pytestmark = pytest.mark.usefixtures("host_login", "claude_in_process", "headroom_off")


class Journeys(NamedTuple):
    """A target with drafted journey cases, and a configuration whose roles all run on the fake Claude."""

    target: Path
    cases: list[dict[str, object]]
    configuration: Configuration

    def draft(self, out: Path) -> Path:
        out.mkdir(mode=0o700)
        _ = (out / "cases.draft.json").write_text(json.dumps(self.cases))
        return out

    def preview(self, out: Path, **approved: object) -> Stop:
        with pytest.raises(Stop) as stop:
            _ = run(self.target, out, MODEL, configuration=self.configuration, **approved)  # pyright: ignore[reportArgumentType]
        return stop.value

    def finish(self, out: Path) -> dict[str, object]:
        shown = self.preview(out).data
        return run(self.target, out, MODEL, configuration=self.configuration, live=True, approve_cases=cast(str, shown["case_hash"]),
                   approve_budget=cast(int, mapping(shown["estimate"])["ceiling_calls"]))


@pytest.fixture
def journeys(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, make_target: Callable[..., Path],
             write_draft: Callable[..., list[str]]) -> Journeys:
    def sandbox(self: ClaudeCode, workspace: Path, argv: list[str], seconds: int | None = None) -> tuple[int, str, str]:
        del self, workspace, seconds
        return 0, '{"score": 1}' if argv == GATE else "isolation-ok\n", ""

    monkeypatch.setattr(ClaudeCode, "sandbox", sandbox)
    target = make_target(tmp_path)
    for path in (target / "SKILL.md", target / "evals/autoimprove.json"):
        _ = path.write_text(path.read_text().replace("echo-skill", "skillz"))
    write(target / "evals/autoimprove.json", read(target / "evals/autoimprove.json") | {
        "kinds": {"journey": {"grader": "journey", "argv": GATE, "rubric": "Grade the talk."}}})
    _ = write_draft(tmp_path / "draft")
    cases = cast(list[dict[str, object]], json.loads((tmp_path / "draft/cases.draft.json").read_text()))
    for case in cases:
        case |= {"kind": "journey", "brief": "wants a plan", "max_turns": MAX_TURNS, "expected": {
            "must": ["a plan"], **cast(dict[str, object], case["expected"])}}
    executable = fake_claude(tmp_path, "two-turns")
    executable.with_name(executable.name + MARKER).touch()  # Only a live conversation starts a process.
    config = tmp_path / "harness.json"
    _ = config.write_text(json.dumps({"schema_version": 1, "adapter": "claude", "command": [str(executable)]}))
    (tmp_path / "runs").mkdir()
    return Journeys(target.rename(target.with_name("skillz")), cases, Configuration.load(config, MODEL))


def forecast(stop: Stop) -> dict[str, object]:
    estimate = mapping(stop.data["estimate"])
    return {key: estimate[key] for key in ("expected_calls", "expected_from", "ceiling_calls", "ceiling_from")}


@pytest.mark.ac("gh-919:AC-1")
@pytest.mark.ac("gh-919:AC-2")
def test_the_preview_shows_the_shortest_path_beside_the_ceiling_and_approves_only_the_ceiling(
        tmp_path: Path, journeys: Journeys) -> None:
    out = journeys.draft(tmp_path / "runs/first")
    trials = TRIALS * len(journeys.cases)

    stop = journeys.preview(out)

    shown, estimate = forecast(stop), mapping(stop.data["estimate"])
    assert (shown["expected_calls"], shown["ceiling_calls"]) == (PREFLIGHT + SHORTEST * trials, PREFLIGHT + WORST * trials)
    assert shown["ceiling_calls"] == estimate["calls"]
    assert "no finished run" in cast(str, shown["expected_from"]) and "first agent turn" in cast(str, shown["expected_from"])
    assert "turn limit" in cast(str, shown["ceiling_from"]) and "--approve-budget" in cast(str, shown["ceiling_from"])

    refused = journeys.preview(out, approve_cases=stop.data["case_hash"], approve_budget=shown["expected_calls"])
    assert refused.code == "budget-unapproved" and forecast(refused) == shown
    prepared = journeys.preview(out, approve_cases=stop.data["case_hash"], approve_budget=1000)
    assert prepared.code == "live-required"
    record = read(out / "run.json")
    assert mapping(record["budget"])["maximum"] == shown["ceiling_calls"]
    assert "expected_calls" not in mapping(record["estimate"])


@pytest.mark.ac("gh-919:AC-3")
def test_a_rerun_expects_the_calls_of_the_finished_run_of_the_same_cases(tmp_path: Path, journeys: Journeys) -> None:
    first = journeys.finish(journeys.draft(tmp_path / "runs/first"))
    second = journeys.draft(tmp_path / "runs/second")

    shown = forecast(journeys.preview(second))
    actual = journeys.finish(second)["calls"]

    trials = TRIALS * len(journeys.cases)
    assert actual == first["calls"] == PREFLIGHT + TWO_TURNS * trials
    assert abs(cast(int, shown["expected_calls"]) - cast(int, actual)) <= 0.25 * cast(int, actual)
    assert shown["expected_calls"] == actual and shown["ceiling_calls"] == PREFLIGHT + WORST * trials
    assert f"{trials} finished trials" in cast(str, shown["expected_from"]) and "first" in cast(str, shown["expected_from"])

    # A run that did not finish, holds other cases, or is not readable is no evidence.
    (tmp_path / "alone").mkdir()
    source = tmp_path / "runs/first"
    record, cases = read(source / "run.json"), read(source / "cases.json")
    third = journeys.draft(tmp_path / "alone/third")
    sibling = tmp_path / "alone/sibling"
    sibling.mkdir()
    unfinished = {key: value for key, value in record.items() if key != "headroom"}
    for run_json, cases_json, used in ((record, cases, True), (unfinished, cases, False),
                                       (record, cases | {"approved_hash": "0" * 64}, False), (record | {"outcomes": 3}, cases, False)):
        write(sibling / "run.json", run_json)
        write(sibling / "cases.json", cases_json)
        expected = forecast(journeys.preview(third))["expected_calls"]
        assert expected == PREFLIGHT + (TWO_TURNS if used else SHORTEST) * trials
    _ = (sibling / "run.json").write_text("{")
    assert forecast(journeys.preview(third))["expected_calls"] == PREFLIGHT + SHORTEST * trials


@pytest.mark.ac("gh-919:AC-1")
def test_the_baseline_report_holds_the_calls_and_the_tokens_that_drive_the_cost_of_each_case(
        tmp_path: Path, journeys: Journeys) -> None:
    report = journeys.finish(journeys.draft(tmp_path / "runs/first"))

    rows = [mapping(row) for row in mapping(report["cases"]).values()]
    # The fake reports 15 uncached input tokens and 7 output tokens for each call.
    assert [(row["calls"], row["task_tokens"], row["judge_tokens"]) for row in rows] == [
        ([TWO_TURNS] * TRIALS, [44] * TRIALS, [22] * TRIALS)] * len(journeys.cases)
    spent = sum(sum(cast(list[int], row["calls"])) for row in rows)
    assert report["calls"] == PREFLIGHT + spent
