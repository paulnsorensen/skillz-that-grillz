"""Count actual managed Python metadata launches during Wedge builds."""

from __future__ import annotations

import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import cast
from unittest.mock import patch
from zipfile import ZipFile

import pytest

from wedge._build import build_many
from wedge._bytecode import ManagedInterpreters


def test_build_many_probes_each_interpreter_once_per_batch(
    tmp_path: Path, copy_consumer: Callable[[Path], Path],
) -> None:
    skill = copy_consumer(tmp_path / "consumer") / "skills" / "hello"
    config = skill / "wedge.toml"
    _ = config.write_text(
        'project = "../.."\nsource = "hello.py"\nrepo = "example-owner/wedge-consumer"\n'
        + '\n[[target]]\nname = "subset"\nentry = "hello:main"\nbytecode = ["3.12"]\n'
        + '\n[[target]]\nname = "default"\nentry = "hello:main"\n'
        + '\n[[target]]\nname = "empty"\nentry = "hello:main"\nbytecode = []\n'
    )

    archives: list[dict[str, bytes]] = []
    for batch in ("first", "second"):
        with patch.object(subprocess, "run", wraps=subprocess.run) as launches:
            outcomes = build_many([skill], tmp_path / batch, jobs=2)
        assert [outcome.error for outcome in outcomes] == [None, None, None]
        commands = [cast(list[str], call.args[0]) for call in launches.call_args_list]
        probes = sorted(
            Path(command[0]).resolve().name for command in commands
            if command[1:3] == ["-I", "-c"] and any(
                name in command[3] for name in ("sys.version_info", "sys.implementation.cache_tag")
            )
        )
        assert probes == [f"python3.{minor}" for minor in range(11, 16)]
        artifacts = {outcome.value.name: outcome.value.path for outcome in outcomes if outcome.value}
        assert set(artifacts) == {"subset", "default", "empty"}
        expected_tags: dict[str, set[str]] = {
            "subset": {"cpython-312"},
            "default": {f"cpython-3{minor}" for minor in range(11, 16)},
            "empty": set(),
        }
        for name, expected in expected_tags.items():
            with ZipFile(artifacts[name]) as archive:
                assert {member.split("/")[0] for member in archive.namelist() if member.startswith("cpython-")} == expected
        archives.append({name: path.read_bytes() for name, path in artifacts.items()})
    assert archives[0] == archives[1]


def _managed_entry(root: Path) -> Path:
    entry = root / "cpython-3.11.18-test" / "bin" / "python3.11"
    entry.parent.mkdir(parents=True)
    return entry


def test_rechecks_metadata_when_interpreter_or_root_changes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    installed = ManagedInterpreters()
    real_python = Path(installed.get("3.11.18").path).absolute()
    wrong_python = Path(installed.get("3.12.16").path).absolute()
    monkeypatch.setenv("PATH", str(tmp_path / "no-uv"))
    first, second = tmp_path / "first", tmp_path / "second"
    first_entry, second_entry = _managed_entry(first), _managed_entry(second)
    first_entry.symlink_to(real_python)
    second_entry.symlink_to(real_python)
    metadata = ManagedInterpreters()
    with patch.object(subprocess, "run", wraps=subprocess.run) as launches:
        monkeypatch.setenv("UV_PYTHON_INSTALL_DIR", str(first))
        assert metadata.get("3.11.18").cache_tag == "cpython-311"
        assert metadata.get("3.11.18").path == str(first_entry)
        assert launches.call_count == 1

        monkeypatch.setenv("UV_PYTHON_INSTALL_DIR", str(second))
        assert metadata.get("3.11.18").path == str(second_entry)
        assert launches.call_count == 2

        second_entry.unlink()
        second_entry.symlink_to(wrong_python)
        with pytest.raises(ValueError, match=r"expected managed CPython 3\.11\.18, found 3\.12\.16"):
            _ = metadata.get("3.11.18")
        assert launches.call_count == 3

        second_entry.unlink()
        second_entry.symlink_to(real_python)
        assert metadata.get("3.11.18").cache_tag == "cpython-311"
        assert launches.call_count == 4


@pytest.mark.parametrize(("output", "error", "message"), [
    ("printf '3.11.17\\ncpython-311\\n'", ValueError, r"expected managed CPython 3\.11\.18"),
    ("printf '3.11.18\\n../outside\\n'", ValueError, "invalid cache tag"),
    ("exit 23", subprocess.CalledProcessError, "exit status 23"),
    ("printf '3.11.18\\ncpython-311\\n'; printf '\\n' >> \"$0\"", ValueError, "changed while reading"),
])
def test_failed_metadata_is_retried(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, output: str, error: type[Exception], message: str,
) -> None:
    entry = _managed_entry(tmp_path)
    _ = entry.write_text(
        f'#!/bin/sh\nif [ -f "$0.fail" ]; then\n    {output}\nelse\n    printf \'3.11.18\\ncpython-311\\n\'\nfi\n'
    )
    entry.chmod(0o755)
    fail = entry.with_name(entry.name + ".fail")
    fail.touch()
    monkeypatch.setenv("PATH", str(tmp_path / "no-uv"))
    monkeypatch.setenv("UV_PYTHON_INSTALL_DIR", str(tmp_path))
    metadata = ManagedInterpreters()
    with patch.object(subprocess, "run", wraps=subprocess.run) as launches:
        with pytest.raises(error, match=message):
            _ = metadata.get("3.11.18")
        fail.unlink()
        assert metadata.get("3.11.18").cache_tag == "cpython-311"
        assert metadata.get("3.11.18").path == str(entry)
        assert launches.call_count == 2
