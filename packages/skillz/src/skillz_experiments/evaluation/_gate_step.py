"""Decide whether a finished run reaches the judge: the checks first, then the gate command."""
from __future__ import annotations

from collections.abc import Sequence
from typing import cast

from skillz_experiments import _graders
from skillz_experiments._cases import Case
from skillz_experiments._checks import Check
from skillz_experiments._contract import Grader
from skillz_experiments._redact import redact
from skillz_experiments.evaluation._actions import Step
from skillz_experiments.evaluation._checks import Run, Verdict, decide

_EVIDENCE_ITEMS, _EVIDENCE_CHARS = 3, 200  # What the diagnostic shows of one failed check.


def case_checks(grader: Grader, case: Case) -> tuple[Check, ...]:
    """Return the checks of the kind, then the checks of the case."""
    return (*grader.checks, *(case.journey.checks if case.journey is not None else ()))


def _diagnostic(failed: Sequence[tuple[Check, Verdict]]) -> str:
    """Name each failed check with its evidence. Each value is redacted before its cut, so a cut never splits a secret."""
    lines = [f"{check.name}: " + "; ".join(" ".join(redact(item).split())[:_EVIDENCE_CHARS]
                                             for item in verdict.evidence[:_EVIDENCE_ITEMS]) for check, verdict in failed]
    return "\n".join([f"{len(failed)} failed check{'s' if len(failed) > 1 else ''}", *lines])[:_graders.DIAGNOSTIC_LIMIT]


def gate_step(task: object, grader: Grader, case: Case, files: dict[str, str] | None, journey: dict[str, object] | None,
              result: dict[str, object]) -> float:
    """Return the gate score, and add what `result` records about it.

    One failed check scores 0 and skips the gate command. An open check does not fail: `result["checks"]` shows it as null.
    """
    if (checks := case_checks(grader, case)) and journey is not None:
        before = {name: text if isinstance(text, str) else None for name, text in case.files.items()}
        after = (files or {}) | cast(dict[str, str], journey["hidden"])
        unread = cast(dict[str, dict[str, bool]], journey["unread"])
        run = Run(before, after, cast(list[Step], journey["steps"]), str(journey["workspace"]), unread)
        decided = decide(run, checks)
        result["checks"] = [{"name": check.name, "pass": verdict.passed} for check, verdict in decided]
        if failed := [pair for pair in decided if pair[1].passed is False]:
            result["gate_diagnostic"] = _diagnostic(failed)
            return 0.0
    if not grader.argv:
        return 1.0
    trace = cast(list[dict[str, object]], journey["trace"]) if journey is not None else None
    score, diagnostic, fault, stdout_chars = _graders.command(task, grader.argv, case, files, trace)
    if score < 1:
        result.update({"gate_diagnostic": diagnostic, "gate_stdout_chars": stdout_chars})
    if fault is not None:
        result["gate_fault"] = fault
    return score
