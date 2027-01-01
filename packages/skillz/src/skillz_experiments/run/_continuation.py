"""Check a finished baseline, pick the search objective, and approve the remaining search work."""
from __future__ import annotations

import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Literal, cast, get_args

from skillz_experiments._budget import BudgetUnapproved, approve
from skillz_experiments._candidate import NEW_CLI, candidate_files
from skillz_experiments._cases import Case, CodedError, case_criteria, mapping
from skillz_experiments._intake import IntakeCase
from skillz_experiments._records import write
from skillz_experiments.gate import Statistics
from skillz_experiments.harness import Configuration, stop_kind
from skillz_experiments.run._auto_cli import available, prepare
from skillz_experiments.run._baseline_pass import check_development
from skillz_experiments.run._edit_plan import ReflectionNotes, editable_chars
from skillz_experiments.run._nomination import check_baseline, check_nomination
from skillz_experiments.run._open import freeze_compatibility, frozen_inputs, verify_budget
from skillz_experiments.run._record_fields import field, int_field, text_field
from skillz_experiments.run._resume import AUTO_TOKEN_THRESHOLDS, frozen_statistics, refuse_too_easy
from skillz_experiments.run._search_warnings import search_warnings, token_opportunity
from skillz_experiments.run._signals import warn
from skillz_experiments.run._plan import preflight_calls
from skillz_experiments.run._sizing import Sizer, budget_data, raised_cap
from skillz_experiments.run._state import RunState
from skillz_experiments.run._stop import Stop
from skillz_experiments.run._token_objective import TOKEN_OBJECTIVES
from skillz_experiments.search import Edit

Objective = Literal["quality", "journey-progress", "tokens", "quality-then-tokens"]
"""`quality` searches for a strict gain. `journey-progress` can also advance a tied failure on required training checks.
`tokens` also accepts a cheaper tie, for `promote-cheaper` (gh-757).
`quality-then-tokens` starts as `quality` and switches to the token rules once the quality gain stalls."""

PROSE_TOKENS_WARNING = ("the token objective with the prose edit mode can edit Markdown only, and the task input "
                        + "tokens dwarf that text; to move steps into a helper CLI, start a new run directory with "
                        + "--edit prose+cli")


def search_objective(record: dict[str, object], given: str | None, search: bool,
                     statistics: Statistics | None = None, nominate_on: str | None = None) -> Objective:
    """Return the objective of this call. Each refusal comes before any model call.

    A record whose `plan_mode` is `search` keeps its recorded objective, and another `given` value refuses the resume.
    Else `given` applies only with `search`. An omitted value means `quality-then-tokens` when `min_token_saving` is set,
    else `quality`. A token objective needs `min_token_saving` in `statistics`, or else in the frozen statistics of
    `record`, which only that case reads.
    """
    if nominate_on is not None and not search:
        raise ValueError("--nominate-on applies only to --search")
    if given is not None and given not in get_args(Objective):
        raise ValueError("--objective must be quality, journey-progress, tokens, or quality-then-tokens")
    if record.get("plan_mode") == "search":
        if nominate_on is not None and nominate_on != record.get("nominate_on"):
            raise CodedError("run-config-differs", "--nominate-on differs from the approved search")
        recorded = record.get("objective")
        if recorded not in get_args(Objective):
            raise CodedError("run-record-tampered", f"the run record holds the objective {recorded!r}, not quality, "
                             + "journey-progress, tokens, or quality-then-tokens; create a new run")
        recorded = cast(Objective, recorded)
        if given is not None and given != recorded:
            raise CodedError("run-config-differs", f"--objective {given} differs from the recorded objective {recorded}; "
                             + "resume with the recorded value or create a new run")
        return recorded
    if given is not None and not search:
        raise ValueError("--objective applies only to a --search call; add --search or omit --objective")
    saving = search and (statistics or frozen_statistics(record)).min_token_saving is not None
    if given in TOKEN_OBJECTIVES and not saving:
        raise ValueError(f"--objective {given} needs min_token_saving: set statistics.min_token_saving in the contract "
                         + "or pass --min-token-saving in a new run directory, or use --objective quality")
    return cast(Objective, given or ("quality-then-tokens" if saving else "quality"))


def check_objective_cases(objective: Objective, cases: Sequence[IntakeCase | Case],
                          nominate_on: str | None = None, val_policy: object = "full") -> None:
    """Check the scored draft before paying for a baseline, or the frozen cases before a later search."""
    if nominate_on is not None:
        check_nomination(cases, nominate_on, objective, val_policy)
    if objective == "journey-progress" and not any(
            case.split == "train" and case.journey is not None and any(c.must for c in case_criteria(case.expected, case.identifier))
            for case in cases):
        raise ValueError("--objective journey-progress needs a training journey with a required criterion "
                         + "(expected.criteria[].must: true); use --objective quality otherwise")


def check_pending_nomination(record: dict[str, object], out: Path, objective: Objective, nominate_on: str) -> None:
    """Check frozen coverage before starting or resuming the baseline, without needing any scores."""
    _, cases = frozen_inputs(record, out, None)
    check_objective_cases(objective, [case for case in cases if case.eligible], nominate_on, record.get("val_policy"))


def default_token_eligible(declared: Mapping[str, object] | None, given: Mapping[str, float] | None,
                           objective: str | None, nominate_on: str | None, *, reviewed: bool) -> bool:
    """Consider the default policy for new runs without an explicit objective or token setting."""
    token_keys = {*AUTO_TOKEN_THRESHOLDS, "max_token_increase_per_gain"}
    return (objective is None and not reviewed and nominate_on is None
            and not (token_keys & (given or {}).keys())
            and not (token_keys & (declared or {}).keys()))


def approve_search(record: dict[str, object], out: Path, approval: int | None, configuration: Configuration | None,
                   repeats: int | None = None, objective: Objective = "quality", nominate_on: str | None = None,
                   *, implicit: bool = False, requested_edit: Edit | None = None) -> None:
    """Apply headroom, the candidate floor, then the search budget. Freeze the approval, the objective, and the start times.

    The token objective skips the `cases-too-easy` stop, because a cheaper tie needs no headroom.
    A baseline run that took no `--repeats` accepts `repeats` here, and the search approval freezes it.
    """
    headroom = record.get("headroom")
    if isinstance(headroom, dict):
        warnings = cast(dict[str, object], headroom).get("warnings")
        if isinstance(warnings, list):
            warn([item for item in cast(list[object], warnings) if isinstance(item, str)])
    nominated = nominate_on is not None or "nominate_on" in record
    coverage_warnings: list[str] = []
    if not nominated and record.get("has_development_journeys") is True:
        coverage_warnings.append("no criterion is nominated; training and validation coverage is not checked")
    warn(coverage_warnings)
    eligible = (implicit and objective == "quality" and not nominated and record.get("auto_tokens_eligible") is True)
    if not eligible:
        refuse_too_easy(record, out, tokens=objective in TOKEN_OBJECTIVES, nominated=nominated)
    try:
        contract, imported = frozen_inputs(record, out, configuration)
    except (OSError, ValueError):
        if eligible:
            refuse_too_easy(record, out)
        raise
    cases = [case for case in imported if case.eligible]
    deferred = "reviewed_plan" in record
    if deferred:
        check_development(record, contract, cases, objective, frozen_statistics(record).min_token_saving)
    check_objective_cases(objective, cases, nominate_on, record.get("val_policy"))
    if nominate_on is not None:
        check_baseline(record, cases, nominate_on)
    options = (configuration.sizing_options() if configuration is not None
               else Configuration.options(text_field(record, "adapter"), mapping(record.get("harness_options", {}))))
    _ = verify_budget(record, cases, contract, options, mapping(field(record, "budget")))
    given = record.get("repeats_given") is True or repeats is not None
    chosen = int_field(record, "repeats") if repeats is None else repeats
    files, editable = candidate_files(field(record, "seed")), cast(list[str], field(record, "editable"))
    chars = editable_chars(files, editable)
    edit = cast(Edit, text_field(record, "edit"))
    ready = setup = False
    policy: dict[str, object] = {}
    if eligible:
        reserved_setup = (requested_edit != "prose" and record.get("val_policy") == "full"
                          and not any(case.journey is not None for case in cases)
                          and files.get(NEW_CLI) == "" and NEW_CLI not in editable)
        proposed_editable = [*editable, NEW_CLI] if reserved_setup else editable
        ready, reason = token_opportunity(record, cases, files, proposed_editable, "prose+cli" if reserved_setup else edit)
        setup = ready and reserved_setup
        if setup and not available(Path(text_field(record, "target_root"))):
            raise CodedError("new-cli-unavailable", "an existing project or wedge configuration prevents automatic setup. "
                             + "Request a fresh quality-only or prose estimate, or start a new run.")
        policy = {"status": "planned" if ready else "skipped", "reason": reason, **AUTO_TOKEN_THRESHOLDS}
        if ready:
            objective = "quality-then-tokens"
            policy["budget"] = "shared approved search allowance; switch at stall, idle or half the live allowance"
            policy["observed_loss_allowed"] = False
        if setup:
            edit, editable = "prose+cli", proposed_editable
            policy["setup"] = "build the first fromargs command with a runner-owned project and locked dependencies"
        if not ready:
            warn([f"default token phase skipped: {reason}"])
        refuse_too_easy(record, out, tokens=ready)
    if edit == "prose+cli" and files.get(NEW_CLI) == "" and all(name.endswith(".md") for name in editable):
        raise CodedError("helper-missing", "prose+cli needs an editable helper; automatic CLI setup did not qualify. "
                         + "Start a new run with an editable helper or --edit prose.")
    notes = ReflectionNotes.for_edit(chars, edit, offer_prose=record.get("offer_prose") is True)
    prose = {"objective_warning": PROSE_TOKENS_WARNING} if not eligible and objective in TOKEN_OBJECTIVES and edit == "prose" else {}
    weak = search_warnings(record, cases, chars, tokens=objective in TOKEN_OBJECTIVES,
                           saving=AUTO_TOKEN_THRESHOLDS["min_token_saving"] if ready else None)
    warn(weak)
    weak.extend(coverage_warnings)
    details: dict[str, object] = {"statistics": record["statistics"], "objective": objective, **prose,
               **({"nominate_on": nominate_on} if nominate_on is not None else {}),
               **({"search_warnings": weak} if weak else {})}
    if eligible:
        details["default_token_phase"] = policy
    sizer = Sizer(contract, cases, options, raised_cap(approval, cases), given, sum(case.split == "holdout" for case in cases),
                  notes, details, preflight_calls(record.get("harness")), deferred=deferred)
    try:
        plan = sizer.plan(chosen)
        sizer.refuse_underpowered(plan, chosen)
    except Stop as error:
        if ready:
            smallest = error.data.get("smallest_approval")
            if isinstance(smallest, int):
                error.data["retry"] = {"approve_budget": smallest, "repeats": chosen,
                                       "objective": objective, "default_token_phase": policy}
            error.data["default_token_phase"] = policy | {"status": "skipped", "reason": "current search budget cannot fund the plan"}
        raise
    shown = sizer.estimate(plan, chosen)
    if eligible:
        if ready:
            warn([f"default token phase: {policy['reason']}; 3% minimum saving, 0.01 loss bound, no observed average loss; "
                  + str(policy["budget"])])
        if setup:
            warn([str(policy["setup"])])
        shown["default_token_phase"] = policy
    try:
        budget = approve(plan.sized, approval, reserve=plan.reserve, reserve_time=plan.reserve_seconds)
    except BudgetUnapproved as error:
        raise sizer.stop(str(error), {"estimate": shown, "approve": "call run --search with --approve-budget CALLS",
                                      **notes.warnings}, chosen) from None
    if setup:
        record["auto_cli"] = prepare(out / "auto-cli", Path(text_field(record, "target_root")), text_field(record, "run_id"))
        record.update(edit=edit, editable=editable)
    if nominate_on is not None:
        record["nominate_on"] = nominate_on
    if chosen != int_field(record, "repeats") or nominate_on is not None or ready:
        _ = record.pop("compatibility", None)
    record.update({"plan_mode": "search", "objective": objective, "estimate": shown, "repeats": chosen,
                   "repeats_given": given, "budget": budget_data(budget) | {"prior_calls": int_field(record, "calls")},
                   "started": time.time(), "started_monotonic": time.monotonic()})
    freeze_compatibility(record, cases, contract, configuration)
    write(out / "run.json", record)


def close_provider(session: RunState, pending: BaseException | None) -> None:
    """Close the provider and checkpoint any close fault.

    With no pending exception, the run keeps its result and records the fault as `close_warning`. When the run
    itself raises another exception, that exception stays, the close fault goes to `close_failure` and a note, and a
    terminal close code also becomes the run's `failure_code`.
    """
    try:
        session.provider.close()
    except CodedError as error:
        detail = {"code": error.code, "message": str(error)}
        with session.lock:
            terminal = stop_kind(error.code) == "terminal" and stop_kind(session.record.get("failure_code")) != "terminal"
            if pending is not None:
                session.record["close_failure"] = detail
                if terminal:
                    session.record["failure_code"] = error.code
                    _ = session.record.pop("preflight", None)
                session.checkpoint()
            else:
                session.record["close_warning"] = detail
                session.checkpoint()
        if pending is not None:
            pending.add_note(f"closing the provider also failed with {error.code}: {error}")
