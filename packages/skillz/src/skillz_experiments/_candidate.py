from __future__ import annotations

import base64
import hashlib
import re
import subprocess
import tomllib
from collections.abc import Mapping
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from functools import cached_property
from pathlib import Path
from typing import cast

from skillz_experiments._cases import Case, CodedError, digest, mapping, relative, string
from skillz_experiments._contract import LOCATION, SIBLING_PREFIX, Contract
from skillz_experiments._records import sibling_trees, write_bytes

OUTPUT_FILE_LIMIT, OUTPUT_BYTES_LIMIT, OUTPUT_TOTAL_LIMIT = 64, 262144, 1_000_000  # files, bytes of one file, characters of all
PACKAGE_LIMIT = 1_000_000
TEXT_FILE_LIMIT = 262144
# Frozen bytes never count against PACKAGE_LIMIT. They have their own limits.
FROZEN_FILE_LIMIT = 24 * 1024 * 1024
FROZEN_TOTAL_LIMIT = 64 * 1024 * 1024
# A candidate file under this prefix is wedge source from the repository, not a skill file.
# The rest of the name is the path relative to the repository root. `materialize` never writes it.
WEDGE_PREFIX = "@wedge/"
# The editable component that proposes one new wedge target. It is not a skill file: `materialize` never writes it.
NEW_CLI = "@new-cli"
# The reflection schema key of the proposer hypothesis. A contract cannot make it an editable component.
HYPOTHESIS = "@hypothesis"
# The reflection schema key of the proposer's own notes. A contract cannot make it an editable component.
NOTES = "@notes"
RUNTIME_OWNED = {"home", "tmp", ".agents", "answer.json", "response-schema.json"}
SHARED_RUNTIME = "scripts/fromargs.pyz"  # `fromargs.pyz runtime scripts` installs it in a skill that builds no archive.
NAMES_RUNTIME = re.compile(rf"(?<![\w./-])(?:\./|\$(?:CLAUDE_)?SKILL_DIR\"?/|\$\{{(?:CLAUDE_)?SKILL_DIR\}}\"?/)?{re.escape(SHARED_RUNTIME)}(?![\w/-]|\.\w)")


def is_skill_file(name: str) -> bool:
    """Return whether the candidate file `name` is a file of the skill: not a wedge source and not the `@new-cli`, `@hypothesis`, or `@notes` component."""
    return not name.startswith((WEDGE_PREFIX, SIBLING_PREFIX)) and name not in {NEW_CLI, HYPOTHESIS, NOTES}


def is_test_file(name: str) -> bool:
    """Return whether `name` is a test file: `*.test.*`, `*.spec.*`, `test_*.py`, `*_test.py`, or below `tests/` or `__tests__/`. Capture freezes it."""
    return re.search(r"(?:^|/)(?:tests|__tests__)/|[^/]\.(?:test|spec)\.[^/]*$|(?:^|/)(?:test_[^/]*|[^/]*_test)\.py$", name) is not None


def _megabytes(size: int) -> str:
    return f"{size / (1024 * 1024):.1f} MiB"


def candidate_files(value: object) -> dict[str, str]:
    files: dict[str, str] = {}
    for name, content in mapping(value).items():
        if not isinstance(content, str):
            raise ValueError("candidate content must be text")
        files[relative(name)] = content
    return files


def ignored_files(root: Path) -> set[str]:
    """Return the git-ignored files under `root`. Any git failure gives an empty set.

    A root that git ignores itself gives an empty set too. Git would list every file below it.
    """
    try:
        inside = subprocess.run(["git", "-C", str(root), "check-ignore", "-q", "--", str(root.resolve())],
                                capture_output=True, check=False, timeout=30)
        if inside.returncode == 0:
            return set()
        run = subprocess.run(["git", "-C", str(root), "ls-files", "--others", "--ignored", "--exclude-standard", "-z"],
                             capture_output=True, check=False, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return set()
    if run.returncode:
        return set()
    return {name for name in run.stdout.decode("utf-8", errors="replace").split("\0") if name}


def _built_archives(root: Path) -> set[str]:
    """Return the `scripts/<name>.pyz` path of each target that `root/wedge.toml` names.

    A built archive is build output, so git can ignore it, but the skill runs it, so capture keeps it.
    The names are enough: a copied skill can lack the parent `wedge.toml` that completes its own one.
    A missing or invalid `wedge.toml` gives an empty set.
    """
    try:
        table = mapping(tomllib.loads((root / "wedge.toml").read_text(encoding="utf-8")))
        # A lazy import: `wedge` loads fromargs, and the wrapper slice imports this module without a CLI framework.
        from wedge import bundle_path
        return {bundle_path(Path(), string(mapping(target).get("name"), "name")).as_posix() for target in cast(list[object], table.get("target", [table]))}
    except (OSError, TypeError, ValueError):
        return set()


def _metadata(posix: str) -> bool:
    """Return True for VCS and host metadata and for bytecode caches. Capture skips them."""
    parts = posix.split("/")
    return (bool({".git", ".github", "__pycache__"} & set(parts))
            or parts[-1] in (".gitignore", ".gitattributes", ".gitkeep", ".gitmodules", ".DS_Store") or parts[-1].endswith(".pyc"))


def as_text(data: bytes) -> str | None:
    """Return `data` as text, or None when it is binary, not UTF-8, or over the text limit."""
    if len(data) > TEXT_FILE_LIMIT or b"\x00" in data:
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None


@dataclass(frozen=True)
class Candidate:
    """The skill files of one candidate.

    `files` holds text, including wedge sources under `WEDGE_PREFIX`. `frozen` holds bytes that no
    proposal edits: binary files, non-UTF-8 files, text over `TEXT_FILE_LIMIT`, test files, and built `.pyz` files.
    """

    files: dict[str, str]
    editable: tuple[str, ...]
    contract: Contract
    frozen: dict[str, bytes] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if (total := sum(len(text) for text in self.files.values())) > PACKAGE_LIMIT:
            largest = ", ".join(f"{name} ({len(self.files[name])})" for name in sorted(self.files, key=lambda name: (-len(self.files[name]), name))[:5])
            raise CodedError("package-too-large", f"the candidate package exceeds the size limit: its text is {total} characters, and the limit is "
                             + f"{PACKAGE_LIMIT}; the largest files are {largest}; frozen files do not count")
        for name, data in self.frozen.items():
            if len(data) > FROZEN_FILE_LIMIT:
                raise CodedError("frozen-file-too-large", f"{name} is {_megabytes(len(data))}; the limit is {_megabytes(FROZEN_FILE_LIMIT)} per file")
        if sum(len(data) for data in self.frozen.values()) > FROZEN_TOTAL_LIMIT:
            largest = max(self.frozen, key=lambda name: len(self.frozen[name]))
            raise CodedError("frozen-file-too-large", f"the frozen files exceed {_megabytes(FROZEN_TOTAL_LIMIT)} in total; "
                             + f"the largest is {largest}")

    @classmethod
    def capture(cls, root: Path, editable: list[str], contract: Contract,
                exclude: tuple[str, ...] = ()) -> Candidate:
        """Read the skill files under `root`. Skip git-ignored files, VCS metadata, bytecode caches, `evals/`, and `exclude`.

        Keep declared wedge archives. Reject an ignored shared runtime named by the guide.
        Freeze binary files, non-UTF-8 files, oversized text, and tests other than declared surface files.
        """
        if root.is_symlink():
            raise ValueError("candidate must not contain symlinks")
        surface = contract.surface
        trees = [(root, "")] + [(path, f"{SIBLING_PREFIX}{name}/") for path, name in sibling_trees(root, surface.companions if surface else ())]
        files: dict[str, str] = {}
        frozen: dict[str, bytes] = {}
        for tree, prefix in trees:
            ignored = ignored_files(tree) - _built_archives(tree)
            for path in sorted(tree.rglob("*")):
                posix = path.relative_to(tree).as_posix()
                if posix in ignored or _metadata(posix) or posix.startswith("evals/"):
                    continue
                if path.is_symlink():
                    raise ValueError("candidate must not contain symlinks")
                if path.is_file():
                    if any(part.startswith(".") for part in posix.split("/")):
                        raise CodedError("hidden-file", f"{posix} is a hidden file; remove it")
                    if not is_skill_file(relative(posix)):
                        raise CodedError("reserved-name", f"{posix} is reserved for wedge sources, the new-target component, and the hypothesis and notes components; rename the file")
                    name = prefix + relative(posix)
                    if name in (LOCATION, *exclude):
                        continue
                    if path.stat().st_size > FROZEN_FILE_LIMIT:
                        raise CodedError("frozen-file-too-large", f"{name} is {_megabytes(path.stat().st_size)}; "
                                         + f"the limit is {_megabytes(FROZEN_FILE_LIMIT)} per file")
                    data = path.read_bytes()
                    freeze_test = is_test_file(posix) and not contract.surface_fixed(name)
                    if freeze_test or (text := as_text(data)) is None:
                        frozen[name] = data
                    else:
                        files[name] = text
            if SHARED_RUNTIME in ignored and NAMES_RUNTIME.search(files.get(prefix + "SKILL.md", "")):
                raise CodedError("runtime-ignored", f"Git ignores {tree / SHARED_RUNTIME}; track it in Git before running the skill")
        if "SKILL.md" not in files or not set(editable) <= files.keys():
            raise ValueError("candidate needs SKILL.md and existing editable components")
        return cls(files, tuple(editable), contract, frozen=frozen)

    @property
    def skill(self) -> str:
        return self.contract.skill

    @cached_property
    def frozen_digests(self) -> dict[str, str]:
        return {name: hashlib.sha256(data).hexdigest() for name, data in sorted(self.frozen.items())}

    @property
    def identity(self) -> str:
        if not self.frozen:
            return digest(self.files)
        return digest({"files": self.files, "frozen": self.frozen_digests})

    def changed(self, components: dict[str, str]) -> Candidate:
        if set(components) != set(self.editable):
            raise ValueError("proposal components differ from the frozen set")
        # The new-target component has its own named size check.
        if any(len(text) > TEXT_FILE_LIMIT for name, text in components.items() if name != NEW_CLI):
            raise ValueError("proposal exceeds component size limit")
        child = Candidate(self.files | components, self.editable, self.contract, self.frozen)
        child.__dict__["frozen_digests"] = self.frozen_digests
        return child

    def with_frozen(self, built: dict[str, bytes]) -> Candidate:
        """Return this candidate with `built` replacing the frozen bytes of the same names.

        The digests of the other frozen files carry over, so they are not hashed again.
        """
        child = replace(self, frozen=self.frozen | built)
        fresh = {name: hashlib.sha256(data).hexdigest() for name, data in built.items()}
        child.__dict__["frozen_digests"] = dict(sorted((self.frozen_digests | fresh).items()))
        return child

    def materialize(self, root: Path) -> None:
        for name, content in self.files.items():
            if not is_skill_file(name):
                continue
            path = root / relative(name)
            path.parent.mkdir(parents=True, exist_ok=True)
            _ = path.write_text(content, encoding="utf-8")
        for name, data in self.frozen.items():
            if name.startswith((WEDGE_PREFIX, SIBLING_PREFIX)):
                continue
            path = root / relative(name)
            path.parent.mkdir(parents=True, exist_ok=True)
            _ = path.write_bytes(data)
            if name.endswith(".pyz"):
                path.chmod(0o755)


def store_frozen(candidate: Candidate, directory: Path) -> dict[str, str]:
    """Write each frozen file of `candidate` to `directory`, named by its digest. Return the digest of each name."""
    directory.mkdir(exist_ok=True)
    for name, data in candidate.frozen.items():
        _ = write_bytes(directory / candidate.frozen_digests[name], data)
    return dict(candidate.frozen_digests)


def load_frozen(digests: Mapping[str, object], directory: Path) -> dict[str, bytes]:
    """Read the frozen files that `store_frozen` wrote. A missing or changed file is tampering."""
    frozen: dict[str, bytes] = {}
    for name, digest_text in digests.items():
        blob = directory / str(digest_text)
        if not isinstance(digest_text, str) or not re.fullmatch(r"[0-9a-f]{64}", digest_text) or not blob.is_file():
            raise CodedError("run-record-tampered", f"the frozen file {name} is missing from the run; create a new run")
        data = blob.read_bytes()
        if hashlib.sha256(data).hexdigest() != digest_text:
            raise CodedError("run-record-tampered", f"the frozen file {name} differs from the run record; create a new run")
        try:
            frozen[relative(name)] = data
        except ValueError:
            raise CodedError("run-record-tampered", f"the frozen file name {name} is not a skill path; create a new run") from None
    return frozen


def make_workspace(workspace: Path) -> Path:
    for directory in ("home", "tmp", ".agents/skills"):
        (workspace / directory).mkdir(parents=True, exist_ok=True)
    return workspace


def stage_task(workspace: Path, candidate: Candidate | None, case: Case | None) -> None:
    if candidate is not None:
        root = workspace / ".agents/skills" / candidate.skill
        candidate.materialize(root)
        _ = (root / "EXPERIMENT_MARKER").write_text(candidate.identity)
    if case is not None:
        for name, content in case.files.items():
            path = workspace / name
            path.parent.mkdir(parents=True, exist_ok=True)
            _ = path.write_text(content, encoding="utf-8") if isinstance(content, str) else path.write_bytes(base64.b64decode(content["base64"]))


# A need control stages no candidate. Only the post-task snapshot reads this trial's reference.
control_archives: ContextVar[tuple[tuple[str, bytes], ...]] = ContextVar("control_archives", default=())


class OutputFiles(dict[str, str]):
    """The judge sees text only. Graders also get verified archives and notice of omitted ones."""

    def __init__(self) -> None:
        super().__init__()
        self.archives: dict[str, bytes] = {}
        self.omitted_pyz: bool = False


def write_outputs(root: Path, files: dict[str, str]) -> None:
    """Recreate the task output without supplying missing dependencies."""
    data = {name: text.encode("utf-8") for name, text in files.items()}
    if isinstance(files, OutputFiles):
        data.update(files.archives)
    for name, content in data.items():
        path = root / relative(name)
        path.parent.mkdir(parents=True, exist_ok=True)
        _ = path.write_bytes(content)
