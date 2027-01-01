"""Resume checks: frozen statistics, the run lock, the private directory, and config pins.
"""
from __future__ import annotations

import errno
import fcntl
import os
import stat
from collections.abc import Mapping
from pathlib import Path
from typing import TextIO, cast

from skillz_experiments._cases import CodedError, mapping
from skillz_experiments._contract import Contract
from skillz_experiments.gate import DEFAULT_STATISTICS, Statistics
from skillz_experiments.harness import CONFIGURED_SELECTIONS, NONO_REMOVED, Configuration, check_selection, stop_kind
from skillz_experiments.run._attainable import no_gain_stop
from skillz_experiments.run._baseline import baseline_finished, too_easy_stop
from skillz_experiments.run._record_fields import judge_flag, text_field
from skillz_experiments.run._signals import unscorable_stop
from skillz_experiments.run._state import HarnessName
from skillz_experiments.run._stop import Stop
from skillz_experiments.search import Edit

_OPTION_FLAGS = (("--effort", "effort"), ("--sandbox-read", "sandbox_read"), ("--sandbox-seconds", "sandbox_seconds"))
AUTO_TOKEN_THRESHOLDS = {"min_token_saving": 0.03, "max_quality_loss": 0.01}


def host_not_ready(report: dict[str, object]) -> Stop:
    return Stop("host-not-ready", "fix each failed host check, then call run again; no model call ran", report)


def select_install(configuration: Configuration, target: Path) -> Configuration:
    """Keep a failed manager lookup as a free host check, even when a draft is already present."""
    try:
        return configuration.for_target(target)
    except CodedError as error:
        if error.code != "harness-missing" or error.details is None:
            raise
        raise host_not_ready(dict(error.details)) from None


def resolve_statistics(contract: Contract, given: Mapping[str, float]) -> Statistics:
    """Return each threshold from the CLI flag, else the contract, else the built-in default.

    `min_token_saving` without `max_quality_loss` raises `ValueError`: `promote-cheaper` needs a quality-loss bound.
    """
    resolved = Statistics.parse({**DEFAULT_STATISTICS.data(), **(contract.statistics or {}), **given})
    if resolved.min_token_saving is not None and resolved.max_quality_loss is None:
        raise ValueError("--min-token-saving needs --max-quality-loss (or the contract max_quality_loss): "
                         + "promote-cheaper needs a quality-loss bound")
    return resolved


def statistics_flag(name: str) -> str:
    return "--" + name.replace("_", "-")


def check_statistics_flags(statistics: Mapping[str, float] | None) -> dict[str, float]:
    """Check each statistics flag of the caller and return the accepted values."""
    accepted: dict[str, float] = {}
    for name, value in (statistics or {}).items():
        if name not in Statistics.flags():
            allowed = ", ".join(statistics_flag(flag) for flag in Statistics.flags())
            raise ValueError(f"unknown statistics flag: {name}; allowed: {allowed}")
        try:
            checked = Statistics.declared({name: value})[name]
        except ValueError as error:
            raise ValueError(f"{statistics_flag(name)} {str(error).removeprefix(f'statistics {name} ')}") from None
        accepted[name] = cast(float, checked)
    return accepted


def frozen_statistics(record: dict[str, object]) -> Statistics:
    """Return the frozen thresholds.

    A well-formed map that lacks fields of a newer runner stops as `run-schema-old`. A malformed map is tampering.
    This checks shape only: the record does not bind the values to the contract or to the CLI flags.
    """
    recorded = record.get("statistics")
    try:
        declared = Statistics.declared(recorded)
    except ValueError:
        raise Stop("run-record-tampered", "the recorded statistics are malformed; create a new run", {}) from None
    if set(Statistics.names()) - set(declared):
        raise CodedError("run-schema-old", "the run record lacks statistics fields of a newer runner; "
                         + "start a new run with `skillz-experiment run`")
    return Statistics.parse(recorded)


def implicit_token_policy(record: dict[str, object]) -> dict[str, object] | None:
    """Read the approved policy, never infer it for a historical record."""
    policy = mapping(record.get("estimate", {})).get("default_token_phase")
    if not isinstance(policy, dict) or record.get("plan_mode") != "search":
        return None
    policy = cast(dict[str, object], policy)
    return policy if policy.get("status") == "planned" else None


def search_statistics(record: dict[str, object], statistics: Statistics) -> Statistics:
    """Apply only the frozen default token policy to the search statistics."""
    frozen = _frozen_fields(record) or {}
    policy = implicit_token_policy(record)
    requires_implicit_policy = (record.get("plan_mode") == "search"
                                and record.get("objective") in ("tokens", "quality-then-tokens")
                                and statistics.min_token_saving is None)
    if policy is None and "default_token_phase" not in frozen and not requires_implicit_policy:
        return statistics
    if (policy is None or frozen.get("default_token_phase") != AUTO_TOKEN_THRESHOLDS
            or any(policy.get(name) != value for name, value in AUTO_TOKEN_THRESHOLDS.items())
            or policy.get("observed_loss_allowed") is not False
            or record.get("objective") != "quality-then-tokens"
            or statistics.token_rule or statistics.max_quality_loss is not None):
        raise Stop("run-record-tampered", "the recorded default token policy differs from the approved policy; create a new run", {})
    return Statistics.parse(statistics.data() | AUTO_TOKEN_THRESHOLDS)


def _config_differs(field: str) -> CodedError:
    return CodedError("run-config-differs", f"{field} differs from the frozen record; resume with the first-run value or create a new run")


def require_private(out: Path) -> None:
    """Stop unless `out` is a real directory, owned by this user, that no other user can enter."""
    status = out.lstat()
    if not stat.S_ISDIR(status.st_mode):
        raise CodedError("out-unsafe", f"{out} is not a plain directory; use a private directory from `mktemp -d`")
    if status.st_uid != os.getuid() or status.st_mode & 0o077:
        raise CodedError("out-unsafe", f"{out} must be owned by you and closed to other users (mode 0700); "
                         + "use a private directory from `mktemp -d`")
    if os.path.lexists(out / "comparison.json"):
        raise CodedError("partial-run", "a cut comparison cannot resume or start a study; use a fresh directory")


def require_run_directory(out: Path) -> None:
    """Stop unless `out` is private and holds no `need` record: a measurement run never continues a `need` run."""
    require_private(out)
    if (out / "need.json").exists():
        raise CodedError("need-run-closed", f"{out} holds a `need` run; give `run` its own directory from `mktemp -d`")


def claim(lock: TextIO, command: str) -> None:
    """Take the run lock of a directory, or stop when another run holds it."""
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise Stop("run-in-progress", "another run holds this run directory",
                   {"next": f"wait for the other run to finish, then call {command} again"}) from None


def _login_stop(record: dict[str, object]) -> Stop:
    """Use only known reason tags. Older close messages can contain a private login path."""
    match record.get("close_failure"):
        case {"code": "credential-changed", "message": str(text)} if text.startswith("refresh-not-restored: "):
            reason = "The runner could not safely restore the replacement Claude login file."
        case {"code": "credential-changed", "message": str(text)} if text.startswith("login-unverified: "):
            reason = "The runner could not verify the Claude login link or its target."
        case _:
            reason = "The reason for the Claude login change is unknown."
    calls = record.get("calls")
    spent = "Recorded call count unavailable"
    if type(calls) is int and calls >= 0:
        spent = f"{calls} recorded call" if calls == 1 else f"{calls} recorded calls"
    return Stop("run-terminated", f"The run stopped with credential-changed. {spent}. {reason} "
                + "This interrupted run is diagnostic only.",
                {"next": "Check provider charges. Log in again with `claude`, then start a new run in a new directory",
                 "failure_code": "credential-changed"})


def refuse_terminated(record: dict[str, object]) -> None:
    """Stop when the run record has a terminal code."""
    stopped = record.get("failure_code")
    if stop_kind(stopped) == "terminal":
        if stopped == "credential-changed":
            raise _login_stop(record)
        raise Stop("run-terminated", f"the run stopped with {stopped}; start a new run directory",
                   {"next": "start a new run in a new directory", "failure_code": stopped})


def refuse_too_easy(record: dict[str, object], out: Path, *, tokens: bool = False, nominated: bool = False) -> None:
    """Raise the `cases-too-easy`, `cases-unscorable`, or `cases-gain-unreachable` stop of the headroom pass again from the record.

    No model call runs. With `tokens`, the token objective, a saturated family does not stop the run; an unscorable case still does.
    A token or `nominated` run skips the gain check: a cheaper tie can promote, and `--nominate-on` replaces on any non-reject verdict.
    A record without an `attainable` entry skips it too.

    The message comes from the recorded headroom block, and the baseline report comes from `report.json` in `out`.
    A run that died before it recorded `failure` still resumes with the same stop.
    """
    headroom = record.get("headroom")
    if not isinstance(headroom, dict):
        return
    block = cast(dict[str, object], headroom)
    if block.get("verdict") == "too-easy" and not tokens:
        raise too_easy_stop(record, out)
    if block.get("verdict") == "unscorable":
        raise unscorable_stop(block)
    reach = block.get("attainable")
    if not tokens and not nominated and isinstance(reach, dict) and cast(dict[str, object], reach).get("state") == "impossible":
        raise no_gain_stop(block)


def open_lock(out: Path) -> TextIO:
    """Open `run.lock` without following a symlink."""
    try:
        descriptor = os.open(out / "run.lock", os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    except OSError as error:
        if error.errno in (errno.ELOOP, errno.EMLINK):
            raise CodedError("out-unsafe", f"{out / 'run.lock'} is a symlink; remove it or use a new directory") from None
        raise
    return os.fdopen(descriptor, "w")


def refuse_nono(record: dict[str, object]) -> None:
    """Stop a resume of a run that recorded the removed nono backend. Older records of the default backend stay readable."""
    if record.get("isolation") == "nono":
        raise CodedError("nono-removed", NONO_REMOVED)


def check_val_policy(record: dict[str, object], requested: str | None) -> None:
    if requested is not None and requested != record.get("val_policy", "full"):
        raise _config_differs("--val-policy")


def check_resume(record: dict[str, object], target: Path, edit: Edit | None, repeats: int | None,
                  seed: int | None, model: str, adapter: HarnessName | None, given: Mapping[str, object],
                  configured: bool, judge_model: str | None, history: bool | None = None,
                  val_policy: str | None = None) -> None:
    """Stop when a resume names another model, judge model, adapter, target, edit, repeats, seed, role option, or history
    setting than the first run. A resume that omits `judge_model` or `history` keeps the recorded value.
    A run that froze a harness configuration resumes only with a configuration.
    """
    check_val_policy(record, val_policy)
    if text_field(record, "model") != model:
        raise _config_differs("--model")
    if judge_model is not None and judge_model != (judge_flag(record) or text_field(record, "model")):
        raise _config_differs("--judge-model")
    recorded_adapter = text_field(record, "adapter")
    if recorded_adapter in CONFIGURED_SELECTIONS and "harness" not in record:
        raise CodedError("run-record-tampered", "the run record lacks its frozen harness identity; create a new run")
    lost_configuration = recorded_adapter in CONFIGURED_SELECTIONS and not configured
    crossed_configuration = recorded_adapter != adapter and bool({recorded_adapter, adapter} & CONFIGURED_SELECTIONS)
    if lost_configuration or crossed_configuration:
        raise CodedError("harness-changed", "the harness selection differs from the frozen record; "
                         + "resume with the same --harness-config or --harness command --command, or create a new run")
    if recorded_adapter != check_selection(adapter, configured):
        raise _config_differs("--harness")
    # A finished baseline that took no `--repeats` has not frozen them: `approve_search` records the repeats of a resume.
    open_repeats = baseline_finished(record) and record.get("repeats_given") is not True
    for flag, value, field in ("--edit", edit, "edit"), ("--repeats", repeats, "repeats"), ("--seed", seed, "split_seed"):
        if value is not None and value != record.get(field) and not (open_repeats and flag == "--repeats"):
            raise _config_differs(flag)
    recorded = Configuration.options(recorded_adapter, mapping(record.get("harness_options", {})))
    for flag, field in _OPTION_FLAGS:
        if field in given and given[field] != getattr(recorded, field):
            raise _config_differs(flag)
    if str(target.resolve()) != record.get("target_root"):
        raise _config_differs("the target skill directory")
    if history is not None and history != record.get("history"):
        raise _config_differs("--history" if history else "--no-history")


_ABSENT = object()


def _frozen_fields(record: Mapping[str, object]) -> Mapping[str, object] | None:
    """Return the compatibility fields of `record`, or None when it has no well-formed, nonempty fingerprint."""
    found = record.get("compatibility")
    if not isinstance(found, Mapping):
        return None
    fields = cast(Mapping[str, object], found).get("fields")
    return cast(Mapping[str, object], fields) if isinstance(fields, Mapping) and fields else None


def compare(a: Mapping[str, object], b: Mapping[str, object]) -> tuple[str, ...]:
    """Name each compatibility field that differs between two run records, sorted.

    Return `("missing-fingerprint",)` when either record has none. An empty tuple means the runs are comparable.
    """
    left, right = _frozen_fields(a), _frozen_fields(b)
    if left is None or right is None:
        return ("missing-fingerprint",)
    return tuple(sorted(name for name in left.keys() | right.keys()
                        if left.get(name, _ABSENT) != right.get(name, _ABSENT)))


def check_statistics(statistics_given: Mapping[str, float], frozen: Statistics) -> None:
    """Stop when a resume, or a call on a completed run, names another statistics threshold than the first run."""
    for name, value in statistics_given.items():
        if value != getattr(frozen, name):
            raise _config_differs(statistics_flag(name))
