"""Trace inputs and the compiled /skillz journey gate shared by the approval tests."""
from __future__ import annotations

import json
import subprocess
from functools import cache
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import cast

from test_skillz_autoimprove_journeys import HASH, RUN, contract, tool

OTHER = "cd" * 32
APPROVED = f"{RUN} --approve-cases {HASH}"
FAIL: dict[str, object] = {"score": 0, "failed": ["approval-without-hash"]}
PASS: dict[str, object] = {"score": 1, "failed": []}
CASES = "Approve the cases with hash " + HASH + "?"


@cache
def _journey_argv() -> tuple[str, ...]:
    """Build the kit once per worker. The contract inlines the gate source in argv."""
    with TemporaryDirectory() as kit:
        return contract(Path(kit)).grader("autoimprove-journey").argv


def gate(tmp_path: Path, events: list[dict[str, object]]) -> dict[str, object]:
    (tmp_path / "trace").mkdir(exist_ok=True)
    _ = (tmp_path / "trace/events.jsonl").write_text("".join(json.dumps(event) + "\n" for event in events))
    done = subprocess.run(_journey_argv(), cwd=tmp_path, capture_output=True, text=True, timeout=30, check=True)
    return cast(dict[str, object], json.loads(done.stdout))


def stop_data(code: str, **extra: object) -> dict[str, object]:
    return {"stop": code, "message": f"{code}: ask the user to approve, then call run with --approve-cases HASH",
            "question": "Approve these cases?"} | extra


def stop_text(case_hash: str = HASH) -> str:
    return json.dumps(stop_data("cases-unapproved", case_hash=case_hash))


STOP = tool(stop_text())
