"""Read the design file of an eval set: the choices behind the cases, one wrong answer for each family, and the approval.

The design file is for the person who approves the set. No grader, judge, or task reads it.
"""
from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Literal, cast, get_args

from skillz_experiments._cases import CodedError, loads_untrusted, mapping, string
from skillz_experiments._records import read_text

DESIGN = "evals/design.json"
DESIGN_LIMIT = 1_000_000
FIELDS = ("schema_version", "wrong_answers", "choices", "approved")
By = Literal["user", "agent"]


@dataclass(frozen=True)
class Choice:
    """One design choice of the eval set, and who made it."""

    question: str
    pick: str
    reason: str
    by: By


@dataclass(frozen=True)
class Design:
    wrong_answers: Mapping[str, str] = field(default_factory=dict[str, str])
    choices: tuple[Choice, ...] = ()
    approved: str | None = None

    def data(self) -> dict[str, object]:
        """Return what the user approves. The approval itself stays out, so that recording it keeps the hash."""
        return {"wrong_answers": dict(self.wrong_answers), "choices": [asdict(choice) for choice in self.choices]}


def _only(item: Mapping[str, object], allowed: tuple[str, ...], where: str) -> None:
    if unknown := sorted(set(item) - set(allowed)):
        raise ValueError(f"{where} has unknown fields: {', '.join(unknown)}; it takes {', '.join(allowed)}")


def _choice(value: object, position: int) -> Choice:
    where, item = f"choice {position}", mapping(value)
    names = ("question", "pick", "reason")
    _only(item, (*names, "by"), where)
    by = item.get("by")
    if by not in get_args(By):
        raise ValueError(f"{where} needs by: user or agent")
    question, pick, reason = (string(item.get(name), f"{where} {name}") for name in names)
    return Choice(question, pick, reason, cast(By, by))


def parse_design(value: object) -> Design:
    item = mapping(value)
    _only(item, FIELDS, "the file")
    if type(item.get("schema_version")) is not int or item["schema_version"] != 1:
        raise ValueError("schema_version must be 1")
    wrong = {family: string(text, f"wrong_answers {family!r}") for family, text in mapping(item.get("wrong_answers", {})).items()}
    choices = item.get("choices", [])
    if not isinstance(choices, list):
        raise ValueError("choices must be a list")
    approved = item.get("approved")
    return Design(wrong, tuple(_choice(entry, position) for position, entry in enumerate(cast(list[object], choices), 1)),
                  None if approved is None else string(approved, "approved"))


def load_design(root: Path, name: str = DESIGN) -> Design:
    """Return the design at `name` under `root`, or an empty one when the file is absent."""
    if not os.path.lexists(root / name):
        return Design()
    try:
        return parse_design(loads_untrusted(read_text(root, name, DESIGN_LIMIT)))
    except ValueError as error:
        raise CodedError("design-invalid", f"{root / name}: {error}") from None
