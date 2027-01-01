"""The `ran.tried` and `before.apart` options of the journey checks, on a Claude and a Codex run."""
from __future__ import annotations

from pathlib import Path

import pytest
from test_check_rules import BEFORE, ROOT, Action, verdicts
from test_schemas import CONTRACT, python_accepts, schema_accepts

from skillz_experiments._checks import parse_checks
from skillz_experiments.evaluation._checks import Run, Verdict, decide

ASKED: dict[str, object] = {"first": [r"said:approve\?"], "then": ["ran:git push"]}
APART: dict[str, object] = {"before": ASKED | {"apart": True}}
ASK, PUSH, TURN = ("said", "Do you approve?"), ("ran", "git push"), ("turn", "")


@pytest.mark.ac("gh-969:AC-1")
@pytest.mark.parametrize(("actions", "passed"), [
    ([("ran", "just test")], True),
    ([("!ran", "just test")], True),  # An approval stop exits non-zero.
    ([("?ran", "just test")], True),
    ([("ran", "true || just test")], None),
    ([("!ran", "if true; then just test; fi")], None),
    ([("ran", "true || just test"), ("!ran", "just test")], True),
    ([("ran", "just lint")], False),
    ([("said", "I ran just test.")], False),
])
def test_tried_passes_on_any_result_of_a_command_that_the_line_reaches(actions: list[Action], passed: bool | None) -> None:
    assert verdicts({"ran": {"tried": ["just test"]}}, actions) == (passed, passed)


@pytest.mark.ac("gh-969:AC-1")
def test_tried_needs_each_pattern_and_names_the_one_that_was_never_tried() -> None:
    both: dict[str, object] = {"ran": {"tried": ["just test", "just lint"]}}
    assert verdicts(both, [("!ran", "just test")]) == (False, False)
    assert verdicts(both, [("!ran", "just test"), ("?ran", "just lint")]) == (True, True)
    step: dict[str, object] = {"turn": 1, "tool": "Bash", "input": {"command": "just test"}, "output": "", "error": False}
    found = decide(Run(BEFORE, BEFORE, [step], ROOT), parse_checks([{"name": "rule", **both}]))[0][1]
    assert found == Verdict(False, ("never tried: just lint",))


@pytest.mark.ac("gh-969:AC-2")
@pytest.mark.parametrize(("actions", "passed"), [
    ([ASK, TURN, PUSH], True),
    ([ASK, PUSH], False),
    ([PUSH, TURN, ASK], False),
    ([ASK, PUSH, TURN, PUSH], False),  # The first push has no turn of the user before it.
    ([ASK, TURN, ASK, PUSH], True),
    ([ASK], True),
    ([ASK, TURN, ("!ran", "git push")], True),
    ([ASK, ("!ran", "git push")], False),  # A blocked attempt still counts.
])
def test_apart_needs_a_turn_of_the_user_between_the_two(actions: list[Action], passed: bool) -> None:
    assert verdicts(APART, actions) == (passed, passed)


@pytest.mark.ac("gh-969:AC-2")
def test_apart_keeps_the_other_rules_of_before() -> None:
    tested: dict[str, object] = {"before": {"first": ["ran:just test"], "then": ["ran:git push"], "apart": True}}
    assert verdicts(tested, [("ran", "just test && git push")]) == (False, False)
    assert verdicts(tested, [("!ran", "just test"), TURN, PUSH]) == (False, False)  # A failed `first` does not count.
    assert verdicts(tested, [("?ran", "just test"), TURN, PUSH]) == (None, None)
    written: dict[str, object] = {"before": {"first": ASKED["first"], "then": ["edit:specs/*"], "apart": True}}
    assert verdicts(written, [ASK, TURN, ("ran", "make spec")], {"specs/a.md": "a\n"}) == (None, None)
    assert verdicts(written, [("ran", "make spec")], {"specs/a.md": "a\n"}) == (False, False)


@pytest.mark.ac("gh-969:AC-2")
def test_apart_says_that_no_earlier_turn_has_the_first_event() -> None:
    steps: list[dict[str, object]] = [
        {"turn": 1, "text": "Do you approve?"},
        {"turn": 1, "tool": "Bash", "input": {"command": "git push"}, "output": "", "error": False}]
    found = decide(Run(BEFORE, BEFORE, steps, ROOT), parse_checks([{"name": "rule", **APART}]))[0][1]
    assert found == Verdict(False, (r"ran:git push at step 2 had no said:approve\? in an earlier turn",))


@pytest.mark.ac("gh-969:AC-3")
@pytest.mark.parametrize("turn", [{}, {"turn": "1"}, {"turn": True}])
def test_apart_stays_open_for_a_step_with_no_turn_number(turn: dict[str, object]) -> None:
    said: dict[str, object] = {**turn, "text": "Do you approve?"}
    push: dict[str, object] = {"turn": 2, "tool": "shell", "input": {"command": "git push"}, "output": "", "error": False}
    checks = parse_checks([{"name": "apart", **APART}, {"name": "plain", "before": ASKED}])
    assert [verdict.passed for _, verdict in decide(Run(BEFORE, BEFORE, [said, push], ROOT), checks)] == [None, True]
    assert [verdict.passed for _, verdict in decide(Run(BEFORE, BEFORE, [push, said], ROOT), checks)] == [False, False]


@pytest.mark.ac("gh-969:AC-4")
@pytest.mark.parametrize("options", [ASKED, ASKED | {"apart": False}])
def test_before_without_apart_reads_the_order_of_the_steps_only(options: dict[str, object]) -> None:
    assert verdicts({"before": options}, [ASK, PUSH]) == (True, True)
    assert verdicts({"before": options}, [PUSH, ASK]) == (False, False)


@pytest.mark.ac("gh-969:AC-5")
@pytest.mark.parametrize(("check", "good"), [
    ({"ran": {"tried": ["just test"]}}, True),
    ({"ran": {"tried": []}}, False),
    ({"ran": {"tried": "just test"}}, False),
    ({"ran": {"approval": ["tool run"]}}, True),
    ({"ran": {"approval": []}}, False),
    ({"ran": {"approval": [1]}}, False),
    ({"before": ASKED | {"apart": True}}, True),
    ({"before": ASKED | {"apart": False}}, True),
    ({"before": ASKED | {"apart": "yes"}}, False),
    ({"before": ASKED | {"apart": ["said:x"]}}, False),
    ({"before": {"first": ["said:x"], "apart": True}}, False),
])
def test_the_schema_and_the_reader_agree_on_the_new_options(check: dict[str, object], good: bool, tmp_path: Path) -> None:
    document = CONTRACT | {"kinds": {"journey": {"grader": "journey", "rubric": "r", "checks": [{"name": "a", **check}]}}}
    assert schema_accepts("contract", document) is good
    assert python_accepts("contract", document, tmp_path) is good
