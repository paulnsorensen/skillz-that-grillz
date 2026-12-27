"""The `-c` settings of a Codex child, and the reasoning efforts that Codex accepts."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Literal, cast, get_args

from skillz_experiments._cases import CodedError, loads_untrusted, mapping
from skillz_experiments._runtime import process
from skillz_experiments.harness._isolation import task_tmpdir

CodexEffort = Literal["low", "medium", "high", "xhigh", "max", "ultra", "persistent"]
"""Every effort that a model of the Codex 0.180.0 catalog supports. Each model supports a subset: see `check_effort`."""
CODEX_EFFORTS: tuple[str, ...] = get_args(CodexEffort)


def _inline(values: dict[str, str]) -> str:
    return "{" + ",".join(f"{json.dumps(key)}={json.dumps(value)}" for key, value in values.items()) + "}"


def configuration(workspace: Path, executable: Path, disabled: list[Path], effort: str | None = None) -> list[str]:
    """Return the `-c` arguments of a Codex child. Without `effort`, the model runs at its default effort."""
    tmpdir = task_tmpdir(workspace)
    filesystem = {":root": "deny", ":minimal": "read", ":slash_tmp": "deny",
                  str(workspace): "write", str(workspace / ".agents"): "read", str(workspace / ".git"): "write",
                  str(tmpdir): "write", str(tmpdir / ".git"): "write", str(executable): "read"}
    environment = {"PATH": "/usr/bin:/bin", "HOME": str(workspace / "home"),
                   "TMPDIR": str(tmpdir), "LANG": "C.UTF-8"}
    settings = [
        'permissions.skillz={extends=":workspace",filesystem=' + _inline(filesystem) + ',network={enabled=false}}',
        'default_permissions="skillz"',
        'shell_environment_policy.inherit="none"',
        "shell_environment_policy.experimental_use_profile=false",
        "shell_environment_policy.ignore_default_excludes=false",
        "shell_environment_policy.set=" + _inline(environment),
        'web_search="disabled"', "skills.bundled.enabled=false", "project_root_markers=[]",
        "features.shell_snapshot=false", "features.hooks=false", "features.plugins=false",
        "features.apps=false", "features.multi_agent=false",
        "skills.config=[" + ",".join('{path=' + json.dumps(str(path)) + ',enabled=false}' for path in disabled) + "]",
        *([f"model_reasoning_effort={json.dumps(effort)}"] if effort is not None else []),
    ]
    return [part for setting in settings for part in ("-c", setting)]


def check_effort(executable: Path, codex_home: Path, model: str, effort: str, timeout: float) -> None:
    """Stop unless the model catalog of the installed Codex lists `effort` for `model`. It makes no model call."""
    result = process([str(executable), "debug", "models"], cwd=Path("/tmp"), timeout=timeout,
                     environment={"PATH": "/usr/bin:/bin", "CODEX_HOME": str(codex_home)})
    try:
        if result.returncode:
            raise ValueError(f"exit {result.returncode}")
        models = {item["slug"]: [mapping(level)["effort"] for level in cast(list[object], item["supported_reasoning_levels"])]
                  for item in map(mapping, cast(list[object], mapping(loads_untrusted(result.stdout))["models"]))}
    except (KeyError, TypeError, ValueError) as error:
        raise CodedError("codex-catalog-unavailable", "cannot check the effort: `codex debug models` gave no readable model "
                         + f"catalog ({type(error).__name__}: {error}); update Codex, or run without an effort") from None
    if model not in models:
        raise CodedError("effort-unsupported", f"cannot check effort {effort!r}: the Codex model catalog does not list the model "
                         + f"{model!r}; choose a listed model, or run without an effort")
    if effort not in models[model]:
        raise CodedError("effort-unsupported", f"the Codex model {model!r} does not support effort {effort!r}; "
                         + f"choose one of {', '.join(map(str, models[model]))}")
