"""The schema bodies of `evals/grading.json` and `evals/need.json`, from the constants that their readers use."""
from __future__ import annotations

from typing import Literal

from skillz_experiments.run._need_suite import (
    DECISION_CHOICES, DECISION_KEYS, OPTIONAL_TEXTS, RECORD_TEXTS, ROW_KEYS,
)

Json = dict[str, object]


def file_schema(name: Literal["grading", "need"], text: Json, criteria: Json) -> Json:
    """Return the schema body of one file. `text` is a nonblank string and `criteria` is a list of criteria."""
    return _grading(text, criteria) if name == "grading" else _records(text)


def _grading(text: Json, criteria: Json) -> Json:
    rows: Json = {
        "input_hash": text | {"description": "The hash that `need` prints for the case and its files."},
        "criteria": criteria,
        "control_prompt": text | {"description": "The same task for the arm with no skill. A journey row has none "
                                  + "of `criteria`."},
    }
    row: Json = {"type": "object", "required": ["input_hash"], "additionalProperties": False,
                 "properties": {key: rows[key] for key in sorted(ROW_KEYS)}}
    return {"type": "object", "required": ["version", "cases"], "additionalProperties": False, "properties": {
        "version": {"const": 1}, "cases": {"type": "object", "additionalProperties": row}, "prerequisites": {}}}


def _records(text: Json) -> Json:
    optional: Json = {"anyOf": [text, {"type": "null"}]}
    family: Json = {"type": "object", "required": ["family", "finding"], "properties": {"family": text, "finding": text}}
    record: Json = {
        "type": "object", "required": [*RECORD_TEXTS, "kinds", "case_ids", "families"],
        "properties": {name: text for name in RECORD_TEXTS} | {name: optional for name in OPTIONAL_TEXTS} | {
            "kinds": {"type": "array", "minItems": 1, "items": text},
            "case_ids": {"type": "array", "minItems": 1, "uniqueItems": True, "items": text},
            "families": {"type": "array", "items": family},
            "routing": {"type": "object", "properties": {name: text for name in ("catalog_hash", "prompt_hash", "date")}},
        }}
    decision: Json = {
        "type": "object", "required": list(DECISION_KEYS), "additionalProperties": False,
        "description": "Only a person writes this object.",
        "properties": {name: text for name in DECISION_KEYS} | {"choice": {"enum": list(DECISION_CHOICES)}}}
    return {"type": "object", "required": ["version", "records"], "additionalProperties": False, "properties": {
        "version": {"const": 1}, "records": {"type": "array", "items": record}, "decision": decision}}
