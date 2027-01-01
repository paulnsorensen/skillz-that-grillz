"""`need --kind journey` on a fake Claude: what the control conversation gets, and which checks give the score."""
from __future__ import annotations

from pathlib import Path
from typing import cast

import pytest

from _need_journey_skill import MODEL, lines, write_journey_skill
from _need_skill import write_json
from skillz_experiments._cases import CodedError
from skillz_experiments.evaluation import Reply, Transcript
from skillz_experiments.harness import Configuration
from skillz_experiments.harness._claude import ClaudeCode
from skillz_experiments.run import Stop, _need
from test_journey import contract, fake_claude, harness, journey_case, received

pytestmark = pytest.mark.usefixtures("host_login")

LOADS: dict[str, object] = {"name": "loads", "skill": {"needs": ["skillz"]}}


def run_journeys(tmp_path: Path, checks: list[dict[str, object]]) -> tuple[dict[str, object], Path]:
    target, out = write_journey_skill(tmp_path, checks=checks), tmp_path / "run"
    executable = fake_claude(tmp_path, "control")
    config = tmp_path / "harness.json"
    write_json(config, {"schema_version": 1, "adapter": "claude", "command": [str(executable)]})
    configuration = Configuration.load(config, MODEL)
    with pytest.raises(Stop) as stopped:
        _ = _need.need(target, out, MODEL, configuration=configuration, kinds=("journey",))
    result = _need.need(target, out, MODEL, live=True, configuration=configuration, kinds=("journey",),
                        approve_cases=cast(str, stopped.value.data["suite_hash"]),
                        approve_budget=cast(dict[str, int], stopped.value.data["estimate"])["calls"])
    return result, executable


def scores(result: dict[str, object]) -> dict[str, set[tuple[object, object]]]:
    rows = cast(list[dict[str, object]], result["trials"])
    return {arm: {(row["status"], row["score"]) for row in rows if row["arm"] == arm} for arm in ("skill", "control")}


@pytest.mark.ac("gh-933:AC-30")
def test_the_control_conversation_stages_no_skill_and_holds_no_load_instruction(tmp_path: Path) -> None:
    result, executable = run_journeys(tmp_path, [])

    streams = [call for call in lines(executable.with_name("claude.log"))
               if "--input-format" in cast(list[str], call["argv"]) and "--model" in cast(list[str], call["argv"])]
    staged = sorted(".claude/skills/skillz/SKILL.md" in cast(dict[str, str], call["staged"]) for call in streams)
    assert staged == [False, False, True, True]
    messages = [cast(str, row["message"]) for row in lines(executable.with_name("claude.journey.log"))]
    loading = [text for text in messages if "load_marker" in text or "SKILL.md" in text or "/skillz" in text]
    assert len(loading) == 2 and len(messages) == 4  # Only the two skill conversations hold a load instruction.
    assert [row["status"] for row in cast(list[dict[str, object]], result["trials"])] == ["scored"] * 4


@pytest.mark.ac("gh-933:AC-31")
def test_a_check_that_names_the_skill_changes_the_score_of_neither_arm(tmp_path: Path) -> None:
    result, _ = run_journeys(tmp_path, [LOADS, {"name": "answers", "reply": {"has": "agent-1"}}])

    by_arm = scores(result)
    assert by_arm["skill"] == by_arm["control"]
    [(status, score)] = by_arm["control"]
    assert status == "scored" and cast(float, score) > 0


@pytest.mark.ac("gh-933:AC-31")
def test_a_check_that_does_not_name_the_skill_grades_both_arms(tmp_path: Path) -> None:
    result, _ = run_journeys(tmp_path, [{"name": "never", "reply": {"has": "NEVER_SAID"}}])

    assert scores(result) == {"skill": {("scored", 0.0)}, "control": {("scored", 0.0)}}


def test_the_judge_of_the_skill_arm_does_not_see_the_staged_skill_directory(tmp_path: Path) -> None:
    _, executable = run_journeys(tmp_path, [])

    judged = [cast(str, call["prompt"]) for call in lines(executable.with_name("claude.log"))
              if '"criteria"' in " ".join(cast(list[str], call["argv"]))]
    assert len(judged) == 4 and not any(".agents/skills/" in prompt or ".claude/skills/" in prompt for prompt in judged)


@pytest.mark.ac("gh-933:AC-30")
def test_a_journey_row_and_record_hold_the_model_and_cli_version_that_claude_reports(tmp_path: Path) -> None:
    result, _ = run_journeys(tmp_path, [])

    rows = cast(list[dict[str, object]], result["trials"])
    assert {(row["arm"], row.get("model"), row.get("cli_version")) for row in rows} == {
        ("skill", "claude-observed", "9.8.7"), ("control", "claude-observed", "9.8.7")}
    record = cast(dict[str, object], result["record"])
    assert (record["observed_model"], record["cli_version"]) == ("claude-observed", "9.8.7")


@pytest.mark.ac("gh-933:AC-30")
def test_the_control_initial_foreign_skill_stops_before_simulation(tmp_path: Path) -> None:
    executable = fake_claude(tmp_path, "journey-control-foreign")
    session = harness(tmp_path, executable)
    case, _ = journey_case(tmp_path, contract(), 2)
    calls: list[Transcript] = []

    def simulate(transcript: Transcript) -> Reply:
        calls.append(transcript)
        return Reply("next", False)

    try:
        task = session.transports["task"]
        assert isinstance(task, ClaudeCode)
        with pytest.raises(CodedError, match="intruder-skill") as caught:
            _ = task.converse("first request", None, case, False, simulate)
    finally:
        session.close()

    assert caught.value.code == "isolation-failed"
    assert not calls and received(executable) == ["first request"]
