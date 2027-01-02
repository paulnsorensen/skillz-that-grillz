"""Compare the two original development attempts per case without running a harness or grader."""
from __future__ import annotations

import argparse
import json
import math
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from skillz_experiments._cases import CodedError, mapping
from skillz_experiments.evaluation import task_tokens
from skillz_experiments.run._development_receipts import Baseline, Mismatch, Observation, read_pair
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


@dataclass(frozen=True)
class _Trial:
    passed: bool
    score: float
    tokens: int | None
    usage: dict[str, object]

    @property
    def correct(self) -> bool:
        # The mandatory checks can pass while an optional criterion falls short.
        return self.passed and self.score == 1


def _trial(observation: Observation, tokens: int | None) -> _Trial:
    item = observation.item
    usage = mapping(item.get("task_usage", item.get("usage"))) if tokens is not None else {}
    return _Trial(observation.stored == "pass", cast(float, item["score"]), tokens, usage)


def _arm(trials: list[_Trial], per_case: bool) -> dict[str, object]:
    passed = sum(trial.passed for trial in trials)
    correct = sum(trial.correct for trial in trials)
    scores = [trial.score for trial in trials]
    tokens = [trial.tokens for trial in trials if trial.tokens is not None]
    usage = None
    if len(tokens) == len(trials):
        usage = {key: sum(int_field(trial.usage, key) for trial in trials)
                 for key in ("input_tokens", "cached_input_tokens", "output_tokens")}
        usage["uncached_tokens"] = sum(tokens)
    result: dict[str, object] = {
        "trials": len(trials), "passed_trials": passed, "failed_trials": len(trials) - passed,
        "correct": correct, "mean_score": sum(scores) / len(trials), "usage_trials": len(tokens),
        "task_usage": usage, "tokens_per_correct": usage["uncached_tokens"] / correct if usage and correct else None,
    }
    if per_case:
        result.update(score_spread=max(scores) - min(scores),
                      task_tokens_spread=max(tokens) - min(tokens) if usage else None)
    return result


def _difference(pairs: list[tuple[float, float]]) -> str:
    """Describe the change against the wider repeat spread of the two arms. It is not an equivalence test."""
    change = abs(sum(b - a for a, b in pairs) / len(pairs))
    before, after = [a for a, _ in pairs], [b for _, b in pairs]
    spread = max(max(before) - min(before), max(after) - min(after))
    return "no detectable difference" if change <= spread or math.isclose(change, spread) else "exceeds repeat spread"


def _summary(pairs: list[tuple[_Trial, _Trial]], *, per_case: bool) -> dict[str, object]:
    tokens: list[tuple[float, float]] = [(a.tokens, b.tokens) for a, b in pairs
                                         if a.tokens is not None and b.tokens is not None]
    complete = len(tokens) == len(pairs)
    result: dict[str, object] = {
        "base": _arm([a for a, _ in pairs], per_case),
        "candidate": _arm([b for _, b in pairs], per_case),
        "improvements": sum(not a.correct and b.correct for a, b in pairs),
        "regressions": sum(a.correct and not b.correct for a, b in pairs),
        "mandatory_improvements": sum(not a.passed and b.passed for a, b in pairs),
        "mandatory_regressions": sum(a.passed and not b.passed for a, b in pairs),
        "delta_mean_score": sum(b.score - a.score for a, b in pairs) / len(pairs),
        "delta_mean_task_tokens": sum(b - a for a, b in tokens) / len(pairs) if complete else None,
    }
    if per_case:
        result.update(score_difference=_difference([(a.score, b.score) for a, b in pairs]),
                      task_tokens_difference=_difference(tokens) if complete else None)
    return result


def _compare(base: Baseline, candidate: Baseline, *, complete: bool) -> dict[str, object]:
    if base.slots.keys() != candidate.slots.keys():
        raise Mismatch("cases")
    grouped: dict[str, list[tuple[_Trial, _Trial]]] = {}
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
        if complete and result in ("missing", "unknown"):
            raise ValueError("incomplete comparison")
        if left is not None and right is not None:
            old, new = _tokens(base, left), _tokens(candidate, right)
            tokens.add(old, new)
            latency.add(_latency(left), _latency(right))
            if complete and before is not None and after is not None:
                a, b = _trial(left, old), _trial(right, new)
                before.update(score=a.score, correct=a.correct)
                after.update(score=b.score, correct=b.correct)
                grouped.setdefault(slot.key, []).append((a, b))
        counts[result] += 1
        rows.append({"key": slot.key, "split": slot.split, "arm": slot.arm, "repeat": slot.repeat,
                     "base": before, "candidate": after, "result": result})
    report: dict[str, object] = {"counts": counts, "slots": rows, "task_tokens": tokens.totals(),
                                 "latency_seconds": latency.totals()}
    if complete:
        report["cases"] = {key: _summary(pairs, per_case=True) for key, pairs in grouped.items()}
        report["total"] = _summary([pair for pairs in grouped.values() for pair in pairs], per_case=False)
    return report


def compare(base: Path, candidate: Path, base_seed: str, candidate_seed: str) -> dict[str, object]:
    """Expose only fixed diagnostics. Reader exceptions can contain private paths or reserved case names."""
    try:
        return _compare(*read_pair(base, candidate, base_seed, candidate_seed), complete=True)
    except Mismatch as error:
        raise CodedError("comparison-mismatch", f"Baselines differ in {error}. Use matching settings.",
                         {"field": str(error)}) from None
    except (OSError, ValueError, KeyError, TypeError, OverflowError, RecursionError):
        raise CodedError("comparison-unavailable", "Check both completed development baselines and their saved seed hashes.") from None


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    _ = parser.add_argument("base")
    _ = parser.add_argument("candidate")
    _ = parser.add_argument("--base-seed", required=True)
    _ = parser.add_argument("--candidate-seed", required=True)
    args = mapping(vars(parser.parse_args(argv)))
    try:
        pair = read_pair(Path(text_field(args, "base")), Path(text_field(args, "candidate")),
                         text_field(args, "base_seed"), text_field(args, "candidate_seed"))
        result = _compare(*pair, complete=False)
        summary = json.dumps(result, allow_nan=False)
    except (OSError, ValueError, KeyError, TypeError, OverflowError, RecursionError):
        # A diagnostic from a reader can contain private input, including a reserved case name.
        print("comparison unavailable", file=sys.stderr)
        return 1
    print(summary)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
