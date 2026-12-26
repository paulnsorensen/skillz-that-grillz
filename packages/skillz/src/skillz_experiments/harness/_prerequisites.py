"""Smoke-test the task's required tools, not the host PATH or the judge's environment."""
from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from tempfile import TemporaryDirectory

from skillz_experiments._budget import BudgetExhausted
from skillz_experiments._candidate import make_workspace
from skillz_experiments._cases import CodedError
from skillz_experiments._graders import Sandbox
from skillz_experiments._runtime import SandboxTimeout
from skillz_experiments.harness._transport import Transport


def prerequisites(task: Transport, probes: Mapping[str, list[str]]) -> dict[str, str]:
    """A new workspace per command prevents a previous probe from satisfying a required check."""
    results: dict[str, str] = {}
    for name, argv in probes.items():
        cause = "sandbox unavailable"
        if isinstance(task, Sandbox):
            with TemporaryDirectory(prefix="skillz-prerequisite-") as directory:
                workspace = make_workspace(Path(directory) / "workspace")
                try:
                    status, _, _ = task.sandbox(workspace, argv)
                except BudgetExhausted:
                    raise
                except SandboxTimeout:
                    cause = "timed out"
                except (CodedError, OSError):
                    cause = "could not start in the task sandbox"
                else:
                    if status == 0:
                        results[name] = "passed"
                        continue
                    cause = f"exit {status}"
        raise CodedError("task-prerequisite-unavailable", f"task prerequisite {name}: {cause}; no task was scored",
                         {"category": "environment-unavailable", "name": name, "cause": cause, "passed": results})
    return results
