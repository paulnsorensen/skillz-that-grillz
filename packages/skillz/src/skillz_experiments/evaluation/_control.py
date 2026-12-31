"""The control arm: one task call or conversation with no skill staged, graded as a skill trial of the same case is."""
from __future__ import annotations

from dataclasses import replace
from typing import cast

from skillz_experiments import _audit, _graders
from skillz_experiments._cases import Case, CodedError, digest, mapping, string
from skillz_experiments._contract import Contract
from skillz_experiments._protocol import LEDGER_KEY
from skillz_experiments.evaluation._evaluator import Conversant, Responder, Steps, evaluate_scored, simulator_for
from skillz_experiments.evaluation._gate_step import case_checks
from skillz_experiments.evaluation._journey_run import journey_data, simulated_usage
from skillz_experiments.evaluation._memo import CheckMemo
from skillz_experiments.evaluation._scoring import grade, usage
from skillz_experiments.evaluation._trace import command_steps
from skillz_experiments.evaluation._wording import RESULT_INSTRUCTION, UNTRUSTED_INPUT, output_file_sentence

CONTROL_SCHEMA: dict[str, object] = {
    "type": "object", "properties": {"result_json": {"type": "string"}},
    "required": ["result_json"], "additionalProperties": False}


def evaluate_control(task: Responder, judge_transport: Responder, contract: Contract, case: Case, *,
                     prompt: str | None = None, holdout: bool = False, checks: CheckMemo,
                     simulator: Responder | None = None, steps: Steps | None = None) -> dict[str, object]:
    """Score the task model on `case` with no skill. `prompt` replaces the case request.

    A journey case runs the conversation of `evaluate` with `simulator` and `steps`. `checks` matches `evaluate`; the
    control arm has no candidate to check, so it goes unused. The result has `loaded` and `helper_executed` set to
    None, and it keeps `events` for the contamination scan.
    """
    del checks
    grader = contract.grader(case.kind)
    if (case.journey is not None) != (grader.type == "journey") or grader.type == "audit":
        raise ValueError("the control arm supports task cases with the exact-json, command, judge, or hybrid grader, "
                         + "and journey cases with the journey grader")
    if case.journey is not None and not isinstance(task, Conversant):
        raise CodedError("journey-unsupported", "a journey case needs a task transport that can hold a conversation; "
                         + "choose a harness whose task adapter declares conversation")
    if steps is None and case_checks(grader, case):
        raise CodedError("journey-checks-unsupported", "the checks of a journey need a task adapter whose steps the "
                         + "runner can read; choose the claude or codex adapter")
    if grader.argv:
        _graders.require_sandbox(task)
    if grader.capture:
        _graders.require_viewer(task, judge_transport)
    if contract.judged(case.kind):
        task.budget.check(contract.calls(case.kind, case.journey.max_turns if case.journey else 1), holdout=holdout)
    opening = case.request if prompt is None else prompt
    text = f"{RESULT_INSTRUCTION}{output_file_sentence(case)} {UNTRUSTED_INPUT}{opening}"
    spent: list[dict[str, object]] = []
    journey: dict[str, object] | None = None
    if case.journey is None:
        result = task.invoke(text, None, case, holdout=holdout, schema=CONTROL_SCHEMA)
    else:
        result, journey = _converse(cast(Conversant, task), simulator or judge_transport, replace(case, request=opening),
                                    text, holdout, spent, steps)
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
    simulated: dict[str, object] | None = None
    if journey is not None:
        result["transcript"] = journey["transcript"]
        simulated = result["simulator_usage"] = simulated_usage(spent)
    commands = command_steps(cast(object, events)) if journey is None else None
    scored = evaluate_scored(task, judge_transport, contract, case, result, answer, files, holdout=holdout,
                             journey=journey, commands=commands, gated=False)
    if simulated is not None:
        scored["usage"] = _audit.combined_usage(mapping(scored["usage"]), simulated)
    return scored


def _converse(task: Conversant, simulator: Responder, case: Case, text: str, holdout: bool,
              spent: list[dict[str, object]],
              steps: Steps | None) -> tuple[dict[str, object], dict[str, object]]:
    """Hold the conversation of `case` with no skill. The simulator reads the request of `case`, not `text`."""
    simulate = simulator_for(simulator, case, holdout, spent)
    result = task.converse(text, None, case, holdout, simulate)
    return result, journey_data(result, steps)