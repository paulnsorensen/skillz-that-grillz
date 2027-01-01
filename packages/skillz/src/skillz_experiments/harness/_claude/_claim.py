"""The budget claim around one Claude Code model call: a preflight probe, a task call, or a journey turn."""
# pyright: reportImportCycles=false
from __future__ import annotations

from collections.abc import Callable, Generator
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING

from skillz_experiments.harness._claude._login import check_ancestors

if TYPE_CHECKING:
    from skillz_experiments.harness._claude._transport import ClaudeCode


@contextmanager
def claimed(claude: ClaudeCode, workspace: Path, role: str, *, holdout: bool = False) -> Generator[Callable[[], None]]:
    """Claim one model call for the block. Give the claim back when the block fails before the call starts.

    The checkpoint write and the wait for a call slot both leave time for a `.git` to appear above the workspace.
    So the workspace check runs after each of them. The block passes the yielded check to the runtime, which calls it
    when the call holds its slot.
    """
    started = False

    def ready() -> None:
        nonlocal started
        check_ancestors(workspace)
        started = True

    claude.budget.claim(holdout=holdout, role=role)
    try:
        claude.checkpoint()
        check_ancestors(workspace)
        yield ready
    except Exception as error:
        if not started:
            claude.budget.cancel_unstarted(role)
            try:
                claude.checkpoint()
            except Exception as rollback:
                error.add_note(f"Could not save the corrected call count ({type(rollback).__name__}).")
        raise
