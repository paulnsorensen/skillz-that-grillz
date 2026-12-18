"""Run the author's generated helper, not just a template snapshot."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from fromargs._cli import main


def _run(script: Path, *argv: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, "-I", str(script), *argv], cwd=script.parent.parent,
                          capture_output=True, text=True, timeout=15)


def test_init_is_ready_to_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.chdir(tmp_path)
    assert main(["init"]) == 0
    report = capsys.readouterr()
    assert json.loads(report.out)["entry"] == "helper:main" and not report.err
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


@pytest.mark.parametrize("bad", [
    "def broken(", "def f(x): return x", "async def f() -> int: return 1",
    "print('unexpected')\ndef f() -> int: return 1", "@decorator\ndef f() -> int: return 1",
    "def f(*, full: bool) -> bool: return full", "def f(json: str) -> str: return json",
    "# /// script\ndef f() -> int: return 1", "def f() -> int: return 1\ndef g() -> int: return 2",
    "from absent_dependency import box\ndef f() -> int: return box()", "def main() -> int: return 1",
])
def test_bad_handler_never_creates_a_file(tmp_path: Path, bad: str, capsys: pytest.CaptureFixture[str]) -> None:
    handler, out = tmp_path / "src.py", tmp_path / "tool.py"
    _ = handler.write_text(bad)
    assert main(["init", "--handler", str(handler), "--out", str(out)]) == 3
    report = capsys.readouterr()
    assert json.loads(report.err)["exit_code"] == 3 and not report.out and not out.exists()


@pytest.mark.parametrize("data", [b"#" * (256 * 1024 + 1), b"\xff"], ids=["oversize", "encoding"])
def test_invalid_source_bytes(tmp_path: Path, data: bytes, capsys: pytest.CaptureFixture[str]) -> None:
    handler, out = tmp_path / "src.py", tmp_path / "tool.py"
    _ = handler.write_bytes(data)
    assert main(["init", str(out), "--handler", str(handler)]) == 3
    assert json.loads(capsys.readouterr().err)["exit_code"] == 3 and not out.exists()


@pytest.mark.parametrize("args", [["bad.txt"], ["json.py"], ["fromargs.py"], ["if.py"], ["--limit", "0"]])
def test_bad_arguments(tmp_path: Path, args: list[str], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.chdir(tmp_path)
    assert main(["init", *args]) == 2
    assert json.loads(capsys.readouterr().err)["exit_code"] == 2 and not list(tmp_path.iterdir())


@pytest.mark.parametrize("module", [
    "attr", "attrs", "cyclopts", "docstring_parser", "markdown_it", "mdurl", "pygments", "rich", "rich_rst",
])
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
