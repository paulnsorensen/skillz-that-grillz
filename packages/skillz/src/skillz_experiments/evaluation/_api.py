from typing import final

from skillz_experiments.evaluation._evaluator import evaluate as _evaluate
from skillz_experiments.evaluation._evidence import record_evidence


@final
class _Evaluator:
    __call__ = staticmethod(_evaluate)
    record_evidence = staticmethod(record_evidence)


evaluate = _Evaluator()
