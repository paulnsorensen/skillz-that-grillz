"""The evaluation slice: score one candidate on one case. Import only this barrel from outside the slice.

`evaluate.control` scores the task model on one case with no skill staged. `evaluate.trace_summary` counts what a trial did.
"""
from skillz_experiments.evaluation._api import evaluate
from skillz_experiments.evaluation._evaluator import Reply, Transcript, answer_schema, task_tokens
from skillz_experiments.evaluation._memo import CheckMemo
from skillz_experiments.evaluation._scoring import CheckResult, helper_failure, usage

__all__ = ["CheckMemo", "CheckResult", "Reply", "Transcript", "answer_schema", "evaluate", "helper_failure", "task_tokens", "usage"]
