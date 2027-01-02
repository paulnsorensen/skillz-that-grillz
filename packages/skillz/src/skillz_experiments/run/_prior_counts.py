"""The counts that a run record holds outside the session budget, and the write of the running totals to the record."""
from __future__ import annotations

from typing import final

from skillz_experiments._budget import Spent
from skillz_experiments._cases import mapping
from skillz_experiments.run._record_fields import field, int_field
from skillz_experiments.run._spend import receipts_of, spend_record


@final
class PriorCounts:
    """Hold the calls spent before the search approval, and the check retries and the spend of earlier sessions.

    The calls count is `budget.prior_calls`, not the record's `calls`: the session budget already holds the calls
    of earlier search sessions. The absorbed contract-check retries are the record's `check_retries` at open.
    """

    def __init__(self, record: dict[str, object]) -> None:
        self._calls = int_field(mapping(field(record, "budget")), "prior_calls", 0)
        self._check_retries = int_field(record, "check_retries", 0)
        self._spend = mapping(record.get("spend", {}))

    def write(self, record: dict[str, object], spent: Spent, check_retries: int, provider: object) -> None:
        """Write the held counts plus the counts of `spent`, `check_retries`, and the receipts of `provider` into `record`."""
        record["calls"] = self._calls + spent.calls
        record["retries"] = spent.retries
        record["check_retries"] = self._check_retries + check_retries
        record["calls_by_role"] = dict(sorted(spent.calls_by_role.items()))
        record["seconds_by_role"] = {role: round(seconds, 3) for role, seconds in sorted(spent.seconds_by_role.items())}
        record["spend"] = spend_record(self._spend, spent.calls_by_role, receipts_of(provider))
