from __future__ import annotations

import base64
import contextlib
import hashlib
import json
import os
import re
import stat
import sys
import tempfile
from collections import Counter, defaultdict
from collections.abc import Callable, Iterator, Mapping, Sequence
from pathlib import Path, PurePosixPath
from typing import cast

from skillz_experiments._cases import Case, CodedError, Fixture, digest, image_type, mapping, relative

DEVELOPMENT = "development.json"

SCHEMA_VERSION = 7


def stored_outcomes(record: Mapping[str, object], case: str, split: str,
                    identity: str) -> Iterator[tuple[dict[str, object], int | None]]:
    """Select validated development rows for one case and candidate."""
    outcomes = record.get("outcomes")
    if not isinstance(outcomes, list):
        raise CodedError("outcome-list", "run record outcomes must be a list")
    case_hash = digest(case)
    seen: set[tuple[object, int]] = set()
    for item in cast(list[object], outcomes):
        row = mapping(item)
        arm = row.get("arm")
        if row.get("case_id") != case or not ((arm == "search" and row.get("search_candidate") == identity)
                                             or (arm == "baseline" and record.get("seed_hash") == identity)):
            continue
        if row.get("split") != split:
            raise CodedError("outcome-split", "outcome split differs from the frozen case")
        if row.get("status") == "evaluation-failed":
            continue
        if (row.get("case_hash"), row.get("candidate_hash")) != (case_hash, identity):
            raise CodedError("outcome-identity", "outcome identity differs from the selected case or arm")
        repeat = row.get("repeat")
        if repeat is None and split == "validation":
            raise CodedError("outcome-repeat-missing", "validation outcome requires a numbered repeat")
        if repeat is not None:
            if type(repeat) is not int or repeat < 0:
                raise CodedError("outcome-repeat", "invalid stored repeat")
            if (arm, repeat) in seen:
                raise CodedError("outcome-repeat-duplicate", "ambiguous stored repeat for the selected case and arm")
            seen.add((arm, repeat))
        yield row, repeat


def open_check(item: Mapping[str, object]) -> bool:
    """Return whether a declared check of an outcome stayed open. The run does not prove that such an attempt passed."""
    return any(mapping(check).get("pass") is None for check in cast(list[object], item.get("checks", [])))


def warn_legacy_proof(rows: object, file: str, findings: list[dict[str, object]] | None) -> None:
    """Report retired metadata once per input file, without interpreting any reference."""
    if findings is not None and isinstance(rows, list) and any(
            isinstance(row, dict) and "proof" in row for row in cast(list[object], rows)):
        findings.append({"code": "ignored-proof", "severity": "warning", "file": file, "pointer": "",
                         "message": "Skillz ignores the retired proof field.",
                         "fix": "remove proof from the cases in this file"})


def write_bytes(path: Path, data: bytes, *, mode: int = 0o600, guard: Callable[[], bool] | None = None) -> bool:
    """Write `data` atomically: fsync a temporary file, call `guard`, then replace `path`.

    If `guard` returns False, leave `path` unchanged and return False. After replacement, return True even if directory fsync fails.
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
    if not path.is_absolute() and Path(os.path.normpath(path)).parts[:1] == ("..",):
        raise ValueError("relative grader path leaves the workspace")
    return path if path.is_absolute() else None


def _command_executable(word: str, path: str) -> Path | None:
    if "/" in word:
        return _external_path(Path(word))
    for base in map(Path, path.split(os.pathsep)):
        if _external_path(base) and (candidate := base / word).is_file() and os.access(candidate, os.X_OK):
            return candidate
    return None


def _script_argument(executable: Path, args: Sequence[str], *, sandboxed: bool) -> Path | None:
    names = {executable.name, executable.resolve().name} if executable.is_absolute() else {executable.name}
    words = iter(args)
    if sandboxed and names & {"sh", "bash", "dash", "ksh", "zsh", "ash"}:
        word = next(words, "")
        return Path(next(words, "") if word == "--" else word)
    if not any(re.fullmatch(r"python(?:[0-9]+(?:\.[0-9]+)?t?)?", name) for name in names):
        if sandboxed and len(args) > 1:
            raise ValueError("cannot identify the grader script")
        return Path(args[0]) if sandboxed and args else None
    for word in words:
        # The first short option that takes a value consumes the rest of its group.
        short = re.fullmatch(r"-(?!\Z)[bBdEiIOPqRsStuvx]*(?:([WXcm])(.*))?", word, re.DOTALL)
        if short and short[1] in ("c", "m"):
            if sandboxed and (short[1] == "m" or not (short[2] or next(words, ""))):
                raise ValueError("name the grader script or supply inline code")
            return None
        if word == "--check-hash-based-pycs" or (short and short[1] and not short[2]):
            _ = next(words, None)
        elif not (short or word.startswith("--check-hash-based-pycs=")):
            return Path(next(words, "") if word == "--" else word)
    return Path("-") if sandboxed else None  # An omitted Python script reads stdin.


def _grader_file(path: Path, *, sandboxed: bool) -> str:
    resolved = path.resolve(strict=True)
    # Bubblewrap maps /bin, /lib and /lib64 to their counterparts under /usr.
    if sandboxed and sys.platform != "darwin" and any(
        Path("/usr", *alias.parts[1:]).resolve(strict=True) != resolved
        for alias in (path, resolved) if alias.parts[1:2] in (("bin",), ("lib",), ("lib64",))
    ):
        raise ValueError("grader input differs in the sandbox")
    if not resolved.is_file():
        raise ValueError("grader input must be a regular file")
    with os.fdopen(os.open(resolved, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError("grader input must be a regular file")
        return approval_digest((str(resolved), hashlib.file_digest(stream, "sha256").hexdigest()))


def grader_fingerprint(commands: Mapping[str, tuple[str, ...]], *, sandboxed: bool = False) -> str | None:
    """Bind the executable and named script; for need, resolve them as the sandbox does."""
    path = "/usr/bin:/bin" if sandboxed else os.environ.get("PATH", os.defpath)
    inputs: dict[str, tuple[str, ...]] = {}
    for kind, argv in commands.items():
        try:
            executable = _command_executable(argv[0], path)
            if (executable is None and sandboxed) or (executable is not None and not os.access(executable, os.X_OK)):
                raise ValueError("cannot execute grader")
            script = _script_argument(executable or Path(argv[0]), argv[1:], sandboxed=sandboxed)
            if script is not None and (script := _external_path(script)) is None and sandboxed:
                raise ValueError("name an absolute grader script")
            if executable is not None or script is not None:
                inputs[kind] = tuple(_grader_file(file, sandboxed=sandboxed) for file in (executable, script) if file is not None)
        except (OSError, ValueError, RuntimeError):
            raise CodedError("review-changed", f"cannot verify command grader for {kind}; repeat plan --multi-pass") from None
    return approval_digest(inputs) if commands else None


def development_key(case: Case) -> str:
    """Match a draft to the scored inputs, not to shared fixture names."""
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
    """Read a regular file of at most `limit` bytes at `name` under `root` without following symlinks in `name`.
    Raise `ValueError` with `name`, never an absolute path.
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
    """Return UTF-8 text first, or a base64 marker for a png, jpg, webp, or gif."""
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