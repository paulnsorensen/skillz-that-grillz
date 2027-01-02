"""The `spend` block of a run record: what the calls of each role cost, and the models that answered them."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from math import fsum
from typing import Protocol, cast, runtime_checkable

from skillz_experiments._cases import mapping


class Receipt(Protocol):
    """What one finished model process reports. `usd` and `model` are None when its harness does not report them."""

    @property
    def role(self) -> str: ...
    @property
    def calls(self) -> int: ...
    @property
    def usd(self) -> float | None: ...
    @property
    def model(self) -> str | None: ...


@runtime_checkable
class Receipted(Protocol):
    """Optional provider capability: the receipts of the calls of this session."""

    def receipts(self) -> Sequence[Receipt]: ...


def receipts_of(provider: object) -> Sequence[Receipt]:
    """Return the receipts of `provider`. A provider without them leaves each of its calls unpriced."""
    return provider.receipts() if isinstance(provider, Receipted) else ()


def _priced(usd: Sequence[float], calls: int, priced: int) -> dict[str, object]:
    """Return the cost of `calls`. It is None unless each call reported one: a part of the spend is not the spend."""
    return {"usd": fsum(usd) if priced == calls else None, "calls": calls, "priced_calls": priced}


def spend_record(prior: Mapping[str, object], calls_by_role: Mapping[str, int], receipts: Sequence[Receipt]) -> dict[str, object]:
    """Return the spend of the run: the total, and one row for each role of `calls_by_role`.

    `prior` is the `spend` block that the earlier sessions left, or an empty mapping. `calls_by_role` covers all sessions.
    A prior role with an unpriced call keeps its cost unknown, because no later receipt can price that call.
    """
    earlier = mapping(prior.get("by_role", {}))
    rows: dict[str, dict[str, object]] = {}
    dollars: list[float] = []
    for role, calls in sorted(calls_by_role.items()):
        before = mapping(earlier.get(role, {}))
        new = [receipt for receipt in receipts if receipt.role == role]
        usd = [receipt.usd for receipt in new if receipt.usd is not None]
        if (held := before.get("usd")) is not None:
            usd.append(cast(float, held))
        priced = cast(int, before.get("priced_calls", 0)) + sum(receipt.calls for receipt in new if receipt.usd is not None)
        models = {*cast(list[str], before.get("models", [])), *(receipt.model for receipt in new if receipt.model is not None)}
        rows[role] = _priced(usd, calls, priced) | {"models": sorted(models)}
        dollars += usd
    total = _priced(dollars, sum(calls_by_role.values()), sum(cast(int, row["priced_calls"]) for row in rows.values()))
    note = None if total["usd"] is not None else (
        f"the cost is unknown: {total['priced_calls']} of {total['calls']} calls reported one")
    return total | {"note": note, "by_role": rows}
