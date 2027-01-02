"""Create a helper without executing its source, or explicitly run a reviewed helper."""
from __future__ import annotations

import ast
import hashlib
import io
import keyword
import re
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from types import CodeType, ModuleType
from typing import cast
from zipimport import zipimporter

from fromargs import App, CliError, contract_error
from fromargs._argv import GLOBAL_FLAGS

_HEADER = '''# /// script
# requires-python = ">=3.11"
# dependencies = ["fromargs>=0.2,<0.3"]
# ///
'''
_STARTER = '''from collections import Counter
from pathlib import Path


def counts(path: Path, *, minimum: int = 1) -> list[dict[str, str | int]]:
    """Count nonempty lines. Sort by count, then by value."""
    if minimum < 1:
        raise fromargs.CliError("--minimum must be at least 1")
    try:
        with path.open(encoding="utf-8-sig") as stream:
            totals = Counter(value for line in stream if (value := line.strip()))
    except (OSError, UnicodeError) as exc:
        raise fromargs.contract_error(exc, context=f"cannot read {path}") from exc
    return [
        {"value": value, "count": count}
        for value, count in sorted(totals.items(), key=lambda item: (-item[1], item[0]))
        if count >= minimum
    ]
'''
_ENTRY = '''

def main() -> int:
    return app.run()


if __name__ == "__main__":
    raise SystemExit(main())
'''
_MAX_BYTES = 256 * 1024
_DEFAULT_OUT = Path("helper.py")
# Use import names, not distribution names. The CLI and the archive must agree
# even for modules loaded only when the generated helper renders help.
_RUNTIME_MODULES = frozenset({
    "attr", "attrs", "cyclopts", "docstring_parser", "fromargs", "markdown_it",
    "mdurl", "pygments", "rich", "rich_rst",
})
_RESERVED = frozenset({"app", "fromargs", "main", "__name__", "SystemExit"})
# PEP 723 opens a block with `# /// TYPE` and closes it with `# ///`, each on its own line.
_METADATA = re.compile(r"^# ///( [a-zA-Z0-9-]+)?\r?$", re.MULTILINE)


def _bound(statement: ast.Import | ast.ImportFrom) -> tuple[set[str], bool]:
    """Return other bound names and whether the import binds the fromargs package."""
    if isinstance(statement, ast.ImportFrom):
        return {alias.asname or alias.name for alias in statement.names}, False
    names: set[str] = set()
    binds_fromargs = False
    for alias in statement.names:
        name = alias.asname or alias.name.split(".")[0]
        # A dotted import without an alias binds the top-level package.
        if name == "fromargs" and (not alias.asname or alias.name == "fromargs"):
            binds_fromargs = True
        else:
            names.add(name)
    return names, binds_fromargs


def _handler(path: Path) -> str:
    if path.suffix != ".py" or not path.is_file():
        raise ValueError("--handler must name a regular Python file")
    with path.open("rb") as stream:
        data = stream.read(_MAX_BYTES + 1)
    if len(data) > _MAX_BYTES:
        raise ValueError("--handler exceeds 256 KiB")
    return data.decode("utf-8-sig")


def _render(source: str, name: str, limit: int | None) -> str:
    """Keep import order and comments. Validate the shape, not the behavior."""
    if _METADATA.search(source):
        raise ValueError("remove inline script metadata from --handler")
    body = ast.parse(source).body
    if not body or not isinstance(fn := body[-1], ast.FunctionDef) or fn.decorator_list:
        raise ValueError("expected imports followed by one undecorated def")
    imports: set[str] = set()
    bound = {fn.name}
    has_fromargs = False
    for statement in body[:-1]:
        if isinstance(statement, ast.Import):
            imports.update(alias.name.split(".")[0] for alias in statement.names)
        elif isinstance(statement, ast.ImportFrom) and not statement.level and statement.module:
            imports.add(statement.module.split(".")[0])
        else:
            raise ValueError("only imports may precede the handler")
        names, binds_fromargs = _bound(statement)
        bound |= names
        has_fromargs |= binds_fromargs
    if bound & _RESERVED:
        raise ValueError("the generated command reserves app, fromargs, main, __name__ and SystemExit")
    if unknown := imports - sys.stdlib_module_names - {"fromargs"}:
        raise ValueError(f"only standard library and fromargs imports are supported: {sorted(unknown)}")
    args = fn.args
    params = [*args.posonlyargs, *args.args, *args.kwonlyargs]
    if args.kwarg or args.vararg or fn.returns is None or any(p.annotation is None for p in params):
        raise ValueError("annotate each parameter and the return type; use no *args or **kwargs")
    if any(p.arg in {"json", "full"} for p in params):
        raise ValueError("fromargs reserves --json and --full")
    # Split only where the tokenizer ends a line, so ast line numbers index this list.
    lines = io.StringIO(source, newline="").readlines()
    prefix = "".join(lines[:fn.lineno - 1]).rstrip()
    handler = "".join(lines[fn.lineno - 1:]).rstrip()
    if not has_fromargs:
        prefix += "\nimport fromargs"
    decorator = "@app.default" if limit is None else f"@app.default(limit={limit})"
    return _HEADER + prefix.lstrip() + f'\n\napp = fromargs.App("{name}")\n\n\n{decorator}\n' + handler + "\n" + _ENTRY


def init(out: Path = _DEFAULT_OUT, *, handler: Path | None = None, limit: int | None = None) -> dict[str, object]:
    """Write a new runnable Python CLI. Never overwrite a file or execute its source.

    Parameters
    ----------
    out
        New snake_case.py file in an existing directory.
    handler
        UTF-8 file with imports and one typed function. Default: a line counter.
    limit
        Preview the first N results of a list. Omit for complete output.
    """
    stem = out.stem
    if (not re.fullmatch(r"[a-z][a-z0-9_]*\.py", out.name) or keyword.iskeyword(stem)
            or stem in sys.stdlib_module_names or stem in _RUNTIME_MODULES):
        raise CliError("use a snake_case.py filename that does not shadow a library or Python keyword")
    if limit is not None and limit < 1:
        raise CliError("--limit must be at least 1")
    name = stem.replace("_", "-")
    try:
        source = _STARTER if handler is None else _handler(handler)
        module = _render(source, name, limit)
        _ = compile(module, str(out), "exec", dont_inherit=True)
        with out.open("x", encoding="utf-8", newline="\n") as stream:
            _ = stream.write(module)
    except FileExistsError as exc:
        raise CliError(f"{out} already exists; choose a new output path") from exc
    except (OSError, ValueError, SyntaxError, RecursionError) as exc:
        raise contract_error(exc, context="cannot create command") from exc
    archive = _archive()
    launcher = [sys.executable, "-I", str(archive), "run"] if archive else [sys.executable, "-P"]
    script = out.absolute() if str(out).startswith("-") else out
    return {"source": str(out), "entry": f"{stem}:main", "name": name,
            "try": [*launcher, str(script), "--help"]}


def _archive() -> Path | None:
    loader = cast(object, __spec__.loader) if __spec__ else None
    return Path(loader.archive) if isinstance(loader, zipimporter) else None


def _publish_runtime(out: Path, data: bytes) -> None:
    if not out.is_symlink() and not out.exists():
        # A hard link publishes complete bytes without replacing a concurrent install.
        with TemporaryDirectory(dir=out.parent) as staging:
            staged = Path(staging) / out.name
            _ = staged.write_bytes(data)
            try:
                out.hardlink_to(staged)
                return
            except FileExistsError:
                pass  # Check the winner just like an existing install.
    if out.is_symlink() or not out.is_file() or out.stat().st_size != len(data) or out.read_bytes() != data:
        raise CliError(f"{out} is not the same runtime; review it before replacing it")


def runtime(directory: Path) -> dict[str, str]:
    """Install this archive into an existing scripts directory. Never replace another runtime."""
    archive = _archive()
    if archive is None:
        raise CliError("use the bundled fromargs.pyz to install a portable runtime")
    out = directory / "fromargs.pyz"
    try:
        data = archive.read_bytes()
        _publish_runtime(out, data)
    except OSError as exc:
        raise contract_error(exc, context="cannot install runtime") from exc
    return {"runtime": str(out), "sha256": hashlib.sha256(data).hexdigest()}


def _split_run(tokens: list[str]) -> tuple[list[str], list[str]]:
    """Recognize wrapper flags only up to the script. The helper owns the rest."""
    seen_run = False
    for index, token in enumerate(tokens):
        if token in GLOBAL_FLAGS:
            continue
        if seen_run:
            end = index + (2 if token == "--" else 1)
            return ["run", *tokens[index:end]], tokens[end:]
        if token != "run":
            break
        seen_run = True
    return tokens, []


def main(argv: list[str] | None = None) -> int:
    tokens, helper_args = _split_run(sys.argv[1:] if argv is None else argv)
    app = App("fromargs", help="Create or run a Python command with typed inputs and JSON output.")
    _ = app.command(init)
    _ = app.command(runtime)
    selected: list[CodeType] = []

    @app.command
    def run(script: Path, /) -> None:
        """Run a trusted .py helper with this runtime. Pass all remaining arguments to it."""
        try:
            if tokens[:1] != ["run"] or script.suffix != ".py" or not script.is_file():
                raise CliError("use run followed by an existing .py file")
            # Read once, without collapsing ".." across a symlink as runpy.run_path does.
            with io.open_code(str(script.absolute())) as source:
                selected.append(compile(source.read(), str(script), "exec", dont_inherit=True))
        except (OSError, SyntaxError, RecursionError, MemoryError) as exc:  # Deep nesting overflows the parser.
            raise contract_error(exc, context=f"cannot load {script}") from exc

    # Only the helper parses its flags and reports its exit status.
    status = app.run(tokens)
    if status or not selected:
        return status
    code = selected[0]
    module = ModuleType("__main__")
    module.__file__ = code.co_filename
    original_argv, original_main = sys.argv, sys.modules["__main__"]
    try:
        sys.argv = [code.co_filename, *helper_args]
        sys.modules["__main__"] = module
        exec(code, vars(module))
    finally:
        # A launched process keeps the helper's state: its threads and exit hooks can outlive this call.
        if argv is not None:
            sys.argv, sys.modules["__main__"] = original_argv, original_main
    return 0
