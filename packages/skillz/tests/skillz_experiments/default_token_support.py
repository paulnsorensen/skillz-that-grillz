"""Read common token-phase test evidence and build synthetic usage."""
from __future__ import annotations

from pathlib import Path
from typing import cast

from skillz_experiments._cases import mapping
from skillz_experiments._records import read


def read_record(out: Path) -> dict[str, object]:
    return read(out / "run.json")


def count_field(record: dict[str, object], key: str) -> int:
    value = record[key]
    assert isinstance(value, int)
    return value


def rows(value: object) -> list[dict[str, object]]:
    assert isinstance(value, list)
    return [mapping(row) for row in cast(list[object], value)]


def usage(count: int) -> dict[str, int]:
    return {"input_tokens": count + 400, "cached_input_tokens": 400, "output_tokens": 0}
