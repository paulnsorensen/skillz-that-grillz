"""The final files of a journey: the text that the snapshot holds, and two facts about each file that it leaves out."""
from __future__ import annotations

import base64
from pathlib import Path

from skillz_experiments._candidate import RUNTIME_OWNED, snapshot_outputs
from skillz_experiments._cases import Case, Fixture

_HEAD = 8192  # A NUL byte in the head marks a file that is not text, as in Git.


def _facts(path: Path, staged: Fixture | None) -> dict[str, bool]:
    """Return whether the file differs from the staged case file, and whether it can hold text."""
    if path.is_symlink() or not path.is_file():
        return {"changed": True, "text": False}
    data = None if staged is None else staged.encode() if isinstance(staged, str) else base64.b64decode(staged["base64"])
    try:
        with path.open("rb") as file:
            text = b"\0" not in file.read(_HEAD)
        return {"changed": data is None or path.stat().st_size != len(data) or path.read_bytes() != data, "text": text}
    except OSError:
        return {"changed": True, "text": True}


def final_files(workspace: Path, case: Case) -> dict[str, object]:
    """Return `output_files`, and `unread_files` for each visible file that the snapshot skips, such as a large or binary file."""
    files = snapshot_outputs(workspace)
    unread: dict[str, dict[str, bool]] = {}
    for path in sorted(workspace.rglob("*")):
        parts = path.relative_to(workspace).parts
        name = "/".join(parts)
        if name in files or parts[0] in RUNTIME_OWNED or any(part.startswith(".") for part in parts):
            continue
        linked = any(workspace.joinpath(*parts[:depth]).is_symlink() for depth in range(1, len(parts)))
        if not linked and (path.is_symlink() or not path.is_dir()):
            unread[name] = _facts(path, case.files.get(name))
    return {"output_files": files, "unread_files": unread}
