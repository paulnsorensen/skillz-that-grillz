from __future__ import annotations

import contextlib
import shutil
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from functools import cache, partial
from pathlib import Path
from typing import cast, final

from skillz_experiments._candidate import Candidate
from skillz_experiments._cases import Case, CodedError, digest, mapping, string
from skillz_experiments._contract import Contract, Grader, Surface
from skillz_experiments.evaluation import CheckMemo, CheckResult, evaluate
from skillz_experiments._budget import Budget
from skillz_experiments.harness._claude import ClaudeLogin, ClaudeOptions, resolve_read_roots
from skillz_experiments.harness._claude._preflight import PREFLIGHT_CALLS
from skillz_experiments.harness._control import control_trial
from skillz_experiments.harness._executable import installed_cli
from skillz_experiments.harness._prerequisites import prerequisites
from skillz_experiments.harness._roles import (ADAPTERS, BUILTIN_ADAPTERS, ROLES, Role, capabilities, check_capabilities,
                                               command_digest, command_paths, file_digest, file_measurement, parse_role,
                                               parse_role_offline, require_harness, role_options, role_values,
                                               runs_claude_preflight, surface_hint, unsupported_surface)
from skillz_experiments.harness._routing import route_trial
from skillz_experiments.harness._spend import run_receipts, run_spend
from skillz_experiments.harness._steps import journey_steps
from skillz_experiments.harness._stops import EnvironmentDiffers, severity
from skillz_experiments.harness._transport import Transport


@dataclass(frozen=True)
class Configuration:
    roles: dict[str, Role]
    source: Path | None = None
    measurement: dict[str, object] | None = None
    _binding: tuple[dict[str, Role], str] | None = field(default=None, kw_only=True, repr=False, compare=False)

    @classmethod
    def _measured(cls, roles: dict[str, Role], measurement: dict[str, object] | None, source: Path | None = None) -> Configuration:
        # Roles are frozen, but both dictionaries can change independently after construction.
        return cls(roles, source, measurement, _binding=(roles.copy(), digest(measurement)))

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
        return cls._measured(roles, file_measurement(values, root, model), path.resolve() if path is not None else None).for_target(target)

    @staticmethod
    def preview_file(path: Path, model: str | None = None, *, require_conversation: bool = False,
                     require_capture: bool = False) -> tuple[ClaudeOptions, dict[str, object]]:
        values, root = role_values(path)
        roles = {name: parse_role_offline(value, root) for name, value in values.items()}
        check_capabilities(roles["task"].adapter, roles["judge"].adapter,
                           conversation=require_conversation, capture=require_capture)
        return roles["task"].options, file_measurement(values, root, model)

    @staticmethod
    def measurement_flags(adapter: str | None, model: str | None, judge_model: str | None, options: ClaudeOptions,
                          command: list[str] | None = None, *, require_conversation: bool = False,
                          require_capture: bool = False) -> dict[str, object]:
        """Use effective defaults, not the spelling of the flags. Do not resolve or expose an executable."""
        if adapter is not None:
            check_capabilities(adapter, adapter, conversation=require_conversation, capture=require_capture)
        return {"model": model, "judge_model": judge_model or model, "harness": adapter, "effort": options.effort,
                **options.data(), **({"command": command_digest(command)} if command is not None else {})}

    @staticmethod
    def options(adapter: str, value: Mapping[str, object], *, flags: bool = False) -> ClaudeOptions:
        """Read the role options in `value`: see `role_options`. The run slice uses this one seam."""
        return role_options(adapter, value, flags=flags)

    @classmethod
    def single(cls, adapter: str | None, model: str, options: ClaudeOptions | None = None, *,
               target: Path | None = None) -> Configuration:
        """Use one built-in for all roles. The judge also simulates journey replies."""
        if (adapter := require_harness(adapter, BUILTIN_ADAPTERS)) not in BUILTIN_ADAPTERS:
            raise ValueError("harness must be claude or codex")
        role = parse_role({"adapter": adapter, **({} if options is None else options.data())}, model, Path.cwd(),
                          path_only=True)
        measurement = cls.measurement_flags(role.adapter, role.model, None, role.options)
        return cls._measured({name: role for name in ROLES}, measurement).for_target(target)

    @classmethod
    def command(cls, argv: list[str], model: str) -> Configuration:
        """Use one command for every role. The run identity also pins the resolved executable."""
        role = parse_role({"adapter": "command", "command": argv, "identity": f"command-{Path(argv[0] if argv else '').name}"},
                          model, Path.cwd())
        return cls._measured({name: role for name in ROLES}, cls.measurement_flags("command", model, None, role.options, argv))

    @classmethod
    def split(cls, adapter: str, model: str, judge_model: str | None,
              options: ClaudeOptions | None = None, *, target: Path | None = None) -> Configuration:
        """Use one built-in for all roles, with an optional separate judge model."""
        configuration = cls.single(adapter, model, options, target=target)
        if judge_model is None or judge_model == model:
            return configuration
        judge = replace(configuration.roles["judge"], model=string(judge_model, "role model"))
        measurement = cls.measurement_flags(judge.adapter, model, judge.model, judge.options)
        return cls._measured(configuration.roles | {"judge": judge}, measurement)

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
        # Only command resolution can change the measured roles without invalidating the review.
        measurement = self.measurement if self._binding == (self.roles, digest(self.measurement)) else None
        return self._measured(roles, measurement, self.source)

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
        """Budget the Bash and Read probes per Claude role (gh-176), not per declared capability."""
        roles = cast(Mapping[str, object], identity).values() if isinstance(identity, Mapping) else ()
        adapters = [cast(Mapping[str, object], role).get("adapter") for role in roles if isinstance(role, Mapping)]
        claude = sum(1 for adapter in adapters if adapter in BUILTIN_ADAPTERS and runs_claude_preflight(cast(str, adapter)))
        return PREFLIGHT_CALLS * claude

    def judge_captures(self) -> bool:
        """Return whether the judge role can show capture files to the judge."""
        return capabilities(self.roles["judge"].adapter).capture

    def create(self, model: str, budget: Budget, checkpoint: Callable[[], None], out: Path | None = None,
               surface: Surface | None = None, files: Mapping[str, str] | None = None, *,
               graders: Mapping[str, Grader] | None = None) -> Harness:
        _ = model
        return Harness(self, budget, checkpoint, out, surface, files, graders=graders)


@final
class Harness:
    def __init__(self, configuration: Configuration, budget: Budget, checkpoint: Callable[[], None],
                 out: Path | None = None, surface: Surface | None = None, files: Mapping[str, str] | None = None, *,
                 graders: Mapping[str, Grader] | None = None) -> None:
        """`surface` and `files` (the seed candidate files) reach the task role only. The task adapter must run each surface part."""
        task = configuration.roles["task"].adapter
        if surface is not None and (parts := unsupported_surface(task, surface)):
            raise CodedError("contract-surface-unsupported", f"the {task} task role cannot run the contract surface "
                             + f"part(s) {', '.join(parts)}; {surface_hint(surface)}")
        self._graders = {kind: g for kind, g in (graders or {}).items() if g.commands()}
        self.configuration = configuration
        self.identity = configuration.identity()
        self.transports: dict[str, Transport] = {}
        self.receipts = partial(run_receipts, self.transports)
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
        """Run free checks before paid preflight. Only a matching Claude fingerprint and environment
        can reuse a live pass. Isolation and prerequisite probes always run, including on resume.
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
        checks = prerequisites(self.transports["task"], self._graders, evidence)
        for name, adapter in sorted(self.transports.items(), key=lambda item: self.configuration.roles[item[0]].adapter == "claude"):
            if name in evidence:
                continue
            kept = passes.get(name)
            if name in reuse_keys and keys.get(name) == reuse_keys[name] and adapter.resume(kept):
                evidence[name] = kept
                continue
            evidence[name] = adapter.preflight()
        self.run_facts = {key: value for name, adapter in self.transports.items()
                          for key, value in adapter.run_facts(mapping(evidence[name])).items()}
        live = sum(cast(int, mapping(item).get("live_calls", 0)) for item in evidence.values())
        return {"roles": evidence, "environment_hash": digest(evidence), "live_calls": live, "reuse_keys": reuse_keys, **checks}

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
        grader = candidate.contract.kinds.get(case.kind)
        check_capabilities(task, self.configuration.roles["judge"].adapter, conversation=case.journey is not None,
                           capture=grader is not None and bool(grader.capture))
        return evaluate(self.transports["task"], self.transports["judge"], candidate, case, holdout=holdout, checks=checks, blind=blind,
                        simulator=self.transports.get("simulator"), steps=journey_steps(capabilities(task).steps if task in ADAPTERS else None))

    def route(self, prompt: str, catalog: tuple[Candidate, Mapping[str, str]]) -> dict[str, object]:
        """Run one routing trial. See `route_trial`."""
        self._unchanged()
        return route_trial(self.configuration.roles["task"].adapter, self.transports["task"], prompt, catalog)

    def control(self, case: Case, *, contract: Contract, prompt: str | None = None, holdout: bool = False,
                checks: CheckMemo) -> dict[str, object]:
        """Run `case` with no skill staged, under the grader of `contract`. See `control_trial`."""
        self._unchanged()
        return control_trial(self.configuration.roles["task"].adapter, self.transports["task"], self.transports["judge"],
                             contract, case, prompt=prompt, holdout=holdout, checks=checks, simulator=self.transports.get("simulator"))

    def spend(self) -> dict[str, object]:
        """Return the cost of every call so far. See `run_spend`."""
        return run_spend(self.transports)

    def invoke(self, prompt: str, candidate: Candidate | None = None, case: Case | None = None,
               *, holdout: bool = False, schema: dict[str, object] | None = None) -> dict[str, object]:
        self._unchanged()
        return self.transports["reflection"].invoke(prompt, candidate, case, holdout=holdout, schema=schema)
