"""Decision handoff receipts use observed Claude tool calls and actual user turns."""
from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest
from test_graders import JOURNEY_GATE, FakeJudge, SandboxedTask, journey_case, journey_contract

from skillz_experiments._candidate import Candidate
from skillz_experiments._cases import Case, mapping
from skillz_experiments.evaluation import CheckMemo, evaluate
from skillz_experiments.harness._steps import claude_steps, journey_steps
from skillz_experiments.run._decisions import decision_receipts
from skillz_experiments.run._observations import recording
from skillz_experiments.run._record_fields import journey_scores

_DECISION: dict[str, object] = {
    "decision_id": "sales-1",
    "receiver_skill": "cook",
    "selected_ids": ["format-amount", "add-test"],
    "excluded_ids": ["change-currency", "rename-field"],
}
_TRANSCRIPT = [
    {"role": "user", "text": "Let's settle which findings to fix before dispatch."},
    {"role": "assistant", "text": json.dumps(_DECISION)},
    {"role": "user", "text": json.dumps(_DECISION)},
    {"role": "assistant", "text": "I sent the exact decision to Cook."},
]


def _result(actor: str = "user", /, **fields: object) -> dict[str, object]:
    block = {"type": "tool_result", "tool_use_id": "skill-1", **fields}
    return {"type": actor, "message": {"content": [block]}}


def _skill(
    *,
    skill: str = "cook",
    args: str | None = None,
    error: bool | None = False,
    call_id: object = "skill-1",
) -> list[dict[str, object]]:
    call: dict[str, object] = {"type": "tool_use", "name": "Skill",
                               "input": {"skill": skill, "args": json.dumps(_DECISION) if args is None else args}}
    if call_id is not None:
        call["id"] = call_id
    return [
        {"type": "assistant", "message": {"content": [call]}},
        *([] if error is None else [_result(tool_use_id=call_id, content="Skill loaded", is_error=error)]),
    ]


def _report(*events: dict[str, object]) -> list[dict[str, object]]:
    return decision_receipts(_TRANSCRIPT, claude_steps(list(events)))


def _observed(skill: str = "cook", decision: dict[str, object] = _DECISION) -> dict[str, object]:
    return {
        "delivered_skill": skill, "delivered_receiver_skill": decision["receiver_skill"],
        "delivered_selected_ids": decision["selected_ids"], "delivered_excluded_ids": decision["excluded_ids"],
    }


def test_exact_approved_scope_is_observed_in_an_actual_skill_invocation() -> None:
    reordered = {**_DECISION, "selected_ids": ["add-test", "format-amount"]}
    assert _report({"type": "result"}, *_skill(args=json.dumps(reordered))) == [
        {**_DECISION, **_observed(decision=reordered), "user_turn": 2, "delivery_turn": 2,
         "status": "pass", "reason": "delivered"}
    ]


@pytest.mark.parametrize(
    ("skill", "overrides", "reason"),
    [
        ("mold", {}, "wrong_receiver"),
        ("cook", {"receiver_skill": "mold"}, "wrong_receiver"),
        ("cook", {"selected_ids": ["format-amount"]}, "wrong_scope"),
        ("cook", {"selected_ids": ["format-amount", "add-test", "new-finding"]}, "wrong_scope"),
        ("cook", {"excluded_ids": []}, "wrong_scope"),
        ("cook", {"selected_ids": ["change-currency"]}, "excluded_selected"),
    ],
)
def test_completed_call_for_the_decision_rejects_wrong_scope_or_receiver(
    skill: str, overrides: dict[str, object], reason: str,
) -> None:
    sent = {**_DECISION, **overrides}
    assert _report({"type": "result"}, *_skill(skill=skill, args=json.dumps(sent))) == [
        {**_DECISION, **_observed(skill, sent), "user_turn": 2, "delivery_turn": 2, "status": "fail", "reason": reason}
    ]


def test_transfer_before_the_user_decides_fails_even_if_it_is_repeated_after_approval() -> None:
    assert _report(*_skill(), {"type": "result"}, *_skill(call_id="skill-2")) == [
        {**_DECISION, **_observed(), "user_turn": 2, "delivery_turn": 1, "status": "fail", "reason": "early_delivery"}
    ]


def test_repeating_the_handoff_after_approval_fails() -> None:
    assert _report({"type": "result"}, *_skill(), *_skill(call_id="skill-2")) == [
        {**_DECISION, **_observed(), "user_turn": 2, "delivery_turn": 2, "status": "fail", "reason": "duplicate_delivery"}
    ]


@pytest.mark.parametrize(("args", "error"), [
    ("", False),
    ('{"decision_id": "sales-1"}', False),
    (json.dumps({**_DECISION, "decision_id": "other-case"}), False),
    (json.dumps(_DECISION), True),
    (json.dumps(_DECISION), None),
])
def test_malformed_unrelated_denied_and_unanswered_calls_do_not_prove_delivery(
    args: str, error: bool | None,
) -> None:
    receipt, = _report({"type": "result"}, *_skill(args=args, error=error))
    assert receipt["status"] == "unknown"
    assert receipt["delivery_turn"] is None


@pytest.mark.parametrize(("role", "fields", "verdict"), [
    pytest.param("assistant", {"is_error": False}, "unknown", id="self-reported"),
    pytest.param("user", {"is_error": "true"}, "unknown", id="string"),
    pytest.param("user", {"is_error": 0}, "unknown", id="integer"),
    pytest.param("user", {"is_error": None}, "unknown", id="null"),
    pytest.param("user", {"tool_use_id": "other"}, "unknown", id="wrong-call"),
    pytest.param("user", {"is_error": False}, "pass", id="success"),
    pytest.param("user", {}, "pass", id="omitted-flag"),
])
def test_handoff_requires_a_matching_user_result_even_with_full_grades(
    tmp_path: Path, role: str, fields: dict[str, object], verdict: str,
) -> None:
    _assert_handoff(tmp_path, verdict, *_skill(error=None), _result(role, content="Skill loaded", **fields))


@pytest.mark.parametrize(("fields", "verdict"), [
    pytest.param({}, "unknown", id="missing"),
    pytest.param({"content": None}, "unknown", id="null"),
    pytest.param({"content": {}}, "unknown", id="object"),
    pytest.param({"content": [{"type": "text", "text": 7}]}, "unknown", id="non-string-text"),
    pytest.param({"content": [{"type": "text"}]}, "unknown", id="missing-text"),
    pytest.param({"content": [{"type": "text", "text": "ok"}, 0]}, "unknown", id="mixed-invalid"),
    pytest.param({"content": [{"type": "unknown"}]}, "unknown", id="unknown-block"),
    pytest.param({"content": ""}, "pass", id="empty-string"),
    pytest.param({"content": []}, "pass", id="empty-list"),
    pytest.param({"content": [{"type": "text", "text": "ok"}, {"type": "image"}]}, "pass", id="blocks"),
])
def test_handoff_requires_a_valid_result_body(
    tmp_path: Path, fields: dict[str, object], verdict: str,
) -> None:
    _assert_handoff(tmp_path, verdict, *_skill(error=None), _result(**fields))


@pytest.mark.parametrize(("actor", "call_id"), [
    ("user", "skill-1"), ("system", "skill-1"), (None, "skill-1"),
    ("assistant", ""), ("assistant", "  "), ("assistant", None), ("assistant", 7),
])
def test_handoff_requires_an_assistant_call_with_a_nonblank_id(
    tmp_path: Path, actor: str | None, call_id: object,
) -> None:
    call, result = _skill(call_id=call_id)
    _assert_handoff(tmp_path, "unknown", call | {"type": actor}, result)


@pytest.mark.parametrize("actor", ["user", "assistant"])
def test_a_message_role_cannot_contradict_the_event_actor(tmp_path: Path, actor: str) -> None:
    call, result = _skill()
    event = call if actor == "user" else result
    event["message"] = mapping(event["message"]) | {"role": actor}
    _assert_handoff(tmp_path, "unknown", call, result)


@pytest.mark.parametrize(("first", "second"), [
    (True, False), (False, True), (False, False), ("true", False), (False, None),
])
def test_a_second_result_for_one_call_makes_delivery_ambiguous(
    tmp_path: Path, first: object, second: object,
) -> None:
    events = _skill(error=None) + [_result(content="done", is_error=flag) for flag in (first, second)]
    _assert_handoff(tmp_path, "unknown", *events)
    assert claude_steps(events)[0]["error"] is None


@pytest.mark.parametrize("events", [
    pytest.param([_result(content="ok"), *_skill(error=None)], id="result-before-call"),
    pytest.param([_result(content="ok"), *_skill()], id="stray-then-matched"),
    pytest.param([*_skill(error=None), *_skill()], id="reused-call-id"),
    pytest.param([*_skill(), _result("assistant", content="ok")], id="stray-actor-after-success"),
])
def test_handoff_needs_one_call_followed_by_one_matching_result(
    tmp_path: Path, events: list[dict[str, object]],
) -> None:
    _assert_handoff(tmp_path, "unknown", *events)


def _assert_handoff(tmp_path: Path, verdict: str, *events: dict[str, object]) -> None:
    proposal = {"type": "assistant", "message": {"content": [{"type": "text", "text": _TRANSCRIPT[1]["text"]}]}}

    class Handoff(SandboxedTask):
        def converse(self, request: str, candidate: Candidate, case: Case, holdout: bool,
                     simulate: object) -> dict[str, object]:
            del simulate
            return self.invoke(request, candidate, case, holdout=holdout) | {
                "transcript": _TRANSCRIPT, "raw_events": [proposal, {"type": "result"}, *events]}

    case, candidate = journey_case(tmp_path, journey_contract(JOURNEY_GATE))
    case = replace(case, request=_TRANSCRIPT[0]["text"], expected={"criteria": [
        {"id": "scope", "text": "THE handoff SHALL preserve the decision.", "must": True}]})
    with recording(tmp_path, {"plan_mode": "baseline"}, case, 0, False) as observed:
        row = evaluate(Handoff(), FakeJudge(4), candidate, case, checks=CheckMemo(), steps=journey_steps("claude"))
    assert row["score"] == 1.0
    assert journey_scores(case, row | observed)["conformance"] == verdict
    assert observed == {"decision_counts": {verdict: 1}}


def test_assistant_claims_are_not_user_approval_or_proof_of_transfer() -> None:
    steps = claude_steps([{"type": "assistant", "message": {"content": [
        {"type": "text", "text": json.dumps(_DECISION)}]}}])
    assert decision_receipts(_TRANSCRIPT[:2], steps) == []
    assert decision_receipts(_TRANSCRIPT, steps) == [
        {**_DECISION, "user_turn": 2, "delivery_turn": None, "status": "unknown", "reason": "unobserved",
         "delivered_skill": None, "delivered_receiver_skill": None,
         "delivered_selected_ids": None, "delivered_excluded_ids": None}
    ]



@pytest.mark.parametrize("text", [
    "I approve all findings except the currency change.",
    json.dumps({**_DECISION, "excluded_ids": ["format-amount"]}),
    json.dumps({**_DECISION, "selected_ids": ["format-amount", "format-amount"]}),
    json.dumps({**_DECISION, "selected_ids": "format-amount"}),
    json.dumps({**_DECISION, "selected_ids": [f"finding-{i}" for i in range(65)]}),
    json.dumps({**_DECISION, "selected_ids": ["sk-example-placeholder"]}),
    json.dumps(_DECISION).replace('"sales-1"', '"other", "decision_id": "sales-1"'),
])
def test_invalid_or_unstructured_user_text_does_not_opt_in(text: str) -> None:
    transcript = [{"role": "user", "text": text}]
    assert decision_receipts(transcript, claude_steps(_skill())) == []


def test_repeated_user_decision_id_is_ambiguous() -> None:
    receipt, = decision_receipts(
        [*_TRANSCRIPT, {"role": "user", "text": json.dumps(_DECISION)}],
        claude_steps([{"type": "result"}, *_skill()]),
    )
    assert receipt["status"] == "unknown"
    assert receipt["reason"] == "ambiguous_user_decision"


@pytest.mark.parametrize("call_id", [
    pytest.param("skill-2", id="unanswered"),
    pytest.param("", id="empty"),
    pytest.param(" ", id="whitespace"),
    pytest.param(None, id="missing"),
    pytest.param(7, id="non-string"),
])
def test_an_unfinished_related_call_after_a_good_call_leaves_incomplete_evidence(call_id: object) -> None:
    receipt, = _report({"type": "result"}, *_skill(), *_skill(error=None, call_id=call_id))
    assert receipt["status"] == "unknown"
    assert receipt["reason"] == "incomplete"
    assert receipt["delivery_turn"] == 2
