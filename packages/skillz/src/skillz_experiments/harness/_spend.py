"""The spend of a whole run: every claimed call of every role, and the dollars that the adapters reported."""
from __future__ import annotations

from collections.abc import Mapping
from math import fsum

from skillz_experiments.harness._claude import ClaudeCode
from skillz_experiments.harness._transport import Transport


def run_spend(transports: Mapping[str, Transport]) -> dict[str, object]:
    """Return `usd`, `calls`, and `priced_calls` of the run. The roles share one budget, and it counts each claimed call.

    `usd` is None unless each call has a reported cost: a part of the spend is not the spend. Only Claude reports one.
    """
    calls = transports["task"].budget.calls
    prices = [price for transport in transports.values() if isinstance(transport, ClaudeCode) for price in transport.prices]
    priced = sum(count for count, _ in prices)
    return {"usd": fsum(usd for _, usd in prices) if priced == calls else None, "calls": calls, "priced_calls": priced}
