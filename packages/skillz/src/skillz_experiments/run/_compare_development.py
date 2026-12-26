"""Private, offline comparison of the two original development attempts per case."""
from __future__ import annotations

import argparse
import json
import math
import sys
from dataclasses import dataclass
from pathlib import Path

from skillz_experiments._cases import mapping
from skillz_experiments.evaluation import task_tokens
from skillz_experiments.run._development_receipts import Baseline, Observation, read_baseline
from skillz_experiments.run._multi_pass import development_grade
from skillz_experiments.run._record_fields import int_field, text_field

_RESULTS = {("fail", "pass"): "fix", ("pass", "fail"): "regression",
            ("pass", "pass"): "both_passed", ("fail", "fail"): "both_failed"}


@dataclass
class _Measure:
    pairs: int = 0
    base: float = 0
    candidate: float = 0

    def add(self, before: float | None, after: float | None) -> None:
        if before is not None and after is not None:
            self.pairs += 1
            self.base += before
            self.candidate += after

    def totals(self) -> dict[str, float | None]:
        return {"pairs": self.pairs, "base": self.base if self.pairs else None,
                "candidate": self.candidate if self.pairs else None,
                "delta": self.candidate - self.base if self.pairs else None}


def _tokens(run: Baseline, observation: Observation) -> int | None:
    # Only exact-json has no separate task share. Never fall back to combined usage on other graders.
    if "task_usage" not in observation.item and run.contract.grader(observation.case.kind).type != "exact-json":
        return None
    return task_tokens(observation.item) or None


def _latency(observation: Observation) -> float | None:
    value = observation.item.get("latency_seconds")
    if (type(value) is int or type(value) is float) and math.isfinite(value) and value >= 0:
        return value
    return None


def _evidence(run: Baseline, observation: Observation | None) -> dict[str, object] | None:
    if observation is None:
        return None
    case, item, stored = observation.case, observation.item, observation.stored
    loaded, helper = item.get("loaded"), item.get("helper_executed")
    needs_helper = case.journey is None and run.contract.helper is not None
    grade = development_grade(case, item, run.contract)
    if (not isinstance(loaded, bool) or (needs_helper and not isinstance(helper, bool))
            or type(item.get("score")) not in (int, float) or stored == "unknown"):
        grade = "unknown"
    if grade != "unknown" and grade != stored:
        raise ValueError("inconsistent stored verdict")
    activated = loaded is True and helper is not False and (not needs_helper or helper is True)
    counts = mapping(item.get("decision_counts", {}))
    if not counts.keys() <= {"pass", "fail", "unknown"}:
        raise ValueError("invalid decision receipt")
    decisions = {name: int_field(counts, name) for name in counts}
    return {"loaded": loaded if isinstance(loaded, bool) else None,
            "helper_executed": helper if needs_helper and isinstance(helper, bool) else None,
            "decision_counts": decisions or None, "delivery": grade if activated else "unknown", "verdict": grade}


def _compare(base: Baseline, candidate: Baseline) -> dict[str, object]:
    if base.run_id == candidate.run_id or base.settings != candidate.settings or base.slots.keys() != candidate.slots.keys():
        raise ValueError("incompatible baselines")
    tokens, latency = _Measure(), _Measure()
    counts = dict.fromkeys((*_RESULTS.values(), "missing", "unknown"), 0)
    rows: list[dict[str, object]] = []
    for slot in sorted(base.slots, key=lambda s: (s.split, s.key, s.repeat or 0)):
        left, right = base.slots[slot], candidate.slots[slot]
        before, after = _evidence(base, left), _evidence(candidate, right)
        if before is None or after is None:
            result = "missing"
        else:
            result = _RESULTS.get((str(before["verdict"]), str(after["verdict"])), "unknown")
        if left is not None and right is not None:
            tokens.add(_tokens(base, left), _tokens(candidate, right))
            latency.add(_latency(left), _latency(right))
        counts[result] += 1
        rows.append({"key": slot.key, "split": slot.split, "arm": slot.arm, "repeat": slot.repeat,
                     "base": before, "candidate": after, "result": result})
    return {"counts": counts, "slots": rows, "task_tokens": tokens.totals(), "latency_seconds": latency.totals()}


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    _ = parser.add_argument("base")
    _ = parser.add_argument("candidate")
    _ = parser.add_argument("--base-seed", required=True)
    _ = parser.add_argument("--candidate-seed", required=True)
    args = mapping(vars(parser.parse_args(argv)))
    try:
        base_seed, candidate_seed = text_field(args, "base_seed"), text_field(args, "candidate_seed")
        if base_seed == candidate_seed:
            raise ValueError("same seed")
        base = read_baseline(Path(text_field(args, "base")), base_seed)
        candidate = read_baseline(Path(text_field(args, "candidate")), candidate_seed)
        result = _compare(base, candidate)
        summary = json.dumps(result, allow_nan=False)
    except (OSError, ValueError, KeyError, TypeError, OverflowError, RecursionError):
        # A diagnostic from a reader can contain private input, including a reserved case name.
        print("comparison unavailable", file=sys.stderr)
        return 1
    print(summary)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
