"""The spend of a whole run: every claimed call of every role, and the dollars that the adapters reported."""
from __future__ import annotations

from collections.abc import Mapping
from math import fsum

from skillz_experiments.harness._claude import ClaudeCode
from skillz_experiments.harness._claude._facts import Receipt
from skillz_experiments.harness._transport import Transport


def run_receipts(transports: Mapping[str, Transport]) -> list[Receipt]:
    """Return the receipt of each finished process of every role. Only Claude gives one."""
    return [receipt for transport in transports.values() if isinstance(transport, ClaudeCode) for receipt in transport.receipts]


def run_spend(transports: Mapping[str, Transport]) -> dict[str, object]:
    """Return `usd`, `calls`, and `priced_calls` of the run. The roles share one budget, and it counts each claimed call.

    `usd` is None unless each call has a reported cost: a part of the spend is not the spend.
    """
    calls = transports["task"].budget.calls
    prices = [(receipt.calls, receipt.usd) for receipt in run_receipts(transports) if receipt.usd is not None]
    priced = sum(count for count, _ in prices)
    return {"usd": fsum(usd for _, usd in prices) if priced == calls else None, "calls": calls, "priced_calls": priced}
