"""The `run` entry point, with the `need` measurement and the one-trial rerun attached to it."""
from __future__ import annotations

from typing import final

from skillz_experiments.run._need import need as _measure_need
from skillz_experiments.run._need_formats import file_schema
from skillz_experiments.run._rerun import rerun as _rerun
from skillz_experiments.run._run import run as _measure


@final
class _Run:
    """`run(...)` measures a skill and searches for a better one. `run.need(...)` compares it with no skill.

    `run.file_schema(...)` describes the files that `run.need` reads and writes.
    `run.rerun(...)` runs one new development trial of a saved case.
    """

    __call__ = staticmethod(_measure)
    need = staticmethod(_measure_need)
    file_schema = staticmethod(file_schema)
    rerun = staticmethod(_rerun)


run = _Run()
