"""Private pending grants for one-case reruns; no run data or used approvals are kept."""
from __future__ import annotations

import os
import re
import stat
from collections.abc import Generator, Sequence
from contextlib import contextmanager
from pathlib import Path
from secrets import token_hex

from skillz_experiments._cases import digest


class ApprovalStateError(ValueError):
    """Local grant storage was unsafe or unavailable."""


def _private(info: os.stat_result) -> bool:
    return info.st_uid == os.getuid() and not info.st_mode & 0o077


@contextmanager
def _directory(inputs: Sequence[Path], *, create: bool) -> Generator[int]:
    configured = Path(os.environ.get("XDG_STATE_HOME", ""))
    root = configured if configured.is_absolute() else Path.home() / ".local" / "state"
    path = root / "skillz" / "rerun-approvals"
    resolved = path.resolve()
    if any(resolved.is_relative_to(source) or source.is_relative_to(resolved) for source in inputs):
        raise ApprovalStateError("rerun approval state must be separate from the local inputs")
    if create:
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
    folder = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        if not _private(os.fstat(folder)):
            raise ApprovalStateError("rerun approval state must be private to the current user")
        yield folder
    finally:
        os.close(folder)


def issue(binding: str, inputs: Sequence[Path]) -> str:
    """Create a pending grant identified only by a fingerprint of its random token and exact inputs."""
    token = token_hex(32)
    name = digest([token, binding])
    try:
        with _directory(inputs, create=True) as folder:
            descriptor = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=folder)
            try:
                os.fsync(descriptor)
            finally:
                os.close(descriptor)
            os.fsync(folder)
    except (OSError, RuntimeError) as error:
        raise ApprovalStateError("cannot save private rerun approval state") from error
    return token


def consume(token: str, binding: str, inputs: Sequence[Path]) -> bool:
    """Only one process can remove a matching grant; sync that removal before any provider work."""
    if re.fullmatch(r"[0-9a-f]{64}", token) is None:
        return False
    name = digest([token, binding])
    try:
        with _directory(inputs, create=False) as folder:
            info = os.stat(name, dir_fd=folder, follow_symlinks=False)
            if not stat.S_ISREG(info.st_mode) or not _private(info) or info.st_size != 0 or info.st_nlink != 1:
                raise ApprovalStateError("rerun approval state does not contain a private pending grant")
            # Removal is the claim. Losing the state directory also invalidates the token.
            os.unlink(name, dir_fd=folder)
            os.fsync(folder)
    except FileNotFoundError:
        return False
    except (OSError, RuntimeError) as error:
        raise ApprovalStateError("cannot consume private rerun approval state") from error
    return True
