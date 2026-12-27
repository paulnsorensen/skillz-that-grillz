"""The control arm: one task call with no skill staged, graded as a skill trial of the same case is."""
from __future__ import annotations

from typing import cast

from skillz_experiments import _graders
from skillz_experiments._cases import Case, digest, mapping, string
from skillz_experiments._contract import Contract
from skillz_experiments._protocol import LEDGER_KEY
from skillz_experiments.evaluation._evaluator import Responder, evaluate_scored
from skillz_experiments.evaluation._memo import CheckMemo
from skillz_experiments.evaluation._scoring import grade, usage
from skillz_experiments.evaluation._trace import command_steps
from skillz_experiments.evaluation._wording import RESULT_INSTRUCTION, UNTRUSTED_INPUT, output_file_sentence

CONTROL_SCHEMA: dict[str, object] = {
    "type": "object", "properties": {"result_json": {"type": "string"}},
    "required": ["result_json"], "additionalProperties": False}


def evaluate_control(task: Responder, judge_transport: Responder, contract: Contract, case: Case, *,
                     prompt: str | None = None, holdout: bool = False, checks: CheckMemo) -> dict[str, object]:
    """Score the task model on `case` with no skill. `prompt` replaces the case request.

    `checks` matches `evaluate`. The control arm has no candidate to check, so it goes unused.
    The result has `loaded` and `helper_executed` set to None, and it keeps `events` for the contamination scan.
    """
    del checks
    grader = contract.grader(case.kind)
    if case.journey is not None or grader.type in ("journey", "audit"):
        raise ValueError("the control arm supports task cases with the exact-json, command, judge, or hybrid grader")
    if grader.argv:
        _graders.require_sandbox(task)
    if grader.capture:
        _graders.require_viewer(task, judge_transport)
    if contract.judged(case.kind):
        task.budget.check(contract.calls(case.kind, 1), holdout=holdout)
    text = (f"{RESULT_INSTRUCTION}{output_file_sentence(case)} {UNTRUSTED_INPUT}"
            + (case.request if prompt is None else prompt))
    result = task.invoke(text, None, case, holdout=holdout, schema=CONTROL_SCHEMA)
    answer = mapping(result.pop("answer"))
    _ = string(result.pop("workspace"), "workspace")
    _ = result.pop(LEDGER_KEY, None)
    events = result.get("events")
    if not isinstance(events, list):
        raise ValueError("events must be a list")
    files = _graders.output_files(result)
    result.update({"score": 0.0, "loaded": None, "helper_executed": None, "case_hash": digest(case.identifier)})
    if grader.type == "exact-json":
        answer_text = answer.get("result_json")
        if isinstance(answer_text, str):
            result["score"] = grade(answer_text, case.expected, loaded=True, helper_executed=True)
        else:
            result["status"] = "invalid-answer"
        return result
    result.update({"task_usage": result.get("usage", usage([])), "judge_usage": None})
    return evaluate_scored(task, judge_transport, contract, case, result, answer, files, holdout=holdout,
                           commands=command_steps(cast(object, events)), gated=False)
