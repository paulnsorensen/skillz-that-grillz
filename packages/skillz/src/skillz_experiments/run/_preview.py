"""Free edit and cost preview without approval or run state."""
from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from skillz_experiments._budget import ceilings
from skillz_experiments._candidate import NEW_CLI, WEDGE_PREFIX
from skillz_experiments._cases import Case, CodedError
from skillz_experiments._contract import LOCATION, Contract
from skillz_experiments._intake import IntakeCase
from skillz_experiments._new_cli import offload_sites
from skillz_experiments.harness import ClaudeOptions
from skillz_experiments.run._continuation import default_token_eligible
from skillz_experiments.run._edit_plan import ReflectionNotes, plan_edit
from skillz_experiments.run._nomination import check_nomination, nomination_preview
from skillz_experiments.run._plan import MINIMUM_CANDIDATES, plan_estimate, preflight_calls
from skillz_experiments.run._run import DEFAULT_REPEATS
from skillz_experiments.run._sizing import Sizer, baseline_plan, raised_cap
from skillz_experiments.run._stop import Stop
from skillz_experiments.search import Edit

# The finding file of each plan_edit step: the target tree, the wedge configuration, or the contract editable list.
STAGE_FILES = {"target": "", "wedge": "wedge.toml", "contract": LOCATION}


def _eligible(cases: Sequence[IntakeCase]) -> list[Case]:
    projected = [Case(case.identifier, case.family, case.split, case.request, case.files, case.expected,
                      case.source, True, kind=case.kind, journey=case.journey, regression=case.regression)
                 for case in cases if case.scored]
    return [case for case in projected if case.eligible]


def _journey(contract: Contract, kinds: Sequence[str]) -> bool | None:
    """Return whether the scored `kinds` size against the journey ceiling, or None when only the draft can tell."""
    names = set(contract.journey_kinds())
    if kinds and all(kind in names for kind in kinds):
        return True
    if kinds and not any(kind in names for kind in kinds):
        return False
    return None


def plan(target: Path, contract: Contract, cases: Sequence[IntakeCase] | None, *, edit: Edit | None = None,
         repeats: int | None = None, planning_call_cap: int | None = None, include_target_hash: bool = False,
         options: ClaudeOptions | None = None, kinds: Sequence[str] = (),
         harness: object = None, multi_pass: bool = False, nominate_on: str | None = None) -> dict[str, object]:
    """Return free planning facts. The app owns diagnostics and draft validation.

    Without `cases`, the scored `kinds` decide the ceiling. A mixed or unknown selection leaves it unresolved.
    `harness` is the role identity of the configured roles. It sizes the preflight like a live run; None keeps the default.
    Set `include_target_hash` to include the read-only fingerprint for development history.
    """
    warnings: list[str] = []
    options = ClaudeOptions() if options is None else options
    scored = _eligible(cases) if cases is not None else []
    if nominate_on is not None and cases is not None:
        check_nomination([case for case in cases if case.scored], nominate_on, "quality", "full")
    visible = [case for case in scored if case.split != "holdout"] if multi_pass else []
    journey = any(case.journey is not None for case in scored) if cases is not None else _journey(contract, kinds)
    cap = development_cap = 0
    cap_error: CodedError | None = None
    ceiling_calls: int | None = None
    ceiling_seconds: int | None = None
    if journey is not None:
        try:
            cap = 0 if journey else raised_cap(planning_call_cap, scored, flag="--planning-call-cap")
            ceiling_calls, ceiling_seconds = ceilings(journey, cap)
            if multi_pass and cases is not None:
                development_cap = raised_cap(planning_call_cap, visible, flag="--planning-call-cap")
        except CodedError as error:
            cap_error = error
    inputs: dict[str, object] = {"repeats": DEFAULT_REPEATS if repeats is None else repeats,
                                 "task_timeout": options.sandbox_seconds, "requested_cap": planning_call_cap,
                                 "effective_ceiling_calls": ceiling_calls, "effective_ceiling_seconds": ceiling_seconds}
    preview: dict[str, object] = {
        "edit": {"requested": edit, "resolved": None, "fallback_reason": None},
        "editable_files": None, "estimate": None, "inputs": inputs,
        "unavailable": {}, "warnings": warnings,
        "not_checked": ["model selection", "executable availability", "resolved command boundaries", "host readiness",
                        "provider behavior", "approval", "helper builds", "site layers"]}
    has_journey = journey is True or (cases is None and bool(set(kinds).intersection(contract.journey_kinds())))
    auto_cli = not has_journey and default_token_eligible(
        contract.statistics, None, None, nominate_on, reviewed=multi_pass)
    stage: list[str] = []
    try:
        free = plan_edit(target, contract, edit, warnings, stage, auto_cli=auto_cli)
    except (CodedError, ValueError, OSError) as error:
        code = error.code if isinstance(error, CodedError) else "invalid"
        preview["unavailable"] = {"edit": code, "editable_files": code, "estimate": code}
        preview["_failure"] = {"code": code, "message": str(error), "file": STAGE_FILES[stage[-1]]}
        return preview
    if include_target_hash:
        preview["target_hash"] = free.target_hash
    notes = ReflectionNotes.size(free.seed, free.mode, offer_prose=edit is not None, emit=False)
    preview["edit"] = {"requested": edit, "resolved": free.mode,
                       "fallback_reason": warnings[0] if warnings else None}
    preview["editable_files"] = sorted(free.seed.editable)
    preview["offload"] = {
        "sites": offload_sites(free.seed.files, free.seed.editable),
        "new_cli": NEW_CLI in free.seed.editable,
        "helper_sources": sorted(name for name in free.seed.editable
                                 if name.startswith((WEDGE_PREFIX, "scripts/")) and not name.endswith("/__init__.py")),
    }
    if free.auto_cli:
        preview["automatic_cli_setup"] = True
        preview["automatic_cli_setup_condition"] = "complete positive seed token counts and separate search approval"
    preview["warnings"] = warnings + list(notes.warnings.values())
    if repeats is not None and repeats < 1:
        preview["unavailable"] = {"estimate": "invalid-repeats"}
        preview["_failure"] = {"code": "invalid-repeats", "message": "repeats must be at least 1"}
        return preview
    if cap_error is not None:
        preview["unavailable"] = {"estimate": cap_error.code}
        preview["_failure"] = {"code": cap_error.code, "message": str(cap_error)}
        return preview
    if cases is None:
        preview["unavailable"] = {"estimate": "valid-draft-required"}
        return preview
    count = sum(case.split == "holdout" for case in scored)
    preflight = preflight_calls(harness)
    if multi_pass:
        baseline = baseline_plan(contract, visible, options, development_cap, preflight)
        preview["development"] = plan_estimate(baseline, 2, 0) | {"trials": 2 * len(visible)}
        sized = baseline.sized
        if sized.journey:
            preview["nomination"] = nomination_preview(visible)
        max_calls, max_seconds = ceilings(sized.journey, sized.cap)
        if sized.calls > max_calls or sized.seconds > max_seconds:
            preview["unavailable"] = {"estimate": "budget-unapproved"}
            preview["_failure"] = {"code": "budget-unapproved", "message":
                                   f"development needs {sized.calls} calls and {sized.seconds} seconds; "
                                   + f"the cap is {max_calls} calls and {max_seconds} seconds"}
            return preview
    sizer = Sizer(contract, scored, options, cap, repeats is not None, count, notes, {}, preflight, deferred=multi_pass)
    chosen = DEFAULT_REPEATS if repeats is None else repeats
    try:
        sized = sizer.plan(chosen)
        preview["estimate"] = sizer.estimate(sized, chosen)
        if multi_pass:
            sizer.refuse_underpowered(sized, chosen)
            preview["search"] = {"status": "sized", "minimum_candidates": MINIMUM_CANDIDATES}
    except Stop as error:
        if preview["estimate"] is None:
            preview["unavailable"] = {"estimate": error.code}
            preview["alternatives"] = {key: value for key, value in error.data.items()
                                       if key in {"smallest_approval", "estimate", "repeats_table"}}
        if multi_pass:
            preview["search"] = {"status": error.code, "minimum_candidates": MINIMUM_CANDIDATES,
                                 "smallest_approval": error.data.get("smallest_approval")}
    preview["warnings"] = warnings + list(notes.warnings.values())
    return preview
