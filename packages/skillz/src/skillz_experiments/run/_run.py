"""Measure the seed and optionally run a search, holdout gate, and patch replay."""
from __future__ import annotations

import time
import uuid
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from functools import cache, partial
from pathlib import Path
from typing import cast, get_args

from skillz_experiments._budget import BudgetUnapproved, approve
from skillz_experiments._candidate import store_frozen
from skillz_experiments._cases import CodedError, digest
from skillz_experiments._intake import DRAFT_NAME, freeze, intake_contract, too_few
from skillz_experiments._records import DEVELOPMENT, SCHEMA_VERSION, open_record, read, write
from skillz_experiments.run._wedge_targets import seal, settle
from skillz_experiments.gate import Statistics
from skillz_experiments.harness import ClaudeOptions, Configuration, EnvironmentDiffers, check_selection, host_report
from skillz_experiments.run._baseline import REPORT_NAME, baseline_finished
from skillz_experiments.run._baseline_pass import BASELINE_REPEATS, baseline_preview, baseline_splits, check_reservations, measure_baseline
from skillz_experiments.run._case_selection import check_captures, check_selection_mode, draft_missing, select_cases, split_draft
from skillz_experiments.run._compare_cut import compare_cut_once
from skillz_experiments.run._continuation import Objective, approve_search, check_objective_cases, check_pending_nomination, close_provider, default_token_eligible, search_objective
from skillz_experiments.run._export import is_inside, summary
from skillz_experiments.run._history_store import Loaded
from skillz_experiments.run._edit_plan import plan_edit, seed_or_prose
from skillz_experiments.run._multi_pass import objective_for, reviewed_inputs
from skillz_experiments.run._plan import plan_estimate, preflight_calls, scored_kinds
from skillz_experiments.run._prose_targets import capture_built
from skillz_experiments.run._sizing import baseline_plan, budget_data, call_forecast, raised_cap
from skillz_experiments.run._resume import (
    check_resume, check_statistics, check_statistics_flags, check_val_policy, claim, frozen_statistics, host_not_ready, open_lock, refuse_nono,
    refuse_terminated, require_run_directory, resolve_statistics, select_install)
from skillz_experiments.run._review import case_page, run_approval, trial_plan
from skillz_experiments.run._open import check_engine, engine_hash, validation_policy
from skillz_experiments.run._ports import HistoryStore, Ports
from skillz_experiments.run._record_fields import text_field
from skillz_experiments.run._session import Session
from skillz_experiments.run._state import Factory, HarnessName
from skillz_experiments.run._stop import Stop
from skillz_experiments.search import Edit

DEFAULT_SEED = 20261006
DEFAULT_REPEATS = 3


def _prepare(target: Path, out: Path, model: str, adapter: HarnessName, edit: Edit | None, repeats: int, seed: int | None,
             approve_cases: str | None, approve_budget: int | None, *, resolve_harness: bool = False,
             options: ClaudeOptions, configuration: Configuration | None = None,
             statistics_given: Mapping[str, float] | None = None, judge_model: str | None,
             repeats_given: bool = True, history: bool = True, requested_kinds: Sequence[str] = (),
             val_policy: str = "full", objective: str | None = None, search: bool = False,
             nominate_on: str | None = None, review: str | None = None, case_ids: Sequence[str] = ()) -> tuple[Statistics, Objective, Configuration | None]:
    """Check the plan and both approvals, then write the prepared record without model calls."""
    draft = out / DRAFT_NAME
    if not draft.is_file():
        hosts = configuration.host_selections() if configuration else []
        report = host_report([(adapter, None)], target=target) if resolve_harness else host_report(hosts) if hosts else None
        if report is not None and not report["ok"]:
            raise host_not_ready(report)
        raise draft_missing(target, draft, report)
    split_seed = DEFAULT_SEED if seed is None else seed
    contract = intake_contract(target)
    resolved = resolve_statistics(contract, statistics_given or {})
    picked = search_objective({}, objective_for({}, review, objective, search), search, resolved, nominate_on)
    kinds = scored_kinds(contract, requested_kinds)
    cases = split_draft(target, draft, contract, kinds, not requested_kinds, split_seed, configuration, adapter)
    if unknown := sorted(set(resolved.family_budgets) - {case.family for case in cases}):
        raise CodedError("contract-family-unknown", f"the contract family_budgets names no draft family: {', '.join(unknown)}; "
                         + f"the draft families are {', '.join(sorted({case.family for case in cases}))}")
    if (shortfall := too_few(Counter(case.family for case in cases if case.scored and case.kind in kinds))) is not None:
        raise shortfall
    draft_cases, cases = cases, select_cases(cases, case_ids) if case_ids else cases
    check_captures(contract, [case.kind for case in cases if case.scored and case.kind not in kinds], configuration, adapter)
    partial = {"partial": True, "selected_cases": [case.identifier for case in cases]} if case_ids else {}
    measurement = configuration.measurement if configuration else Configuration.measurement_flags(adapter, model, judge_model, options)
    reviewed = reviewed_inputs(review, contract, draft_cases, measurement or {}, cases if partial else None)
    chosen = select_install(Configuration.split(adapter, model, judge_model, options), target) if resolve_harness else configuration
    if chosen is not None:
        chosen.check_read_roots(out)
    check_objective_cases(picked, [case for case in cases if case.scored], nominate_on, val_policy)
    visible = baseline_preview(cases, baseline_splits(bool(reviewed)))
    scored = [case for case in visible if case.scored]
    trials = repeats if partial and repeats_given else BASELINE_REPEATS
    scope = {**reviewed, "partial_repeats": trials} if partial else reviewed
    design, frozen_hash, expected = run_approval(out, target, draft_cases, cases, split_seed, resolved.data(), contract, scope)
    sizing = options if configuration is None else configuration.sizing_options()
    cap = raised_cap(approve_budget if approve_cases == expected else None, scored)
    harness = chosen if partial else configuration
    preflight = preflight_calls(harness.identity() if harness else None, partial=bool(partial))
    plan = baseline_plan(contract, scored, sizing, cap, preflight, repeats=trials)
    shown = plan_estimate(plan, trials, sum(case.split == "holdout" for case in scored))
    skeleton = capture_built(target, contract)  # A package size stop or a missing archive comes before any approval.
    preview = trial_plan(contract, scored, phase="partial" if partial else "baseline", repeats=trials, snapshot=skeleton.identity, record=out / "run.json",
                         configuration=chosen, adapter=adapter, model=model, judge_model=judge_model or model)
    details: dict[str, object] = {"estimate": shown | call_forecast(contract, scored, plan, trials, preflight, out, frozen_hash), "trial_plan": preview, "statistics": resolved.data(), **reviewed, **partial,
                                  **({} if configuration is not None else {"harness_options": options.data()})}
    if approve_cases != expected:
        raise Stop("cases-unapproved", "ask the user to approve the cases and the baseline budget",
                   details | case_page(out, target, contract, visible, design, expected, split_seed, resolved.data(), skeleton.identity))
    auto_tokens = not partial and default_token_eligible(
        contract.statistics, statistics_given, objective, nominate_on, reviewed=bool(reviewed))
    free = plan_edit(target, contract, edit, skeleton=skeleton, auto_cli=auto_tokens and val_policy == "full" and not any(case.journey is not None for case in scored))
    try:
        budget = approve(plan.sized, approve_budget, reserve=0)
    except BudgetUnapproved as error:
        raise Stop(error.code, str(error), details | {"approve": "call run with --approve-budget CALLS"}) from None
    freeze(out / "cases.json", cases, split_seed, frozen_hash, resolved.data())
    mode, wedge, skeleton, seed_candidate = free.mode, free.wedge, free.skeleton, free.seed
    wedge, layers = settle(wedge, out / "site")
    if free.wedge.capable is not None and wedge.capable is None:
        files = skeleton.files | wedge.sources
        frozen = skeleton.frozen | wedge.frozen
        mode, wedge, seed_candidate, fell_back = seed_or_prose(target, skeleton, contract, edit, mode, wedge, files, frozen)
        if fell_back:
            layers = {}
    seed_candidate, owned = seal(wedge, seed_candidate, target, layers)
    seed_frozen = store_frozen(seed_candidate, out / "frozen")
    write(out / "run.json", {
        "schema_version": SCHEMA_VERSION, "run_id": str(uuid.uuid4()), "history": history,
        "phase": "prepared", "plan_mode": "partial" if partial else "baseline", **reviewed, **partial,
        "calls": 0, "retries": 0, "calls_by_role": {},
        "seconds_by_role": {}, "model": model, "adapter": adapter,
        "judge_model_flag": judge_model,
        **({"harness_options": options.data()} if resolve_harness else {}),
        **({"harness": chosen.identity()} if chosen is not None and (reviewed or configuration is not None) else {}),
        "edit": mode, "repeats": trials if partial else repeats, "split_seed": split_seed, "cases_hash": expected,
        "target_root": str(target.resolve()), "dataset_hash": digest(read(out / "cases.json")),
        "seed_hash": seed_candidate.identity, "seed": seed_candidate.files, "editable": list(seed_candidate.editable),
        "target_hash": free.target_hash, "target_edit": free.mode,
        "seed_frozen": seed_frozen, "own_targets": owned,
        "contract": contract.data(), "contract_hash": contract.identity, "contract_source": contract.source,
        "estimate": shown, "trial_plan": preview, "engine_hash": engine_hash(), "statistics": resolved.data(),
        "validation_policy": validation_policy(), "val_policy": val_policy, "auto_tokens_eligible": auto_tokens,
        "budget": budget_data(budget), "repeats_given": repeats_given, "offer_prose": edit is not None, "exposed": [],
        "outcomes": [], "started": time.time(), "started_monotonic": time.monotonic()})
    return resolved, picked, chosen

def _check_arguments(adapter: HarnessName | None, configuration: Configuration | Callable[[], Configuration] | None,
                     factory: Factory | None, edit: Edit | None, repeats: int | None,
                     values: Mapping[str, object]) -> tuple[ClaudeOptions, dict[str, object]]:
    """Check the run arguments before any work. Return the requested role options and the fields that the caller gave."""
    if adapter is not None:  # A finished run shows its report without a harness.
        _ = check_selection(adapter, configuration is not None)
    if edit is not None and edit not in get_args(Edit):
        raise ValueError("edit must be prose or prose+cli")
    if repeats is not None and repeats < 1:
        raise ValueError("repeats must be at least 1")
    given = {field: value for field, value in values.items() if value is not None}
    if given and (configuration is not None or factory is not None):
        raise ValueError("--effort, --sandbox-read, and --sandbox-seconds apply only to the built-in harness; "
                         + "set them in the supplied configuration")
    requested = Configuration.options(adapter, given, flags=True) if given and adapter is not None else ClaudeOptions()
    return requested, {field: getattr(requested, field) for field in given} if adapter is not None else {}


def _record_history(session: Session, history: HistoryStore, loaded: Loaded) -> None:
    """Add this run's attempts to the store, then write the history block of the search. A store fault adds a warning."""
    attempts = cast(dict[str, object], session.record["search"]).get("attempts")
    warning = history.write(session.contract.skill, text_field(session.record, "target_root"), session.record,
                            text_field(session.record, "run_id"), cast(list[dict[str, object]], attempts or []))
    if warning is not None and warning not in loaded.warnings:
        loaded.warnings.append(warning)
    with session.lock:
        cast(dict[str, object], session.record["search"])["history"] = loaded.summary()
        session.checkpoint()


def _search(session: Session, history: HistoryStore) -> None:
    """Run the search with the compatible earlier attempts of the history store, then add this run's attempts to it.

    A run with `history` off neither reads nor writes the store. A store fault adds a warning and keeps the result.
    """
    if session.record.get("history") is not True:
        session.search()
        with session.lock:
            cast(dict[str, object], session.record["search"])["history"] = {"enabled": False}
            session.checkpoint()
        return
    loaded = history.load(session.contract.skill, text_field(session.record, "target_root"), session.record,
                          text_field(session.record, "run_id"))
    session.search(earlier=loaded.attempts)
    _record_history(session, history, loaded)


def _repair_history(session: Session, history: HistoryStore) -> None:
    """Write the store for a run that stopped after the `searched` checkpoint and before the store write.

    The write replaces the line of the same run id, so a repeat is safe. The block names no earlier run, because this
    resume did not use the history in its search.
    """
    search = session.record.get("search")
    if session.record.get("history") is True and isinstance(search, dict) and "history" not in search:
        _record_history(session, history, Loaded())


def _drive(session: Session, ports: Ports) -> dict[str, object]:
    """Run the remaining phases of `session`, close the provider, and return the run summary."""
    pending: BaseException | None = None
    try:
        try:
            if session.phase == "prepared":
                session.check_name()
            session.preflight()
            if session.phase == "prepared":
                session.check_seed()
                if session.record.get("plan_mode") in ("baseline", "partial"):
                    session.telemetry.phase("cases")
                    return measure_baseline(session)
                _search(session, ports.history)
            elif session.phase == "searched":
                _repair_history(session, ports.history)
            if session.phase == "searched":
                session.gate()
            if session.phase == "gated":
                session.replay(ports.patches)
            if session.phase == "replayed":
                session.finish()
        except EnvironmentDiffers:
            raise
        except (OSError, ValueError, RuntimeError, OverflowError) as error:
            fault = session.authoritative(error)
            session.record_failure(fault)
            if fault is error:
                raise
            raise fault from error
    except BaseException as error:
        pending = error
        raise
    finally:
        close_provider(session, pending)
    return summary(session.record, session.out)


def run(target: Path, out: Path, model: str, *, adapter: HarnessName | None = None, live: bool = False,
        edit: Edit | None = None, repeats: int | None = None, seed: int | None = None,
        approve_cases: str | None = None, approve_budget: int | None = None,
        effort: str | None = None, sandbox_read: Sequence[str] | None = None, sandbox_seconds: int | None = None,
        factory: Factory | None = None, configuration: Configuration | Callable[[], Configuration] | None = None,
        statistics: Mapping[str, float] | None = None, record_evidence: bool = False, nominate_on: str | None = None,
        judge_model: str | None = None, history: bool | None = None, kinds: Sequence[str] = (), objective: str | None = None,
        val_policy: str | None = None, search: bool = False, ports: Ports | None = None,
        review: str | None = None, case_ids: Sequence[str] = (),
        compare_cut: Path | None = None) -> dict[str, object]:
    """Run or resume with frozen inputs. Each Stop carries the question data. Ports replace adapters.

    A named check freezes only the selected development cases. An omitted selection on resume keeps those cases.
    """
    requested, given = _check_arguments(adapter, configuration, factory, edit, repeats,
        {"effort": effort, "sandbox_read": None if sandbox_read is None else tuple(sandbox_read),
         "sandbox_seconds": sandbox_seconds})
    named_harness = partial(check_selection, adapter, configuration is not None)
    if judge_model is not None and not judge_model.strip():
        raise ValueError("--judge-model must name a model")
    if judge_model is not None and (configuration is not None or factory is not None):
        raise ValueError("--judge-model applies only to the built-in harness; set the judge model in the supplied configuration")
    if val_policy is not None and val_policy not in ("full", "subset"):
        raise ValueError("--val-policy must be full or subset")
    statistics_given = check_statistics_flags(statistics)
    if is_inside(out, target):
        raise CodedError("out-inside-target", f"{out} is inside the target skill directory; "
                         + "use a private directory outside the skill from `mktemp -d`")

    @cache
    def configured() -> Configuration | None:
        supplied = configuration() if callable(configuration) else configuration
        return select_install(supplied, target) if supplied is not None else None

    if not out.exists():
        _ = named_harness(), configured()
    out.mkdir(mode=0o700, parents=True, exist_ok=True)
    require_run_directory(out)
    with open_lock(out) as lock:
        claim(lock, "run")
        require_run_directory(out)  # A `need` run can finish between the first check and the lock.
        if compare_cut is not None:
            if (search or case_ids or kinds or record_evidence or statistics_given
                    or any(value is not None for value in (
                        objective, edit, seed, repeats, history, val_policy, nominate_on, factory, ports))):
                raise CodedError("partial-run", "--compare-cut takes only the authored tasks, two repeats and one "
                                 + "harness configuration. Do not combine it with study or search options.")
            selected = named_harness()
            chosen = configured()
            if chosen is None:
                chosen = select_install(Configuration.split(selected, model, judge_model, requested), target)
            chosen.check_read_roots(out)
            contract = intake_contract(target)
            check_captures(contract, scored_kinds(contract, ("task",)), chosen, selected)
            return compare_cut_once(target, compare_cut, out, contract, chosen, model, live=live,
                                    review=review, approve_cases=approve_cases, approve_budget=approve_budget)

        path = out / "run.json"
        record = open_record(path) if path.exists() else None
        check_selection_mode(record, case_ids, search, review, repeats, approve_budget)
        if record is not None:
            complete = record.get("phase") == "complete"
            finished = baseline_finished(record) or record.get("partial_finished") is True
            if not complete:
                refuse_nono(record)
            check_engine(record)
            refuse_terminated(record)
            check_reservations(record)
            selected = objective_for(record, review, objective, search)
            picked = search_objective(record, selected, search, nominate_on=nominate_on)
            if complete or (finished and not search):
                check_val_policy(record, val_policy)
                if statistics_given:
                    check_statistics(statistics_given, frozen_statistics(record))
                return read(out / REPORT_NAME) if finished else summary(record, out)
            frozen = frozen_statistics(record)
            check_statistics(statistics_given, frozen)
            check_resume(record, target, edit, repeats, seed, model, adapter, given, configuration is not None, judge_model, history, val_policy)
            chosen = configured()
            if finished:
                approve_search(record, out, approve_budget, chosen, repeats, picked, nominate_on, implicit=objective is None, requested_edit=edit)
            elif nominate_on is not None and record.get("plan_mode") == "baseline":
                check_pending_nomination(record, out, picked, nominate_on)
        else:
            if case_ids and (out / DEVELOPMENT).exists():
                raise CodedError("run-config-differs", "use a new directory for a named check")
            frozen, picked, chosen = _prepare(target, out, model, named_harness(), edit, repeats or DEFAULT_REPEATS, seed,
                              approve_cases, approve_budget, resolve_harness=factory is None and configuration is None,
                              options=requested, configuration=configured(), history=True if history is None else history,
                              statistics_given=statistics_given, judge_model=judge_model, repeats_given=repeats is not None,
                              requested_kinds=kinds, val_policy="full" if val_policy is None else val_policy,
                              objective=objective, search=search, nominate_on=nominate_on, review=review, case_ids=case_ids)
        if not live:
            raise Stop("live-required", "live model calls require --live", {"next": "call run again with --live"})
        session = Session(out, model, named_harness(), factory, chosen, statistics=frozen, record_evidence=record_evidence)
        measuring = session.record.get("plan_mode") == "baseline"
        result = _drive(session, ports or Ports())
        if measuring and search:
            approve_search(session.record, out, None, configured(), objective=picked, nominate_on=nominate_on, implicit=objective is None, requested_edit=edit)
        return result
