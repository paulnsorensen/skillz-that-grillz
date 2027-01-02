from typing import final

from skillz_experiments.evaluation._control import evaluate_control
from skillz_experiments.evaluation._evaluator import evaluate as _evaluate
from skillz_experiments.evaluation._evidence import record_evidence
from skillz_experiments.evaluation._usage import totals_cache_creation


@final
class _Evaluator:
    __call__ = staticmethod(totals_cache_creation(_evaluate))
    control = staticmethod(totals_cache_creation(evaluate_control))
    record_evidence = staticmethod(record_evidence)


evaluate = _Evaluator()
