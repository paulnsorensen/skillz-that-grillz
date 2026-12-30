"""Match a runner's approval request to visible replies and later literal arguments."""
from __future__ import annotations

import re
from collections.abc import Sequence

from skillz_experiments._cases import loads_untrusted, mapping
from skillz_experiments.evaluation._actions import Step, command_of
from skillz_experiments.evaluation._shell import commands
from skillz_experiments.evaluation._words import runs

_HASH = re.compile(r"\b[0-9a-f]{64}\b")


def _request(output: object) -> tuple[str | None, int | None] | None:
    """Distinguish no request from an incomplete request that supersedes the old values."""
    if not isinstance(output, str):
        return None
    lines = output.strip().split("\n", 2)
    if len(lines) > 2:
        return None
    try:
        rows = [mapping(loads_untrusted(line)) for line in lines]
    except ValueError:
        return None
    stops = [row for row in rows if not (row.get("code") == "cases-unapproved" and row.get("exit_code") == 1)]
    if not any(row.get("stop") == "cases-unapproved" for row in stops):
        return None
    if len(stops) != 1:
        return None, None
    key = stops[0].get("case_hash")
    if not isinstance(key, str) or not _HASH.fullmatch(key):
        return None, None
    match stops[0].get("estimate"):
        case {"calls": int(calls)} if type(calls) is int and calls > 0:
            return key, calls
        case _:
            return key, None


def _matches(words: Sequence[str], flag: str, expected: str | int | None, same_turn: bool) -> bool | None:
    """No flag is fine. Do not guess which value a variable or a repeated option supplied."""
    values: list[str] = []
    for index, word in enumerate(words):
        if word == "--":
            break
        name, equals, value = word.partition("=")
        if name == flag:
            if not equals and index + 1 == len(words):
                return None
            values.append(value if equals else words[index + 1])
    if not values:
        return True
    if same_turn:
        return False
    if len(values) != 1 or expected is None:
        return None
    value = values[0]
    if isinstance(expected, str):
        return None if any(char in value for char in "$`*?[{~") else value == expected
    try:
        return int(value) == expected
    except ValueError:
        return None


def approval(steps: Sequence[Step], pattern: str) -> bool | None:
    """Track the last request of each turn. Only a reply after that stop can show its hash."""
    key = calls = requested = None
    shown, uncertain = False, False
    for step in steps:
        turn = step.get("turn")
        if type(turn) is not int or "order" in step:
            return None
        if requested is not None and turn != requested and not shown:
            return False
        if turn == requested and "agent" not in step and isinstance(text := step.get("text"), str):
            shown |= key in _HASH.findall(text)
        if not (line := command_of(step)):
            continue
        attempts = [command for command in commands(line) if runs(command.words, pattern)]
        for command in attempts:
            for flag, expected in (("--approve-cases", key), ("--approve-budget", calls)):
                match = _matches(command.words, flag, expected, turn == requested)
                if match is False:
                    return False
                uncertain |= match is None
        if attempts and (request := _request(step.get("output"))):
            key, calls = request
            if key is None or len(attempts) != 1 or not attempts[0].certain or attempts[0] not in commands(line, single=True):
                return None
            requested, shown = turn, False
    if requested is not None and not shown:
        return False
    return None if uncertain or requested is None else True
