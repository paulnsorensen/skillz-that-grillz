"""Save opt-in development evidence separately from run reports and optimizer feedback."""
from __future__ import annotations

import json
import time
from collections import Counter
from collections.abc import Generator, Mapping
from contextlib import contextmanager
from pathlib import Path

from skillz_experiments._cases import Case, digest
from skillz_experiments._records import development_key, write_bytes
from skillz_experiments.evaluation import evaluate
from skillz_experiments.run._decisions import decision_receipts


def recording_identity(record: Mapping[str, object]) -> dict[str, object]:
    return {
        "engine_hash": record.get("engine_hash"), "environment_hash": record.get("environment_hash"),
        "judge_hash": digest([record.get("judge"), record.get("judge_model")]),
        "harness_hash": digest([record.get("harness"), record.get("compatibility")]),
    }


@contextmanager
def recording(out: Path, record: Mapping[str, object], case: Case, repeat: int | None,
              enabled: bool) -> Generator[dict[str, object]]:
    """Check development handoffs without saving private evidence unless approved.

    A named-case check measures the unchanged seed as a baseline does, so approved evidence is saved for both.
    Search trials are never saved.
    """
    mode = record.get("plan_mode")
    baseline = mode == "baseline"
    retain = enabled and mode in ("baseline", "partial")
    inspect = "reviewed_plan" in record or (case.split == "validation" and isinstance(record.get("nominate_on"), str))
    if case.journey is None or case.split == "holdout" or not (baseline or inspect or retain):
        yield {}
        return
    attachment: dict[str, object] = {"observation": None} if retain else {}
    start = time.time_ns()
    identity = recording_identity(record)

    decisions: list[dict[str, object]] = []

    def observe(transcript: object, steps: object) -> None:
        decisions[:] = decision_receipts(transcript, steps)
        if decisions:
            attachment["decision_counts"] = dict(Counter(str(row["status"]) for row in decisions))

    def save(evidence: dict[str, object], _transcript: object, _steps: object) -> None:
        if not retain or not all(isinstance(value, str) and value for value in identity.values()):
            return
        entry: dict[str, object] = {
            "version": 1, "run_id": record["run_id"], "identity": identity, "key": development_key(case),
            "case_id": case.identifier, "split": case.split, "repeat": repeat or 0,
            "seed_hash": record["seed_hash"], "contract_hash": record["contract_hash"],
            "started_ns": start, "graded_ns": time.time_ns(), "evidence": evidence,
            "decisions": decisions,
        }
        data = json.dumps(entry, sort_keys=True).encode()
        if len(data) > 131_072:
            return
        key = digest(entry)
        try:
            _ = write_bytes(out / f"observation-{key}.json", data)
        except OSError:
            # Never retry a paid measurement because its optional copy could not be saved.
            return
        attachment["observation"] = key

    with evaluate.record_evidence(save if retain else None, allow_grades_only=True, inspect_decisions=observe):
        yield attachment
