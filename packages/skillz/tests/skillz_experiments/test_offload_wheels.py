"""Check the test-only, locked wheel provisioning boundary without network."""
from __future__ import annotations

from hashlib import sha256
from pathlib import Path

import pytest

from offload_wheels import LOCAL_WHEELS, copy_local_offload_wheels, stage_offload_wheels

_NAME = "test_pkg-1.0.0-py3-none-any.whl"
_DATA = b"test payload"
_LOCK = f"""
[[package]]
source = {{ registry = "https://pypi.org/simple" }}
wheels = [
    {{ url = "https://files.pythonhosted.org/packages/aa/bb/{'a' * 60}/{_NAME}", size = {len(_DATA)},
       hash = "sha256:{sha256(_DATA).hexdigest()}" }},
]
""".replace(",\n       hash", ", hash")


def test_stages_supplied_wheel_offline(tmp_path: Path) -> None:
    local, destination = tmp_path / "supplied", tmp_path / "staged"
    local.mkdir()
    destination.mkdir()
    _ = (local / _NAME).write_bytes(_DATA)
    stage_offload_wheels(_LOCK, destination, {LOCAL_WHEELS: str(local), "UV_OFFLINE": "1"})
    assert [path.name for path in destination.iterdir()] == [_NAME]
    assert (destination / _NAME).read_bytes() == _DATA


def test_fixture_requires_staged_wheels_even_when_online(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="run just test-skillz"):
        copy_local_offload_wheels(_LOCK, tmp_path, {})
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(("data", "error"), [(None, "missing or not a plain file"), (b"bad payload!", "size or SHA-256")])
def test_never_repairs_bad_supplied_wheel(tmp_path: Path, data: bytes | None, error: str) -> None:
    local, destination = tmp_path / "supplied", tmp_path / "staged"
    local.mkdir()
    destination.mkdir()
    if data is not None:
        assert len(data) == len(_DATA)
        _ = (local / _NAME).write_bytes(data)
    with pytest.raises(ValueError, match=error):
        stage_offload_wheels(_LOCK, destination, {LOCAL_WHEELS: str(local)})
    with pytest.raises(ValueError, match=error):
        copy_local_offload_wheels(_LOCK, destination, {LOCAL_WHEELS: str(local)})
    assert not list(destination.iterdir())
    assert ((local / _NAME).read_bytes() if (local / _NAME).exists() else None) == data


@pytest.mark.parametrize("flag", ["UV_OFFLINE", "UV_NO_INDEX"])
def test_offline_mode_requires_supplied_wheels(tmp_path: Path, flag: str) -> None:
    with pytest.raises(ValueError, match=LOCAL_WHEELS):
        stage_offload_wheels(_LOCK, tmp_path, {flag: "1"})
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("url_part", ["http://files.pythonhosted.org", "https://files.pythonhosted.org.invalid"])
def test_rejects_untrusted_wheel_origins(tmp_path: Path, url_part: str) -> None:
    with pytest.raises(ValueError, match="unsafe automatic CLI fixture wheel"):
        stage_offload_wheels(_LOCK.replace("https://files.pythonhosted.org", url_part), tmp_path, {})
    assert not list(tmp_path.iterdir())
