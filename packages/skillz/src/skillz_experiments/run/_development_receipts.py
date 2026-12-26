"""Read reviewed development receipts without opening a session, a grader or the mixed report."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple, cast
from uuid import UUID

from skillz_experiments._audit import identity as judge_identity
from skillz_experiments._candidate import Candidate, candidate_files, load_frozen
from skillz_experiments._cases import Case, digest, load_cases, mapping, string
from skillz_experiments._contract import Contract, parse
from skillz_experiments._records import DEVELOPMENT, SCHEMA_VERSION, development_key, read_text
from skillz_experiments.run._baseline import baseline_finished
from skillz_experiments.run._baseline_pass import baseline_slots
from skillz_experiments.run._observations import recording_identity
from skillz_experiments.run._open import judge_kind
from skillz_experiments.run._record_fields import int_field, record_outcomes, text_field
from skillz_experiments.run._resume import require_private


class Slot(NamedTuple):
    key: str
    split: str
    arm: str
    repeat: int | None


@dataclass(frozen=True)
class Observation:
    case: Case
    item: dict[str, object]
    stored: str


@dataclass(frozen=True)
class Baseline:
    run_id: str
    settings: str
    contract: Contract
    slots: dict[Slot, Observation | None]


def _unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("duplicate receipt field")
    return fields


def _read(out: Path, name: str) -> dict[str, object]:
    return mapping(cast(object, json.loads(read_text(out, name, 10_000_000), object_pairs_hook=_unique)))


def _hash(record: dict[str, object], key: str) -> str:
    value = text_field(record, key)
    if not re.fullmatch("[0-9a-f]{64}", value):
        raise ValueError("invalid fingerprint")
    return value


def _bind(out: Path, record: dict[str, object], index: dict[str, object], expected: str) -> Contract:
    if (int_field(record, "schema_version") != SCHEMA_VERSION or int_field(index, "version") != 1
            or not baseline_finished(record) or record["phase"] != "prepared"
            or {"search", "gate", "replay", "winner"}.intersection(record)
            or mapping(record["passes"])["confirmation"] != "not-run"):
        raise ValueError("not a reviewed development baseline")
    if any(index[key] != record[key] for key in ("run_id", "contract_hash", "seed_hash", "target_hash", "target_edit")):
        raise ValueError("index belongs to another run")
    if str(UUID(text_field(record, "run_id"))) != record["run_id"]:
        raise ValueError("invalid run identity")
    _ = _hash(record, "target_hash")
    if "identity" in index and index["identity"] != recording_identity(record):
        raise ValueError("different recording environment")
    contract = parse(record["contract"], text_field(record, "contract_source"))
    frozen = load_frozen(mapping(record["seed_frozen"]), out / "frozen")
    seed = Candidate(candidate_files(record["seed"]), (), contract, frozen)
    if (contract.identity != record["contract_hash"] or "SKILL.md" not in seed.files
            or not expected == record["seed_hash"] == seed.identity):
        raise ValueError("unexpected contract or skill")
    return contract


def _cases(out: Path, record: dict[str, object], contract: Contract) -> dict[str, Case]:
    manifest = _read(out, "cases.json")
    if (digest(manifest) != record["dataset_hash"] or manifest["approved_hash"] != _hash(record, "cases_hash")
            or manifest["seed"] != record["split_seed"]):
        raise ValueError("different approved inputs")
    cases = load_cases(out / "cases.json", contract.grader_types())
    if any(contract.grader(case.kind).argv for case in cases):
        _ = _hash(record, "reviewed_graders")
    visible = {case.identifier: case for case in cases if case.split in ("train", "validation")}
    exposed = record["exposed"]
    if (not visible or not all(case.eligible for case in visible.values()) or not isinstance(exposed, list)
            or sorted(cast(list[str], exposed)) != sorted(visible)):
        raise ValueError("unexpected development membership")
    started = {digest((arm, name, repeat)): name for name, case in visible.items() for arm, repeat in baseline_slots(case)}
    if record["development_started"] != started:
        raise ValueError("different development reservations")
    return visible


def _settings(record: dict[str, object], contract: Contract, cases: dict[str, Case]) -> str:
    harness = mapping(record["harness"])
    preflight = mapping(record["preflight"])
    roles = mapping(preflight["roles"])
    if (roles.keys() != harness.keys() or not {"task", "judge", "reflection"} <= harness.keys()
            or not digest(roles) == preflight["environment_hash"] == record["environment_hash"]):
        raise ValueError("incomplete harness evidence")
    for role in harness.values():
        _ = _hash(mapping(role), "fingerprint")
    if any(contract.judged(case.kind) for case in cases.values()):
        model = text_field(mapping(harness["judge"]), "model")
        if model != record["judge_model"] or record["judge"] != judge_identity(model, judge_kind(contract)):
            raise ValueError("different judge")
    compatibility = mapping(record["compatibility"])
    fields = mapping(compatibility["fields"])
    task = mapping(harness["task"])
    splits = {split: sorted(name for name, case in cases.items() if case.split == split)
              for split in ("train", "validation")}
    same = ("contract_hash", "reviewed_plan", "edit", "repeats", "statistics", "validation_policy", "val_policy")
    if (digest(fields) != compatibility["fingerprint"] or fields["skill"] != contract.skill
            or fields["split_digest"] != digest(splits) or fields["judge_model"] != record.get("judge_model")
            or fields["task_model"] != string(task["model"], "model") or fields["adapter"] != string(task["adapter"], "adapter")
            or any(fields[key] != record[key] for key in same)):
        raise ValueError("inconsistent compatibility receipt")
    for key in ("reviewed_plan", "engine_hash"):
        _ = _hash(record, key)
    for key in ("scoring_digest", "leakage_digest"):
        _ = _hash(fields, key)
    _ = mapping(fields["claude_options"])
    return digest([recording_identity(record), record["cases_hash"], record["split_seed"], record.get("reviewed_graders"),
                   string(record["model"], "model"), string(record["adapter"], "adapter"),
                   record["judge_model_flag"], record.get("claude_options"), record["target_edit"]])


def _pair(value: object) -> list[object]:
    if not isinstance(value, list) or len(cast(list[object], value)) != 2:
        raise ValueError("unidentifiable trial order")
    return cast(list[object], value)


def read_baseline(out: Path, expected: str) -> Baseline:
    require_private(out)
    record, index = _read(out, "run.json"), _read(out, DEVELOPMENT)
    contract = _bind(out, record, index, expected)
    cases = _cases(out, record, contract)
    settings = _settings(record, contract, cases)
    rows, trials = mapping(index["cases"]), mapping(mapping(record["passes"])["trials"])
    if not cases.keys() == rows.keys() == trials.keys():
        raise ValueError("unindexed cases")
    outcomes = _outcomes(record, cases)
    slots: dict[Slot, Observation | None] = {}
    for name, case in cases.items():
        row = mapping(rows[name])
        key = development_key(case)
        if row["key"] != key or row["split"] != case.split:
            raise ValueError("changed development case")
        scores, grades = _pair(row["scores"]), _pair(trials[name])
        for position, (arm, repeat) in enumerate(baseline_slots(case)):
            item = outcomes.get((name, arm, repeat))
            slot = Slot(key, case.split, arm, repeat)
            stored = grades[position]
            if slot in slots or stored not in ("pass", "fail", "unknown", None):
                raise ValueError("ambiguous development verdict")
            score = scores[position]
            if type(score) not in (int, float) or not 0 <= cast(float, score) <= 1:
                raise ValueError("invalid indexed score")
            if item and "score" in item and item["score"] != score:
                raise ValueError("different indexed score")
            slots[slot] = Observation(case, item, str(stored or "unknown")) if item else None
    return Baseline(text_field(record, "run_id"), settings, contract, slots)


def _outcomes(record: dict[str, object], cases: dict[str, Case]) -> dict[tuple[str, str, int | None], dict[str, object]]:
    result: dict[tuple[str, str, int | None], dict[str, object]] = {}
    seed = record["seed_hash"]
    for item in record_outcomes(record):
        name, arm = text_field(item, "case_id"), text_field(item, "arm")
        repeat = int_field(item, "repeat") if "repeat" in item else None
        case = cases[name]
        slot = (name, arm, repeat)
        if (slot in result or (arm, repeat) not in baseline_slots(case) or item["split"] != case.split
                or item["candidate_hash"] != seed or item["case_hash"] != digest(name)
                or item.get("search_candidate") != (seed if arm == "search" else None)):
            raise ValueError("duplicate or foreign observation")
        result[slot] = item
    return result
