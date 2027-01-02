"""Adapter selection: which adapter class serves a role name, and how a harness configuration names its roles."""
from __future__ import annotations

import hashlib
import os
import re
import shutil
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, cast

from skillz_experiments._cases import CodedError, digest, mapping, string
from skillz_experiments._contract import Surface
from skillz_experiments._records import read
from skillz_experiments.harness._capabilities import Capabilities, Feature, run_with
from skillz_experiments._budget import Budget
from skillz_experiments.harness._claude import OPTION_FIELDS, ClaudeCode, ClaudeEffort, ClaudeLogin, ClaudeOptions
from skillz_experiments.harness._codex import CODEX_IDENTITY, Codex
from skillz_experiments.harness._codex_config import CodexEffort
from skillz_experiments.harness._command import Command
from skillz_experiments.harness._transport import Transport

HarnessName = str
Effort = Literal[ClaudeEffort, CodexEffort]
"""Every effort that some adapter takes. `role_options` checks the value against one adapter."""
_OPTION_FEATURES: tuple[tuple[Feature, tuple[str, ...]], ...] = (
    ("efforts", ("effort",)), ("sandbox_options", ("sandbox_read", "sandbox_seconds")))
CLAUDE_IDENTITY = "claude-code-restricted"
ROLES = ("task", "reflection", "judge")
BUILTIN_ADAPTERS = ("claude", "codex")
NONO_REMOVED = ("this run used the nono isolation backend, which the runner no longer supports; see "
                "https://github.com/paulnsorensen/skillz-that-grillz/issues/211; start a new run in a new --out directory")


JOURNEY_UNSUPPORTED = "a journey case needs a task transport that can hold a conversation; "
CAPTURE_UNSUPPORTED = "the selected kind declares capture, and the judge role cannot show capture files to the judge; "

COMMAND_SELECTION = "command"
ADAPTERS = (*BUILTIN_ADAPTERS, COMMAND_SELECTION)
"""Every adapter name, in the order that a stop message lists them."""
CONFIG_SELECTION = "config"
CONFIGURED_SELECTIONS = frozenset({COMMAND_SELECTION, CONFIG_SELECTION})
"""The run-level labels of a harness selection that carries a configuration instead of a built-in adapter name."""


def require_harness(harness: str | None, choices: Iterable[str] = ADAPTERS) -> str:
    """Return the harness that the caller named. No adapter is the default, so a missing name stops before any work."""
    if harness is None:
        raise CodedError("harness-required", f"no harness is selected, and the runner has no default; {run_with(choices)}")
    return harness


def configured_selection(harness: str | None, config: Path | None, command: list[str] | None) -> str | None:
    """Check CLI options without resolving programs. None means the caller selected no harness."""
    if config is not None:
        if harness is not None or command is not None:
            raise CodedError("usage", "--harness-config cannot combine with --harness or --command")
        return CONFIG_SELECTION
    if (command is not None) != (harness == COMMAND_SELECTION):
        message = "--command requires --harness command" if command is not None else "--harness command requires --command ARGV..."
        raise CodedError("usage", message)
    return harness


def check_selection(adapter: str | None, configured: bool) -> str:
    """Return the run-level `adapter` label. Raise `harness-required` for no label, and `ValueError` unless the label is
    legal for a run that has (or lacks) a configuration."""
    selected = require_harness(adapter)
    if selected not in (BUILTIN_ADAPTERS if not configured else (*BUILTIN_ADAPTERS, *CONFIGURED_SELECTIONS)):
        raise ValueError("harness must be claude, codex, or command")
    if selected == COMMAND_SELECTION and not configured:
        raise ValueError("--harness command requires a command configuration")
    return selected


def capabilities(adapter: str) -> Capabilities:
    """Return the declared capabilities of `adapter`. Raise `ValueError` for an unknown name."""
    return adapter_class(adapter).capabilities


def supporting(feature: Feature) -> list[str]:
    """Return each adapter, in `ADAPTERS` order, whose declared capabilities include `feature`."""
    return [name for name in ADAPTERS if getattr(capabilities(name), feature)]


def role_options(adapter: str, value: Mapping[str, object], *, flags: bool = False) -> ClaudeOptions:
    """Read the option fields of a role mapping, a run record, or the `run` flags for `adapter`.

    Raise `ValueError` for an option or an effort that the adapter does not take. With `flags`, the message names the
    `run` flags. A mapping without an option gives the defaults for any adapter label.
    """
    if not value.keys() & OPTION_FIELDS:
        return ClaudeOptions()
    for feature, fields in _OPTION_FEATURES:
        if value.keys() & set(fields) and adapter not in supporting(feature):
            names = " and ".join("--" + name.replace("_", "-") if flags else name for name in fields)
            verb = "apply" if len(fields) > 1 else "applies"
            adapters = " or ".join(supporting(feature))
            raise ValueError(f"{names} {verb} only to {f'--harness {adapters}' if flags else f'a {adapters} role'}")
    return ClaudeOptions.parse(value, capabilities(adapter).efforts)


def runs_claude_preflight(adapter: str) -> bool:
    """Return whether `ClaudeCode` serves `adapter`: its preflight makes the `PREFLIGHT_CALLS` live checks, whatever it declares."""
    return adapter_class(adapter) is ClaudeCode


def unsupported_surface(adapter: str, surface: Surface) -> list[str]:
    """Return each part of `surface` that `adapter` cannot run, in contract order: `tool X`, `mcp_config X`, `agent X`, `companion X`."""
    tools = capabilities(adapter).surface_tools
    if tools is None:
        return []
    return [*(f"tool {tool}" for tool in surface.tools if tool not in tools),
            *([f"mcp_config {surface.mcp_config}"] if surface.mcp_config is not None else []),
            *(f"agent {agent}" for agent in surface.agents), *(f"companion {root}" for root in surface.companions)]


def surface_hint(surface: Surface) -> str:
    """Return the fix that names each adapter that runs every part of `surface`."""
    return run_with(name for name in ADAPTERS if not unsupported_surface(name, surface))


def adapter_class(adapter: str) -> type[Transport]:
    """Return the class that serves `adapter`. Raise `ValueError` for a name that is not `claude`, `codex`, or `command`."""
    match adapter:
        case "claude":
            return ClaudeCode
        case "codex":
            return Codex
        case "command":
            return Command
        case _:
            raise ValueError(f"unknown adapter {adapter!r}")


_LONG_OR_EQUALS = re.compile(r"(-[^=]*=|[A-Za-z_][A-Za-z0-9_]*=)(.*)", re.DOTALL)
_SHORT_ATTACHED = re.compile(r"(-[A-Za-z])(/.*)", re.DOTALL)


def _split(argument: str) -> tuple[str, str]:
    """Split `--option=value`, `NAME=value`, and `-rVALUE` (absolute value) into prefix and value. Any other argument is all value."""
    found = _LONG_OR_EQUALS.fullmatch(argument) or _SHORT_ATTACHED.fullmatch(argument)
    return (found.group(1), found.group(2)) if found is not None else ("", argument)


def command_paths(command: tuple[str, ...]) -> list[str]:
    """Return absolute paths, including file names attached to flags."""
    return [name for _, name in map(_split, command) if Path(name).is_absolute()]


def _command(value: object, root: Path, *, path_only: bool = False, offline: bool = False) -> tuple[str, ...]:
    if not isinstance(value, list) or not value:
        raise ValueError("harness command must be a nonempty argument array, not a shell string")
    parts = [string(item, "command argument") for item in cast(list[object], value)]
    if offline:
        return tuple(parts)
    executable = shutil.which(parts[0])
    if executable is None:
        candidate = root / parts[0]
        if path_only:
            raise CodedError("harness-missing", f"the `{parts[0]}` executable is not on PATH; install it and log in, "
                             + "or choose the other harness with --harness")
        if not os.path.isfile(candidate):  # Unlike Path.is_file, it is False for a name that is too long.
            raise ValueError("harness executable is unavailable")
        executable = str(candidate)
    parts[0] = str(Path(executable).absolute())
    for index, argument in enumerate(parts[1:], 1):
        prefix, name = _split(argument)
        path = root / name
        if (prefix or not argument.startswith("-")) and os.path.isfile(path):
            parts[index] = prefix + str(path.absolute())
    return tuple(parts)


def command_digest(argv: list[str]) -> str:
    root = Path.cwd()
    parts = _command(argv, root, offline=True)
    values = (name for prefix, name in map(_split, parts[1:]) if prefix or not name.startswith("-"))
    relative = any(not Path(name).is_absolute() for name in (parts[0], *values))
    return digest({"root": str(root) if relative else None, "argv": parts})


def file_digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@dataclass(frozen=True)
class Role:
    adapter: str
    model: str
    command: tuple[str, ...]
    identity: str
    options: ClaudeOptions = ClaudeOptions()

    def fingerprint(self, hash_file: Callable[[Path], str] = file_digest) -> str:
        # Unlike Path.is_file, os.path.isfile is False for a name that is too long.
        files: dict[str, tuple[str, str]] = {}
        for part in command_paths(self.command):
            if os.path.isfile(part):
                path = Path(part).resolve()
                files[part] = str(path), hash_file(path)
        options = self.options.data()
        return digest({"adapter": self.adapter, "model": self.model, "command": self.command,
                       "identity": self.identity, "files": files}
                      | ({"options": options} if options else {}))

    def frozen(self, hash_file: Callable[[Path], str]) -> dict[str, object]:
        """Return the identity that a run record freezes. The fingerprint covers every option, and `effort` is also readable."""
        return {"adapter": self.adapter, "model": self.model, "fingerprint": self.fingerprint(hash_file),
                **({} if self.options.effort is None else {"effort": self.options.effort})}

    def create(self, budget: Budget, checkpoint: Callable[[], None], out: Path | None = None,
               login: ClaudeLogin | None = None, surface: Surface | None = None,
               files: Mapping[str, str] | None = None) -> Transport:
        if self.adapter == "claude":
            return ClaudeCode(self.model, budget, checkpoint, Path(self.command[0]), out, login, self.options, surface, files)
        return (Codex(self.model, budget, checkpoint, self.command[0], self.options.effort,
                      agents=surface is not None and "Agent" in surface.tools) if self.adapter == "codex"
                else Command(self.command, self.model, budget, checkpoint))


def role_values(path: Path | None) -> tuple[dict[str, dict[str, object]], Path]:
    document = read(path) if path is not None else {"schema_version": 1}
    if type(document.get("schema_version")) is not int or document["schema_version"] != 1:
        raise ValueError("unsupported harness configuration version")
    overrides = mapping(document.get("roles", {}))
    if set(overrides) - {*ROLES, "simulator"}:
        raise ValueError("unknown harness role")
    defaults = {key: value for key, value in document.items() if key not in {"schema_version", "roles"}}
    named = [*ROLES, *(["simulator"] if "simulator" in overrides else [])]
    values = {name: defaults | mapping(overrides.get(name, {})) for name in named}
    if unnamed := [name for name, value in values.items() if "adapter" not in value]:
        raise CodedError("harness-required", f"the harness configuration names no adapter for role {', '.join(unnamed)}, and the "
                         + f"runner has no default; set adapter to {' or '.join(ADAPTERS)} for each role or at the top level")
    return values, path.resolve().parent if path is not None else Path.cwd()


def file_measurement(values: dict[str, dict[str, object]], root: Path, model: str | None) -> dict[str, object]:
    """Bind the same role declarations we parsed, including the base for relative commands. Keep argv private."""
    roles = {name: {"adapter": role["adapter"], "model": role.get("model", model), "effort": role.get("effort")}
             for name, role in values.items()}
    return {"harness": CONFIG_SELECTION, "model": model, "roles": roles,
            "harness_config": digest({"root": str(root), "roles": values})}


@dataclass(frozen=True)
class OfflineRole:
    adapter: str
    model: str | None
    command: tuple[str, ...]
    identity: str
    options: ClaudeOptions = ClaudeOptions()


def parse_role_offline(value: dict[str, object], root: Path) -> OfflineRole:
    """Validate one role without selecting a model or resolving its command."""
    if "isolation" in value:
        if value["isolation"] == "nono":
            raise CodedError("nono-removed", NONO_REMOVED)
        raise CodedError("isolation-removed", "the role key `isolation` is removed; delete it from the harness configuration")
    if set(value) - {"adapter", "command", "identity", "model", *OPTION_FIELDS}:
        raise ValueError("unknown harness role configuration field")
    adapter = value.get("adapter")
    selected_model = string(value["model"], "role model") if "model" in value else None
    if adapter == "codex" and set(value) - {"adapter", "model", *OPTION_FIELDS}:
        raise ValueError("Codex role accepts only adapter, model, and effort")
    options = role_options(cast(str, adapter), value) if adapter in ADAPTERS else ClaudeOptions()
    if adapter == "codex":
        return OfflineRole("codex", selected_model, _command(["codex"], root, offline=True), CODEX_IDENTITY, options)
    if adapter == "claude":
        if set(value) - {"adapter", "model", "command", *OPTION_FIELDS}:
            raise ValueError("Claude role accepts only adapter, model, command, effort, sandbox_read, "
                             + "and sandbox_seconds")
        parts = value.get("command", ["claude"])
        if not isinstance(parts, list) or len(cast(list[object], parts)) != 1:
            raise ValueError("Claude command must name only the executable")
        return OfflineRole("claude", selected_model, _command(cast(list[object], parts), root, offline=True),
                           CLAUDE_IDENTITY, options)
    if adapter != "command":
        raise ValueError("harness adapter must be codex, claude, or command")
    return OfflineRole("command", selected_model, _command(value.get("command"), root, offline=True),
                       string(value.get("identity"), "adapter identity"))


def parse_role(value: dict[str, object], model: str, root: Path, *, path_only: bool = False) -> Role:
    parsed = parse_role_offline(value, root)
    selected_model = parsed.model if parsed.model is not None else string(model, "role model")
    # Codex has no command setting. Never infer an install from a file beside the role configuration.
    requires_path = parsed.adapter == "codex" or (path_only and parsed.adapter != "command")
    command = _command(list(parsed.command), root, path_only=requires_path)
    return Role(parsed.adapter, selected_model, command, parsed.identity, parsed.options)


def check_capabilities(task: str, judge: str, *, conversation: bool, capture: bool) -> None:
    """Check the task and judge roles. A role outside `ADAPTERS` declares nothing."""
    if conversation and task in ADAPTERS and not capabilities(task).conversation:
        raise CodedError("journey-unsupported", JOURNEY_UNSUPPORTED + run_with(supporting("conversation")))
    if capture and judge in ADAPTERS and not capabilities(judge).capture:
        raise CodedError("contract-capture-unsupported", CAPTURE_UNSUPPORTED + run_with(supporting("capture")))
