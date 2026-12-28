from __future__ import annotations

import contextlib
import shutil
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from functools import cache
from pathlib import Path
from typing import cast, final

from skillz_experiments._candidate import Candidate
from skillz_experiments._cases import Case, CodedError, digest, mapping, string
from skillz_experiments._contract import Contract, Surface
from skillz_experiments.evaluation import CheckMemo, CheckResult, evaluate
from skillz_experiments._budget import Budget
from skillz_experiments.harness._claude import ClaudeLogin, ClaudeOptions, resolve_read_roots
from skillz_experiments.harness._claude._preflight import PREFLIGHT_CALLS
from skillz_experiments.harness._capabilities import run_with
from skillz_experiments.harness._control import control_trial
from skillz_experiments.harness._executable import installed_cli
from skillz_experiments.harness._roles import (ADAPTERS, BUILTIN_ADAPTERS, ROLES, Role, capabilities, command_paths,
                                               file_digest, parse_role, parse_role_offline, role_values, runs_claude_preflight,
                                               role_options, supporting, surface_hint, unsupported_surface)
from skillz_experiments.harness._steps import journey_steps
from skillz_experiments.harness._stops import EnvironmentDiffers, severity
from skillz_experiments.harness._transport import Transport

JOURNEY_UNSUPPORTED = "a journey case needs a task transport that can hold a conversation; "
CAPTURE_UNSUPPORTED = "the selected kind declares capture, and the judge role cannot show capture files to the judge; "


@dataclass(frozen=True)
class Configuration:
    roles: dict[str, Role]
    source: Path | None = None

    @classmethod
    def load(cls, path: Path | None, model: str | None, *, target: Path | None = None) -> Configuration:
        """Read the role file at `path`. `model` is the model of each role that names none; with None, every role must name one."""
        values, root = role_values(path)
        blank = [name for name, value in values.items()
                 if not isinstance(selected := value.get("model", model), str) or not selected.strip()]
        if blank:
            raise CodedError("usage", f"the harness configuration names no valid model for role {', '.join(blank)}; "
                             + "set a nonempty model for each role in the file, or remove invalid model entries and pass --model")
        roles = {name: parse_role(value, model or "", root) for name, value in values.items()}
        return cls(roles, path.resolve() if path is not None else None).for_target(target)

    @classmethod
    def sizing_options_from_file(cls, path: Path, *, require_conversation: bool = False,
                                 require_capture: bool = False) -> ClaudeOptions:
        values, root = role_values(path)
        roles = {name: parse_role_offline(value, root) for name, value in values.items()}
        if require_conversation and not cls.supports_conversation(roles["task"].adapter):
            raise CodedError("journey-unsupported", JOURNEY_UNSUPPORTED + run_with(supporting("conversation")))
        if require_capture and not capabilities(roles["judge"].adapter).capture:
            raise CodedError("contract-capture-unsupported", CAPTURE_UNSUPPORTED + run_with(supporting("capture")))
        return roles["task"].options

    @classmethod
    def identity_from_file(cls, path: Path) -> dict[str, object]:
        """Return the adapter of each role in the role file, as the frozen identity shows it, without a model or executable check.

        `claude_preflight_calls` reads it, so an offline preview sizes the preflight like a live run.
        """
        values, root = role_values(path)
        return {name: {"adapter": parse_role_offline(value, root).adapter} for name, value in values.items()}

    @staticmethod
    def options(adapter: str, value: Mapping[str, object], *, flags: bool = False) -> ClaudeOptions:
        """Read the role options in `value`: see `role_options`. The run slice uses this one seam."""
        return role_options(adapter, value, flags=flags)

    @classmethod
    def single(cls, adapter: str, model: str, options: ClaudeOptions | None = None, *,
               target: Path | None = None) -> Configuration:
        """Return a configuration that runs every role on `claude` or `codex`, with the same `options`.
        The simulator role is absent: a journey case then uses the judge role as its simulator."""
        if adapter not in BUILTIN_ADAPTERS:
            raise ValueError("harness must be claude or codex")
        role = parse_role({"adapter": adapter, **({} if options is None else options.data())}, model, Path.cwd(),
                          path_only=True)
        return cls({name: role for name in ROLES}).for_target(target)

    @classmethod
    def command(cls, argv: list[str], model: str) -> Configuration:
        """Return a configuration that runs every role through one user command that speaks the adapter protocol.

        The identity names the executable, so a resume with another executable stops with `harness-changed`.
        """
        role = parse_role({"adapter": "command", "command": argv, "identity": f"command-{Path(argv[0] if argv else '').name}"},
                          model, Path.cwd())
        return cls({name: role for name in ROLES})

    @classmethod
    def split(cls, adapter: str, model: str, judge_model: str | None,
              options: ClaudeOptions | None = None, *, target: Path | None = None) -> Configuration:
        """Return `single(...)`, with the judge role on `judge_model` when it names another model than `model`.

        The task and reflection roles keep `model`. Every role uses the same adapter.
        """
        configuration = cls.single(adapter, model, options, target=target)
        if judge_model is None or judge_model == model:
            return configuration
        judge = replace(configuration.roles["judge"], model=string(judge_model, "role model"))
        return cls(configuration.roles | {"judge": judge})

    def for_target(self, target: Path | None) -> Configuration:
        """Without a candidate, keep the launcher inert. Check every role before running a manager."""
        if target is None:
            return self
        self.check_boundary(target)
        installed = self.installed()
        installed.check_boundary(target)
        return installed

    def installed(self) -> Configuration:
        """Resolve once per launcher before a standalone preflight or after checking the candidate boundary."""
        commands = {(adapter, path): (installed_cli(adapter, path),) for adapter, path in self.host_selections()}
        roles = {name: replace(role, command=commands[role.adapter, role.command[0]])
                 if role.adapter in BUILTIN_ADAPTERS else role for name, role in self.roles.items()}
        return replace(self, roles=roles)

    def check_boundary(self, target: Path) -> None:
        paths = [Path(argument) for role in self.roles.values() for argument in command_paths(role.command)]
        if self.source is not None:
            paths.append(self.source)
        if any(path.resolve().is_relative_to(target.resolve()) for path in paths):
            raise ValueError("harness configuration and commands must stay outside the candidate")

    def identity(self) -> dict[str, object]:
        hash_file = cache(file_digest)  # Share only within this check. A resume must read the files again.
        return {name: role.frozen(hash_file) for name, role in self.roles.items()}

    def sizing_options(self) -> ClaudeOptions:
        """Return the options that size a run: those of the task role. A role of another adapter has the defaults."""
        return self.roles["task"].options

    @classmethod
    def host_cli(cls, adapter: str, target: Path) -> str | None:
        """Check the launcher before the first host probe. Let the doctor report a missing CLI."""
        if shutil.which(adapter) is None:
            return None
        return cls.single(adapter, "doctor", target=target).roles["task"].command[0]

    def host_selections(self) -> list[tuple[str, str]]:
        """Check the same executables the built-in roles will launch. Command roles rely on their sandbox probe."""
        return sorted({(role.adapter, role.command[0]) for role in self.roles.values() if role.adapter in BUILTIN_ADAPTERS})

    def check_read_roots(self, out: Path | None) -> None:
        """Resolve the sandbox read roots of every role against `out`. Raise when a root is unusable."""
        for role in self.roles.values():
            _ = resolve_read_roots(role.options.sandbox_read, out)

    @staticmethod
    def supports_conversation(adapter: str) -> bool:
        """Return whether an adapter declares that it runs a journey in one live conversation."""
        return capabilities(adapter).conversation

    @staticmethod
    def claude_preflight_calls(identity: object) -> int:
        """Return the budgeted calls that a first preflight claims for the Claude roles of a frozen role identity.

        Each Claude role runs a Bash sandbox check and a Read file-access check (gh-176), `PREFLIGHT_CALLS` in all.
        A Codex or Command role claims none. The count follows the `ClaudeCode` class, not a declared capability.
        """
        roles = cast(Mapping[str, object], identity).values() if isinstance(identity, Mapping) else ()
        adapters = [cast(Mapping[str, object], role).get("adapter") for role in roles if isinstance(role, Mapping)]
        claude = sum(1 for adapter in adapters if adapter in BUILTIN_ADAPTERS and runs_claude_preflight(cast(str, adapter)))
        return PREFLIGHT_CALLS * claude

    def judge_captures(self) -> bool:
        """Return whether the judge role can show capture files to the judge."""
        return capabilities(self.roles["judge"].adapter).capture

    def create(self, model: str, budget: Budget, checkpoint: Callable[[], None], out: Path | None = None,
               surface: Surface | None = None, files: Mapping[str, str] | None = None) -> Harness:
        _ = model
        return Harness(self, budget, checkpoint, out, surface, files)


@final
class Harness:
    def __init__(self, configuration: Configuration, budget: Budget, checkpoint: Callable[[], None],
                 out: Path | None = None, surface: Surface | None = None, files: Mapping[str, str] | None = None) -> None:
        """`surface` and `files` (the seed candidate files) reach the task role only. The task adapter must run each surface part."""
        task = configuration.roles["task"].adapter
        if surface is not None and (parts := unsupported_surface(task, surface)):
            raise CodedError("contract-surface-unsupported", f"the {task} task role cannot run the contract surface "
                             + f"part(s) {', '.join(parts)}; {surface_hint(surface)}")
        self.configuration = configuration
        self.identity = configuration.identity()
        self.transports: dict[str, Transport] = {}
        self.login: ClaudeLogin | None = None
        self.run_facts: dict[str, object] = {}
        try:
            for name, role in configuration.roles.items():
                transport = role.create(budget, checkpoint, out, self.login, surface if name == "task" else None, files)
                transport.role = name
                self.transports[name] = transport
                if self.login is None:
                    self.login = transport.adopt_login()
        except (OSError, ValueError, RuntimeError):
            with contextlib.suppress(Exception):
                self.close()
            raise

    def _unchanged(self) -> None:
        if self.configuration.identity() != self.identity:
            raise CodedError("harness-changed", "harness executable or script differs from the frozen record")

    def preflight(self, recorded: dict[str, object] | None = None) -> dict[str, object]:
        """Run each role preflight. A Claude role reuses its recorded live pass when its reuse key is unchanged.

        The reuse key joins the role fingerprint and the Claude environment key. A changed key means that the
        runtime environment differs from the frozen record. It fails before any live call, so it costs nothing.
        A reused role still runs the free sandbox probe. Codex and Command roles always run, and they run first:
        a Codex effort that the model lacks then stops before a Claude role makes a live call.
        The observed Codex version sits in the evidence, so another version changes the environment hash.
        The caller compares that hash and stops with `environment-differs`. `run_facts` holds the facts that the
        adapters add to the run record, such as the observed Codex version.
        """
        self._unchanged()
        keys = mapping(recorded.get("reuse_keys", {})) if recorded else {}
        passes = mapping(recorded.get("roles", {})) if recorded else {}
        candidates = {name: adapter.reuse_key(mapping(self.identity[name])["fingerprint"])
                      for name, adapter in self.transports.items()}
        reuse_keys = {name: key for name, key in candidates.items() if key is not None}
        if any(name in keys and keys[name] != key for name, key in reuse_keys.items()):
            raise EnvironmentDiffers(
                "runtime environment differs from the frozen record; a changed executable, platform, or sandbox "
                + "setting causes this (a token variable does not, because the runner forwards none); "
                + "restore the first-run environment and resume. "
                + "A runner upgrade that changes the sandbox settings or the network probe also causes this; "
                + "restoring the environment cannot fix that case, so start a new run")
        evidence: dict[str, object] = {}
        for name, adapter in sorted(self.transports.items(), key=lambda item: self.configuration.roles[item[0]].adapter == "claude"):
            kept = passes.get(name)
            if name in reuse_keys and keys.get(name) == reuse_keys[name] and adapter.resume(kept):
                evidence[name] = kept
                continue
            evidence[name] = adapter.preflight()
        self.run_facts = {key: value for name, adapter in self.transports.items()
                          for key, value in adapter.run_facts(mapping(evidence[name])).items()}
        live = sum(cast(int, mapping(item).get("live_calls", 0)) for item in evidence.values())
        return {"roles": evidence, "environment_hash": digest(evidence), "live_calls": live, "reuse_keys": reuse_keys}

    def close(self) -> None:
        """Close every transport, then the shared Claude login once. Raise the most severe error.

        A terminal code ranks first, then any other error, then a notice code.
        """
        errors: list[Exception] = []
        for closer in [adapter.close for adapter in self.transports.values()] + ([self.login.close] if self.login else []):
            try:
                closer()
            except Exception as error:
                errors.append(error)
        if errors:
            raise min(errors, key=severity)

    def check_name(self, candidate: Candidate) -> None:
        """Stop when the task role cannot load the candidate under its name. It makes no model call."""
        self._unchanged()
        self.transports["task"].check_name(candidate)

    def check_candidate(self, candidate: Candidate) -> CheckResult:
        """Run the local contract check of the task role. It makes no model call."""
        self._unchanged()
        return self.transports["task"].check_candidate(candidate)

    def evaluate(self, candidate: Candidate, case: Case, *, holdout: bool = False,
                 checks: CheckMemo, blind: bool = False) -> dict[str, object]:
        self._unchanged()
        task = self.configuration.roles["task"].adapter
        declared = capabilities(task) if task in ADAPTERS else None  # A role outside ADAPTERS declares nothing.
        if case.journey is not None and declared is not None and not declared.conversation:
            raise CodedError("journey-unsupported", JOURNEY_UNSUPPORTED + run_with(supporting("conversation")))
        judge = self.configuration.roles["judge"].adapter
        if (judge in ADAPTERS and not capabilities(judge).capture
                and case.kind in candidate.contract.kinds and candidate.contract.kinds[case.kind].capture):
            raise CodedError("contract-capture-unsupported", CAPTURE_UNSUPPORTED + run_with(supporting("capture")))
        return evaluate(self.transports["task"], self.transports["judge"], candidate, case, holdout=holdout,
                        simulator=self.transports.get("simulator"), checks=checks, blind=blind,
                        steps=journey_steps(declared.steps if declared is not None else None))

    def control(self, case: Case, *, contract: Contract, prompt: str | None = None, holdout: bool = False,
                checks: CheckMemo) -> dict[str, object]:
        """Run `case` with no skill staged, under the grader of `contract`. See `control_trial`."""
        self._unchanged()
        return control_trial(self.configuration.roles["task"].adapter, self.transports["task"], self.transports["judge"],
                             contract, case, prompt=prompt, holdout=holdout, checks=checks, simulator=self.transports.get("simulator"))

    def invoke(self, prompt: str, candidate: Candidate | None = None, case: Case | None = None,
               *, holdout: bool = False, schema: dict[str, object] | None = None) -> dict[str, object]:
        self._unchanged()
        return self.transports["reflection"].invoke(prompt, candidate, case, holdout=holdout, schema=schema)
