"""Opt-in evidence for offline regrading of text-only journey judgments."""
from __future__ import annotations

import json
from collections.abc import Callable, Generator
from contextlib import contextmanager
from contextvars import ContextVar

from skillz_experiments._cases import Case, digest
from skillz_experiments._redact import redact

EvidenceSink = Callable[[dict[str, object], object, object], None]
_JudgeSink = Callable[[str, dict[str, object], dict[str, int], float], None]
_DecisionSink = Callable[[object, object], None]
_sink: ContextVar[tuple[EvidenceSink | None, bool, _DecisionSink | None]] = ContextVar(
    "journey_evidence", default=(None, False, None))
_LIMIT = 65_536


@contextmanager
def record_evidence(callback: EvidenceSink | None, *, allow_grades_only: bool = False,
                    inspect_decisions: _DecisionSink | None = None) -> Generator[None]:
    """Record eligible text evidence and optionally inspect decisions without retaining judge input."""
    token = _sink.set((callback, allow_grades_only, inspect_decisions))
    try:
        yield
    finally:
        _sink.reset(token)


def _safe_input(prompt: str, judge_input: dict[str, object]) -> bool:
    if len(prompt) > _LIMIT:
        return False
    encoded = json.dumps(judge_input)
    return len(encoded) <= _LIMIT and redact(prompt) == prompt and redact(encoded) == encoded


def observe_decisions(case: Case, journey: dict[str, object] | None) -> None:
    _, _, inspect = _sink.get()
    if inspect is not None and case.split in ("train", "validation") and journey is not None:
        inspect(journey["transcript"], journey["steps"])


def judge_evidence(case: Case, journey: dict[str, object] | None) -> _JudgeSink | None:
    callback, allow_grades_only, _ = _sink.get()
    if callback is None or case.split not in ("train", "validation") or journey is None:
        return None

    def retain(prompt: str, schema: dict[str, object], levels: dict[str, int], score: float) -> None:
        judge_input: dict[str, object] = {"prompt": prompt, "schema": schema}
        if not _safe_input(prompt, judge_input):
            if not allow_grades_only or any(redact(name) != name for name in levels):
                return
            judge_input = {"schema_hash": digest(schema)}
        callback(judge_input | {"levels": levels, "score": score, "digest": digest(judge_input)},
                 journey["transcript"], journey["steps"])

    return retain
