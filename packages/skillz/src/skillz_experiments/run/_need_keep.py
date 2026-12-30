"""Keep the record of a complete `need` run in `evals/need.json` of the skill."""
from __future__ import annotations

import fcntl
import json
import os
from collections.abc import Generator, Mapping
from contextlib import contextmanager
from pathlib import Path
from time import monotonic, sleep
from typing import cast

from skillz_experiments._cases import CodedError, mapping
from skillz_experiments._records import write_bytes
from skillz_experiments.run._need_report import model_key
from skillz_experiments.run._need_suite import FILE_LIMIT, RECORDS, read_records

LOCK_SECONDS = 10.0
_RETRY_SECONDS = 0.05


def keep_record(target: Path, result: Mapping[str, object]) -> dict[str, object]:
    """Write the record of `result` in place of the record of its harness and model, and name the file in `kept`.

    Every other record and the `decision` object stay. A newer record stays, and the call stops. A record with no
    `routing`, or with a failed probe over a probe that did not fail, keeps the replaced `routing`. `replaced_kinds`
    names the kinds of the replaced record when they differ.
    """
    record = mapping(result["record"])
    report: dict[str, object] = {"kept": str(target / RECORDS)}
    with _locked((target / RECORDS).parent):
        document = read_records(target)
        records = cast(list[Mapping[str, object]], document["records"])
        place = next((index for index, old in enumerate(records) if _key(old) == _key(record)), None)
        if place is None:
            records.append(record)
        else:
            old = records[place]
            if str(old["date"]) > str(record["date"]):
                raise CodedError("need-record-newer", f"{target / RECORDS} holds a record of {old['date']} for this "
                                 + f"harness and model, and this run is older ({record['date']}); nothing changed")
            records[place] = _merged(old, record)
            replaced = old.get("kinds")
            if isinstance(replaced, list) and set(map(str, cast(list[object], replaced))) != set(
                    cast(list[str], record["kinds"])):
                report["replaced_kinds"] = cast(list[object], replaced)
        data = (json.dumps(document, sort_keys=True, indent=2) + "\n").encode()
        if len(data) > FILE_LIMIT:
            raise CodedError("need-records-too-large", f"{target / RECORDS} would exceed {FILE_LIMIT} bytes; "
                             + "archive older records and retry with `--keep`; nothing changed")
        _ = write_bytes(target / RECORDS, data, mode=0o644)  # The skill commits this file.
    return dict(result) | report


def _merged(old: Mapping[str, object], record: Mapping[str, object]) -> Mapping[str, object]:
    if "routing" not in old:
        return dict(record)
    failed = "routing" in record and mapping(record["routing"]).get("status") == "failed"
    if "routing" not in record or (failed and mapping(old["routing"]).get("status") in ("measured", "not-applicable")):
        return dict(record) | {"routing": old["routing"]}
    return dict(record)


@contextmanager
def _locked(directory: Path) -> Generator[None]:
    """Hold an exclusive lock on `directory`, so that no other keep reads or writes its record file. No file is made."""
    descriptor = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        deadline = monotonic() + LOCK_SECONDS
        while True:
            try:
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if monotonic() >= deadline:
                    raise CodedError("need-records-locked", f"another keep holds {directory / Path(RECORDS).name}; "
                                     + "call need again with --keep after it ends") from None
                sleep(_RETRY_SECONDS)
        yield
    finally:
        os.close(descriptor)


def _key(record: Mapping[str, object]) -> tuple[object, str]:
    return record["harness"], model_key(record)
