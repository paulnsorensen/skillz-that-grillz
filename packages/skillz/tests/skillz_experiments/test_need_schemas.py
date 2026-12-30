"""The schemas of `evals/grading.json` and `evals/need.json`, and their parity with the `need` readers."""
from __future__ import annotations

import json
from pathlib import Path
from typing import cast

import pytest
from jsonschema import Draft202012Validator

from _need_skill import CRITERION, FakeNeed, entry, write_json, write_skill
from claude_need import need
from skillz_experiments._cases import CodedError
from skillz_experiments._schemas import SchemaName, schema
from skillz_experiments.run import Stop, _need_suite

ROW = {"input_hash": "abc", "criteria": [CRITERION], "control_prompt": "Write it."}
RECORD = {"harness": "claude", "date": "2026-01-01T00:00:00Z", "requested_model": "m", "observed_model": None,
          "suite_hash": "s", "skill_hash": "k", "engine_hash": "e", "kinds": ["task"], "case_ids": ["c1"],
          "families": [{"family": "f", "finding": "floor"}]}
DECISION = {"choice": "retire", "reason": "The model does this.", "revisit": "Never."}


def records(**changes: object) -> dict[str, object]:
    return {"version": 1, "records": [RECORD]} | changes


def accepts(name: SchemaName, document: object) -> bool:
    return Draft202012Validator(schema(name)).is_valid(document)  # pyright: ignore[reportArgumentType, reportUnknownMemberType]


def reads(name: SchemaName, document: object, root: Path) -> bool:
    write_json(root / f"evals/{name}.json", document)
    try:
        _ = _need_suite.read_grading(root) if name == "grading" else _need_suite.read_records(root)
    except CodedError:
        return False
    return True


@pytest.mark.parametrize("name, document, valid", [
    ("grading", {"version": 1, "cases": {"c1": ROW, "journey": {"input_hash": "abc"}}}, True),
    ("grading", {"version": 1, "cases": {"c1": ROW | {"note": "x"}}}, False),
    ("grading", {"version": 1, "cases": {"c1": {"criteria": [CRITERION]}}}, False),
    ("grading", {"version": 1, "cases": {"c1": ROW | {"control_prompt": " "}}}, False),
    ("grading", {"version": 2, "cases": {}}, False),
    ("need", records(decision=DECISION, records=[RECORD | {"routing": {"catalog_hash": "h"}}]), True),
    ("need", records(notes="mine"), False),
    ("need", records(decision=DECISION | {"choice": "delete"}), False),
    ("need", records(decision={"choice": "keep"}), False),
    ("need", records(records=[RECORD | {"families": [{"family": "f"}]}]), False),
    ("need", records(records=[RECORD | {"routing": {"catalog_hash": ""}}]), False),
    ("need", records(records=[RECORD | {"kinds": []}]), False),
])
def test_the_schema_and_the_reader_agree(tmp_path: Path, name: SchemaName, document: object, valid: bool) -> None:
    assert (accepts(name, document), reads(name, document, tmp_path)) == (valid, valid)


@pytest.mark.ac("gh-933:AC-24")
@pytest.mark.parametrize("fields", [{}, {"case_ids": "c1"}, {"case_ids": []}, {"case_ids": [1]},
                                    {"case_ids": ["", "c1"]}, {"case_ids": [" ", "c1"]},
                                    {"case_ids": ["c1", "c1"]}])
def test_invalid_case_ids_fail_schema_and_stop_need_before_spend(tmp_path: Path, fields: dict[str, object]) -> None:
    target, fake = write_skill(tmp_path), FakeNeed()
    with pytest.raises(Stop) as approval:
        _ = need(target, tmp_path / "run", "m", factory=fake.open, keep=False)
    data = approval.value.data
    record = {key: value for key, value in RECORD.items() if key != "case_ids"} | fields
    document = records(records=[record])
    write_json(target / "evals/need.json", document)

    with pytest.raises(CodedError, match="case_ids") as stopped:
        _ = need(target, tmp_path / "run", "m", factory=fake.open, keep=False, live=True,
                 approve_cases=cast(str, data["suite_hash"]),
                 approve_budget=cast(dict[str, int], data["estimate"])["calls"])

    assert stopped.value.code == "need-records-unreadable" and fake.opened == 0
    assert not accepts("need", document)


@pytest.mark.parametrize("name,document", [("grading", {"version": True, "cases": {}}), ("need", records(version=True))])
def test_true_is_not_schema_version_one(tmp_path: Path, name: SchemaName, document: object) -> None:
    assert not accepts(name, document)
    assert not reads(name, document, tmp_path)


@pytest.mark.parametrize("field,value", [("prompt_hash", 5), ("date", "")])
def test_routing_measurement_identity_must_be_nonempty_text(tmp_path: Path, field: str, value: object) -> None:
    document = records(records=[RECORD | {"routing": {field: value}}])
    assert not reads("need", document, tmp_path)
    assert not accepts("need", document)


@pytest.mark.ac("gh-933:AC-24")
def test_a_kept_file_and_the_grading_file_pass_their_schemas(tmp_path: Path) -> None:
    trigger: dict[str, object] = {"name": "t1", "prompt": "START the report", "kind": "trigger"}
    target, out = write_skill(tmp_path, [entry("c1"), trigger]), tmp_path / "run"
    with pytest.raises(Stop) as stopped:
        _ = need(target, out, "m", factory=FakeNeed().open, routing=True)
    data = stopped.value.data

    _ = need(target, out, "m", factory=FakeNeed().open, live=True, routing=True, keep=True,
             approve_cases=cast(str, data["suite_hash"]),
             approve_budget=cast(dict[str, int], data["estimate"])["calls"])

    for name in ("need", "grading"):
        document = cast(object, json.loads((target / f"evals/{name}.json").read_text()))
        assert accepts(name, document), name
