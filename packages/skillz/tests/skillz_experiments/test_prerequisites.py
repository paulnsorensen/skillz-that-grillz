"""Probe failures stop before the first trial and cannot turn into scores."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import cast

import pytest

from skillz_experiments._budget import BudgetExhausted
from skillz_experiments._cases import CodedError
from skillz_experiments._contract import Grader
from skillz_experiments._runtime import SandboxTimeout
from skillz_experiments.harness._prerequisites import prerequisites
from skillz_experiments.harness._transport import Transport


class NoSandbox:
    def preflight(self) -> dict[str, object]:
        return {}


@dataclass
class Unavailable(NoSandbox):
    failure: Exception

    def sandbox(self, workspace: Path, argv: list[str]) -> tuple[int, str, str]:
        assert not (workspace / "output").exists()
        assert argv == ["tool"]
        raise self.failure


def check(task: object, *argv: str) -> None:
    _ = prerequisites(cast(Transport, task), {"task": Grader("exact-json", task_probe=argv)}, {})


@pytest.mark.parametrize(("failure", "cause"), [(SandboxTimeout(), "timed out"), (OSError("private"), "could not start")])
def test_probe_reports_no_private_output(failure: Exception, cause: str) -> None:
    with pytest.raises(CodedError, match=cause) as caught:
        check(Unavailable(failure), "tool")
    assert caught.value.code == "prerequisite-unavailable" and "private" not in str(caught.value)


def test_missing_sandbox_does_not_run_on_the_host(tmp_path: Path) -> None:
    marker = tmp_path / "marker"
    with pytest.raises(CodedError, match="no sandbox operation"):
        check(NoSandbox(), "touch", str(marker))
    assert not marker.exists()


@pytest.mark.parametrize("stop", [BudgetExhausted("out of time"), CodedError("sandbox-unavailable", "stop")])
def test_existing_stops_take_precedence(stop: CodedError) -> None:
    with pytest.raises(CodedError) as caught:
        check(Unavailable(stop), "tool")
    assert caught.value is stop
