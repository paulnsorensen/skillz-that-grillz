"""Join reusable grading criteria to current task inputs. Never accept a second copy of a prompt or fixture."""
from __future__ import annotations

import os
import shlex
from collections import Counter
from collections.abc import Iterator, Sequence
from dataclasses import replace
from itertools import pairwise
from pathlib import Path
from typing import cast

from skillz_experiments._cases import Case, CodedError, loads_untrusted, mapping, string
from skillz_experiments._contract import Contract
from skillz_experiments._intake import DraftCase, IntakeCase, Measurement, check_criteria, split_cases, too_few
from skillz_experiments._records import DEVELOPMENT, approval_digest, development_key, read_text

GRADING = "evals/grading.json"


def _config_redirect(line: str) -> bool:
    """Spot a direct shell redirect, not a comment or an example inside a quoted argument."""
    if ".config/" not in line or ">" not in line:
        return False
    words = shlex.shlex(line, punctuation_chars="<>;&|")
    words.wordchars = words.wordchars + "${}"  # Keep an unquoted $HOME or ${HOME} with its path.
    prefixes = ("$HOME/.config/", "${HOME}/.config/", "home/.config/")
    try:
        for op, path in pairwise(words):
            if op in (">", ">>", "&>", "&>>") and (
                    path.startswith("~/.config/") or path.removeprefix('"').startswith(prefixes)):
                return True
        return False
    except ValueError:
        # A quote can span several lines. This advisory cannot establish the destination.
        return False


def fixture_warnings(case: DraftCase) -> Iterator[dict[str, object]]:
    """Report the first suspect line of each setup script. Never execute a case input."""
    file, pointer = case.proof_origin or ("", "")
    for name, script in case.files.items():
        if not name.endswith((".sh", ".bash")) or not isinstance(script, str):
            continue
        for number, line in enumerate(script.splitlines(), 1):
            if _config_redirect(line):
                yield {"code": "case-fixture-claude-config", "severity": "warning", "file": file,
                       "pointer": pointer.removesuffix("/proof") + "/files",
                       "message": f"case {case.identifier}: {name}:{number} may write to $HOME/.config, read-only in Claude Code on Linux",
                       "fix": "keep setup writes in the workspace; for a Git identity use git -c user.name=... -c user.email=... commit",
                       "data": {"case_id": case.identifier, "fixture": name, "line": number}}
                break


def groups(findings: Sequence[dict[str, object]]) -> dict[str, object]:
    """Keep detail offsets stable so a summary can link back to every individual finding."""
    indexes: dict[str, list[int]] = {}
    cases: dict[str, dict[str, None]] = {}
    for index, item in enumerate(findings):
        code = str(item["code"])
        indexes.setdefault(code, []).append(index)
        name = mapping(item.get("data", {})).get("case_id")
        if isinstance(name, str):
            cases.setdefault(code, {})[name] = None
    return {code: {"count": len(details), "cases": list(cases.get(code, {})), "details": details}
            for code, details in indexes.items()}


def development(root: Path) -> tuple[dict[str, object], dict[str, dict[str, object]]]:
    """This projection is the only allowed source. Never fall back to mixed-split reports."""
    data = mapping(loads_untrusted(read_text(root, DEVELOPMENT, 8_000_000)))
    if type(data.get("version")) is not int or data["version"] != 1:
        raise ValueError("unsupported development baseline")
    rows = {name: mapping(value) for name, value in mapping(data.get("cases")).items()}
    for row in rows.values():
        scores = row.get("scores")
        if row.get("split") not in ("train", "validation") or not isinstance(scores, list):
            raise ValueError("expected development scores only")
        pair = cast(list[object], scores)
        if len(pair) != 2 or any(type(v) not in (int, float) or not 0 <= cast(float, v) <= 1 for v in pair):
            raise ValueError("expected two baseline scores in [0, 1]")
    return data, rows


def _grading(target: Path) -> tuple[dict[str, object], dict[str, list[str]]]:
    if not os.path.lexists(target / GRADING):
        return {}, {}
    raw = mapping(loads_untrusted(read_text(target, GRADING, 2_000_000)))
    if type(raw.get("version")) is not int or raw["version"] != 1 or raw.keys() - {"version", "cases", "prerequisites"}:
        raise ValueError(f"{GRADING}: expected version 1, cases and optional prerequisites")
    probes: dict[str, list[str]] = {}
    for name, argv in mapping(raw.get("prerequisites", {})).items():
        if not name.strip() or not isinstance(argv, list) or not argv or len(probes) >= 16:
            raise ValueError("expected up to 16 named prerequisite argv arrays")
        probes[name] = [string(arg, "prerequisite argument") for arg in cast(list[object], argv)]
    return mapping(raw.get("cases")), probes


def _tasks(drafted: Sequence[DraftCase], seed: int) -> tuple[list[IntakeCase], str]:
    tasks = [case for case in drafted if case.kind == "task"]
    if not tasks:
        raise ValueError("no existing task cases")
    if too_few(Counter(case.family for case in tasks)) is None:
        return split_cases(tasks, seed, "task", ()), "family-split"
    # A small test set has no independent holdout. It can never enter search or confirmation.
    return [IntakeCase(c.identifier, c.family, c.kind, c.request, c.source, c.files, c.expected,
                       proof=c.proof, proof_origin=c.proof_origin, split="train") for c in tasks], "all-exposed"


def _focus(baseline: Path, names: Sequence[str], cases: Sequence[IntakeCase],
           contract: Contract) -> tuple[str, dict[str, dict[str, object]]]:
    index, rows = development(baseline)
    available = {case.identifier for case in cases if case.split != "holdout"}
    if not names or not set(names) <= rows.keys() & available or len(set(names)) != len(names):
        raise ValueError("name distinct --case IDs in the original and current development set")
    if index.get("contract_hash") != contract.identity:
        raise ValueError("contract changed since the development baseline")
    return string(index.get("run_id"), "run_id"), {name: rows[name] for name in names}


def _check_key(case: IntakeCase, row: dict[str, object]) -> None:
    frozen = Case(case.identifier, case.family, case.split, case.request, case.files, case.expected,
                  case.source, provider_approved=False, kind=case.kind)
    if row.get("key") != development_key(frozen) or row["split"] != case.split:
        raise ValueError(f"development inputs changed for {case.identifier}")


def existing_tasks(target: Path, contract: Contract, drafted: Sequence[DraftCase], seed: int, baseline: Path | None,
                   names: Sequence[str]) -> tuple[Measurement, dict[str, dict[str, object]]]:
    """Select only after the full family assignment. Never show, probe or freeze excluded cases on a repair."""
    cases, layout = _tasks(drafted, seed)
    criteria, probes = _grading(target)
    if criteria and not contract.judged("task"):
        raise ValueError(f"{GRADING}: command-only tasks do not use judge criteria")
    if criteria.keys() - {case.identifier for case in cases}:
        raise ValueError(f"{GRADING}: grading entries must name existing tasks")
    prior: dict[str, dict[str, object]] = {}
    excluded = {case.identifier: case.kind for case in drafted if case.kind != "task"}
    run_id = None
    if baseline is not None:
        run_id, prior = _focus(baseline, names, cases, contract)
        cases = [case for case in cases if case.identifier in prior]
        excluded = {}
    elif names:
        raise ValueError("a focused task test needs --baseline and --case")
    inputs: dict[str, str] = {}
    missing: list[str] = []
    for index, case in enumerate(cases):
        name = case.identifier
        inputs[name] = approval_digest({"contract": contract.identity, "task": case.data(), "proof": case.proof})
        if name in criteria:
            row = mapping(criteria[name])
            if row.keys() != {"input_hash", "criteria"} or row["input_hash"] != inputs[name]:
                raise CodedError("grading-stale", f"review the grading for {name}; current input_hash: {inputs[name]}")
            cases[index] = replace(case, expected=mapping(case.expected) | {"criteria": row["criteria"]})
            check_criteria(contract, [cases[index]])
        elif contract.judged("task"):
            missing.append(name)
        if prior:
            _check_key(cases[index], prior[name])
    report: dict[str, object] = {
        "behavior": "not-tested", "live_calls": 0, "contract_hash": contract.identity,
        "scope": "focused-development" if prior else "existing-tasks", "layout": layout,
        "baseline_run": run_id, "historical_scores": {name: row["scores"] for name, row in prior.items()},
        "inputs": inputs, "missing_criteria": missing, "scored": list(inputs), "excluded": excluded,
        "prerequisites": probes}
    return Measurement(cases, report, probes, {case.family for case in drafted}), prior
