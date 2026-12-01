"""What a harness adapter can do, declared as data, and the stop hint that names the adapters with a feature.

Each adapter class declares one `Capabilities` value. A stop message never names a harness by hand: it renders the
adapters that `_roles.supporting` computes from these values.
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal

Feature = Literal["capture", "conversation", "run_options"]
"""A yes-or-no capability that a stop message can ask about."""


@dataclass(frozen=True)
class Capabilities:
    """The capabilities of one adapter. The docs table in `experiment-harness.md` renders from these fields."""

    surface_tools: frozenset[str] | None
    """The contract surface tools that the adapter runs, or None when it runs every surface part.

    An adapter with a set runs no MCP config, agent, or companion."""
    capture: bool
    """As judge, the adapter can show capture files to the judge."""
    conversation: bool
    """As task, the adapter runs a journey case in one live conversation."""
    steps: str | None
    """The dialect of the raw journey events that `_steps` renders for the judge, or None for no known shape."""
    run_options: bool
    """The adapter takes the run-level `--effort`, `--sandbox-read`, and `--sandbox-seconds` flags."""


def run_with(adapters: Iterable[str]) -> str:
    """Return the fix that names each adapter in `adapters` as a `--harness` value, joined by `or`."""
    names = list(adapters)
    return "run with --harness " + " or ".join(names) if names else "no harness adapter supports it"
