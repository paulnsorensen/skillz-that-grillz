"""The suite of a `need` run: the task cases of a skill, their committed criteria, and the control prompts.

The cases come from `evals/evals.json`. `evals/grading.json` holds the criteria and the control prompt of each case.
Each stop here comes before any model call.
"""
from __future__ import annotations

import os
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import cast

from skillz_experiments._cases import Case, CodedError, Fixture, case_criteria, digest, loads_untrusted, mapping, string
from skillz_experiments._contract import Contract
from skillz_experiments._intake import intake_contract
from skillz_experiments._records import grader_fingerprint, read_text
from skillz_experiments._seed import seed_cases
from skillz_experiments.run._need_report import SETTINGS

GRADING = "evals/grading.json"
RECORDS = "evals/need.json"
FILE_LIMIT = 1_000_000
DEFAULT_FAMILY = "default"
KIND = "task"
_UNSUPPORTED_GRADERS = frozenset({"journey", "audit"})  # Neither arm can grade a task case with one of these.
_ROW_KEYS = frozenset({"input_hash", "criteria", "control_prompt"})
_RECORD_TEXTS = ("harness", "date", "requested_model", "suite_hash", "skill_hash", "engine_hash")
_OPTIONAL_TEXTS = ("observed_model", "cli_version", "judge_model", "effort")


@dataclass(frozen=True)
class Suite:
    contract: Contract
    cases: tuple[Case, ...]
    control_prompts: Mapping[str, str]
    skipped: tuple[dict[str, str], ...]
    identity: str


def input_hash(request: str, files: Mapping[str, Fixture]) -> str:
    """Return the digest of the input of a case. A grading row is current only for this value."""
    return digest({"request": request, "files": dict(files)})


def suite_hash(contract: Contract, cases: Sequence[Case], control_prompts: Mapping[str, str]) -> str:
    """Return the digest of everything that the scores and the findings depend on, apart from the skill and the model."""
    rows = [{"id": case.identifier, "family": case.family, "input_hash": input_hash(case.request, case.files),
             "expected": case.expected, "control_prompt": control_prompts.get(case.identifier)}
            for case in sorted(cases, key=lambda case: case.identifier)]
    grader = contract.grader(KIND)
    commands = {name: argv for name, argv in ((KIND, grader.argv), (f"{KIND}-capture", grader.capture)) if argv}
    try:
        graders = grader_fingerprint(commands)  # The content of the external files that the gate and the capture run.
    except CodedError:
        raise CodedError("review-changed", f"cannot read the command grader or the capture of the `{KIND}` kind; "
                         + "fix its command in the contract, then call need again") from None
    # The contract fields that change a trial of this kind. The skill hash does not cover the contract file.
    document = contract.data()
    fields = {key: document[key] for key in ("invocation", "helper", "surface") if key in document}
    fields["grader"] = mapping(document["kinds"])[KIND]
    return digest({"cases": rows, "contract": fields, "settings": SETTINGS}
                  | ({} if graders is None else {"grader_files": graders}))


def load(target: Path) -> Suite:
    """Read the suite of the skill at `target`, or stop with a `CodedError`."""
    contract = intake_contract(target)
    if KIND not in contract.kinds:
        raise CodedError("contract-kinds", f"`need` runs task cases, and the contract declares no kind `{KIND}`")
    if (grader := contract.grader(KIND).type) in _UNSUPPORTED_GRADERS:
        raise CodedError("contract-kinds", "`need` grades a task case with the exact-json, command, judge, or hybrid "
                         + f"grader, and the contract grades `{KIND}` with `{grader}`")
    entries = [entry for entry in seed_cases(target) or [] if entry["kind"] == KIND]
    rows = _grading(target)
    _check_control_prompts(contract.skill, entries, rows)
    named = re.compile(rf"(?<![\w-])[/$]?{re.escape(contract.skill)}(?![\w-])")
    selected: list[Mapping[str, object]] = []
    skipped: list[dict[str, str]] = []
    for entry in entries:
        identifier = cast(str, entry["id"])
        if named.search(cast(str, entry["request"])) and "control_prompt" not in rows.get(identifier, {}):
            skipped.append({"case_id": identifier, "reason": "not-applicable"})
        elif any("skills" in PurePosixPath(path).parts for path in cast(Mapping[str, Fixture], entry["files"])):
            # The contamination scan voids a control trial that names a `skills/` path.
            skipped.append({"case_id": identifier, "reason": "files-under-skills"})
        else:
            selected.append(entry)
    _check_rows(contract, selected, rows)
    if not selected:
        raise CodedError("cases-missing", "`need` reads the task cases of evals/evals.json, and none of them can run",
                         {"skipped": skipped})
    cases = tuple(_case(contract, entry, rows.get(cast(str, entry["id"]), {})) for entry in selected)
    prompts = {case.identifier: cast(str, rows[case.identifier]["control_prompt"])
               for case in cases if "control_prompt" in rows.get(case.identifier, {})}
    return Suite(contract, cases, prompts, tuple(skipped), suite_hash(contract, cases, prompts))


def earlier_records(target: Path) -> list[Mapping[str, object]]:
    """Return the records that `evals/need.json` holds, or none when the skill has no such file."""
    if not os.path.lexists(target / RECORDS):
        return []
    try:
        document = mapping(loads_untrusted(read_text(target, RECORDS, FILE_LIMIT)))
        records = document.get("records")
        if document.get("version") != 1 or not isinstance(records, list):
            raise ValueError("the file needs `version` 1 and a `records` list")
        return [_record(value) for value in cast(list[object], records)]
    except (ValueError, OSError) as error:
        raise CodedError("need-records-unreadable", f"{RECORDS} is not readable: {error}") from None


def _record(value: object) -> Mapping[str, object]:
    """Check the fields of a committed record that the comparison reads."""
    record = mapping(value)
    for name in _RECORD_TEXTS:
        _ = string(record.get(name), name)
    for name in _OPTIONAL_TEXTS:
        if record.get(name) is not None:
            _ = string(record[name], name)
    families = record.get("families")
    if not isinstance(families, list):
        raise ValueError("`families` must be a list")
    for row in cast(list[object], families):
        for name in ("family", "finding"):
            _ = string(mapping(row).get(name), name)
    return record


def _grading(target: Path) -> dict[str, Mapping[str, object]]:
    if not os.path.lexists(target / GRADING):
        return {}
    try:
        document = mapping(loads_untrusted(read_text(target, GRADING, FILE_LIMIT)))
        if document.get("version") != 1 or set(document) - {"version", "cases", "prerequisites"}:
            raise ValueError("the file needs `version` 1 and `cases`")
        return {identifier: _row(identifier, value) for identifier, value in mapping(document.get("cases")).items()}
    except (ValueError, OSError) as error:
        raise CodedError("grading-unreadable", f"{GRADING} is not readable: {error}") from None


def _row(identifier: str, value: object) -> Mapping[str, object]:
    row = mapping(value)
    if set(row) - _ROW_KEYS:
        raise ValueError(f"case {identifier} has an unknown key")
    _ = string(row.get("input_hash"), f"{identifier}.input_hash")
    if "control_prompt" in row and not string(row["control_prompt"], f"{identifier}.control_prompt").strip():
        raise ValueError(f"{identifier}.control_prompt must not be blank")
    return row


def _stop(code: str, message: str, entries: Sequence[Mapping[str, object]]) -> CodedError:
    cases = [{"case_id": entry["id"], "input_hash": _entry_hash(entry)} for entry in entries]
    return CodedError(code, f"{message}: {', '.join(str(case['case_id']) for case in cases)}", {"cases": cases})


def _entry_hash(entry: Mapping[str, object]) -> str:
    return input_hash(cast(str, entry["request"]), cast(Mapping[str, Fixture], entry["files"]))


def _check_control_prompts(skill: str, entries: Sequence[Mapping[str, object]],
                           rows: Mapping[str, Mapping[str, object]]) -> None:
    called = re.compile(rf"(?<![\w-])[/$]{re.escape(skill)}(?![\w-])")
    calling = [entry for entry in entries
               if called.search(str(rows.get(cast(str, entry["id"]), {}).get("control_prompt", "")))]
    if calling:
        raise _stop("control-prompt-names-skill", f"a control prompt calls the skill `{skill}`", calling)


def _check_rows(contract: Contract, selected: Sequence[Mapping[str, object]],
                rows: Mapping[str, Mapping[str, object]]) -> None:
    stale = [entry for entry in selected
             if (row := rows.get(cast(str, entry["id"]))) is not None and row["input_hash"] != _entry_hash(entry)]
    if stale:
        raise _stop("grading-stale", f"the row in {GRADING} is for another input", stale)
    if contract.judged(KIND):
        bare = [entry for entry in selected if not rows.get(cast(str, entry["id"]), {}).get("criteria")]
        if bare:
            raise _stop("case-criteria-missing", f"{GRADING} holds no criteria", bare)


def _case(contract: Contract, entry: Mapping[str, object], row: Mapping[str, object]) -> Case:
    """Build a case. A judged case holds the criteria of its row and no other one, so the assertions are dropped."""
    identifier = cast(str, entry["id"])
    expected = entry["expected"]
    if contract.judged(KIND):
        _ = case_criteria(row, identifier)
        expected = {"expected_output": mapping(expected)["expected_output"], "criteria": row["criteria"]}
    return Case(identifier, str(entry.get("family", DEFAULT_FAMILY)), "train", cast(str, entry["request"]),
                cast(dict[str, Fixture], entry["files"]), expected, "skill", True, kind=KIND)
