"""Show a whole eval set on one page, and record one approval of it.

`review` reads the eval files of a skill. `case_page` shows the draft cases of a run at its `cases-unapproved` stop.
Each page names the hash that its approval takes, and code computes that hash from the same cases that the page shows.
"""
from __future__ import annotations

import ast
import json
import os
from collections.abc import Iterable, Mapping, Sequence
from contextlib import suppress
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from typing import cast

from skillz_experiments._cases import Case as TrialCase, CodedError, mapping
from skillz_experiments._contract import LOCATION, Contract, read_contract
from skillz_experiments._intake import IntakeCase, approval_question, case_hash
from skillz_experiments._records import approval_digest, read_text, write_bytes
from skillz_experiments._seed import seed_cases
from skillz_experiments.harness import Configuration
from skillz_experiments.run._design import DESIGN, Design, load_design
from skillz_experiments.run._export import is_inside
from skillz_experiments.run._review_page import Page, State, families, render

RUN_DESIGN = "cases.design.json"
RUN_PAGE = "cases.review.html"
GATE_LIMIT = 64 * 1024
Case = Mapping[str, object]


def _kinds(contract: Contract) -> dict[str, dict[str, object]]:
    return {kind: mapping(entry) for kind, entry in mapping(contract.data()["kinds"]).items()}


def _gates(target: Path) -> dict[str, tuple[str, str]]:
    """Return the gate path and the gate docstring of each kind that names a gate file."""
    if not os.path.lexists(target / LOCATION):
        return {}
    found: dict[str, tuple[str, str]] = {}
    for kind, entry in mapping(mapping(read_contract(target)).get("kinds")).items():
        gate = mapping(entry).get("gate")
        if isinstance(gate, str):
            text = ""
            with suppress(SyntaxError):
                text = ast.get_docstring(ast.parse(read_text(target, gate, GATE_LIMIT))) or ""
            found[kind] = (gate, text)
    return found


def _grader_files(contract: Contract) -> dict[str, str]:
    """Return the digest of each file that a grader command names by absolute path. A gate file is part of the kind already."""
    named = {part for grader in contract.kinds.values() for part in (*grader.argv, *grader.capture) if os.path.isabs(part)}
    return {part: sha256(Path(part).read_bytes()).hexdigest() for part in sorted(named) if Path(part).is_file()}


def _set_hash(cases: Sequence[Case], contract: Contract, design: Design) -> str:
    """Hash all that the page shows: the cases with their fixtures, how each kind is graded, and the design file."""
    ordered = sorted(cases, key=lambda case: str(case["id"]))
    files = _grader_files(contract)
    return approval_digest({"cases": ordered, "kinds": _kinds(contract), "design": design.data()}
                           | ({"grader_files": files} if files else {}))


def _family_names(cases: Iterable[Case], design: Design, name: str) -> list[str]:
    """Return the families in file order. Refuse a wrong answer for any other family, because no page would show it."""
    names = list(families(cases))
    if unknown := sorted(set(design.wrong_answers) - set(names)):
        raise CodedError("design-invalid", f"{name}: wrong_answers names no case family: {', '.join(unknown)}; "
                         + f"the families are {', '.join(names)}")
    return names


def _write_page(path: Path, target: Path, contract: Contract, cases: Sequence[Case], design: Design, approval: str,
                state: State) -> None:
    page = Page(contract.skill, cases, _kinds(contract), _gates(target), design, approval, state)
    _ = write_bytes(path, render(page).encode("utf-8"))


def _record(target: Path, approval: str) -> None:
    """Write the approved hash to the design file and keep its other fields."""
    path = target / DESIGN
    raw = mapping(cast(object, json.loads(path.read_text(encoding="utf-8")))) if path.exists() else {"schema_version": 1}
    _ = write_bytes(path, (json.dumps(raw | {"approved": approval}, indent=2, ensure_ascii=False) + "\n").encode("utf-8"),
                    mode=0o644)


def review(target: Path, contract: Contract, out: Path, approve_cases: str | None = None) -> dict[str, object]:
    """Write the page of the checked-in eval set to `out`. With `approve_cases`, record that approval in `evals/design.json`.

    A hash that does not match the current files records nothing, and the new page still appears, so that the user can read it.
    A hash that matches is recorded first, so the page says that the set is approved only when the record holds it.
    """
    if is_inside(out, target):
        raise CodedError("usage", f"--out {out} is inside the skill; the page holds the answers of the cases, so write it elsewhere")
    cases = seed_cases(target)
    if not cases:
        raise CodedError("evals-missing", f"{target} has no evals/evals.json and no evals/journeys.json; write the cases first")
    design = load_design(target)
    names = _family_names(cases, design, DESIGN)
    found = _set_hash(cases, contract, design)
    if approve_cases == found:
        _record(target, found)
    approved = found if approve_cases == found else design.approved
    state: State = "new" if approved is None else "approved" if approved == found else "changed"
    out.parent.mkdir(parents=True, exist_ok=True)
    _write_page(out, target, contract, cases, design, found, state)
    if approve_cases not in (None, found):
        raise CodedError("cases-unapproved", "the approved hash does not match the eval set, so nothing was recorded; show the user "
                         + "the new page and ask again", {"case_hash": found, "page": str(out)})
    return {"page": str(out), "case_hash": found, "approval": state, "cases": len(cases), "families": len(names),
            "no_wrong_answer": [name for name in names if name not in design.wrong_answers]}


def run_approval(out: Path, target: Path, draft: Sequence[IntakeCase], cases: Sequence[IntakeCase], seed: int,
                 statistics: Mapping[str, object], contract: Contract, scope: Mapping[str, object]) -> tuple[Design, str, str]:
    """Return the design behind a run's cases, the hash that freezes them, and the hash that the user approves.

    The design comes from `RUN/cases.design.json`, or from the skill when the run has none. The run's own file must fit the
    whole draft. A run of named cases takes fewer cases than the draft, so the page and the approved hash keep only the
    wrong answers of the families that the run takes. Approval also binds the grading contract.
    """
    own = os.path.lexists(out / RUN_DESIGN)
    design = load_design(out, RUN_DESIGN) if own else load_design(target)
    if own:
        _ = _family_names([case.data() for case in draft], design, RUN_DESIGN)
    shown = families(case.data() for case in cases)
    design = replace(design, wrong_answers={name: text for name, text in design.wrong_answers.items() if name in shown})
    frozen = case_hash(cases, seed, statistics)
    notes = {"design": design.data()} if design.choices or design.wrong_answers else {}
    approved = approval_digest({"cases": frozen, "contract": contract.identity, **notes, **scope})
    return design, frozen, approved


def case_page(out: Path, target: Path, contract: Contract, cases: Sequence[IntakeCase], design: Design, approval: str,
              seed: int, statistics: Mapping[str, object], snapshot: str) -> dict[str, object]:
    """Show the same selected cases and approval hash in the question and the page."""
    path = out / RUN_PAGE
    _write_page(path, target, contract, [case.data() for case in cases], design, approval, "run")
    question = approval_question(cases, seed, contract, statistics, approval)
    return {"question": f"Skill snapshot (not locked): {snapshot}\n{question}", "case_hash": approval,
            "seed": seed, "page": str(path)}


def trial_plan(contract: Contract, cases: Sequence[IntakeCase | TrialCase], *, repeats: int, phase: str,
               snapshot: str, record: Path, configuration: Configuration | None, adapter: str, model: str,
               judge_model: str | None, controls: Mapping[str, str] | None = None) -> dict[str, object]:
    """Describe the trials already selected for sizing. Never copy the simulator brief into the plan."""
    rows: dict[str, dict[str, object]] = {}
    for case in cases:
        row: dict[str, object] = {"kind": case.kind, "family": case.family, "expected": case.expected}
        if isinstance(case, IntakeCase):
            row["split"] = case.split
        if case.journey is not None:
            row["max_turns"] = case.journey.max_turns
            row["checks"] = [check.data() for check in case.journey.checks]
        if controls and case.identifier in controls:
            row["control_prompt"] = controls[case.identifier]
        rows[case.identifier] = row
    kinds = _kinds(contract)
    roles = ({"task": {"adapter": adapter, "model": model}, "judge": {"adapter": adapter, "model": judge_model}}
             if configuration is None else {name: {"adapter": role.adapter, "model": role.model}
                                             for name, role in configuration.roles.items()})
    return {"cases": rows, "graders": {case.kind: kinds[case.kind] for case in cases}, "skill_hash": snapshot,
            "contract_hash": contract.identity, "roles": roles, "phase": phase, "repeats": repeats,
            "private_record": str(record)}
