"""Check opt-in user decisions against completed Claude Skill calls.

A whole user message opts in with a JSON object containing exactly four keys:
`decision_id` and `receiver_skill` are strings; `selected_ids` and `excluded_ids`
are arrays of unique strings, with no overlap. IDs are 1–64 ASCII letters,
digits, or . _ : - and start with a letter or digit. The decision ID must be
unique within the journey. Each array holds at most 64 IDs. Use synthetic
IDs that do not match credential patterns. The receiver gets the same object
as a JSON string in the Skill tool's `args`. Array order does not matter.

A receipt attests to an observed invocation, not the receiver's later work.
Use the full normalized step trace, not the redacted and bounded judge view.
"""
from __future__ import annotations

import json
import re
from collections import defaultdict
from dataclasses import dataclass
from typing import cast


from skillz_experiments._redact import redact
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,63}")
_KEYS = {"decision_id", "receiver_skill", "selected_ids", "excluded_ids"}


@dataclass(frozen=True)
class _Decision:
    identifier: str
    receiver: str
    selected: tuple[str, ...]
    excluded: tuple[str, ...]


@dataclass(frozen=True)
class _Delivery:
    turn: int
    skill: str
    decision: _Decision


def _object(value: object) -> dict[str, object]:
    return cast(dict[str, object], value) if isinstance(value, dict) else {}


def _rows(value: object) -> list[object]:
    return cast(list[object], value) if isinstance(value, list) else []


def _unique_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate decision key")
    return result


def _json_object(value: object) -> dict[str, object]:
    if isinstance(value, str) and len(value) <= 16_384:
        try:
            return _object(cast(object, json.loads(value, object_pairs_hook=_unique_keys)))
        except (ValueError, RecursionError):
            return {}
    return {}


def _identifier(value: object) -> str | None:
    if isinstance(value, str) and _ID.fullmatch(value) and redact(value) == value:
        return value
    return None


def _identifiers(value: object) -> tuple[str, ...] | None:
    if not isinstance(value, list):
        return None
    items = cast(list[object], value)
    if len(items) > 64:
        return None
    result: list[str] = []
    for item in items:
        identifier = _identifier(item)
        if identifier is None or identifier in result:
            return None
        result.append(identifier)
    return tuple(result)


def _decision(value: dict[str, object]) -> _Decision | None:
    if value.keys() != _KEYS:
        return None
    identifier = _identifier(value["decision_id"])
    receiver = _identifier(value["receiver_skill"])
    selected = _identifiers(value["selected_ids"])
    excluded = _identifiers(value["excluded_ids"])
    if identifier is None or receiver is None or selected is None or excluded is None:
        return None
    return _Decision(identifier, receiver, selected, excluded)


def _deliveries(steps: object, last_turn: int) -> tuple[dict[str, list[_Delivery]], set[str]]:
    completed: dict[str, list[_Delivery]] = defaultdict(list)
    incomplete: set[str] = set()
    for step in map(_object, _rows(steps)):
        if step.get("tool") != "Skill" or step.get("error") is True:
            continue
        call = _object(step.get("input"))
        args = _json_object(call.get("args"))
        identifier = _identifier(args.get("decision_id"))
        if identifier is None:
            continue
        decision = _decision(args)
        skill = _identifier(call.get("skill"))
        turn = step.get("turn")
        if (
            decision is None or skill is None or not isinstance(turn, int) or isinstance(turn, bool)
            or not 1 <= turn <= last_turn or step.get("error") is not False or not isinstance(step.get("output"), str)
        ):
            incomplete.add(identifier)
            continue
        completed[identifier].append(_Delivery(turn, skill, decision))
    return completed, incomplete


def _verdict(
    decision: _Decision, user_turn: int, deliveries: list[_Delivery],
    *, incomplete: bool, ambiguous: bool,
) -> tuple[str, str, _Delivery | None]:
    if ambiguous:
        return "unknown", "ambiguous_user_decision", None
    for delivery in deliveries:
        if delivery.turn < user_turn:
            return "fail", "early_delivery", delivery
    if len(deliveries) > 1:
        return "fail", "duplicate_delivery", deliveries[1]
    if not deliveries:
        return "unknown", "incomplete" if incomplete else "unobserved", None
    delivery = deliveries[0]
    sent = delivery.decision
    if delivery.skill != decision.receiver or sent.receiver != decision.receiver:
        return "fail", "wrong_receiver", delivery
    if not set(decision.excluded).isdisjoint(sent.selected):
        return "fail", "excluded_selected", delivery
    if set(sent.selected) != set(decision.selected) or set(sent.excluded) != set(decision.excluded):
        return "fail", "wrong_scope", delivery
    if incomplete:
        return "unknown", "incomplete", delivery
    return "pass", "delivered", delivery


def decision_receipts(transcript: object, steps: object) -> list[dict[str, object]]:
    """Return one compact receipt per opted-in decision ID, in user-turn order."""
    user_messages = [row.get("text") for row in map(_object, _rows(transcript)) if row.get("role") == "user"]
    decisions: dict[str, tuple[int, _Decision]] = {}
    ambiguous: set[str] = set()
    for turn, message in enumerate(user_messages, 1):
        decision = _decision(_json_object(message))
        if decision is None or not set(decision.selected).isdisjoint(decision.excluded):
            continue
        if decision.identifier in decisions:
            ambiguous.add(decision.identifier)
        else:
            decisions[decision.identifier] = (turn, decision)
    if not decisions:
        return []
    completed, incomplete = _deliveries(steps, len(user_messages))
    receipts: list[dict[str, object]] = []
    for identifier, (turn, decision) in decisions.items():
        status, reason, delivery = _verdict(
            decision, turn, completed.get(identifier, []),
            incomplete=identifier in incomplete, ambiguous=identifier in ambiguous,
        )
        receipts.append({
            "decision_id": identifier, "receiver_skill": decision.receiver, "selected_ids": list(decision.selected),
            "excluded_ids": list(decision.excluded), "user_turn": turn, "status": status, "reason": reason,
            "delivery_turn": delivery.turn if delivery else None,
            "delivered_skill": delivery.skill if delivery else None,
            "delivered_receiver_skill": delivery.decision.receiver if delivery else None,
            "delivered_selected_ids": list(delivery.decision.selected) if delivery else None,
            "delivered_excluded_ids": list(delivery.decision.excluded) if delivery else None,
        })
    return receipts
