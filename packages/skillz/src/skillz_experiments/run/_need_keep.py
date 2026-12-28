"""Keep the record of a complete `need` run in `evals/need.json` of the skill."""
from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import cast

from skillz_experiments._cases import mapping
from skillz_experiments._records import write_bytes
from skillz_experiments.run._need_report import model_key
from skillz_experiments.run._need_suite import RECORDS, read_records


def keep_record(target: Path, result: Mapping[str, object]) -> dict[str, object]:
    """Write the record of `result` in place of the record of its harness and model, and name the file in `kept`.

    Every other record and the `decision` object stay. A record with no `routing` keeps the replaced one.
    """
    document = read_records(target)
    records = cast(list[Mapping[str, object]], document["records"])
    record = mapping(result["record"])
    place = next((index for index, old in enumerate(records) if _key(old) == _key(record)), None)
    if place is None:
        records.append(record)
    else:
        carried = {"routing": records[place]["routing"]} if "routing" in records[place] else {}
        records[place] = carried | dict(record)
    data = json.dumps(document, sort_keys=True, indent=2) + "\n"
    _ = write_bytes(target / RECORDS, data.encode(), mode=0o644)  # The skill commits this file.
    return dict(result) | {"kept": str(target / RECORDS)}


def _key(record: Mapping[str, object]) -> tuple[object, str]:
    return record["harness"], model_key(record)
