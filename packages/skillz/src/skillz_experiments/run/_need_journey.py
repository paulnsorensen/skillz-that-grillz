"""The journey cases of a `need` suite, and the checks that neither arm can be scored on."""
from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import cast

from skillz_experiments._cases import Case, Fixture, case_criteria, journey_of
from skillz_experiments._checks import Check
from skillz_experiments._contract import Contract


def journey_case(contract: Contract, entry: Mapping[str, object], family: str) -> Case:
    """Build the case of a journey entry. It keeps the checks and the criteria of `evals/journeys.json`."""
    identifier, kind = cast(str, entry["id"]), cast(str, entry["kind"])
    journey = journey_of(dict(entry), True)
    if contract.judged(kind):
        _ = case_criteria(entry["expected"], identifier)
    return Case(identifier, family, "train", cast(str, entry["request"]),
                cast(dict[str, Fixture], entry.get("files", {})), entry["expected"], "skill", True, kind=kind, journey=journey)


def _names(value: object, skill: re.Pattern[str]) -> bool:
    if isinstance(value, str):
        return skill.search(value) is not None
    if isinstance(value, Mapping):
        return any(_names(item, skill) for item in cast(Mapping[object, object], value).values())
    return isinstance(value, list) and any(_names(item, skill) for item in cast(list[object], value))


def _kept(checks: Sequence[Check], skill: re.Pattern[str]) -> tuple[Check, ...]:
    return tuple(check for check in checks if not _names(check.options, skill))


def without_skill_checks(contract: Contract, cases: Sequence[Case],
                         skill: re.Pattern[str]) -> tuple[Contract, tuple[Case, ...]]:
    """Drop each check that names the measured skill, so that the compared score of neither arm counts it.

    Such a check asks for the skill itself, and the control arm has no skill.
    """
    kinds = {name: replace(grader, checks=_kept(grader.checks, skill)) for name, grader in contract.kinds.items()}
    kept = tuple(case if case.journey is None else
                 replace(case, journey=replace(case.journey, checks=_kept(case.journey.checks, skill))) for case in cases)
    return replace(contract, kinds=kinds), kept
