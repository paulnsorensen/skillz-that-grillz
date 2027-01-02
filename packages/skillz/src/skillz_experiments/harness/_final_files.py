"""Capture task outputs for grading and the extra file facts for journey checks."""
from __future__ import annotations

import base64
from collections import Counter
from collections.abc import Iterator
from io import BytesIO
from os import stat_result
from pathlib import Path
from stat import S_ISDIR, S_ISREG
from zipfile import is_zipfile

from skillz_experiments._candidate import (
    OUTPUT_BYTES_LIMIT, OUTPUT_FILE_LIMIT, OUTPUT_TOTAL_LIMIT, RUNTIME_OWNED, TEXT_FILE_LIMIT,
    Candidate, OutputFiles, as_text, control_archives,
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


def _owned(parts: tuple[str, ...]) -> bool:
    """Return whether the name belongs to the runner or Git."""
    return bool(parts) and (parts[0] in RUNTIME_OWNED or ".git" in parts)


def _output_entries(workspace: Path, files: OutputFiles) -> Iterator[tuple[Path, Path, stat_result]]:
    """Visit entries in path order without following links. A partial scan cannot prove absence or uniqueness.

    Skip a directory that the runner, Git, or the staged skill owns. A regular file of such a name is still an entry.
    """
    pending = [workspace]
    while pending:
        path = pending.pop()
        relative = path.relative_to(workspace)
        try:
            info = path.lstat()
            if S_ISDIR(info.st_mode):
                if _owned(relative.parts) or relative.as_posix() + "/" in _STAGED:
                    continue
                pending.extend(sorted(path.iterdir(), reverse=True))
            elif relative.parts:
                yield path, relative, info
        except OSError:
            files.omitted_pyz = True


def snapshot_outputs(workspace: Path, candidate: Candidate | None = None) -> OutputFiles:
    """Keep bounded text plus at most one identical copy of each frozen scripts/*.pyz.

    Never trust files in the staged skill as the reference. Exclude links below the workspace,
    even when the workspace itself sits under a symlink.
    """
    files = OutputFiles()
    frozen = dict(candidate.frozen if candidate is not None else control_archives.get())
    # Index by content so counts and deliveries retain only the frozen bytes, not a second copy.
    runtimes = {data: data for key, data in frozen.items() if key.endswith(".pyz")}
    sizes = {len(data) for data in runtimes}
    copies: Counter[bytes] = Counter()
    delivered: dict[bytes, str] = {}
    total = archive_count = 0
    for path, relative, info in _output_entries(workspace, files):
        name = relative.as_posix()
        regular = S_ISREG(info.st_mode)
        size = info.st_size
        # Look for copies under any name, even in hidden files and beyond the text limits.
        runtime = None
        if regular and size in sizes:
            try:
                with path.open("rb") as stream:
                    runtime = runtimes.get(stream.read(size + 1))
            except OSError:
                files.omitted_pyz = True
                continue
        if runtime is not None:
            copies[runtime] += 1
        archive = runtime is not None or name.lower().endswith((".pyz", ".pyzw", ".zip"))
        if archive:
            archive_count += 1
        # A late duplicate must not free a slot for more output. An owned name can hold a copy, but it is never output.
        full = len(files) + len(delivered) >= OUTPUT_FILE_LIMIT or total > OUTPUT_TOTAL_LIMIT
        if full or not regular or _owned(relative.parts) or any(part.startswith(".") for part in relative.parts):
            continue
        if archive:
            if (runtime is not None and path.parent.name == "scripts" and name.endswith(".pyz")
                    and frozen.get("scripts/" + path.name) == runtime):
                _ = delivered.setdefault(runtime, name)
            continue
        if size > OUTPUT_BYTES_LIMIT:
            continue
        try:
            data = path.read_bytes()
            text = data.decode("utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        if is_zipfile(BytesIO(data)):  # A stored ZIP can decode as text under any name.
            archive_count += 1
            continue
        total += len(text)
        if total <= OUTPUT_TOTAL_LIMIT:
            files[name] = text
    if not files.omitted_pyz:
        files.archives = {name: data for data, name in delivered.items() if copies[data] == 1}
    files.omitted_pyz |= archive_count > len(files.archives)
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
