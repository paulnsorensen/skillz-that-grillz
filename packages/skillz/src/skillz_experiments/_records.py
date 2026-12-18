from __future__ import annotations

import base64
import contextlib
import hashlib
import json
import os
import re
import stat
import tempfile
from collections import Counter, defaultdict
from collections.abc import Callable, Collection, Mapping, Sequence
from pathlib import Path, PurePosixPath
from typing import cast

from skillz_experiments._cases import MET_LEVEL, Case, CodedError, Fixture, image_type, mapping, relative

DEVELOPMENT = "development.json"

SCHEMA_VERSION = 6


def required_progress(levels: Collection[int]) -> float:
    return sum(level - 1 for level in levels) / ((MET_LEVEL - 1) * len(levels))


def conformance(levels: Collection[int], decisions: Mapping[str, object]) -> str:
    """A high rubric grade cannot excuse a contradictory or unobserved explicit handoff."""
    if not levels:
        return "unknown"
    if min(levels) < MET_LEVEL or decisions.get("fail"):
        return "fail"
    return "unknown" if decisions.get("unknown") else "pass"


def proof_problem(value: object) -> tuple[str, str] | None:
    """Return the first invalid proof field and reason without accessing a fixture."""
    if not isinstance(value, dict) or not all(isinstance(key, str) for key in cast(dict[object, object], value)):
        return "", "proof must be an object with pass and fail references"
    proof = cast(dict[str, object], value)
    for key in proof:
        if key not in ("pass", "fail"):
            return f"/{key.replace('~', '~0').replace('/', '~1')}", "unknown proof field"
    for side in ("pass", "fail"):
        if side not in proof:
            continue
        path = proof[side]
        if not isinstance(path, str):
            return f"/{side}", "proof reference must be a path below evals/"
        try:
            _ = relative(path)
        except ValueError:
            return f"/{side}", "proof reference must be a plain path below evals/"
        if not path.startswith("evals/") or path == "evals/":
            return f"/{side}", "proof reference must be a path below evals/"
    return None


def fixture_problem(path: str) -> bool:
    try:
        _ = relative(path)
    except ValueError:
        return True
    return not path.startswith("evals/files/")


def write_bytes(path: Path, data: bytes, *, mode: int = 0o600, guard: Callable[[], bool] | None = None) -> bool:
    """Write `data` to `path` atomically: temporary file, `fsync`, `guard`, then replace and directory `fsync`.

    Return False and leave `path` alone when `guard` returns False just before the replace.
    The directory `fsync` is best effort: after the replace, `path` holds `data`, so an `OSError` there returns True.
    """
    descriptor, name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.skillz-", suffix=".tmp")
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            os.fchmod(stream.fileno(), mode)
            _ = stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        if guard is not None and not guard():
            return False
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
    with contextlib.suppress(OSError):
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    return True


def approval_digest(value: object) -> str:
    """Hash canonical approval JSON without collecting repeated fixture text."""
    result = hashlib.sha256()
    for chunk in json.JSONEncoder(sort_keys=True).iterencode(value):
        result.update(chunk.encode())
    return result.hexdigest()


def _external_path(path: Path) -> Path | None:
    if path.is_absolute():
        return path
    if Path(os.path.normpath(path)).parts[:1] == ("..",):
        raise ValueError("relative grader path leaves the proof directory")
    return None


def command_executable(word: str, path: str, workspace: Path | None = None) -> Path | None:
    """Resolve like a proof command, without consulting the caller's working directory."""
    if "/" in word:
        return _external_path(Path(word)) if workspace is None else workspace / word
    for part in path.split(os.pathsep):
        base = Path(part)
        if not base.is_absolute():
            if workspace is None:
                _ = _external_path(base)
                continue
            base = workspace / base
        candidate = base / word
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return candidate
    return None


def _script_argument(executable: Path, args: Sequence[str]) -> Path | None:
    names = (executable, executable.resolve()) if executable.is_absolute() else (executable,)
    if not any(re.fullmatch(r"python(?:[0-9]+(?:\.[0-9]+)?t?)?", name.name) for name in names):
        return None
    words = iter(args)
    for word in words:
        # In a short-option group, the first option that takes a value consumes the rest.
        short = re.fullmatch(r"-(?!\Z)[bBdEiIOPqRsStuvx]*(?:([WXcm])(.*))?", word, re.DOTALL)
        if short and short[1] in ("c", "m"):
            return None
        if word == "--check-hash-based-pycs" or (short and short[1] and not short[2]):
            _ = next(words, None)
        elif not (short or word.startswith("--check-hash-based-pycs=")):
            return _external_path(Path(next(words, "") if word == "--" else word))
    return None


def _grader_file(path: Path) -> str:
    resolved = path.resolve(strict=True)
    if not resolved.is_file():
        raise ValueError("grader input must be a regular file")
    with os.fdopen(os.open(resolved, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError("grader input must be a regular file")
        return approval_digest((str(resolved), hashlib.file_digest(stream, "sha256").hexdigest()))


def grader_fingerprint(commands: Mapping[str, tuple[str, ...]]) -> str | None:
    """Bind only external files that a proof invocation names as executable or script."""
    if not commands:
        return None
    path = os.environ.get("PATH", os.defpath)
    inputs: dict[str, tuple[str, ...]] = {}
    for kind, argv in commands.items():
        try:
            executable = command_executable(argv[0], path)
            if executable is not None and not os.access(executable, os.X_OK):
                raise ValueError("grader executable cannot execute")
            script = _script_argument(executable or Path(argv[0]), argv[1:])
            if files := tuple(_grader_file(file) for file in (executable, script) if file is not None):
                inputs[kind] = files
        except (OSError, ValueError, RuntimeError):
            raise CodedError("review-changed", f"cannot verify command grader for {kind}; repeat plan --multi-pass") from None
    return approval_digest(inputs)


def development_key(case: Case) -> str:
    """Match a draft to the scored inputs, not to proof references or shared fixture names."""
    return approval_digest({
        "id": case.identifier, "family": case.family, "split": case.split, "kind": case.kind,
        "source": case.provenance,
        "request": case.request, "files": case.files, "expected": case.expected,
        "journey": case.journey.data() if case.journey else None, "regression": case.regression,
    })


def write(path: Path, value: object) -> None:
    _ = write_bytes(path, (json.dumps(value, sort_keys=True, indent=2) + "\n").encode("utf-8"))


def write_cases(path: Path, value: object) -> None:
    """Write a frozen case manifest only when the complete JSON fits the loader bound."""
    data = (json.dumps(value, sort_keys=True, indent=2) + "\n").encode("utf-8")
    if len(data) > 2_000_000:
        raise CodedError("cases-too-large", "the frozen cases exceed 2000000 bytes; reduce the draft and ask for approval again")
    _ = write_bytes(path, data)


def read_bytes(root: Path, name: str, limit: int) -> bytes:
    """Return the bytes of a regular file of at most `limit` bytes at `name` under `root`.

    Open each path part with `O_NOFOLLOW`, so a symlink anywhere in `name` fails. Raise `ValueError` that
    names `name` and never an absolute path.
    """
    parts = PurePosixPath(relative(name)).parts
    descriptors: list[int] = []
    try:
        here = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
        descriptors.append(here)
        for part in parts[:-1]:
            here = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=here)
            descriptors.append(here)
        leaf = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=here)
        with os.fdopen(leaf, "rb") as stream:
            status = os.fstat(stream.fileno())
            if not stat.S_ISREG(status.st_mode):
                raise ValueError(f"{name} must be a regular file")
            data = stream.read(limit + 1)
    except OSError:
        raise ValueError(f"{name} cannot be read") from None
    finally:
        for descriptor in descriptors:
            os.close(descriptor)
    if len(data) > limit:
        size = max(status.st_size, len(data))
        raise ValueError(f"{name} is too large: {size} bytes, limit {limit} bytes, overage {size - limit} bytes")
    return data


def read_text(root: Path, name: str, limit: int) -> str:
    """Return the strict UTF-8 text of the file that `read_bytes` reads."""
    try:
        return read_bytes(root, name, limit).decode("utf-8")
    except UnicodeDecodeError:
        raise ValueError(f"{name} must be UTF-8 text") from None


def share_files(cases: Sequence[Mapping[str, object]], fixtures: dict[str, Fixture]) -> list[dict[str, object]]:
    """Select fixture values by saved JSON bytes before encoding references (gh-580). A binary marker is one value."""
    candidates: defaultdict[str, Counter[str | tuple[tuple[str, str], ...]]] = defaultdict(Counter)
    for case in cases:
        files = case.get("files")
        if isinstance(files, dict):
            for path, value in cast(dict[str, Fixture], files).items():
                candidates[path][value if isinstance(value, str) else tuple(sorted(value.items()))] += 1
    for path, counts in candidates.items():
        # Each fixture adds one string; each reference replaces an inline string with null.
        selected = max(counts, key=lambda key: ((counts[key] - 1) * len(json.dumps(key if isinstance(key, str) else dict(key)))
                                                - 4 * counts[key], str(key)))
        _ = fixtures.setdefault(path, selected if isinstance(selected, str) else dict(selected))
    shared: list[dict[str, object]] = []
    for case in cases:
        files = case.get("files")
        if isinstance(files, dict):
            references: dict[str, Fixture | None] = {}
            for path, text in cast(dict[str, Fixture], files).items():
                references[path] = None if fixtures.setdefault(path, text) == text else text
            case = {**case, "files": list(references) if all(text is None for text in references.values()) else references}
        shared.append(dict(case))
    return shared

def read(path: Path) -> dict[str, object]:
    if path.is_symlink() or path.stat().st_size > 10_000_000:
        raise ValueError("unsafe run record")
    return mapping(cast(object, json.loads(path.read_text(encoding="utf-8"))))

def open_record(path: Path) -> dict[str, object]:
    """Read `run.json`. An older schema stops with the coded error `run-schema-old`."""
    record = read(path)
    if record.get("schema_version") != SCHEMA_VERSION:
        raise CodedError("run-schema-old", f"{path} uses an older run schema; start a new run with `skillz-experiment run`")
    return record


def fixture_from_bytes(data: bytes, name: str) -> Fixture:
    """Return a fixture file's text when it decodes as UTF-8, else a base64 marker for a png, jpg, webp, or gif.

    Valid UTF-8 always stays text, so a text file that starts with `GIF89a` does not become an image.
    """
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        pass
    kind = image_type(data)
    if kind is None:
        raise ValueError(f"{name} must be UTF-8 text or a png, jpg, webp, or gif image")
    return {"base64": base64.b64encode(data).decode("ascii"), "type": kind}


def sibling_trees(root: Path, companions: Sequence[str]) -> list[tuple[Path, str]]:
    """Return the directory and the name of each `../<name>` companion. Refuse one that is not a plain directory beside `root`."""
    base = root.resolve()
    trees: list[tuple[Path, str]] = []
    for companion in companions:
        name = companion[3:]
        path = base.parent / name
        if not companion.startswith("../"):
            continue
        if name == base.name or path.is_symlink() or not path.is_dir() or path.resolve().parent != base.parent:
            raise CodedError("contract-surface", f"companion {companion} must name an existing directory beside the skill: "
                             + "not the skill, a symlink, or a path that leaves the parent directory")
        trees.append((path, name))
    return trees