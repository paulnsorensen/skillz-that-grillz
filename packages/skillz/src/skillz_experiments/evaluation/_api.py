from typing import final

from skillz_experiments.evaluation._control import evaluate_control
from skillz_experiments.evaluation._evaluator import evaluate as _evaluate
from skillz_experiments.evaluation._evidence import record_evidence
from skillz_experiments.evaluation._trace_summary import trace_summary


@final
class _Evaluator:
    __call__ = staticmethod(_evaluate)
    control = staticmethod(evaluate_control)
    record_evidence = staticmethod(record_evidence)
    trace_summary = staticmethod(trace_summary)


evaluate = _Evaluator()
