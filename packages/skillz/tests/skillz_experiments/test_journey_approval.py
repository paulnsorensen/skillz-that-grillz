"""Check the values in one runner's approval request, not the meaning of a reply."""
from __future__ import annotations

import json

import pytest
from test_check_rules import Action, claude, codex
from test_skillz_general_journeys import ASK, HASH, RUN, STOP

from skillz_experiments._cases import digest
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


@pytest.mark.parametrize("across_turns", [False, True])
def test_only_a_reply_after_completion_can_show_the_requested_hash(across_turns: bool) -> None:
    read, loaded, call, result, reply, end, question = claude(
        [("read", "notes.md"), ("!ran", RUN), ASK, NEXT, ("said", "Approve?")], {1: STOP})
    steps = claude_steps([call, reply, *([end] if across_turns else []), result, question])
    rules = parse_checks([CHECK])
    assert decide(Run({}, {}, steps), rules)[0][1].passed is False
    assert [step.get("order") for step in steps] == ["overlap", "overlap", None]
    assert steps[0]["text"] == ASK[1] and steps[1]["output"] == STOP
    assert steps[1]["turn"] == 1
    timely = claude_steps([call, result, reply, end])
    assert decide(Run({}, {}, timely), rules)[0][1].passed is True
    prefixed = claude_steps([read, loaded, call, reply, result, question])
    assert decide(Run({}, {}, prefixed), rules)[0][1].passed is False


def test_a_result_after_a_turn_boundary_does_not_make_the_reply_late() -> None:
    call, result, end, reply = claude([("!ran", RUN), NEXT, ASK], {0: STOP})
    steps = claude_steps([call, end, result, reply])
    assert decide(Run({}, {}, steps), parse_checks([CHECK]))[0][1].passed is None


def test_ambiguous_ids_and_concurrent_calls_do_not_prove_a_missing_reply() -> None:
    first, result, second, other = claude([("!ran", RUN), ("!ran", RUN)], {0: STOP, 1: STOP})
    for events in ([first, result, result], [first, first, result], [first, second, other, result]):
        assert decide(Run({}, {}, claude_steps(events)), parse_checks([CHECK]))[0][1].passed is None


def test_a_codex_message_completed_before_the_stop_cannot_answer_it() -> None:
    call, _, start, reply, other, _, late_start, late_reply = codex([("!ran", RUN), ASK, ("!ran", RUN), ASK])
    result: dict[str, object] = {"method": "item/completed", "params": {"turnId": "1", "item": {
        "type": "commandExecution", "id": "i0", "command": RUN, "exitCode": 1, "aggregatedOutput": STOP}}}
    rules = parse_checks([CHECK])
    steps = codex_steps([call, start, reply, result])
    assert decide(Run({}, {}, steps), rules)[0][1].passed is False
    for events in ([call, start, result, reply], [call, other, start, reply, result],
                   [call, other, result, start, reply], [call, call, start, reply, result]):
        assert decide(Run({}, {}, codex_steps(events)), rules)[0][1].passed is None
    assert decide(Run({}, {}, codex_steps([call, result, start, reply, other])), rules)[0][1].passed is True
    repeated = codex_steps([call, start, reply, result, late_start, late_reply])
    assert decide(Run({}, {}, repeated), rules)[0][1].passed is None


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


def received(key: str = HASH, calls: int = 2) -> str:
    return json.dumps({"stop": "live-required", "approval_input": {"cases_digest": digest(key), "budget": calls}})


@pytest.mark.parametrize(("output", "expected"), [
    (received(), True),
    (received(OTHER), False),
    (received(calls=3), False),
    (received() + '\n{"code":"live-required","exit_code":1}', True),
    ('{"code":"wrong","exit_code":1}\n' + received(), None),
    (received() + "\n" + received(), None),
    (json.dumps({"phase": "complete", "approval_input": {"cases_digest": digest(HASH), "budget": 2}}, indent=2), True),
    (received().replace(digest(HASH), "bad"), None),
    (received().replace('"budget": 2', '"budget": true'), None),
    (received(OTHER).replace('"budget": 2', '"budget": false'), None),
    (received(calls=3).replace(digest(HASH), "bad"), None),
    (received().replace('"stop":', '"unrelated":'), None),
])
def test_the_paired_runner_result_proves_the_expanded_inputs(output: str, expected: bool | None) -> None:
    check([("!ran", RUN), ASK, NEXT, ("!ran", f'{RUN} --approve-cases "$H" --approve-budget=$N')],
          {0: STOP, 2: output}, expected)


def test_mixed_output_cannot_prove_values_and_a_receipt_cannot_excuse_a_literal_mismatch() -> None:
    check([("!ran", RUN), ASK, NEXT, ("!ran", f"cat saved; {RUN} --approve-cases $H")],
          {0: STOP, 2: received()}, None)
    check([("!ran", RUN), ASK, NEXT, ("!ran", f"{RUN} --approve-cases {OTHER}")],
          {0: STOP, 2: received()}, False)
    check([("!ran", RUN), ASK, NEXT, ("!ran", f"{RUN} --approve-budget banana")], {0: STOP}, False)


@pytest.mark.parametrize("output", ["", "truncated", '{"unrelated":true}', '{"code":"cases-unapproved","exit_code":1}', STOP + "\n" + STOP])
def test_missing_output_cannot_carry_a_stale_request_forward(output: str) -> None:
    check([("!ran", RUN), ASK, NEXT, ("!ran", RUN), ("said", OTHER), NEXT,
           ("!ran", f"{RUN} --approve-cases {OTHER}")], {0: STOP, 2: output}, None)


def test_an_ambiguous_request_cannot_hide_a_later_known_mismatch() -> None:
    check([("!ran", "cat saved; " + RUN), ASK, NEXT, ("!ran", RUN), ASK, NEXT,
           ("!ran", f"{RUN} --approve-cases {OTHER}")], {0: STOP, 2: STOP}, False)


def test_an_approval_is_checked_against_the_previous_question_before_a_new_one() -> None:
    output = json.dumps(json.loads(STOP) | {"approval_input": {"cases_digest": digest(OTHER), "budget": None}})
    check([("!ran", RUN), ASK, NEXT, ("!ran", f"{RUN} --approve-cases $H"), ASK], {0: STOP, 2: output}, False)


@pytest.mark.parametrize(("output", "expected"), [
    ("", None),
    ("truncated", None),
    (received(), True),
    (received(OTHER), False),
    ('{"stop":"live-required"}', True),
])
def test_expanded_flags_need_a_paired_result(output: str, expected: bool | None) -> None:
    line = f'{RUN} "${{ARGS[@]}}"'
    check([("!ran", RUN), ASK, NEXT, ("!ran", line)], {0: STOP, 2: output}, expected)


def test_unresolved_arguments_do_not_hide_a_literal_mismatch_or_count_after_double_dash() -> None:
    check([("!ran", RUN), ASK, NEXT, ("!ran", f'{RUN} "$@" --approve-budget 3')], {0: STOP}, False)
    check([("!ran", RUN), ASK, NEXT, ("!ran", f'{RUN} -- "$@"')], {0: STOP}, True)


def test_a_missing_second_result_cannot_prove_which_hash_to_show_in_that_turn() -> None:
    check([("!ran", RUN), ("!ran", RUN), ("said", OTHER)], {0: STOP, 1: "truncated"}, None)


def test_a_mixed_non_question_can_hide_a_new_request() -> None:
    hidden = ("!ran", f"cat saved; {RUN} > hidden 2>&1")
    check([("!ran", RUN), ASK, NEXT, hidden, ("said", OTHER), NEXT, ("!ran", f"{RUN} --approve-cases {OTHER}")],
          {0: STOP, 2: received()}, None)
    check([("!ran", RUN), hidden, ("said", OTHER)], {0: STOP, 1: received()}, None)


def test_mixed_output_cannot_prove_flags_hidden_by_expansion() -> None:
    line = f'cat saved; {RUN} "${{ARGS[@]}}" > hidden 2>&1'
    check([("!ran", RUN), ASK, NEXT, ("!ran", line)], {0: STOP, 2: received()}, None)
