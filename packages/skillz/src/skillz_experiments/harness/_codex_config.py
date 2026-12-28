"""The `-c` settings of a Codex child, and the reasoning efforts that Codex accepts."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Literal, cast, get_args

from skillz_experiments._budget import Budget, BudgetExhausted
from skillz_experiments._cases import CodedError, loads_untrusted, mapping
from skillz_experiments._runtime import process
from skillz_experiments.harness._isolation import task_tmpdir

CodexEffort = Literal["low", "medium", "high", "xhigh", "max", "ultra", "persistent"]
"""Every effort that a model of the Codex 0.180.0 catalog supports. Each model supports a subset: see `check_effort`."""
CODEX_EFFORTS: tuple[str, ...] = get_args(CodexEffort)
CATALOG_SECONDS = 30


def _inline(values: dict[str, str]) -> str:
    return "{" + ",".join(f"{json.dumps(key)}={json.dumps(value)}" for key, value in values.items()) + "}"


def configuration(workspace: Path, executable: Path, disabled: list[Path], effort: str | None = None, *,
                  agents: bool = False) -> list[str]:
    """Return the `-c` arguments of a Codex child. Without `effort`, the model runs at its default effort.

    Without `agents`, the model has no sub-agent tools. A sub-agent gets the same permission profile as its parent.
    """
    switch = json.dumps(agents)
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
        "features.apps=false",
        # A model whose catalog entry sets `multi_agent_version` ignores the feature and reads only `agents.enabled`.
        f"features.multi_agent={switch}", f"agents.enabled={switch}",
        "skills.config=[" + ",".join('{path=' + json.dumps(str(path)) + ',enabled=false}' for path in disabled) + "]",
        *([f"model_reasoning_effort={json.dumps(effort)}"] if effort is not None else []),
    ]
    return [part for setting in settings for part in ("-c", setting)]


def check_effort(executable: Path, codex_home: Path, model: str, effort: str, budget: Budget) -> None:
    """Stop unless the model catalog of the installed Codex lists `effort` for `model`. It makes no model call."""
    try:
        result = process([str(executable), "debug", "models"], cwd=Path("/tmp"), timeout=min(CATALOG_SECONDS, budget.remaining()),
                         environment={"PATH": "/usr/bin:/bin", "CODEX_HOME": str(codex_home)})
    except BudgetExhausted:
        _ = budget.remaining()  # The run itself is out of time: keep the budget stop.
        raise _unavailable(f"no answer in {CATALOG_SECONDS} seconds") from None
    try:
        if result.returncode:
            raise ValueError(f"exit {result.returncode}")
        models = {item["slug"]: item for item in map(mapping, cast(list[object], mapping(loads_untrusted(result.stdout))["models"]))}
        levels = None if model not in models else [
            mapping(level)["effort"] for level in cast(list[object], models[model]["supported_reasoning_levels"])]
    except (KeyError, TypeError, ValueError) as error:
        raise _unavailable(f"{type(error).__name__}: {error}") from None
    if levels is None:
        raise CodedError("effort-unsupported", f"cannot check effort {effort!r}: the Codex model catalog does not list the model "
                         + f"{model!r}; choose a listed model, or run without an effort")
    if effort not in levels:
        raise CodedError("effort-unsupported", f"the Codex model {model!r} does not support effort {effort!r}; "
                         + f"choose one of {', '.join(level for level in CODEX_EFFORTS if level in levels)}")


def _unavailable(reason: str) -> CodedError:
    return CodedError("codex-catalog-unavailable", "cannot check the effort: `codex debug models` gave no readable model "
                      + f"catalog ({reason}); update Codex, or run without an effort")
