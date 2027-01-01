"""Capture task outputs for grading and the extra file facts for journey checks."""
from __future__ import annotations

import base64
from pathlib import Path

from skillz_experiments._candidate import (
    OUTPUT_BYTES_LIMIT, OUTPUT_FILE_LIMIT, OUTPUT_TOTAL_LIMIT, RUNTIME_OWNED, TEXT_FILE_LIMIT,
    Candidate, OutputFiles, as_text,
)
from skillz_experiments._cases import Case, Fixture
from skillz_experiments.harness._claude._git import PLACEHOLDERS

_HEAD = 8192  # A NUL byte in the head marks a file that is not text, as in Git.
_HIDDEN_CHARS = 8_000_000  # The text of all hidden files. A tool can leave a large `.venv`.
_STAGED = (".claude/skills/", ".claude/agents/")  # The runner copies the skill here for Claude Code.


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


def _text(path: Path) -> str | None:
    try:
        plain = path.is_file() and not path.is_symlink() and path.stat().st_size <= TEXT_FILE_LIMIT
        return as_text(path.read_bytes()) if plain else None
    except OSError:
        return None


def _not_the_agent(path: Path, name: str, parts: tuple[str, ...]) -> bool:
    """Return whether the runner, Git, Python, or the sandbox of Claude Code made the file."""
    return (parts[0] in RUNTIME_OWNED or bool({".git", "__pycache__"} & set(parts)) or name.endswith(".pyc") or name.startswith(_STAGED)
            or (name in PLACEHOLDERS and path.is_file() and path.stat().st_size == 0))


def _renamed_runtime(path: Path, sizes: set[int], runtimes: set[bytes]) -> bool:
    """Count matching copies and unreadable files of a frozen runtime's size, even beyond text limits."""
    if not sizes or path.is_symlink() or not path.is_file():
        return False
    try:
        size = path.stat().st_size
    except OSError:
        return False
    if size not in sizes:
        return False
    try:
        with path.open("rb") as stream:
            return stream.read(size + 1) in runtimes
    except OSError:
        return True


def snapshot_outputs(workspace: Path, candidate: Candidate | None = None) -> OutputFiles:
    """Keep bounded text plus at most one identical copy of each frozen scripts/*.pyz.

    Never trust files in the staged skill as the reference. Exclude links below the workspace,
    even when the workspace itself sits under a symlink.
    """
    files = OutputFiles()
    frozen = {} if candidate is None else dict(candidate.frozen)
    runtimes = {data for key, data in frozen.items() if key.endswith(".pyz")}
    sizes = {len(data) for data in runtimes}
    delivered: dict[str, str] = {}
    total = archive_count = 0
    for path in sorted(workspace.rglob("*")):
        parts = path.relative_to(workspace).parts
        name = "/".join(parts)
        if parts[0] in RUNTIME_OWNED or name.startswith(_STAGED) or ".git" in parts:
            continue
        # Count archive names even after the snapshot fills. Never replay omitted names or bytes.
        archive_name = name.lower().endswith((".pyz", ".pyzw", ".zip"))
        if archive_name and (path.is_symlink() or not path.is_dir()):
            archive_count += 1
        elif not archive_name and _renamed_runtime(path, sizes, runtimes):
            archive_count += 1
            continue
        # A late duplicate can invalidate a delivery, but must not free a slot for more output.
        full = len(files) + len(delivered) >= OUTPUT_FILE_LIMIT or total > OUTPUT_TOTAL_LIMIT
        if full and not archive_name:
            continue
        if any(part.startswith(".") for part in parts) or path.is_symlink() or not path.is_file() or any(
                workspace.joinpath(*parts[:depth]).is_symlink() for depth in range(1, len(parts))):
            continue
        try:
            size = path.stat().st_size
            if archive_name:
                source = "scripts/" + path.name
                if full and source not in delivered:
                    continue
                archive = frozen.get(source) if path.parent.name == "scripts" and name.endswith(".pyz") else None
                if archive is not None and size == len(archive) and path.read_bytes() == archive:
                    # Multiple matching deliveries are ambiguous, regardless of traversal order.
                    if source in delivered:
                        del files.archives[delivered[source]]
                        del frozen[source]
                    else:
                        delivered[source] = name
                        files.archives[name] = archive
                continue
            if size > OUTPUT_BYTES_LIMIT:
                continue
            text = path.read_bytes().decode("utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        total += len(text)
        if total <= OUTPUT_TOTAL_LIMIT:
            files[name] = text
    files.omitted_pyz = archive_count > len(files.archives)
    return files


def final_files(workspace: Path, case: Case, candidate: Candidate | None = None) -> dict[str, object]:
    """Return `output_files`, the text of `hidden_files`, and facts about `unread_files`, such as a large or binary file."""
    files = snapshot_outputs(workspace, candidate)
    hidden: dict[str, str] = {}
    unread: dict[str, dict[str, bool]] = {}
    room = _HIDDEN_CHARS
    for path in sorted(workspace.rglob("*")):
        parts = path.relative_to(workspace).parts
        name = "/".join(parts)
        linked = any(workspace.joinpath(*parts[:depth]).is_symlink() for depth in range(1, len(parts)))
        if name in files or linked or (path.is_dir() and not path.is_symlink()) or _not_the_agent(path, name, parts):
            continue
        text = _text(path) if any(part.startswith(".") for part in parts) else None
        if text is not None and len(text) <= room:
            hidden[name] = text
            room -= len(text)
        else:
            unread[name] = _facts(path, case.files.get(name))
    return {"output_files": files, "hidden_files": hidden, "unread_files": unread}
