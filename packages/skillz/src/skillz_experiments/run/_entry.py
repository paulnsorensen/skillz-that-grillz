"""The measurement entry point and its related commands."""
from __future__ import annotations

from pathlib import Path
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

    @staticmethod
    def compare(base: Path, candidate: Path, *, base_seed: str, candidate_seed: str) -> dict[str, object]:
        """Compare completed baselines without opening a session."""
        from skillz_experiments.run._compare_development import compare
        return compare(base, candidate, base_seed, candidate_seed)


run = _Run()
