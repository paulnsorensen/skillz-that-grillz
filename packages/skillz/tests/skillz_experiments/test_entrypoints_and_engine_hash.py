"""The engine hash covers every module of the package, and the CLI entry points still start after the layout move."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path
from typing import cast

import pytest

import skillz_experiments
from skillz_experiments._cases import digest
from skillz_experiments.run import _open

PACKAGE = Path(skillz_experiments.__file__).parent
REPO = PACKAGE.parents[3]


@pytest.fixture
def copied(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point `_engine_hash` at a private copy of the package, so a test can change a module."""
    copy = tmp_path / "skillz_experiments"
    _ = shutil.copytree(PACKAGE, copy, ignore=shutil.ignore_patterns("__pycache__"))
    monkeypatch.setattr(_open, "__file__", str(copy / "run" / "_open.py"))
    return copy


def test_engine_hash_is_stable_across_two_calls() -> None:
    first = _open.engine_hash()
    assert first == _open.engine_hash()


def test_engine_hash_of_a_pristine_copy_equals_the_hash_of_the_package(copied: Path) -> None:
    del copied
    copy_hash = _open.engine_hash()
    assert copy_hash == digest({path.relative_to(PACKAGE).as_posix(): path.read_text()
                                for path in PACKAGE.rglob("*.py")})


@pytest.mark.parametrize("module", ["harness/_claude/_events.py", "__init__.py"])
def test_engine_hash_changes_when_any_module_changes(copied: Path, module: str) -> None:
    before = _open.engine_hash()
    path = copied / module
    _ = path.write_text(path.read_text() + "\n# changed\n")
    assert _open.engine_hash() != before


def test_engine_hash_changes_when_a_module_is_added_to_a_subpackage(copied: Path) -> None:
    before = _open.engine_hash()
    _ = (copied / "harness" / "_claude" / "_added.py").write_text("X = 1\n")
    assert _open.engine_hash() != before


def test_engine_hash_changes_when_a_module_moves_between_slices(copied: Path) -> None:
    before = _open.engine_hash()
    _ = shutil.move(copied / "gate" / "_rules.py", copied / "search" / "_rules.py")
    assert _open.engine_hash() != before


def test_the_cli_module_imports_and_exposes_main() -> None:
    from skillz_experiments import _cli

    assert callable(_cli.main)


def test_python_dash_m_help_exits_zero_with_usage(tmp_path: Path) -> None:
    result = subprocess.run([sys.executable, "-I", "-m", "skillz_experiments", "--help"], cwd=tmp_path,
                            capture_output=True, text=True, check=False, timeout=60)
    assert result.returncode == 0, result.stderr
    assert "usage" in (result.stdout + result.stderr).lower() and "Traceback" not in result.stderr


def test_the_bundled_pyz_help_exits_zero_with_usage(tmp_path: Path) -> None:
    bundle = REPO / "skills/skillz/scripts/skillz-experiment.pyz"
    if not bundle.is_file():
        pytest.skip("bundle not built")
    result = subprocess.run([sys.executable, str(bundle), "--help"], cwd=tmp_path, capture_output=True, text=True,
                            check=False, timeout=60)
    assert result.returncode == 0, result.stderr
    assert "usage" in (result.stdout + result.stderr).lower() and "Traceback" not in result.stderr


def test_failed_runtime_write_allows_retry(tmp_path: Path) -> None:
    if sys.platform == "win32":
        pytest.skip("the subprocess file-size limit requires Unix")
    bundle = REPO / "skills/skillz/scripts/fromargs.pyz"
    if not bundle.is_file():
        pytest.skip("bundle not built")
    # Limit only the installer subprocess, not pytest or the subsequent retry.
    limited = tmp_path / "limited.py"
    _ = limited.write_text("""import resource, runpy, sys
resource.setrlimit(resource.RLIMIT_FSIZE, (1024, 1024))
sys.argv.pop(0)
runpy.run_path(sys.argv[0], run_name="__main__")
""")
    args = [str(bundle), "runtime", str(tmp_path)]
    failed = subprocess.run([sys.executable, "-I", "-S", limited, *args], check=False,
                            capture_output=True, text=True, timeout=15)
    assert failed.returncode == 3 and "cannot install runtime" in failed.stderr
    runtime = tmp_path / bundle.name
    assert not runtime.exists()
    _ = subprocess.run([sys.executable, "-I", "-S", *args], check=True, capture_output=True, timeout=15)
    assert runtime.read_bytes() == bundle.read_bytes()


def test_the_bundled_fromargs_pyz_init_writes_a_runnable_command(tmp_path: Path) -> None:
    bundle = REPO / "skills/skillz/scripts/fromargs.pyz"
    if not bundle.is_file():
        pytest.skip("bundle not built")
    scripts = tmp_path / "my skill" / "scripts"
    scripts.mkdir(parents=True)
    runtime = scripts / "fromargs.pyz"
    out, rows = scripts / "line_counts.py", tmp_path / "rows.txt"
    python = [sys.executable, "-I", "-S"]
    install = [*python, str(bundle), "runtime", str(scripts)]
    for _ in range(2):
        result = subprocess.run(install, cwd=tmp_path, env={"PATH": ""}, capture_output=True, text=True, timeout=60)
        assert result.returncode == 0, result.stderr
        assert json.loads(result.stdout)["sha256"] == hashlib.sha256(bundle.read_bytes()).hexdigest()
    assert runtime.read_bytes() == bundle.read_bytes()
    made = subprocess.run([*python, str(runtime), "init", str(out), "--limit", "1"], cwd=tmp_path,
                          capture_output=True, text=True, check=False, timeout=60)
    assert made.returncode == 0, made.stderr
    assert json.loads(made.stdout)["entry"] == "line_counts:main"
    assert json.loads(made.stdout)["try"] == [sys.executable, "-I", str(runtime), "run", str(out), "--help"]
    _ = rows.write_text("brie\nedam\nbrie\n")
    moved = scripts.rename(tmp_path / "elsewhere")
    command = [*python, str(moved / runtime.name), "run", str(moved / out.name)]
    for args, status in [(["--help"], 0), ([str(rows), "--full"], 0), ([str(rows), "--minimum", "0"], 2)]:
        run = subprocess.run([*command, *args], cwd=tmp_path, env={"PATH": ""}, capture_output=True, text=True, timeout=60)
        assert run.returncode == status, run.stderr
        if status:
            assert not run.stdout and json.loads(run.stderr)["exit_code"] == status
        elif "--help" in args:
            assert "minimum" in run.stdout
        else:
            assert json.loads(run.stdout) == [{"value": "brie", "count": 2}, {"value": "edam", "count": 1}]


def test_bundled_try_runs_the_helper_written_through_a_symlink(tmp_path: Path) -> None:
    src = tmp_path / "project/src"
    src.mkdir(parents=True)
    (tmp_path / "src-link").symlink_to(src, target_is_directory=True)
    _ = (tmp_path / "helper.py").write_text("raise AssertionError('ran the wrong helper')\n")
    bundle = REPO / "skills/skillz/scripts/fromargs.pyz"
    made = subprocess.run([sys.executable, "-I", "-S", bundle, "init", "src-link/../helper.py"],
                          cwd=tmp_path, capture_output=True, text=True, check=True, timeout=15)
    assert (src.parent / "helper.py").is_file()
    argv = cast(list[str], json.loads(made.stdout)["try"])
    tried = subprocess.run(argv, cwd=tmp_path, capture_output=True, text=True, timeout=15)
    assert tried.returncode == 0 and "minimum" in tried.stdout, tried.stderr


def test_bundled_run_passes_literal_script_and_helper_arguments(tmp_path: Path) -> None:
    script = "-docs/echoargs.py"
    (tmp_path / "-docs").mkdir()
    _ = (tmp_path / script).write_text("import json, sys\nprint(json.dumps(sys.argv))\nraise SystemExit(7)\n")
    bundle = REPO / "skills/skillz/scripts/fromargs.pyz"
    args = [script, "--full", "--", "--json"]
    result = subprocess.run([sys.executable, "-I", "-S", bundle, "run", "--", *args], cwd=tmp_path,
                            capture_output=True, text=True, timeout=15)
    assert result.returncode == 7 and not result.stderr, result.stderr
    assert json.loads(result.stdout) == args


def test_bundled_run_reports_unreadable_source_once(tmp_path: Path) -> None:
    script = tmp_path / "unreadable.py"
    _ = script.write_text("raise AssertionError('should not run')\n")
    script.chmod(0)
    if os.access(script, os.R_OK):
        pytest.skip("This account can read files with mode 000.")
    bundle = REPO / "skills/skillz/scripts/fromargs.pyz"
    result = subprocess.run([sys.executable, "-I", "-S", bundle, "run", script], cwd=tmp_path,
                            capture_output=True, text=True, timeout=15)
    assert result.returncode == 3 and not result.stdout, result.stderr
    assert len(result.stderr.splitlines()) == 1
    error = cast(dict[str, object], json.loads(result.stderr))
    assert error["exit_code"] == 3
    assert isinstance(error["error"], str) and script.name in error["error"]


@pytest.fixture
def source_archive(tmp_path: Path) -> Path:
    archive = tmp_path / "skillz-experiment.pyz"
    with zipfile.ZipFile(archive, "w") as bundle:
        for path in PACKAGE.rglob("*.py"):
            bundle.write(path, f"skillz_experiments/{path.relative_to(PACKAGE).as_posix()}")
        bundle.writestr("__main__.py", """
import json
import sys
from pathlib import Path
from skillz_experiments.run._open import engine_hash, leakage_digest, scoring_digest
from skillz_experiments._scaffold import scaffold
from importlib.resources import files
package = files('skillz_experiments')
result = {
    'engine': engine_hash(),
    'scoring': scoring_digest(package),
    'leakage': leakage_digest(package),
    'source': package.joinpath('_scaffold.py').read_bytes().hex(),
}
scaffold(Path(sys.argv[1]))
print(json.dumps(result))
""")
    return archive


@pytest.mark.ac("gh-581:AC-8")
@pytest.mark.ac("gh-581:AC-19")
def test_archive_source_digests_and_scaffold_match_checkout(source_archive: Path, tmp_path: Path) -> None:
    from importlib.resources import files

    from skillz_experiments._scaffold import scaffold
    from skillz_experiments.run._open import engine_hash, leakage_digest, scoring_digest

    checkout, archived = tmp_path / "checkout", tmp_path / "archived"
    for target in (checkout, archived):
        target.mkdir()
        _ = (target / "SKILL.md").write_text("---\nname: sample\ndescription: test\n---\n")
    _ = scaffold(checkout)
    result = subprocess.run([sys.executable, "-I", str(source_archive), str(archived)],
                            capture_output=True, text=True, check=False, timeout=60)
    assert result.returncode == 0, result.stderr
    package = files("skillz_experiments")
    assert json.loads(result.stdout) == {
        "engine": engine_hash(), "scoring": scoring_digest(PACKAGE), "leakage": leakage_digest(PACKAGE),
        "source": package.joinpath("_scaffold.py").read_bytes().hex(),
    }
    assert (archived / "evals/autoimprove.json").read_bytes() == (checkout / "evals/autoimprove.json").read_bytes()


@pytest.mark.ac("gh-581:AC-9")
def test_archive_probe_denies_a_real_archive_file(source_archive: Path, tmp_path: Path) -> None:
    from skillz_experiments.harness._isolation import probe

    virtual_engine = source_archive / "skillz_experiments/harness/_isolation.py"
    script = probe(tmp_path, tmp_path / "absent-sealed", virtual_engine, 0)
    assert source_archive.is_file()
    assert str(source_archive) in script
    result = subprocess.run([sys.executable, "-c", script], cwd=tmp_path,
                            capture_output=True, text=True, check=False, timeout=10)
    assert result.returncode != 0
    assert "read isolation failed" in result.stderr
