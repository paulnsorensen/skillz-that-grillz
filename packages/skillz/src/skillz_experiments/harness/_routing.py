"""The routing probe: one raw prompt against a skill catalog, on a task adapter that reports skill starts."""
from __future__ import annotations

from collections.abc import Mapping

from skillz_experiments._candidate import Candidate
from skillz_experiments._cases import CodedError
from skillz_experiments.harness._capabilities import run_with
from skillz_experiments.harness._claude import ClaudeCode
from skillz_experiments.harness._claude._route import route_call
from skillz_experiments.harness._roles import ADAPTERS, capabilities, supporting
from skillz_experiments.harness._transport import Transport


def route_trial(adapter: str, task: Transport, prompt: str,
                catalog: tuple[Candidate, Mapping[str, str]]) -> dict[str, object]:
    """Run one routing trial on the task role `adapter`. `catalog` is the measured skill and the sibling stubs."""
    if adapter not in ADAPTERS or not capabilities(adapter).routing or not isinstance(task, ClaudeCode):
        raise CodedError("routing-unsupported", "a routing probe needs a task adapter that reports each skill start; "
                         + run_with(supporting("routing")))
    candidate, stubs = catalog
    return route_call(task, prompt, candidate, stubs)
