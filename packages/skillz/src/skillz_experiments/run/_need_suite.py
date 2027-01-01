"""The suite of a `need` run: the cases of the selected kinds, their committed criteria, and the control prompts.

The task cases come from `evals/evals.json`, and the journey cases from `evals/journeys.json`. `evals/grading.json`
holds the control prompt of each case, and the criteria of each case that is not a journey.
Each stop here comes before any model call.
"""
from __future__ import annotations

import json
import os
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import cast

from skillz_experiments._cases import Case, CodedError, Fixture, case_criteria, digest, loads_untrusted, mapping, string
from skillz_experiments._contract import Contract
from skillz_experiments._intake import check_helper_input, intake_contract
from skillz_experiments._records import grader_fingerprint, read_text
from skillz_experiments._seed import seed_cases
from skillz_experiments.run._need_journey import journey_case, without_skill_checks
from skillz_experiments.run._need_report import ROUTE_SETTINGS, SETTINGS
from skillz_experiments.run._plan import scored_kinds

GRADING = "evals/grading.json"
RECORDS = "evals/need.json"
FILE_LIMIT = 1_000_000
# Only a person writes the `decision` object of `evals/need.json`.
DECISION_CHOICES = ("keep", "shorten", "retire")
DECISION_KEYS = ("choice", "reason", "revisit")
DEFAULT_FAMILY = "default"
KIND = "task"
ROUTED_KINDS = ("trigger", "near-miss")
_UNSUPPORTED_GRADERS = frozenset({"journey", "audit"})  # Neither arm can grade a task case with one of these.
ROW_KEYS = frozenset({"input_hash", "criteria", "control_prompt"})
RECORD_TEXTS = ("harness", "date", "requested_model", "suite_hash", "skill_hash", "engine_hash")
OPTIONAL_TEXTS = ("observed_model", "cli_version", "judge_model", "effort")


@dataclass(frozen=True)
class Suite:
    contract: Contract
    cases: tuple[Case, ...]
    control_prompts: Mapping[str, str]
    skipped: tuple[dict[str, str], ...]
    identity: str
    kinds: tuple[str, ...]
    routing: tuple[tuple[str, str], ...] = ()
    """The `(kind, request)` of each routing prompt, or none without a routing probe."""
    dropped: tuple[dict[str, str], ...] = ()
    """The `kind` and `check` name of each check that neither arm is scored on."""

    @property
    def case_ids(self) -> list[str]:
        return sorted({case.identifier for case in self.cases})


def input_hash(request: str, files: Mapping[str, Fixture]) -> str:
    """Return the digest of the input of a case. A grading row is current only for this value."""
    return digest({"request": request, "files": dict(files)})


def suite_hash(contract: Contract, cases: Sequence[Case], control_prompts: Mapping[str, str],
               kinds: Sequence[str]) -> str:
    """Return the digest of everything that the scores and the findings depend on, apart from the skill and the model."""
    rows = [{"id": case.identifier, "kind": case.kind, "family": case.family,
             "input_hash": input_hash(case.request, case.files), "expected": case.expected,
             "journey": None if case.journey is None else case.journey.data(),
             "control_prompt": control_prompts.get(case.identifier)}
            for case in sorted(cases, key=lambda case: case.identifier)]
    commands = {name: argv for kind in kinds for name, argv in (
        (f"gate:{kind}", contract.grader(kind).argv), (f"capture:{kind}", contract.grader(kind).capture)) if argv}
    try:
        graders = grader_fingerprint(commands, sandboxed=True)
    except CodedError:
        raise CodedError("review-changed", "cannot read the command grader or the capture of a selected kind; "
                         + "fix its command in the contract, then call need again") from None
    # The contract fields that change a trial of these kinds. The skill hash does not cover the contract file.
    document = contract.data()
    fields = {key: document[key] for key in ("invocation", "helper", "surface") if key in document}
    fields["graders"] = {kind: mapping(document["kinds"])[kind] for kind in kinds}
    return digest({"cases": rows, "contract": fields, "settings": SETTINGS}
                  | ({} if graders is None else {"grader_files": graders}))


def load(target: Path, kinds: Sequence[str] = (), *, routing: bool = False) -> Suite:
    """Read the suite of the skill at `target` for `kinds`, or for `task` alone. Stop with a `CodedError`.

    `routing` adds the `trigger` and `near-miss` prompts of evals/evals.json, and the suite hash then covers them. It
    changes the hash also when the skill has no such prompt.
    """
    contract = intake_contract(target)
    if contract.surface and (companions := contract.surface.companions):
        raise CodedError("need-requires-skill", f"`need` cannot stage companions ({', '.join(companions)}); "
                         + "use measure or improve for handoffs, and use outcome cases for a single skill in need")
    selected_kinds = tuple(dict.fromkeys(kinds)) or (KIND,)
    if KIND in selected_kinds:
        _check_task_kind(contract)
    _ = scored_kinds(contract, selected_kinds)
    seeded = seed_cases(target, journey_family=DEFAULT_FAMILY) or []
    entries = [entry for entry in seeded if entry["kind"] in selected_kinds]
    rows = read_grading(target)
    _check_control_prompts(contract.skill, entries, rows)
    named = re.compile(rf"(?<![\w-])[/$]?{re.escape(contract.skill)}(?![\w-])")
    selected: list[Mapping[str, object]] = []
    skipped: list[dict[str, str]] = []
    for entry in entries:
        identifier = cast(str, entry["id"])
        if named.search(cast(str, entry["request"])) and "control_prompt" not in rows.get(identifier, {}):
            skipped.append({"case_id": identifier, "reason": "not-applicable", "input_hash": _entry_hash(entry)})
        elif any("skills" in PurePosixPath(path).parts for path in _files(entry)):
            # The contamination scan voids a control trial that names a `skills/` path.
            skipped.append({"case_id": identifier, "reason": "files-under-skills"})
        else:
            selected.append(entry)
    check_rows(contract, selected, rows)
    if not selected:
        raise CodedError("cases-missing", "`need` reads the cases of evals/evals.json and evals/journeys.json of the "
                         + f"kinds {', '.join(selected_kinds)}, and none of them can run", {"skipped": skipped})
    cases = tuple(graded_case(contract, entry, rows.get(cast(str, entry["id"]), {})) for entry in selected)
    check_helper_input(contract, cases)
    prompts = {case.identifier: cast(str, rows[case.identifier]["control_prompt"])
               for case in cases if "control_prompt" in rows.get(case.identifier, {})}
    identity = suite_hash(contract, cases, prompts, selected_kinds)  # Over the declared checks, before the drop.
    probes = tuple((cast(str, entry["kind"]), cast(str, entry["request"]))
                   for entry in seeded if entry["kind"] in ROUTED_KINDS) if routing else ()
    if routing:
        identity = digest({"suite": identity, "routing": sorted(probes), "settings": ROUTE_SETTINGS})
    contract, cases, dropped = without_skill_checks(contract, cases, selected_kinds, named)
    return Suite(contract, cases, prompts, tuple(skipped), identity, selected_kinds, probes, dropped)


def _check_task_kind(contract: Contract) -> None:
    if KIND not in contract.kinds:
        raise CodedError("contract-kinds", f"`need` runs task cases, and the contract declares no kind `{KIND}`")
    if (grader := contract.grader(KIND).type) in _UNSUPPORTED_GRADERS:
        raise CodedError("contract-kinds", "`need` grades a task case with the exact-json, command, judge, or hybrid "
                         + f"grader, and the contract grades `{KIND}` with `{grader}`")


def earlier_records(target: Path) -> list[Mapping[str, object]]:
    """Return the records that `evals/need.json` holds, or none when the skill has no such file."""
    return cast(list[Mapping[str, object]], read_records(target)["records"])


def _version_one(document: Mapping[str, object]) -> bool:
    version = document.get("version")
    return version == 1 and not isinstance(version, bool)


def read_records(target: Path) -> dict[str, object]:
    """Return the checked document of `evals/need.json`, or an empty one when the skill has no such file."""
    if not os.path.lexists(target / RECORDS):
        return {"version": 1, "records": []}
    try:
        document = mapping(loads_untrusted(read_text(target, RECORDS, FILE_LIMIT)))
        records = document.get("records")
        if not _version_one(document) or not isinstance(records, list):
            raise ValueError("the file needs `version` 1 and a `records` list")
        if set(document) - {"version", "records", "decision"}:
            raise ValueError("the file holds only `version`, `records`, and `decision`")
        if "decision" in document:
            _check_decision(document["decision"])
        return dict(document) | {"records": [_record(value) for value in cast(list[object], records)]}
    except (ValueError, OSError) as error:
        raise CodedError("need-records-unreadable", f"{RECORDS} is not readable: {error}") from None


def _check_decision(value: object) -> None:
    """Check the `decision` object that only a person writes."""
    decision = mapping(value)
    if set(decision) != set(DECISION_KEYS) or decision["choice"] not in DECISION_CHOICES:
        raise ValueError(f"`decision` needs {', '.join(DECISION_KEYS)}, and a choice of {', '.join(DECISION_CHOICES)}")
    for name in DECISION_KEYS:
        _ = string(decision[name], f"decision.{name}")


def _record(value: object) -> Mapping[str, object]:
    """Check the fields of a committed record that the comparison reads."""
    record = mapping(value)
    for name in RECORD_TEXTS:
        _ = string(record.get(name), name)
    for name in OPTIONAL_TEXTS:
        if record.get(name) is not None:
            _ = string(record[name], name)
    for name, item in (("kinds", "kind"), ("case_ids", "case ID")):
        values = record.get(name)
        if not isinstance(values, list) or not values:
            raise ValueError(f"`{name}` must be a list with at least one {item}")
        entries = [string(entry, name) for entry in cast(list[object], values)]
        if name == "case_ids" and len(set(entries)) != len(entries):
            raise ValueError("`case_ids` must not contain duplicates")
    families = record.get("families")
    if not isinstance(families, list):
        raise ValueError("`families` must be a list")
    for row in cast(list[object], families):
        for name in ("family", "finding"):
            _ = string(mapping(row).get(name), name)
    routing = mapping(record.get("routing", {}))
    for name in ("catalog_hash", "prompt_hash", "date"):
        if name in routing:
            _ = string(routing[name], f"routing.{name}")
    return record


def read_grading(target: Path, *, comparison: bool = False) -> dict[str, Mapping[str, object]]:
    """Return the checked rows of `evals/grading.json`, or none when the skill has no such file."""
    if not os.path.lexists(target / GRADING):
        return {}
    try:
        document = mapping(loads_untrusted(read_text(target, GRADING, FILE_LIMIT)))
        if not _version_one(document) or set(document) - {"version", "cases", "prerequisites"}:
            raise ValueError("the file needs `version` 1 and `cases`")
        if comparison and document.get("prerequisites"):
            raise ValueError("declare executable comparison prerequisites as contract probes, not grading metadata")
        return {identifier: _row(identifier, value) for identifier, value in mapping(document.get("cases")).items()}
    except (ValueError, OSError) as error:
        raise CodedError("grading-unreadable", f"{GRADING} is not readable: {error}") from None


def _row(identifier: str, value: object) -> Mapping[str, object]:
    row = mapping(value)
    if set(row) - ROW_KEYS:
        raise ValueError(f"case {identifier} has an unknown key")
    _ = string(row.get("input_hash"), f"{identifier}.input_hash")
    if "control_prompt" in row and not string(row["control_prompt"], f"{identifier}.control_prompt").strip():
        raise ValueError(f"{identifier}.control_prompt must not be blank")
    return row


def _named(message: str, entries: Sequence[Mapping[str, object]]) -> tuple[str, dict[str, object]]:
    """Return the message and the data of a stop that names `entries`. Each caller gives its code as a literal."""
    cases = [{"case_id": entry["id"], "input_hash": _entry_hash(entry)} for entry in entries]
    return f"{message}: {', '.join(str(case['case_id']) for case in cases)}", {"cases": cases}


def _files(entry: Mapping[str, object]) -> Mapping[str, Fixture]:
    return cast(Mapping[str, Fixture], entry.get("files", {}))


def _entry_hash(entry: Mapping[str, object]) -> str:
    return input_hash(cast(str, entry["request"]), _files(entry))


def _check_control_prompts(skill: str, entries: Sequence[Mapping[str, object]],
                           rows: Mapping[str, Mapping[str, object]]) -> None:
    called = re.compile(rf"(?<![\w-])[/$]{re.escape(skill)}(?![\w-])")
    calling = [entry for entry in entries
               if called.search(str(rows.get(cast(str, entry["id"]), {}).get("control_prompt", "")))]
    if calling:
        raise CodedError("control-prompt-names-skill", *_named(f"a control prompt calls the skill `{skill}`", calling))


def check_rows(contract: Contract, selected: Sequence[Mapping[str, object]], rows: Mapping[str, Mapping[str, object]]) -> None:
    stale = [entry for entry in selected
             if (row := rows.get(cast(str, entry["id"]))) is not None and row["input_hash"] != _entry_hash(entry)]
    if stale:
        raise CodedError("grading-stale", *_named(f"the row in {GRADING} is for another input", stale))
    journeys = contract.journey_kinds()
    for entry in selected:
        if "brief" in entry and entry["kind"] not in journeys:
            raise CodedError("contract-kinds", f"case {entry['id']!r}: kind {entry['kind']!r} needs a journey grader")
    extra = [entry for entry in selected
             if entry["kind"] in journeys and "criteria" in rows.get(cast(str, entry["id"]), {})]
    if extra:
        raise CodedError("grading-unreadable", *_named(f"{GRADING} holds criteria for a journey case, and its criteria "
                                                       + "come from evals/journeys.json", extra))
    bare = [entry for entry in selected if entry["kind"] not in journeys and contract.judged(cast(str, entry["kind"]))
            and not rows.get(cast(str, entry["id"]), {}).get("criteria")]
    if bare:
        raise CodedError("case-criteria-missing", *_named(f"{GRADING} holds no criteria", bare))


def _exact_reference(identifier: str, expected: object) -> object:
    reference = None if expected is None else mapping(expected).get("expected_output")
    if not isinstance(reference, str) or not reference.strip():
        raise CodedError("expected-missing", f"case {identifier!r}: set expected_output to a JSON value for exact-json")
    try:
        value = loads_untrusted(reference)
        _ = json.dumps(value, allow_nan=False)
    except (ValueError, RecursionError) as error:
        raise CodedError("expected-invalid", f"case {identifier!r}: expected_output is not valid JSON: {error}") from None
    return value


def graded_case(contract: Contract, entry: Mapping[str, object], row: Mapping[str, object], *, keep_assertions: bool = False) -> Case:
    """A cut keeps assertions. A blind need comparison does not."""
    identifier, kind = cast(str, entry["id"]), cast(str, entry["kind"])
    family = str(entry.get("family", DEFAULT_FAMILY))
    if kind in contract.journey_kinds():
        return journey_case(contract, entry, family)
    expected = entry.get("expected")
    if contract.judged(kind):
        _ = case_criteria(row, identifier)
        described = {} if expected is None else dict(mapping(expected))
        if not keep_assertions:
            described = {"expected_output": described["expected_output"]} if described else {}
        expected = described | {"criteria": row["criteria"]}
    elif contract.grader(kind).type == "exact-json":
        expected = _exact_reference(identifier, expected)
    return Case(identifier, family, "train", cast(str, entry["request"]), dict(_files(entry)), expected, "skill", True,
                kind=kind)
