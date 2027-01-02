"""Run the author's generated helper, not just a template snapshot."""
from __future__ import annotations

import json
import re
import subprocess
import sys
import sysconfig
import venv
from importlib.metadata import packages_distributions, requires, version
from pathlib import Path
from typing import cast
from zipfile import ZipFile
from zipimport import zipimporter

import pytest
from packaging.requirements import Requirement
from packaging.specifiers import SpecifierSet
from packaging.utils import canonicalize_name
from packaging.version import Version

from fromargs._cli import _HEADER, _RUNTIME_MODULES, main  # pyright: ignore[reportPrivateUsage]


def _runtime_closure() -> set[str]:
    """Import names of fromargs and every runtime dependency this interpreter installs."""
    # An editable workspace install does not report its own top-level module.
    modules: dict[str, set[str]] = {"fromargs": {"fromargs"}}
    for module, dists in packages_distributions().items():
        for dist in dists:
            modules.setdefault(canonicalize_name(dist), set()).add(module)
    seen: set[str] = set()
    pending = ["fromargs"]
    while pending:
        if (dist := canonicalize_name(pending.pop())) in seen:
            continue
        seen.add(dist)
        for line in requires(dist) or []:
            req = Requirement(line)
            if req.marker is None or req.marker.evaluate({"extra": ""}):
                pending.append(req.name)
    return {module for dist in seen for module in modules.get(dist, set()) if module.isidentifier()}


def _run(script: Path, *argv: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, "-I", str(script), *argv], cwd=script.parent.parent,
                          capture_output=True, text=True, timeout=15)


def test_init_is_ready_to_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.chdir(tmp_path)
    assert main(["init"]) == 0
    report = capsys.readouterr()
    assert json.loads(report.out) == {"source": "helper.py", "entry": "helper:main", "name": "helper",
                                      "try": [sys.executable, "-P", "helper.py", "--help"]}
    assert not report.err
    path = tmp_path / "helper.py"
    original = path.read_bytes()
    rows = tmp_path / "rows.txt"
    _ = rows.write_text("b\na\nb\n\nc\n")
    for _ in range(2):
        run = _run(path, str(rows))
        assert run.returncode == 0 and not run.stderr
        assert json.loads(run.stdout) == [{"value": "b", "count": 2}, {"value": "a", "count": 1}, {"value": "c", "count": 1}]
    assert json.loads(_run(path, str(rows), "--minimum", "2").stdout) == [{"value": "b", "count": 2}]
    for args, status in [([str(rows), "--minimum", "0"], 2), ([str(tmp_path / "missing")], 3)]:
        result = _run(path, *args)
        assert result.returncode == status and not result.stdout
        assert json.loads(result.stderr)["exit_code"] == status
    assert main(["init"]) == 2 and path.read_bytes() == original
    assert "exist" in capsys.readouterr().err


def test_init_try_handles_a_directory_starting_with_a_dash(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.chdir(tmp_path)
    Path("-docs").mkdir()
    assert main(["init", "./-docs/helper.py"]) == 0
    argv = cast(list[str], json.loads(capsys.readouterr().out)["try"])
    run = subprocess.run(argv, check=False, capture_output=True, text=True, timeout=15)
    assert run.returncode == 0, run.stderr
    assert "minimum" in run.stdout


def test_init_try_uses_the_user_site_not_the_script_directory(tmp_path: Path) -> None:
    # A venv with system packages enabled also honors a private PYTHONUSERBASE.
    venv.EnvBuilder(system_site_packages=True).create(tmp_path / "venv")
    python = tmp_path / "venv" / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    env = {"PYTHONUSERBASE": str(tmp_path / "user")}
    site = Path(subprocess.check_output([python, "-m", "site", "--user-site"], env=env, text=True, timeout=15).strip())
    site.mkdir(parents=True)
    source = Path(__file__).resolve().parents[1] / "src"
    _ = (site / "fromargs.pth").write_text(f"{source}\n{sysconfig.get_path('purelib')}\n")
    cli = tmp_path / "fromargs"
    _ = cli.write_text("from fromargs._cli import main\nraise SystemExit(main())\n")
    report = subprocess.check_output([python, cli, "init"], cwd=tmp_path, env=env, text=True, timeout=15)
    _ = (tmp_path / "fromargs.py").write_text("raise AssertionError('imported from the script directory')")
    argv = cast(list[str], json.loads(report)["try"])
    run = subprocess.run(argv, cwd=tmp_path, env=env, capture_output=True, text=True, timeout=15)
    assert run.returncode == 0, run.stderr
    assert "minimum" in run.stdout


def test_run_preserves_helper_argv_and_restores_the_callers(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    script = tmp_path / "show.py"
    original = sys.argv
    _ = script.write_text("import json, sys\nprint(json.dumps(sys.argv))\n")
    args = ["--full", "--", "--json", "two words"]
    for prefix in (["run"], ["--json", "run"], ["run", "--full", "--json"]):
        assert main([*prefix, str(script), *args]) == 0
        assert json.loads(capsys.readouterr().out) == [str(script), *args]
        assert sys.argv is original
    _ = script.write_text("raise SystemExit(3)")
    with pytest.raises(SystemExit) as failure:
        _ = main(["run", str(script)])
    assert failure.value.code == 3 and sys.argv is original
    for argv in [["run", str(tmp_path)], ["run", str(tmp_path / "missing.py")], ["runtime", str(tmp_path)]]:
        assert main(argv) == 2
        assert json.loads(capsys.readouterr().err)["exit_code"] == 2


def test_run_marker_only_ends_wrapper_options(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.chdir(tmp_path)
    script = Path("-docs/echoargs.py")
    script.parent.mkdir()
    _ = script.write_text("import json, sys\nprint(json.dumps(sys.argv))\n")
    args = ["--full", "--", "--json", "--help", "two words"]
    assert main(["--json", "run", "--full", "--", str(script), *args]) == 0
    assert json.loads(capsys.readouterr().out) == [str(script), *args]
    assert main(["run", "--"]) == 2
    assert json.loads(capsys.readouterr().err)["exit_code"] == 2
    assert main(["run", "--help", "--", str(script)]) == 0
    assert "Usage" in capsys.readouterr().out


def test_run_does_not_report_the_helpers_own_file_error(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    script = tmp_path / "fails.py"
    _ = script.write_text("import sys\nprint('helper', file=sys.stderr)\nraise PermissionError('helper failed')\n")
    original = sys.argv, sys.modules["__main__"]
    with pytest.raises(PermissionError, match="helper failed"):
        _ = main(["run", str(script)])
    assert capsys.readouterr().err == "helper\n"
    assert sys.argv is original[0] and sys.modules["__main__"] is original[1]


def test_run_reports_source_that_python_cannot_compile(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    script = tmp_path / "deep.py"
    _ = script.write_text("-" * 100_000 + "1\n")
    assert main(["run", str(script)]) == 3
    assert json.loads(capsys.readouterr().err)["exit_code"] == 3


def test_a_helper_thread_keeps_its_main_module_after_the_last_line(tmp_path: Path) -> None:
    script = tmp_path / "late.py"
    _ = script.write_text("import sys, threading, time\nVALUE = 'helper'\n"
                          + "def late():\n    time.sleep(0.3)\n    print(sys.modules['__main__'].VALUE, sys.argv[1])\n"
                          + "threading.Thread(target=late).start()\n")
    launch = "from fromargs._cli import main; raise SystemExit(main())"
    done = subprocess.run([sys.executable, "-c", launch, "run", str(script), "arg"], capture_output=True, text=True, timeout=15)
    assert (done.returncode, done.stdout, done.stderr) == (0, "helper arg\n", "")


def test_runtime_only_reuses_an_identical_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                             capsys: pytest.CaptureFixture[str]) -> None:
    archive = tmp_path / "fromargs.pyz"
    with ZipFile(archive, "w") as bundle:
        bundle.writestr("__main__.py", "raise SystemExit(1)")
    spec = zipimporter(str(archive)).find_spec("__main__")
    monkeypatch.setattr(sys.modules[main.__module__], "__spec__", spec)
    scripts = tmp_path / "scripts"
    argv = ["runtime", str(scripts)]
    assert main(argv) != 0 and not scripts.exists()
    assert "cannot install runtime" in capsys.readouterr().err
    scripts.mkdir()
    out = scripts / archive.name
    for _ in range(2):
        assert main(argv) == 0
        assert json.loads(capsys.readouterr().out)["runtime"] == str(out)
        assert out.read_bytes() == archive.read_bytes()
    out.unlink()
    link = Path.hardlink_to

    def competing_install(path: Path, target: Path) -> None:
        _ = path.write_bytes(archive.read_bytes())
        link(path, target)

    with monkeypatch.context() as race:
        race.setattr(Path, "hardlink_to", competing_install)
        assert main(argv) == 0
        assert out.read_bytes() == archive.read_bytes()
    _ = out.write_bytes(b"x" * archive.stat().st_size)
    assert main(argv) == 2 and out.read_bytes() == b"x" * archive.stat().st_size
    assert "not the same runtime" in capsys.readouterr().err
    out.unlink()
    out.symlink_to(archive)
    assert main(argv) == 2 and out.is_symlink()
    assert "not the same runtime" in capsys.readouterr().err


def test_custom_handler_is_not_imported(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    handler, out, marker = (tmp_path / name for name in ("input.py", "selected_rows.py", "ran"))
    _ = handler.write_text(f'''from __future__ import annotations
import fromargs
from pathlib import Path

def selected(key: str, *, marker: Path = Path({str(marker)!r}).touch()) -> list[str]:
    """Keep the explicitly requested key."""
    return [key, key]
''')
    assert main(["init", str(out), "--handler", str(handler), "--limit", "1"]) == 0
    assert json.loads(capsys.readouterr().out)["entry"] == "selected_rows:main"
    assert not marker.exists()
    preview = _run(out, "shipping")
    assert preview.returncode == 0 and json.loads(preview.stdout) == ["shipping"]
    assert "showing 1 of 2" in preview.stderr and marker.is_file()
    full = _run(out, "shipping", "--full")
    assert full.returncode == 0 and json.loads(full.stdout) == ["shipping", "shipping"] and not full.stderr


@pytest.mark.parametrize(("bad", "reason"), [
    ("def broken(", "never closed"), ("async def f() -> int: return 1", "one undecorated def"),
    ("@decorator\ndef f() -> int: return 1", "one undecorated def"),
    ("print('unexpected')\ndef f() -> int: return 1", "only imports"),
    ("def f() -> int: return 1\ndef g() -> int: return 2", "only imports"),
    ("from . import sibling\ndef f() -> int: return 1", "only imports"),
    ("# /// script\ndef f() -> int: return 1", "inline script metadata"),
    ("# notes\n# ///\nimport json\ndef f() -> int: return 1", "inline script metadata"),
    ("import fromargs._cli as fromargs\ndef f() -> int: return 1", "reserves app"),
    ("from absent_dependency import box\ndef f() -> int: return box()", "standard library"),
    ("import absent_dependency\ndef f() -> int: return 1", "standard library"),
])
def test_bad_handler_shape_never_creates_a_file(tmp_path: Path, bad: str, reason: str,
                                                 capsys: pytest.CaptureFixture[str]) -> None:
    _assert_rejected(tmp_path, bad, reason, capsys)


@pytest.mark.parametrize(("bad", "reason"), [
    ("def f(x) -> int: return 1", "annotate"), ("def f(x: int): return x", "annotate"),
    ("def f(*rows: int) -> int: return 1", "annotate"), ("def f(**rows: int) -> int: return 1", "annotate"),
    ("def f(*, full: bool) -> bool: return full", "reserves --json"),
    ("def f(json: str) -> str: return json", "reserves --json"),
    ("def main() -> int: return 1", "reserves app"), ("def app() -> int: return 1", "reserves app"),
    ("def fromargs() -> int: return 1", "reserves app"),
    ("from os import getcwd as app\ndef f() -> str: return app()", "reserves app"),
    ("from unittest import main\ndef f() -> int: return 1", "reserves app"),
    ("import json as fromargs\ndef f() -> int: return 1", "reserves app"),
])
def test_bad_handler_signature_never_creates_a_file(tmp_path: Path, bad: str, reason: str,
                                                     capsys: pytest.CaptureFixture[str]) -> None:
    _assert_rejected(tmp_path, bad, reason, capsys)


@pytest.mark.parametrize("name", ["__name__", "SystemExit"])
@pytest.mark.parametrize("handler", [
    "def {name}() -> int: return 1",
    "import json as {name}\ndef f() -> int: return 1",
])
def test_entry_point_name_collisions_never_create_a_file(
    tmp_path: Path, name: str, handler: str, capsys: pytest.CaptureFixture[str],
) -> None:
    _assert_rejected(tmp_path, handler.format(name=name), name, capsys)


def _assert_rejected(tmp_path: Path, bad: str, reason: str, capsys: pytest.CaptureFixture[str]) -> None:
    handler, out = tmp_path / "src.py", tmp_path / "tool.py"
    _ = handler.write_text(bad)
    assert main(["init", "--handler", str(handler), "--out", str(out)]) == 3
    report = capsys.readouterr()
    assert json.loads(report.err)["exit_code"] == 3 and not report.out and not out.exists()
    assert reason in report.err, report.err


_ECHO = b"def echo(value: str) -> str:\n    return value\n"
# Pad a trailing comment so the whole file is exactly the 256 KiB limit.
_AT_LIMIT = _ECHO + b"#" + b"x" * (256 * 1024 - len(_ECHO) - 2) + b"\n"


@pytest.mark.parametrize("source", [
    b"import json\n# section\x0c\nimport os\n" + _ECHO,
    "import json\n# page \u2028 break\nimport os\n".encode() + _ECHO,
    _ECHO + b"# /// trailing note\n",
    b"\xef\xbb\xbfimport fromargs\n" + _ECHO,
    _AT_LIMIT,
], ids=["form-feed", "line-separator", "comment-like-metadata", "bom", "exact-size-limit"])
def test_valid_handler_variants_run(tmp_path: Path, source: bytes, capsys: pytest.CaptureFixture[str]) -> None:
    handler, out = tmp_path / "src.py", tmp_path / "echo_value.py"
    _ = handler.write_bytes(source)
    assert main(["init", str(out), "--handler", str(handler)]) == 0, capsys.readouterr().err
    run = _run(out, "brie")
    assert run.returncode == 0 and json.loads(run.stdout) == "brie", run.stderr


@pytest.mark.parametrize(("prefix", "needs_import"), [
    ("from __future__ import annotations\n# page\u2028import fromargs\n", True),
    ("import fromargs as fa\n", True),
    ("from fromargs import App\n", True),
    ("import fromargs as fromargs\n", False),
    ("import json, fromargs\n", False),
    ("import fromargs._cli\n", False),
], ids=["fake-import", "other-alias", "from-import", "package-alias", "combined", "submodule"])
def test_generated_command_binds_fromargs(
    tmp_path: Path, prefix: str, needs_import: bool, capsys: pytest.CaptureFixture[str],
) -> None:
    handler, out = tmp_path / "src.py", tmp_path / "echo_value.py"
    _ = handler.write_bytes(prefix.encode() + _ECHO)
    assert main(["init", str(out), "--handler", str(handler)]) == 0, capsys.readouterr().err
    run = subprocess.run([sys.executable, str(out), "Ana"], cwd=tmp_path,
                         capture_output=True, text=True, timeout=15)
    assert run.returncode == 0 and json.loads(run.stdout) == "Ana", run.stderr
    generated = out.read_text(encoding="utf-8")
    assert prefix in generated
    assert ("\nimport fromargs\n" in generated) == needs_import


@pytest.mark.parametrize(("data", "error"), [
    (_AT_LIMIT + b"\n", "--handler exceeds 256 KiB"),
    (b"\xff", "'utf-8' codec can't decode byte 0xff in position 0: invalid start byte"),
], ids=["oversize", "encoding"])
def test_invalid_source_bytes(
    tmp_path: Path, data: bytes, error: str, capsys: pytest.CaptureFixture[str],
) -> None:
    handler, out = tmp_path / "src.py", tmp_path / "tool.py"
    _ = handler.write_bytes(data)
    assert main(["init", str(out), "--handler", str(handler)]) == 3
    report = capsys.readouterr()
    assert json.loads(report.err) == {"error": f"cannot create command: {error}", "exit_code": 3}
    assert not report.out and not out.exists()


@pytest.mark.parametrize("args", [["bad.txt"], ["json.py"], ["fromargs.py"], ["if.py"], ["--limit", "0"]])
def test_bad_arguments(tmp_path: Path, args: list[str], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.chdir(tmp_path)
    assert main(["init", *args]) == 2
    assert json.loads(capsys.readouterr().err)["exit_code"] == 2 and not list(tmp_path.iterdir())


def test_runtime_modules_match_the_installed_dependency_closure() -> None:
    assert _runtime_closure() == _RUNTIME_MODULES


def test_header_pin_admits_the_installed_minor_only() -> None:
    match = re.search(r'"fromargs(?P<spec>[^"]+)"', _HEADER)
    assert match is not None
    spec, current = SpecifierSet(match["spec"]), Version(version("fromargs"))
    assert current in spec
    assert Version(f"{current.major}.{current.minor + 1}.0") not in spec
    assert Version(f"{current.major}.{current.minor}.0") in spec


@pytest.mark.parametrize("module", sorted(_RUNTIME_MODULES - {"fromargs"}))
def test_init_rejects_runtime_modules(tmp_path: Path, module: str, capsys: pytest.CaptureFixture[str]) -> None:
    out = tmp_path / f"{module}.py"
    assert main(["init", str(out)]) == 2
    report = capsys.readouterr()
    assert json.loads(report.err)["exit_code"] == 2 and not report.out and not out.exists()


def test_similar_name_runs_with_normal_imports(tmp_path: Path) -> None:
    out = tmp_path / "attrs_report.py"
    assert main(["init", str(out)]) == 0
    # Isolated mode (-I) hides collisions by removing the script directory from sys.path.
    run = subprocess.run([sys.executable, str(out), "--help"], cwd=tmp_path.parent,
                         capture_output=True, text=True, timeout=15)
    assert run.returncode == 0, run.stderr
    assert "attrs-report" in run.stdout


def test_missing_input_and_output_parent(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    out = tmp_path / "missing" / "tool.py"
    for args in ([str(out)], [str(tmp_path / "tool.py"), "--handler", str(out)]):
        assert main(["init", *args]) == 3
        assert json.loads(capsys.readouterr().err)["exit_code"] == 3
    assert not list(tmp_path.iterdir())
