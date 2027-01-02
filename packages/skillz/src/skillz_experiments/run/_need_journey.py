"""The journey cases of a `need` suite, and the checks that neither arm can be scored on."""
from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import cast

from skillz_experiments._cases import Case, CodedError, Fixture, case_criteria, journey_of
from skillz_experiments._checks import KINDS, Check, bare_skill_name
from skillz_experiments._contract import Contract

# One regex escape: a character code in hexadecimal, a group or an octal number, or one other character.
_ESCAPE = re.compile(r"\\(?:x([0-9A-Fa-f]{2})|u([0-9A-Fa-f]{4})|U([0-9A-Fa-f]{8})|[0-9]{1,3}|(.))", re.DOTALL)


def journey_case(contract: Contract, entry: Mapping[str, object], family: str) -> Case:
    """Build the case of a journey entry. It keeps the checks and the criteria of `evals/journeys.json`."""
    identifier, kind = cast(str, entry["id"]), cast(str, entry["kind"])
    journey = journey_of(dict(entry), True)
    if contract.judged(kind):
        _ = case_criteria(entry["expected"], identifier)
    return Case(identifier, family, "train", cast(str, entry["request"]),
                cast(dict[str, Fixture], entry.get("files", {})), entry["expected"], "skill", True, kind=kind, journey=journey)


def _escape_text(found: re.Match[str]) -> str:
    """Return what an escape stands for in the scan: its character, or a space for a class such as `\\b` or `\\s`."""
    code = found[1] or found[2] or found[3]
    if code is not None:
        return chr(int(code, 16)) if int(code, 16) < 0x110000 else " "
    return " " if found[4] is None or found[4].isalnum() else found[4]


def _source_text(source: str) -> str:
    """Return a regex source with its escapes read, so that `\\b` or `\\x20` before a name does not extend the name."""
    return _ESCAPE.sub(_escape_text, source)


def _texts(check: Check) -> list[str]:
    """Return each text of the options of a check, with each regex source read."""
    texts: list[str] = []
    for name, value in check.options.items():
        shape = KINDS[check.kind].options[name]
        for item in cast(list[object], value if isinstance(value, list) else [value]):
            if isinstance(item, str):
                regex = shape == "regex" or (check.kind == "before" and item.startswith("said:"))
                texts.append(_source_text(item) if regex else item)
    return texts


def _names(check: Check, skill: re.Pattern[str]) -> bool:
    return any(skill.search(text) is not None for text in _texts(check))


def _kept(checks: Sequence[Check], skill: re.Pattern[str]) -> tuple[Check, ...]:
    return tuple(check for check in checks if not _names(check, skill))


def without_skill_checks(contract: Contract, cases: Sequence[Case], kinds: Sequence[str], skill: re.Pattern[str]
                         ) -> tuple[Contract, tuple[Case, ...], tuple[dict[str, str], ...]]:
    """Reject peer requirements before dropping checks that name the measured skill from both arms.

    The last value names each dropped check of the selected kinds and cases.
    """
    declared = [(kind, check) for kind in kinds for check in contract.grader(kind).checks]
    declared += [(case.kind, check) for case in cases if case.journey is not None for check in case.journey.checks]
    for kind, check in declared:
        if check.kind == "skill":
            names = cast(list[str], check.options.get("needs", []))
        elif check.kind == "before":
            first = cast(list[str], check.options["first"])
            if not all(event.startswith("skill:") for event in first):
                continue
            names = [event.removeprefix("skill:") for event in first]
        else:
            continue
        peer = next((name for name in names if bare_skill_name(name) != contract.skill), None)
        if peer is not None:
            raise CodedError("need-requires-skill", f"{kind}/{check.name} requires a skill load (includes {peer!r}); "
                             + "use an outcome check that does not require a skill")
    dropped = dict.fromkeys((kind, check.name) for kind, check in declared if _names(check, skill))
    graders = {name: replace(grader, checks=_kept(grader.checks, skill)) for name, grader in contract.kinds.items()}
    kept = tuple(case if case.journey is None else
                 replace(case, journey=replace(case.journey, checks=_kept(case.journey.checks, skill))) for case in cases)
    return replace(contract, kinds=graders), kept, tuple({"kind": kind, "check": name} for kind, name in dropped)
