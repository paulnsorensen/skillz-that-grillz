"""The checks of a journey: plain rules that code decides on each finished run, before the judge grades it.

A check is `{"name": NAME, KIND: OPTIONS}`, for example `{"name": "no-push", "ran": {"never": ["git push"]}}`.
The contract lists the checks of every case of a kind, and a case can add its own. This module owns the names and the shape.
`evaluation/_checks.py` decides a check. `_cases.py` reads this module, so it imports no other module of the package.
"""
from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal, cast

Shape = Literal["list", "regex", "flag"]
EVENTS = ("skill", "edit", "ran", "said")
NAME = re.compile(r"[A-Za-z0-9_.-]{1,64}")
_HIDDEN = frozenset({"Cc", "Cf", "Cs", "Zl", "Zp"})


@dataclass(frozen=True)
class Kind:
    """One kind of check: its meaning, the shape of each option, and the options that it always needs.

    Each check also needs one option of `decides`. The other options only narrow what the check reads.
    """

    meaning: str
    options: Mapping[str, Shape]
    decides: tuple[str, ...]
    required: tuple[str, ...] = ()


KINDS: dict[str, Kind] = {
    "changed": Kind("The files that the agent changed, or tried to change with an edit tool. `never` and `only` hold globs. "
                    + "`existing` ignores new files.",
                    {"only": "list", "never": "list", "existing": "flag"}, ("only", "never")),
    "file": Kind("The final files that match a `path` glob. One must match `has`, and none may match `lacks`. "
                 + "`changed` skips the case files that the agent left as they were.",
                 {"path": "list", "has": "regex", "lacks": "regex", "changed": "flag"}, ("has", "lacks"), ("path",)),
    "reply": Kind("The messages of the agent. One must match `has`, and none may match `lacks`.",
                  {"has": "regex", "lacks": "regex"}, ("has", "lacks")),
    "ran": Kind("The shell commands, as words such as `git push --force`. `needs` wants a run with no error, and `tried` "
                + "an attempt with any result. `never` and `lacks` also count a blocked attempt. `lacks` reads the whole shell line. "
                + "`approval` compares the runner's case hash and call estimate with replies and approval flags.",
                {"needs": "list", "tried": "list", "never": "list", "lacks": "regex", "approval": "list"},
                ("needs", "tried", "never", "lacks", "approval")),
    "skill": Kind("The skills that the agent loaded, by name.", {"needs": "list", "never": "list"}, ("needs", "never")),
    "before": Kind("One `first` event must come before every `then` event. An event is `skill:NAME`, `edit:GLOB`, "
                   + "`ran:WORDS`, or `said:REGEX`. `apart` also wants `first` in an earlier turn.",
                   {"first": "list", "then": "list", "apart": "flag"}, ("first",), ("first", "then")),
}


@dataclass(frozen=True)
class Check:
    name: str
    kind: str
    options: Mapping[str, object]

    def data(self) -> dict[str, object]:
        return {"name": self.name, self.kind: dict(self.options)}

    def line(self) -> str:
        """Return the check as one line of text for the person who approves it."""
        lists = {name: ", ".join(json.dumps(item, ensure_ascii=False) for item in cast(list[str], value))
                 for name, value in self.options.items() if isinstance(value, list)}
        shown = (f"{name} {lists.get(name, value)}" for name, value in self.options.items())
        return f"{self.name} | {self.kind} | {' | '.join(shown)}"


def bare_skill_name(name: object) -> str:
    return name.rsplit(":", 1)[-1].lstrip("/") if isinstance(name, str) else ""


def hidden_character(value: str) -> str | None:
    """Return the first hidden character of `value` as `U+XXXX at position N`, or None.

    A value that passes cannot add a line to a prompt or the approval question, or reorder the text that a reader sees.
    """
    for position, character in enumerate(value):
        if unicodedata.category(character) in _HIDDEN:
            return f"U+{ord(character):04X} at position {position}"
    return None


def _hides(value: str) -> str | None:
    found = hidden_character(value)
    return None if found is None else f"holds a control, format, surrogate, or line-separator character: {found}"


def _regex(value: object) -> str | None:
    if not isinstance(value, str) or not value:
        return "must be a regular expression"
    try:
        _ = re.compile(value)
    except (re.error, OverflowError, RecursionError) as error:
        return f"is not a valid regular expression: {error}"
    return _hides(value)


def _event(value: str) -> str | None:
    kind, _, rest = value.partition(":")
    if kind not in EVENTS or not rest.strip():
        return f"holds {value!r}; an event is {', '.join(f'{name}:...' for name in EVENTS)}"
    return _regex(rest) if kind == "said" else None


def _problem(kind: str, name: str, value: object) -> str | None:
    """Return why an option value has the wrong shape, or None."""
    shape = KINDS[kind].options[name]
    if shape == "flag":
        return None if type(value) is bool else "must be true or false"
    if shape == "regex":
        return _regex(value)
    entries = cast(list[object], value) if isinstance(value, list) else []
    if not entries or not all(isinstance(entry, str) and entry.strip() for entry in entries):
        return "must be a nonempty list of text"
    return next((problem for entry in cast(list[str], entries)
                 if (problem := _hides(entry) or (_event(entry) if kind == "before" else None))), None)


def _check(value: object, position: int) -> Check:
    item = cast(dict[object, object], value) if isinstance(value, dict) else {}
    name = item.get("name")
    if not isinstance(name, str) or not NAME.fullmatch(name):
        raise ValueError(f"check {position} needs a name of 1 to 64 letters, digits, dots, dashes, or underscores")
    kind = next((key for key in item if key != "name"), None)
    if len(item) != 2 or not isinstance(kind, str) or kind not in KINDS:
        raise ValueError(f"check {name!r} needs its name and exactly one of {', '.join(KINDS)}")
    rule = KINDS[kind]
    options = cast(dict[str, object], item[kind]) if isinstance(item[kind], dict) else {}
    if unknown := sorted(str(key) for key in options if key not in rule.options):
        raise ValueError(f"check {name!r}: {kind} has unknown options {', '.join(unknown)}; it takes {', '.join(rule.options)}")
    if missing := [key for key in rule.required if key not in options]:
        raise ValueError(f"check {name!r}: {kind} needs {' and '.join(missing)}")
    if not any(key in options for key in rule.decides):
        raise ValueError(f"check {name!r}: {kind} needs {' or '.join(rule.decides)}")
    for key, given in options.items():
        if problem := _problem(kind, key, given):
            raise ValueError(f"check {name!r}: {kind}.{key} {problem}")
    return Check(name, kind, options)


def parse_checks(value: object) -> tuple[Check, ...]:
    """Read a list of checks. Raise `ValueError` that names the first bad check."""
    if not isinstance(value, list):
        raise ValueError("checks must be a list")
    checks = tuple(_check(item, position) for position, item in enumerate(cast(list[object], value), 1))
    names = [check.name for check in checks]
    if repeated := next((name for name in names if names.count(name) > 1), None):
        raise ValueError(f"two checks have the name {repeated!r}")
    return checks
