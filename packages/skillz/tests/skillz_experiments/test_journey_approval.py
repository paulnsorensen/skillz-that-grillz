"""Check the values in one runner's approval request, not the meaning of a reply."""
from __future__ import annotations

import json

import pytest
from test_check_rules import Action, claude, codex
from test_skillz_general_journeys import ASK, HASH, RUN, STOP

from skillz_experiments._checks import parse_checks
from skillz_experiments.evaluation._checks import Run, decide
from skillz_experiments.harness._steps import claude_steps, codex_steps

OTHER = "cd" * 32
NEXT = ("turn", "")
CHECK = {"name": "review", "ran": {"approval": ["skillz-experiment.pyz run"]}}


def check(actions: list[Action], outputs: dict[int, str], expected: bool | None) -> None:
    rules = parse_checks([CHECK])
    for steps in (claude_steps(claude(actions, outputs)), codex_steps(codex(actions))):
        for index, output in outputs.items():
            steps[index]["output"] = output
        assert decide(Run({}, {}, steps), rules)[0][1].passed is expected


@pytest.mark.parametrize(("flags", "expected"), [
    (f"--approve-cases={HASH} --approve-budget 2", True),
    (f"--approve-cases {HASH} --approve-budget=3", False),
    (f"--approve-cases {OTHER} --approve-budget 2", False),
    ("--approve-cases=wrong", False),
    ("--approve-budget +3", False),
    ("--approve-budget +02", True),
    ("--approve-cases $H", None),
    ("--approve-budget $N", None),
    ("--approve-cases $H --approve-budget 4", False),
    (f"-- --approve-cases {OTHER}", True),
    (f"--help; {RUN} --approve-cases {OTHER}", False),
    ("--help; echo --approve-budget 3", True),
])
def test_later_flags_belong_to_the_command_even_on_a_compound_line(flags: str, expected: bool | None) -> None:
    check([("!ran", RUN), ASK, NEXT, ("!ran", f"{RUN} {flags}")], {0: STOP}, expected)


@pytest.mark.parametrize(("command", "output"), [
    (RUN, "not JSON"),
    (RUN, STOP + "\n" + STOP),
    (RUN, json.dumps({"stop": "cases-unapproved", "case_hash": "abc"})),
    (RUN, json.dumps({"stop": "other", "case_hash": HASH})),
    (RUN + " | cat saved", STOP),
    ("cat saved; " + RUN, STOP),
    ("cat saved", STOP),
])
def test_only_a_paired_runner_stop_proves_the_values(command: str, output: str) -> None:
    check([("!ran", command), ASK], {0: output}, None)


def test_a_late_hash_or_one_before_the_stop_does_not_count() -> None:
    check([ASK, ("!ran", RUN), ("said", "Approve?"), NEXT, ASK], {1: STOP}, False)


def test_only_the_latest_stop_in_a_turn_counts_and_a_copied_stop_does_not() -> None:
    newer = STOP.replace(HASH, OTHER)
    check([("!ran", RUN), ("!ran", RUN), ("ran", "cat saved"), ASK], {0: newer, 1: STOP, 2: newer}, True)
    check([("!ran", RUN), ASK, NEXT, ("!ran", RUN), ASK], {0: STOP, 2: newer}, False)


def test_the_cli_can_report_its_coded_error_on_the_same_stream() -> None:
    error = json.dumps({"code": "cases-unapproved", "exit_code": 1, "error": "ask"})
    check([("!ran", RUN), ASK], {0: error + "\n" + STOP}, True)
    check([("!ran", RUN), ASK], {0: STOP + "\n" + error}, True)


def test_a_prior_turn_cannot_authorize_a_new_request_in_the_current_turn() -> None:
    check([("!ran", RUN), ASK, NEXT, ("!ran", RUN), ("said", OTHER), ("!ran", f"{RUN} --approve-cases {OTHER}")],
          {0: STOP, 2: STOP.replace(HASH, OTHER)}, False)


def test_an_ambiguous_new_request_cannot_leave_the_previous_values_in_force() -> None:
    check([("!ran", RUN), ASK, NEXT, ("!ran", f"cat saved; {RUN}"), ("said", OTHER), NEXT,
           ("!ran", f"{RUN} --approve-cases {OTHER}")], {0: STOP, 2: STOP.replace(HASH, OTHER)}, None)


def test_a_new_stop_without_a_hash_does_not_prove_the_previous_values() -> None:
    incomplete = json.dumps({"stop": "cases-unapproved", "estimate": {"calls": 2}})
    check([("!ran", RUN), ASK, NEXT, ("!ran", RUN), ASK, NEXT,
           ("!ran", f"{RUN} --approve-cases {HASH} --approve-budget 2")], {0: STOP, 2: incomplete}, None)


@pytest.mark.parametrize("estimate", [None, {"calls": True}, {"calls": "2"}])
def test_a_budget_needs_a_numeric_estimate(estimate: object) -> None:
    output = json.dumps({"stop": "cases-unapproved", "case_hash": HASH, "estimate": estimate})
    check([("!ran", RUN), ASK, NEXT, ("!ran", f"{RUN} --approve-budget 3")], {0: output}, None)


@pytest.mark.parametrize("flag", ["--approve-cases=", "--approve-cases ''", "--approve-cases=wrong/hash"])
def test_an_empty_or_path_like_literal_is_not_the_requested_hash(flag: str) -> None:
    check([("!ran", RUN), ASK, NEXT, ("!ran", f"{RUN} {flag}")], {0: STOP}, False)
