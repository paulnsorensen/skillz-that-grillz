"""Decision handoff receipts use observed Claude tool calls and actual user turns."""
from __future__ import annotations

import json

import pytest

from skillz_experiments.harness._steps import claude_steps
from skillz_experiments.run._decisions import decision_receipts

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


def _skill(
    *,
    skill: str = "cook",
    args: str | None = None,
    error: bool | None = False,
    call_id: str = "skill-1",
) -> list[dict[str, object]]:
    return [
        {"type": "assistant", "message": {"content": [
            {"type": "tool_use", "id": call_id, "name": "Skill",
             "input": {"skill": skill, "args": json.dumps(_DECISION) if args is None else args}}]}},
        *([] if error is None else [
            {"type": "user", "message": {"content": [
                {"type": "tool_result", "tool_use_id": call_id, "content": "Skill loaded", "is_error": error}]}}
        ]),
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


def test_an_unfinished_related_call_after_a_good_call_leaves_incomplete_evidence() -> None:
    receipt, = _report({"type": "result"}, *_skill(), *_skill(error=None, call_id="skill-2"))
    assert receipt["status"] == "unknown"
    assert receipt["reason"] == "incomplete"
    assert receipt["delivery_turn"] == 2
