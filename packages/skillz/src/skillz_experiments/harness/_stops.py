"""The stop that a changed environment raises, and the order in which close errors are raised."""
from __future__ import annotations

from skillz_experiments._cases import CodedError
from skillz_experiments.harness._claude import NOTICE_CODES, TERMINAL_CODES


class EnvironmentDiffers(CodedError):
    """The runtime environment differs from the frozen record. The run stays resumable after the user restores the environment."""

    def __init__(self, message: str) -> None:
        super().__init__("environment-differs", message)


def severity(error: Exception) -> int:
    """Rank a close error: a terminal code first, then any other error, then a notice code."""
    code = error.code if isinstance(error, CodedError) else None
    return 0 if code in TERMINAL_CODES else 2 if code in NOTICE_CODES else 1
