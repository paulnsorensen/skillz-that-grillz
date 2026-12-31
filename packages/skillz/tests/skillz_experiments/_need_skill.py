"""A small skill with task cases and grading rows, and a fake harness, for the `need` tests."""
from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from threading import Lock
from typing import cast

from typing_extensions import override

from fake_provider import FakeRunProvider
from skillz_experiments._candidate import Candidate
from skillz_experiments._cases import Case, CodedError
from skillz_experiments.run import _need_suite

SKILL = "skillz"
CRITERION = {"id": "c-week", "text": "THE answer SHALL name the week"}
USAGE = {"input_tokens": 30, "cached_input_tokens": 10, "output_tokens": 5}


def entry(name: str, prompt: str = "Write the weekly report.", **extra: object) -> dict[str, object]:
    return {"name": name, "prompt": prompt, "expected_output": "A report.", "assertions": ["never shown to the judge"]} | extra


def write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    _ = path.write_text(json.dumps(value))


def write_skill(root: Path, entries: Sequence[Mapping[str, object]] | None = None,
                prompts: Mapping[str, str] | None = None, name: str = SKILL) -> Path:
    """Write a skill with `entries` and one current grading row per entry. `prompts` gives the control prompts."""
    target = root / "skill"
    target.mkdir()
    _ = (target / "SKILL.md").write_text(f"---\nname: {name}\ndescription: probe\n---\nWrite reports.\n")
    listed = [entry("c1")] if entries is None else list(entries)
    write_json(target / "evals/evals.json", {"skill_name": name, "evals": listed})
    rows: dict[str, object] = {}
    for item in listed:
        case_id = cast(str, item["name"])
        row: dict[str, object] = {"input_hash": _need_suite.input_hash(cast(str, item["prompt"]), {}), "criteria": [CRITERION]}
        if prompts and case_id in prompts:
            row["control_prompt"] = prompts[case_id]
        rows[case_id] = row
    write_grading(target, rows)
    return target


def grading(target: Path) -> dict[str, dict[str, object]]:
    return cast(dict[str, dict[str, object]], json.loads((target / "evals/grading.json").read_text())["cases"])


def write_grading(target: Path, rows: Mapping[str, object]) -> None:
    write_json(target / "evals/grading.json", {"version": 1, "cases": rows})


def tree_digest(root: Path) -> str:
    seen = hashlib.sha256()
    for path in sorted(root.rglob("*")):
        seen.update(path.relative_to(root).as_posix().encode())
        if path.is_file():
            seen.update(path.read_bytes())
    return seen.hexdigest()


class FakeNeed(FakeRunProvider):
    """Record each trial call. `skill` and `control` hold the keys that replace those of a passing result.

    `spent` is the spend of the whole run. The default is a run in which no call reported a cost.
    """

    def __init__(self, *, skill: Mapping[str, object] | None = None, control: Mapping[str, object] | None = None,
                 fail_after: int | None = None, spent: Mapping[str, object] | None = None) -> None:
        super().__init__()
        self.opened: int = 0
        self.closed: int = 0
        self.calls: list[tuple[str, str, str, object]] = []
        self.blind: list[bool] = []
        self.replaced: dict[str, dict[str, object]] = {"skill": dict(skill or {}), "control": dict(control or {})}
        self.fail_after: int | None = fail_after
        self.spent: Mapping[str, object] | None = spent
        self.routed: list[tuple[str, str, dict[str, str]]] = []
        self._turn: Lock = Lock()  # The trials run in two threads; the count and the record must change together.

    def open(self, model: str, budget: object, checkpoint: object) -> FakeNeed:
        del model, budget, checkpoint
        self.opened += 1
        return self

    @override
    def close(self) -> None:
        self.closed += 1

    def _answer(self, arm: str, case: Case, sent: str) -> dict[str, object]:
        with self._turn:
            if self.fail_after is not None and len(self.calls) >= self.fail_after:
                raise CodedError("isolation-failed", "the fake stops here")
            self.calls.append((arm, case.identifier, sent, case.expected))
        passed: dict[str, object] = {"score": 1.0 if arm == "skill" else 0.0, "loaded": True if arm == "skill" else None,
                                     "usage": USAGE}
        return passed | self.replaced[arm]

    def spend(self) -> dict[str, object]:
        return dict(self.spent or {"usd": None, "calls": len(self.calls) + len(self.routed), "priced_calls": 0})

    def route(self, prompt: str, catalog: tuple[Candidate, Mapping[str, str]]) -> dict[str, object]:
        """Start the measured skill when the prompt holds `START`."""
        with self._turn:
            self.routed.append((prompt, catalog[0].skill, dict(catalog[1])))
        return {"started": "START" in prompt}

    def evaluate(self, candidate: object, case: Case, *, checks: object, blind: bool = False) -> dict[str, object]:
        del candidate, checks
        self.blind.append(blind)
        return self._answer("skill", case, case.request)

    def control(self, case: Case, *, contract: object, prompt: str | None = None, checks: object) -> dict[str, object]:
        del contract, checks
        return self._answer("control", case, case.request if prompt is None else prompt)
