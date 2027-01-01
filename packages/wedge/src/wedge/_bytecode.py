"""Select and compile the bytecode shipped beside the source closure."""

from __future__ import annotations

import ast
from concurrent.futures import ThreadPoolExecutor
import importlib.machinery
import importlib.util
from importlib.resources import files
import json
import modulefinder
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from threading import Lock
from typing import TYPE_CHECKING, IO, NamedTuple, cast, final

if TYPE_CHECKING:
    from wedge._config import WedgeConfig


class _SourceFinder(modulefinder.ModuleFinder):
    """Follow imports through the modules of the site directory only."""

    def __init__(self, site_dir: Path, path: list[str]) -> None:
        super().__init__(path=path)
        self._site_dir: Path = site_dir

    def find_module(  # pyright: ignore[reportImplicitOverride]
        self, name: str, path: str | None, parent: modulefinder.Module | None = None
    ) -> tuple[IO[bytes] | None, str | None, tuple[str, str, int]]:
        try:
            return super().find_module(name, path, parent)
        except AttributeError:
            spec = importlib.machinery.PathFinder.find_spec(name, cast(list[str], path or self.path))
            if spec is not None and spec.loader is None:
                raise ImportError(f"namespace package {name!r} has no source loader") from None
            raise

    def load_module(  # pyright: ignore[reportImplicitOverride]
        self, fqname: str, fp: IO[str], pathname: str, file_info: tuple[str, str, str]
    ) -> modulefinder.Module:
        # The archive does not ship a module from outside the site directory. Record its name, but do not read it:
        # its imports must not select bytecode, and a compile of the standard library is most of the selection time.
        # A package directory goes to the base class, which sets the search path and then loads `__init__` here.
        if pathname and not Path(pathname).is_relative_to(self._site_dir) and not os.path.isdir(pathname):
            return self.add_module(fqname)
        return super().load_module(fqname, fp, pathname, file_info)


def _site_modules(site_dir: Path, entry: str) -> set[Path]:
    finder = _SourceFinder(site_dir, [str(site_dir), *(path for path in sys.path if Path(path).is_dir())])
    pending = {entry.split(":", 1)[0]}
    entry_file = site_dir / (next(iter(pending)).replace(".", "/") + ".py")
    if entry_file.is_file():
        try:
            _ = ast.parse(entry_file.read_bytes(), filename=str(entry_file))
        except SyntaxError as error:
            raise ValueError(f"invalid source while selecting bytecode: {error}") from error
    scanned: set[Path] = set()
    while pending:
        module = pending.pop()
        try:
            _ = finder.import_hook(module)
        except ImportError:
            continue
        except SyntaxError as error:
            raise ValueError(f"invalid source while selecting bytecode: {error}") from error
        for found in finder.modules.values():
            filename = cast(str | None, getattr(found, "__file__", None))
            if filename is None:
                continue
            path = Path(filename)
            if path.suffix != ".py" or not path.is_relative_to(site_dir) or path in scanned:
                continue
            scanned.add(path)
            source = path.read_bytes()
            # Only a file with this text can hold a literal call. A non-ASCII file can spell the name in another way.
            # So can a declared encoding such as UTF-7; the declaration is in one of the first two lines.
            declared = any(b"coding" in line for line in source.split(b"\n", 2)[:2])
            if b"import_module" not in source and source.isascii() and not declared:
                continue
            try:
                tree = ast.parse(source, filename=str(path))
            except SyntaxError as error:
                raise ValueError(f"invalid source while selecting bytecode: {error}") from error
            for node in ast.walk(tree):
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and isinstance(node.func.value, ast.Name)
                    and node.func.value.id == "importlib"
                    and node.func.attr == "import_module"
                ):
                    argument = node.args[0] if node.args else next(
                        (keyword.value for keyword in node.keywords if keyword.arg == "name"), None
                    )
                    if not isinstance(argument, ast.Constant) or not isinstance(argument.value, str):
                        continue
                    name = argument.value
                    if name.startswith("."):
                        package = node.args[1] if len(node.args) > 1 else next(
                            (keyword.value for keyword in node.keywords if keyword.arg == "package"), None
                        )
                        if not isinstance(package, ast.Constant) or not isinstance(package.value, str):
                            continue
                        try:
                            name = importlib.util.resolve_name(name, package.value)
                        except ImportError:
                            continue
                    pending.add(name)
    return scanned


def _managed_python(pin: str) -> tuple[Path, str]:
    minor = ".".join(pin.split(".")[:2])
    uv = shutil.which("uv")
    if uv is None:
        if "UV_PYTHON_INSTALL_DIR" in os.environ:
            root = Path(os.environ["UV_PYTHON_INSTALL_DIR"])
        else:
            root = Path(sys.executable).resolve().parents[2]
            if root.name != "python" or root.parent.name != "uv":
                raise ValueError(f"uv is required to resolve managed CPython {pin}")
        matches = sorted(root.glob(f"cpython-{pin}-*/bin/python{minor}"))
        if len(matches) != 1:
            raise ValueError(f"expected one installed managed CPython {pin} in {root}")
        python = str(matches[0])
    else:
        root = Path(subprocess.run([uv, "python", "dir"], check=True, capture_output=True, text=True).stdout.strip())
        matches = sorted(root.glob(f"cpython-{pin}-*/bin/python{minor}"))
        if len(matches) == 1:
            python = str(matches[0])
        else:
            # `--system` stops uv from returning an active virtual environment built on a host interpreter.
            request = [uv, "python", "find", "--no-project", "--system", "--managed-python", "--no-python-downloads", pin]
            found = subprocess.run(request, capture_output=True, text=True)
            if found.returncode != 0:
                _ = subprocess.run([uv, "python", "install", pin], check=True, capture_output=True, text=True)
                found = subprocess.run(request, check=True, capture_output=True, text=True)
            python = found.stdout.strip()
    return root, python


class Interpreter(NamedTuple):
    path: str
    cache_tag: str


def _probe_python(pin: str, python: str) -> Interpreter:
    probe = "import sys; print('.'.join(map(str, sys.version_info[:3])), sys.implementation.cache_tag, sep='\\n')"
    actual, _, tag = subprocess.run(
        [python, "-I", "-c", probe], check=True, capture_output=True, text=True,
    ).stdout.strip().partition("\n")
    if actual != pin:
        raise ValueError(f"expected managed CPython {pin}, found {actual}")
    if not re.fullmatch(r"cpython-[a-z0-9]+", tag):
        raise ValueError(f"managed CPython {pin} returned an invalid cache tag: {tag!r}")
    return Interpreter(python, tag)


_InterpreterIdentity = tuple[Path, Path, tuple[int, int], tuple[int, int, int, int, int]]


def _interpreter_identity(root: Path, python: str) -> _InterpreterIdentity:
    managed_root = root.resolve()
    root_info = managed_root.stat()
    executable = Path(python).resolve()
    info = executable.stat()
    return (
        managed_root, executable, (root_info.st_dev, root_info.st_ino),
        (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns),
    )


def _unchanged(root: Path, identity: _InterpreterIdentity, interpreter: Interpreter) -> bool:
    try:
        return _interpreter_identity(root, interpreter.path) == identity
    except OSError:  # The interpreter or its root is gone.
        return False


@final
class ManagedInterpreters:
    """Reuse a successful lookup within one build or batch, not across builds.

    A cached pin resolves again only when its root or its executable changes on disk.
    """

    def __init__(self) -> None:
        self._lock = Lock()
        self._pins: dict[str, tuple[Path, _InterpreterIdentity, Interpreter]] = {}

    def get(self, pin: str) -> Interpreter:
        with self._lock:
            cached = self._pins.get(pin)
            if cached is not None and _unchanged(*cached):
                return cached[2]
            _ = self._pins.pop(pin, None)
            root, python = _managed_python(pin)
            identity = _interpreter_identity(root, python)
            interpreter = _probe_python(pin, python)
            if _interpreter_identity(root, python) != identity:
                raise ValueError(f"managed CPython {pin} changed while reading its metadata")
            self._pins[pin] = (root, identity, interpreter)
            return interpreter


def _copy_selected(site_dir: Path, tree: Path, selected: set[Path], first_party: frozenset[str]) -> None:
    for top in sorted(first_party):
        source = site_dir / top
        target = tree / top
        if source.is_dir():
            _ = shutil.copytree(source, target)
        else:
            _ = shutil.copy2(source, target)
    for source in sorted(selected):
        relative = source.relative_to(site_dir)
        if relative.parts[0] in first_party:
            continue
        target = tree / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        _ = shutil.copy2(source, target)
    package_roots = {path.relative_to(site_dir).parts[0] for path in selected} - first_party
    for root in sorted(package_roots):
        package = site_dir / root
        if not package.is_dir():
            continue
        for source in sorted(package.rglob("*")):
            if source.is_file() and source.suffix not in {".py", ".pyc"}:
                target = tree / source.relative_to(site_dir)
                target.parent.mkdir(parents=True, exist_ok=True)
                _ = shutil.copy2(source, target)


def _compile_tree(site_dir: Path, tree: Path, selected: set[Path], first_party: frozenset[str], python: str) -> None:
    _copy_selected(site_dir, tree, selected, first_party)
    for directory in tree.rglob("*"):
        if directory.is_dir():
            directory.chmod(directory.stat().st_mode | 0o200)
    _ = subprocess.run(
        [python, "-I", "-m", "compileall", "-q", "-b", "--invalidation-mode", "unchecked-hash",
         "-s", str(tree), "-p", "site-packages", str(tree)],
        check=True, capture_output=True, text=True,
    )
    for source in sorted(tree.rglob("*.py")):
        if source.relative_to(tree).parts[0] not in first_party:
            source.unlink()


def build_bytecode_trees(
    site_dir: Path, scratch: Path, entry: str, config: WedgeConfig, first_party: frozenset[str],
    interpreters: ManagedInterpreters | None = None,
) -> dict[str, Path]:
    """Compile isolated trees; never write through links into the cached layer.

    Each tree has its own directory and interpreter, so the trees compile at the same time. `unchecked-hash`
    bytecode does not depend on the build order.
    """
    if not config.bytecode:
        return {}
    from wedge._config import BYTECODE_PYTHONS

    pins = dict(BYTECODE_PYTHONS)
    analyzer_pin = next(iter(pins.values()))
    interpreters = interpreters if interpreters is not None else ManagedInterpreters()
    analyzer = interpreters.get(analyzer_pin)
    result = subprocess.run(
        [analyzer.path, "-I", "-S", "-c", files("wedge").joinpath("_bytecode.py").read_text(), str(site_dir), entry],
        capture_output=True, text=True,
    )
    if result.returncode:
        raise ValueError(f"managed CPython selector {analyzer.path} failed: {result.stderr.strip()}")
    selected = {Path(name) for name in cast(list[str], json.loads(result.stdout))}
    trees: dict[str, Path] = {}
    pythons: list[str] = []
    for minor in config.bytecode:
        interpreter = analyzer if pins[minor] == analyzer_pin else interpreters.get(pins[minor])
        tree = scratch / interpreter.cache_tag
        tree.mkdir()
        trees[interpreter.cache_tag] = tree
        pythons.append(interpreter.path)
    with ThreadPoolExecutor(max_workers=min(len(pythons), os.cpu_count() or 1)) as pool:
        jobs = [pool.submit(_compile_tree, site_dir, tree, selected, first_party, python)
                for tree, python in zip(trees.values(), pythons)]
        for job in jobs:
            _ = job.result()
    return trees


if __name__ == "__main__":
    print(json.dumps(sorted(str(path) for path in _site_modules(Path(sys.argv[1]), sys.argv[2]))))
