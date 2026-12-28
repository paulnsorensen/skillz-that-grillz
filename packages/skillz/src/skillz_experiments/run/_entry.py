"""The `run` entry point, with the `need` measurement attached to it."""
from __future__ import annotations

from typing import final

from skillz_experiments.run._need import need as _measure_need
from skillz_experiments.run._need_formats import file_schema
from skillz_experiments.run._run import run as _measure


@final
class _Run:
    """`run(...)` measures a skill and searches for a better one. `run.need(...)` compares it with no skill.

    `run.file_schema(...)` describes the files that `run.need` reads and writes.
    """

    __call__ = staticmethod(_measure)
    need = staticmethod(_measure_need)
    file_schema = staticmethod(file_schema)


run = _Run()
