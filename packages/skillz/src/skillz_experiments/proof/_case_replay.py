"""Inspect saved development outcomes. A record never supplies executable input."""
from __future__ import annotations

import json
import re
import sys
from collections.abc import Callable
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from typing import cast

from skillz_experiments._cases import MET_LEVEL, digest, loads_untrusted, mapping, string
from skillz_experiments._contract import GRADERS
from skillz_experiments._records import SCHEMA_VERSION, read_text, stored_outcomes
from skillz_experiments._redact import redact


def _read_object(run: Path, name: str, limit: int) -> dict[str, object]:
    text = read_text(run, name, limit)
    try:
        return mapping(loads_untrusted(text))
    except ValueError:
        raise ValueError(f"{name} must contain a valid JSON object") from None


def _case_split(run: Path, record: dict[str, object], case: str) -> str:
    manifest = _read_object(run, "cases.json", 2_000_000)
    cases = manifest.get("cases")
    version = manifest.get("schema_version")
    if (type(version) is not int or version != 1 or not isinstance(cases, list)
            or digest(manifest) != record.get("dataset_hash")):
        raise ValueError("dataset differs from the frozen record")
    selected = [row for item in cast(list[object], cases) if (row := mapping(item)).get("id") == case]
    if len(selected) != 1 or selected[0].get("split") not in ("train", "validation"):
        raise ValueError("case replay requires one known development case")
    contract = mapping(record.get("contract"))
    if digest(contract) != record.get("contract_hash"):
        raise ValueError("contract differs from the frozen record")
    row = selected[0]
    kinds = mapping(contract.get("kinds"))
    kind = row.get("kind")
    grader = mapping(kinds[kind]).get("grader") if isinstance(kind, str) and kind in kinds else None
    if grader not in GRADERS or grader == "journey" or "brief" in row:
        raise ValueError("case replay requires an ordinary task case")
    return string(row.get("split"), "split")


def _trial(row: dict[str, object], repeat: int | None, judge_detail: bool) -> dict[str, object]:
    scores = row.get("scores")
    judge = mapping(scores).get("judge") if scores is not None else None
    if judge is not None and (type(judge) not in (int, float) or not 0 <= cast(float, judge) <= 1):
        raise ValueError("invalid stored judge score")
    trial: dict[str, object] = {"repeat": repeat, "judge_score": judge, "commands": None, "answer": None,
                                "changed_outputs": None}
    if judge_detail:
        criteria = row.get("criteria")
        verdicts: list[dict[str, object]] = []
        for name, raw in mapping(criteria if criteria is not None else {}).items():
            verdict = mapping(raw)
            level = verdict.get("level")
            if type(level) is not int or not 1 <= level <= MET_LEVEL:
                continue
            reason, met = verdict.get("reason"), verdict.get("met")
            verdicts.append({"id": redact(name), "level": level, "met": met if type(met) is bool else None,
                             "reason": redact(reason) if isinstance(reason, str) else None})
        trial["criteria"] = verdicts if criteria is not None else None
    return trial


def _trials(record: dict[str, object], case: str, split: str, identity: str, judge_detail: bool) -> list[dict[str, object]]:
    trials = [_trial(row, repeat, judge_detail) for row, repeat in stored_outcomes(record, case, split, identity)]
    if not trials:
        raise ValueError("no stored outcome for the selected case and arm")
    return sorted(trials, key=lambda trial: (trial["repeat"] is None, cast(int | None, trial["repeat"]) or 0))


def replay_case(run: Path, *, case: str, arm: str, judge_detail: bool = False,
                rerun: bool = False) -> dict[str, object]:
    """Show saved evidence for one ordinary development case. Never starts a rerun."""
    if rerun:
        raise ValueError("replay does not support --rerun")
    if arm not in ("seed", "winner"):
        raise ValueError("--arm must be seed or winner")
    record = _read_object(run, "run.json", 10_000_000)
    version = record.get("schema_version")
    if type(version) is not int or version != SCHEMA_VERSION:
        raise ValueError("unsupported run record schema")
    split = _case_split(run, record, case)
    identity = record.get("seed_hash" if arm == "seed" else "winner_hash")
    if not isinstance(identity, str) or not re.fullmatch(r"[a-f0-9]{64}", identity):
        raise ValueError("the selected arm has no frozen identity")
    trials = _trials(record, case, split, identity, judge_detail)
    return {"case": redact(case), "split": split, "arm": arm, "source": "stored", "live_calls": 0, "trials": trials}

def replay_diagnostics(run: Callable[[list[str]], int], arguments: list[str]) -> int:
    """Keep replay output failures outside fromargs and hide raw parser diagnostics."""
    # fromargs strips both global flags before it selects the command.
    command = next((token for token in arguments if token not in ("--full", "--json")), None)
    if command not in ("replay", "rerun"):
        return run(arguments)
    # fromargs saves tracebacks on unexpected output errors, even with stderr captured.
    with redirect_stderr(StringIO()) as diagnostics, redirect_stdout(StringIO()) as output:
        status = run(arguments)
    if not status:
        try:
            _ = sys.stdout.write(output.getvalue())
        except (OSError, ValueError):
            print(json.dumps({"error": f"cannot write {command} output", "exit_code": 1}), file=sys.stderr)
            return 1
    if status == 3:  # The handlers reserve this status for safe refusals.
        print(diagnostics.getvalue().splitlines()[-1], file=sys.stderr)
    elif status:
        message = {2: f"invalid {command} arguments; see {command} --help", 130: "interrupted"}.get(status, f"{command} failed")
        print(json.dumps({"error": message, "exit_code": status}), file=sys.stderr)
    return status
