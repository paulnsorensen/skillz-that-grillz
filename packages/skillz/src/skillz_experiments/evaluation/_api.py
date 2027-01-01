from typing import final

from skillz_experiments.evaluation._control import evaluate_control
from skillz_experiments.evaluation._evaluator import evaluate as _evaluate
from skillz_experiments.evaluation._evidence import record_evidence


@final
class _Evaluator:
    __call__ = staticmethod(_evaluate)
    control = staticmethod(evaluate_control)
    record_evidence = staticmethod(record_evidence)


evaluate = _Evaluator()
