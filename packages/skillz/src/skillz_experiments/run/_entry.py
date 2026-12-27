"""The `run` entry point, with the `need` measurement attached to it."""
from __future__ import annotations

from typing import final

from skillz_experiments.run._need import need as _measure_need
from skillz_experiments.run._run import run as _measure


@final
class _Run:
    """`run(...)` measures a skill and searches for a better one. `run.need(...)` compares it with no skill."""

    __call__ = staticmethod(_measure)
    need = staticmethod(_measure_need)


run = _Run()
