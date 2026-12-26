"""Stage the pinned automatic CLI wheels before the real offline Wedge install."""
from __future__ import annotations

import http.client
import os
import re
import sys
import tomllib
from collections.abc import Mapping
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from typing import TypedDict, cast

LOCAL_WHEELS = "SKILLZ_TEST_OFFLOAD_WHEELS"
_HOST = "files.pythonhosted.org"
_WHEEL_PATH = re.compile(r"/packages/[0-9a-f]{2}/[0-9a-f]{2}/[0-9a-f]{60}/([a-zA-Z0-9_.+-]+-none-any\.whl)")
_FLAGS = ("UV_OFFLINE", "UV_NO_INDEX")


class _Wheel(TypedDict):
    url: str
    size: int
    hash: str


class _Package(TypedDict):
    source: dict[str, str]
    wheels: list[_Wheel]


def _locked_wheels(lock: str) -> dict[str, tuple[str, int, str]]:
    packages = cast(list[_Package], tomllib.loads(lock)["package"])
    wheels: dict[str, tuple[str, int, str]] = {}
    for package in packages:
        if package["source"] == {"virtual": "."}:
            continue
        if package["source"] != {"registry": "https://pypi.org/simple"} or len(package.get("wheels", [])) != 1:
            raise ValueError("automatic CLI fixture requires one universal wheel per pinned PyPI dependency")
        wheel = package["wheels"][0]
        prefix = f"https://{_HOST}"
        path = wheel["url"].removeprefix(prefix)
        match = _WHEEL_PATH.fullmatch(path) if wheel["url"].startswith(prefix) else None
        size, checksum = wheel["size"], wheel["hash"]
        if match is None or not 0 < size <= 4 * 1024 * 1024 or re.fullmatch(r"sha256:[0-9a-f]{64}", checksum) is None:
            raise ValueError("unsafe automatic CLI fixture wheel in the lock")
        name = match[1]
        if name in wheels:
            raise ValueError("duplicate automatic CLI fixture wheel in the lock")
        wheels[name] = (path, size, checksum[7:])
    if not wheels:
        raise ValueError("automatic CLI fixture found no wheels in the lock")
    return wheels


def _download(path: str, size: int) -> bytes:
    # HTTPSConnection verifies TLS and does not follow redirects or consult proxy settings.
    with closing(http.client.HTTPSConnection(_HOST, timeout=10)) as connection:
        connection.request("GET", path)
        with connection.getresponse() as response:
            if response.status != http.client.OK:
                raise OSError(f"PyPI returned HTTP {response.status}")
            return response.read(size + 1)


def _read_local(path: Path, size: int) -> bytes:
    if path.is_symlink() or not path.is_file():
        raise OSError("missing or not a plain file in the supplied wheel directory")
    with path.open("rb") as wheel:
        return wheel.read(size + 1)


def _supplied_wheels(environ: Mapping[str, str]) -> Path | None:
    supplied = environ.get(LOCAL_WHEELS)
    if supplied is None:
        return None
    if not supplied or not Path(supplied).is_dir():
        raise ValueError(f"{LOCAL_WHEELS} must name a directory of pinned wheels")
    return Path(supplied)


def _copy_wheels(lock: str, destination: Path, local: Path | None) -> None:
    for name, (path, size, checksum) in _locked_wheels(lock).items():
        try:
            data = _read_local(local / name, size) if local is not None else _download(path, size)
        except (OSError, http.client.HTTPException) as exc:
            raise ValueError(f"cannot stage automatic CLI fixture wheel {name}; see {LOCAL_WHEELS}: {exc}") from exc
        if len(data) != size or sha256(data).hexdigest() != checksum:
            raise ValueError(f"automatic CLI fixture wheel size or SHA-256 differs from the lock: {name}")
        _ = (destination / name).write_bytes(data)


def copy_local_offload_wheels(lock: str, destination: Path, environ: Mapping[str, str]) -> None:
    """Verify and copy only staged local wheels for the offline Wedge install."""
    local = _supplied_wheels(environ)
    if local is None:
        raise ValueError(f"run just test-skillz to stage the pinned wheels or set {LOCAL_WHEELS}")
    _copy_wheels(lock, destination, local)


def stage_offload_wheels(lock: str, destination: Path, environ: Mapping[str, str]) -> None:
    """Stage verified local wheels, or download them outside pytest when online."""
    local = _supplied_wheels(environ)
    if local is None and any(environ.get(flag, "").strip().lower() not in {"", "0", "false", "no", "off"} for flag in _FLAGS):
        raise ValueError(f"offline automatic CLI tests need {LOCAL_WHEELS} pointing to the pinned wheels")
    _copy_wheels(lock, destination, local)


def _main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: offload_wheels.py LOCK DESTINATION", file=sys.stderr)
        return 2
    lock, destination = map(Path, argv)
    try:
        destination.mkdir()
        stage_offload_wheels(lock.read_text(encoding="utf-8"), destination, os.environ)
    except (OSError, ValueError) as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
