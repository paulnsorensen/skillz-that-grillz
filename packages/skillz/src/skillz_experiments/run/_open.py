"""Open a recorded run: freeze its identities and compatibility fingerprint, and rebuild the approved budget.
"""
from __future__ import annotations

import math
import time
from collections.abc import Iterator, Sequence
from importlib.resources import files
from importlib.resources.abc import Traversable
from pathlib import Path
from typing import cast, get_args

from skillz_experiments._audit import GraderKind
from skillz_experiments._audit import identity as judge_identity
from skillz_experiments._budget import APPROVED_CALLS, JOURNEY_CALLS, SECONDS_PER_CALL, Budget, BudgetExhausted, ceilings
from skillz_experiments._candidate import Candidate
from skillz_experiments._cases import Case, CodedError, Split, digest, load_cases, mapping
from skillz_experiments._contract import RUBRIC_GRADERS, Contract, Grader, parse
from skillz_experiments._records import read
from skillz_experiments._seed import reviewed_graders
from skillz_experiments.harness import ClaudeOptions, Configuration
from skillz_experiments.run._multi_pass import check_unreviewed
from skillz_experiments.run._plan import VALIDATION_REPEATS, plan_estimate, preflight_calls, size_plan
from skillz_experiments.run._sizing import baseline_plan
from skillz_experiments.run._record_fields import (
    POST_GATE_PHASES, count_map, field, int_field, judge_flag, number_field, phase, text_field,
)
from skillz_experiments.run._stop import Stop

# Seconds that the wall clock may step back between prepare and resume, for example after an NTP step.
CLOCK_TOLERANCE = 5.0

# The modules whose source decides a score, next to every file in `gate/`. Follow a module when a later wave moves it into a slice.
# Trace rendering, bounds, and redaction shape the evidence that the journey judge sees.
SCORING_FILES = ("evaluation/_evaluator.py", "evaluation/_memo.py", "evaluation/_scoring.py", "evaluation/_trace.py",
                 "evaluation/_checks.py", "evaluation/_actions.py", "evaluation/_gate_step.py", "evaluation/_regex.py", "evaluation/_shell.py",
                 "evaluation/_words.py", "evaluation/_approval.py", "harness/_final_files.py", "harness/_steps.py", "_checks.py", "_graders.py", "_audit.py",
                 "_contract.py", "_redact.py")


def _source_files(root: Traversable, prefix: str = "") -> Iterator[tuple[str, str]]:
    for entry in sorted(root.iterdir(), key=lambda item: item.name):
        name = f"{prefix}{entry.name}"
        if entry.is_dir():
            yield from _source_files(entry, f"{name}/")
        elif name.endswith(".py"):
            yield name, entry.read_text()


def engine_hash() -> str:
    checkout = Path(__file__).parent.parent
    package = checkout if checkout.is_dir() else files("skillz_experiments")
    return digest(dict(_source_files(package)))


def check_engine(record: dict[str, object]) -> None:
    estimate, budget = mapping(field(record, "estimate")), mapping(field(record, "budget"))
    if "engine_hash" not in record or "seconds_per_call" not in estimate or "reserve_seconds" not in budget:
        raise ValueError("run was prepared by an older runner; create a new run")
    if record.get("phase") != "complete":
        _check_validation_policy(record)
    if record["engine_hash"] != engine_hash():
        raise ValueError("evaluator differs from the frozen record; create a new run")


def leakage_digest(package: Traversable) -> str:
    """Digest the source of the leakage check. A rule change decides which proposals get scored, so it starts a new cohort."""
    return digest({"search/_leakage.py": package.joinpath("search", "_leakage.py").read_text(encoding="utf-8")})


def scoring_digest(package: Traversable) -> str:
    """Digest the source of the scoring modules under `package`: every file in `gate/`, then `SCORING_FILES`.

    A scoring change gives a new digest. An edit to `search/`, `run/`, or `harness/` keeps it, except to the trace
    renderer `harness/_steps.py`.
    """
    sources = dict(_source_files(package.joinpath("gate"), "gate/"))
    sources.update({name: package.joinpath(name).read_text(encoding="utf-8") for name in SCORING_FILES})
    return digest(sources)


def judge_kind(contract: Contract) -> GraderKind:
    """Return `criteria` when a kind of `contract` uses a criteria-level rubric judge, else `audit`.

    A contract can declare an audit kind next to a rubric kind, but `run` refuses to score an audit kind
    (`contract-audit-unsupported` in `_plan.py`). So each judge that a run calls is a rubric judge.
    """
    return "criteria" if any(kind in RUBRIC_GRADERS for kind in contract.grader_types().values()) else "audit"


def frozen_inputs(record: dict[str, object], out: Path, configuration: Configuration | None) -> tuple[Contract, list[Case]]:
    """Check the frozen harness, contract, and dataset of `record`. Return the contract and all its cases.

    A factory can prepare a reviewed run without an executable. Check the frozen settings before
    accepting the first resolved harness, whether opened by `Session` or `approve_search`.
    """
    reviewed = "reviewed_plan" in record or "case_review" in record
    if configuration is not None:
        if reviewed and "harness" not in record:
            adapter = text_field(record, "adapter")
            options = Configuration.options(adapter, mapping(record.get("harness_options", {})))
            expected = Configuration.measurement_flags(adapter, text_field(record, "model"), judge_flag(record), options)
            if configuration.measurement != expected:
                raise CodedError("harness-changed", "harness settings differ from the reviewed plan; create a new run")
        identity = configuration.identity()
        if record.setdefault("harness", identity) != identity:
            raise CodedError("harness-changed", "harness configuration differs from the frozen record; create a new run")
    contract = parse(field(record, "contract"), text_field(record, "contract_source"))
    if contract.identity != text_field(record, "contract_hash"):
        raise ValueError("contract differs from the frozen record; create a new run")
    path = out / "cases.json"
    if digest(read(path)) != text_field(record, "dataset_hash"):
        raise ValueError("dataset differs from the frozen record")
    cases = load_cases(path, contract.grader_types())
    if record.get("partial") is True and (
            record.get("plan_mode") != "partial" or record.get("phase") != "prepared" or "reviewed_plan" in record
            or any(case.split == "holdout" or not case.eligible for case in cases)
            or sorted(case.identifier for case in cases) != record.get("selected_cases")):
        raise CodedError("run-record-tampered", "the frozen cases or phase differ from this named check")
    kinds = {case.kind for case in cases if case.eligible}
    if reviewed:
        if record.get("reviewed_graders") != reviewed_graders(contract, kinds):
            raise CodedError("review-changed", "grader or probe differs from the reviewed plan; create a new reviewed run")
    else:
        check_unreviewed(contract, kinds)
    return contract, cases


def trial_graders(record: dict[str, object], contract: Contract, cases: Sequence[Case]) -> dict[str, Grader]:
    """A deferred kind must not execute a probe in a development baseline."""
    defer = "reviewed_plan" in record and record["plan_mode"] == "baseline"
    return {case.kind: contract.grader(case.kind) for case in cases if not defer or case.split != "holdout"}


def freeze_identities(record: dict[str, object], seed: Candidate, model: str, configuration: Configuration | None,
                      judged: bool, contract: Contract) -> None:
    if configuration is not None:
        target = record.get("target_root")
        if not isinstance(target, str):
            raise ValueError("run lacks candidate boundary; create a new run")
        configuration.check_boundary(Path(target))
    if judged:
        judge_model = configuration.roles["judge"].model if configuration is not None else model
        _ = record.setdefault("judge_model", judge_model)
        expected = judge_identity(judge_model, judge_kind(contract))
        _ = record.setdefault("judge", expected)
        if record["judge"] != expected:
            raise ValueError("judge differs from the frozen record; create a new run")
    if seed.identity != text_field(record, "seed_hash"):
        raise ValueError("seed differs from the frozen record")


def validation_policy() -> dict[str, object]:
    """Return the validation policy of this runner: the runs of one search candidate on one validation case."""
    return {"repeats": VALIDATION_REPEATS}


def _check_validation_policy(record: dict[str, object]) -> None:
    """Stop a run whose frozen validation policy differs from this runner's, or that has none.

    `_prepare` freezes the policy. The check runs before the engine-hash check, so the stop names the cause.
    A completed run never opens a session, so a record from an older runner stays readable by `export`.
    """
    recorded = record.get("validation_policy")
    if recorded != validation_policy():
        found = "no validation_policy" if recorded is None else f"validation_policy {recorded!r}"
        raise CodedError("validation-policy-differs", f"the run record froze {found}, and this runner uses "
                         + f"{validation_policy()!r}; finish the run with the runner that prepared it, or create a new run")


def freeze_compatibility(record: dict[str, object], cases: list[Case], contract: Contract,
                         configuration: Configuration | None) -> None:
    """Freeze the compatibility fingerprint once. It runs after `freeze_identities`, so `judge_model` is final.

    A supplied configuration decides the task fields through its task role, which can override the CLI flags.
    """
    if "compatibility" in record:
        return
    task = configuration.roles["task"] if configuration is not None else None
    splits = {split: sorted(case.identifier for case in cases if case.split == split)
              for split in ("train", "validation")}
    fields: dict[str, object] = {
        "contract_hash": text_field(record, "contract_hash"), "skill": contract.skill,
        "adapter": task.adapter if task else text_field(record, "adapter"),
        "task_model": task.model if task else text_field(record, "model"),
        "judge_model": record.get("judge_model"),
        "harness_options": task.options.data() if task else record.get("harness_options", {}),
        "edit": text_field(record, "edit"),
        "repeats": field(record, "repeats"), "statistics": field(record, "statistics"),
        "validation_policy": field(record, "validation_policy"), "val_policy": field(record, "val_policy"),
        "split_digest": digest(splits), "scoring_digest": scoring_digest(files("skillz_experiments")),
        "leakage_digest": leakage_digest(files("skillz_experiments"))}
    # `harness_options` holds the task effort. A run whose roles have different efforts is another environment.
    efforts = {name: role.options.effort for name, role in configuration.roles.items()} if configuration is not None else {}
    if len(set(efforts.values())) > 1:
        fields["role_efforts"] = efforts
    for key in ("nominate_on", "reviewed_plan"):
        if key in record:
            fields[key] = record[key]
    saved_policy = mapping(record.get("estimate", {})).get("default_token_phase")
    if isinstance(saved_policy, dict):
        policy = cast(dict[str, object], saved_policy)
        if policy.get("status") == "planned":
            fields["default_token_phase"] = {name: policy[name] for name in ("min_token_saving", "max_quality_loss")}
    record["compatibility"] = {"fingerprint": digest(fields), "fields": fields}


def open_budget(record: dict[str, object], cases: list[Case], contract: Contract, sizing: ClaudeOptions) -> Budget:
    """Rebuild the approved budget. A resumed run keeps `approved=True` and the calls it already spent.

    Elapsed time is the larger of the monotonic and the wall-clock span since prepare. A reboot resets the
    monotonic clock, so a negative monotonic span falls back to the wall clock. The wall clock may step back
    by up to `CLOCK_TOLERANCE` seconds. The gate time reserve applies only inside `search`.
    """
    budget = mapping(field(record, "budget"))
    sandbox_seconds = verify_budget(record, cases, contract, sizing, budget)
    total = int_field(record, "calls")
    prior = int_field(budget, "prior_calls", 0)
    if prior > total:
        raise Stop("run-record-tampered", "the baseline call count exceeds the total; create a new run", {})
    calls = total - prior
    by_role = ({role: int(count) for role, count in count_map(record.get("calls_by_role")).items()}
               if "calls_by_role" in record else {"unattributed": total} if total else {})
    seconds_by_role = count_map(record.get("seconds_by_role"))
    retries = int_field(record, "retries", 0)
    call_seconds = SECONDS_PER_CALL + sandbox_seconds
    wall = time.time() - number_field(record, "started")
    if not -CLOCK_TOLERANCE <= wall < math.inf:
        raise CodedError("clock-skew", "the wall clock is more than "
                         + f"{CLOCK_TOLERANCE:g} seconds earlier than the run start; set the clock right, or create a new run")
    monotonic = time.monotonic() - number_field(record, "started_monotonic")
    elapsed = max(wall, monotonic, 0.0)
    seconds = number_field(budget, "seconds")
    approved, journey, cap = budget.get("approved") is True, budget.get("journey") is True, _cap(budget)
    if seconds - elapsed <= 0:
        if phase(record) not in POST_GATE_PHASES:
            raise BudgetExhausted("global deadline exhausted")
        # A gated or replayed run makes no model call without a deadline check, so the replay ends on its own.
        return Budget.expired(int_field(budget, "maximum"), reserve=int_field(budget, "reserve"), calls=calls,
                              approved=approved, journey=journey, calls_by_role=by_role, cap=cap,
                              seconds_by_role=seconds_by_role, retries=retries, call_seconds=call_seconds)
    return Budget(int_field(budget, "maximum"), seconds - elapsed, reserve=int_field(budget, "reserve"),
                  calls=calls, approved=approved, journey=journey, calls_by_role=by_role, cap=cap,
                  seconds_by_role=seconds_by_role, retries=retries, call_seconds=call_seconds)


def _cap(budget: dict[str, object]) -> int:
    """Return the raised call cap that the run recorded, or 0 for the standard cap."""
    cap = int_field(budget, "cap", 0)
    if cap != 0 and not APPROVED_CALLS < cap <= JOURNEY_CALLS:
        raise Stop("run-record-tampered", "the recorded budget cap lies outside the raised call cap range; create a new run", {})
    return cap


def verify_budget(record: dict[str, object], cases: list[Case], contract: Contract, sizing: ClaudeOptions,
                  budget: dict[str, object]) -> int:
    """Stop when the recorded budget differs from the plan that the frozen cases, repeats, and edit give.

    Return the sandbox seconds of one evaluation, which add to the per-call time estimate.
    """
    count = {split: sum(case.split == split for case in cases) for split in cast(tuple[str, ...], get_args(Split))}
    repeats = int_field(record, "repeats")
    cap = _cap(budget)
    partial = record.get("partial") is True
    baseline = record.get("plan_mode") == "baseline" or partial
    preflight = preflight_calls(record.get("harness"), partial=partial)
    trials = repeats if partial or not baseline else 2
    deferred = "reviewed_plan" in record
    if baseline and deferred:
        cases = [case for case in cases if case.split != "holdout"]
        count["holdout"] = 0
    plan = (baseline_plan(contract, cases, sizing, cap, preflight, repeats=trials) if baseline
            else size_plan(contract, cases, repeats, sizing, cap, preflight, deferred=deferred))
    expected = plan_estimate(plan, trials, count["holdout"])
    recorded = mapping(field(record, "estimate"))
    maximum = max(plan.sized.calls, 1)
    seconds = number_field(budget, "seconds")
    if ("reserve_seconds" not in budget or "replay_calls" not in recorded or "headroom" not in recorded
            or ("sandbox_seconds" in expected and "sandbox_seconds" not in recorded)):
        raise ValueError("run was prepared by an older runner; create a new run")

    def differs(found: object, wanted: object) -> bool:
        return isinstance(found, bool) or found != wanted

    if (any(differs(recorded.get(key), value) for key, value in expected.items())
            or differs(budget.get("maximum"), maximum)
            or differs(budget.get("reserve"), min(plan.reserve, maximum))
            or differs(budget.get("reserve_seconds"), plan.reserve_seconds)
            or (budget.get("journey") is True) != plan.sized.journey
            or not 0 < seconds <= ceilings(plan.sized.journey, cap)[1]):
        raise Stop("run-record-tampered", "the recorded budget differs from the plan of the frozen run; create a new run", {})
    return plan.sandbox_seconds
