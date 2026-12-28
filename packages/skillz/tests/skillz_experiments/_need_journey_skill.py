"""A skill with one task case and journey cases, for the journey tests of `need`."""
from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import cast

from _need_skill import FakeNeed, grading, write_grading, write_json, write_skill
from skillz_experiments.run import Stop, _need, _need_suite

MODEL = "claude-test-model"
OPENING = "Help me plan the week."
NAMED = "/skillz plan the week."
BRIEF = "BRIEF_SENTINEL: wants a short plan."
CRITERION = {"id": "must-0", "text": "THE transcript SHALL show a plan."}


def journey(name: str = "j1", request: str = OPENING, **extra: object) -> dict[str, object]:
    return {"id": name, "kind": "journey", "request": request, "source": "skill", "brief": BRIEF, "max_turns": 3,
            "expected": {"must": ["gives a plan"], "criteria": [CRITERION]}} | extra


def write_contract(target: Path, checks: Sequence[Mapping[str, object]] = (), rubric: str = "Grade the plan.",
                   journeys: bool = True) -> None:
    kinds: dict[str, object] = {"task": {"grader": "judge", "rubric": "Grade the report."}}
    if journeys:
        kinds["journey"] = {"grader": "journey", "rubric": rubric, "checks": list(checks)}
    write_json(target / "evals/autoimprove.json", {"schema_version": 1, "status": "approved", "skill": "skillz",
                                                  "invocation": "/skillz", "kinds": kinds})


def write_journey_skill(root: Path, cases: Sequence[Mapping[str, object]] | None = None,
                        checks: Sequence[Mapping[str, object]] = ()) -> Path:
    target = write_skill(root)
    write_contract(target, checks)
    write_json(target / "evals/journeys.json", [journey()] if cases is None else list(cases))
    return target


def add_row(target: Path, case_id: str, request: str, **extra: object) -> None:
    rows = grading(target)
    rows[case_id] = {"input_hash": _need_suite.input_hash(request, {})} | extra
    write_grading(target, rows)


def stopped(target: Path, out: Path, *, kinds: Sequence[str] = ()) -> tuple[Stop, FakeNeed]:
    fake = FakeNeed()
    try:
        _ = _need.need(target, out, MODEL, factory=fake.open, kinds=kinds)
    except Stop as stop:
        return stop, fake
    raise AssertionError("`need` did not stop")


def measured(target: Path, out: Path, *, kinds: Sequence[str] = ()) -> tuple[dict[str, object], FakeNeed]:
    data = stopped(target, out, kinds=kinds)[0].data
    fake = FakeNeed()
    result = _need.need(target, out, MODEL, factory=fake.open, live=True,
                        approve_cases=cast(str, data["suite_hash"]),
                        approve_budget=cast(dict[str, int], data["estimate"])["calls"], kinds=kinds)
    return result, fake


def record_of(result: Mapping[str, object]) -> dict[str, object]:
    return cast(dict[str, object], result["record"])


def lines(path: Path) -> list[dict[str, object]]:
    return [cast(dict[str, object], json.loads(line)) for line in path.read_text().splitlines()]
