"""Resolve built-in CLI shims before the harness isolates HOME and PATH."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import final

from skillz_experiments._cases import CodedError
from skillz_experiments.harness._check import failed


@final
class MissingInstall(CodedError):
    """A launcher exists, but its manager could not supply the requested program."""

    def __init__(self, name: str) -> None:
        super().__init__("harness-missing", f"`mise which {name}` did not find an installed executable; "
                         + f"fix: configure {name} in your home mise settings or put its install directory first on PATH")
        row = failed(name, self, f"put the installed {name} CLI on PATH")
        self.report: dict[str, object] = {"ok": False, "harness": name, "checks": [row.data()], "live_calls": 0}
        self.details = self.report


def installed_cli(name: str, executable: str) -> str:
    """Resolve only a host mise shim. Keep ordinary executable paths, including aliases, intact."""
    path = Path(executable).absolute()
    if path.name != name or not path.is_symlink():
        return executable
    home = Path.home()
    data = Path(os.environ.get("XDG_DATA_HOME", home / ".local/share")) / "mise"
    shims = Path(os.environ.get("MISE_DATA_DIR", data)) / "shims"
    if path.parent.resolve() != shims.resolve() or (mise := path.resolve()).name != "mise":
        return executable

    # Ask the shim's own manager about its host install, never a candidate's project configuration.
    env = {key: os.environ[key] for key in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "MISE_CONFIG_DIR", "MISE_DATA_DIR")
           if key in os.environ}
    env.update(HOME=str(home), PATH="/usr/bin:/bin", MISE_OFFLINE="1", MISE_AUTO_INSTALL="0")
    try:
        result = subprocess.run([mise, "which", name], cwd=home, env=env, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=10, check=False)
        lines = result.stdout.splitlines()
        if not result.returncode and len(lines) == 1:
            cli = Path(os.fsdecode(lines[0]))
            if cli.is_absolute() and cli.is_file() and os.access(cli, os.X_OK) and not cli.samefile(mise):
                return str(cli)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        pass
    raise MissingInstall(name)
