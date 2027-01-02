"""Check skill eval files offline. Run independent checks to report all problems together."""
from __future__ import annotations

import os
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import cast

from skillz_experiments._cases import CodedError, journey_of, mapping, string, text_map
from skillz_experiments._contract import LOCATION, Contract, parse, read_contract
from skillz_experiments._evals_format import TASK_FIXTURE
from skillz_experiments._gate_files import expand_gates, probe_gates
from skillz_experiments._intake import (
    HOLDOUT_MINIMUM, MINIMUM_FAMILIES, TRAIN_FAMILIES_MINIMUM, TRAIN_MINIMUM, DraftCase, IntakeCase, check_criteria,
    check_helper_input, intake_contract, load_draft, split_cases, too_few,
)
from skillz_experiments._seed import (EVALS, JOURNEYS, SEED_LIMIT, check_coverage, fixture_error, fixture_misses,
                                      seed_cases, seed_family, seed_projection, seed_size)
from skillz_experiments.harness import ClaudeOptions, Configuration, configured_selection
from skillz_experiments.proof import CaseProofs
from skillz_experiments.run import DEFAULT_SEED, frozen_targets, plan, resolve_statistics, scored_kinds
from skillz_experiments.search import Edit

Finding = dict[str, object]
FAILURES = (CodedError, ValueError, OSError)
CRITERIA_FIX = "draft or fix expected.criteria of the case with the criteria drafting reference that SKILL.md lists"


def _finding(code: str, severity: str, file: str, message: str, fix: str = "", pointer: str = "",
             data: Mapping[str, object] | None = None) -> Finding:
    found: Finding = {"code": code, "severity": severity, "file": file, "pointer": pointer, "message": message, "fix": fix}
    if data is not None:
        found["data"] = dict(data)
    return found


def _failure(error: Exception, file: str) -> Finding:
    if isinstance(error, CodedError):
        details = error.details or {}
        return _finding(error.code, "error", file, str(error), str(details.get("fix", "")), data=error.details)
    return _finding("invalid", "error", file, str(error))


def draft_contract(target: Path, findings: list[Finding], document: object = None) -> Contract:
    """Return the contract, also one with status draft, without permission to run it. `document` is the contract file when the caller read it."""
    if not os.path.lexists(target / LOCATION):
        return intake_contract(target)
    raw = mapping(expand_gates(read_contract(target) if document is None else document, target))
    if raw.get("status") == "draft":
        findings.append(_finding("contract-unapproved", "warning", LOCATION, "contract has status draft; approve it before a run",
                                 "set status to approved after review", "/status"))
        raw = {**raw, "status": "approved"}
    return parse(raw, "skill")


def _from_seed(seeded: Sequence[Mapping[str, object]], journeys: Sequence[str], findings: list[Finding],
               scores_task: bool = True, origins: Mapping[str, tuple[str, str]] | None = None) -> list[DraftCase]:
    """Map the seed cases to draft cases, the way an agent copies them into the draft.

    A case with no family joins no split, as in `seed_projection`. Each one adds a finding.
    A task case with no files stays in the split, and adds the `cases-invalid` finding that `run` stops with.
    Unless `scores_task`, the run does not score a task case: it takes `family = id` and needs no files (gh-701).
    """
    drafted: list[DraftCase] = []
    for case in seeded:
        kind = str(case["kind"])
        family = seed_family(case)
        if family is None and kind == "task" and not scores_task:
            family = str(case["id"])
        if family is None:
            findings.append(_finding(
                "case-family-missing", "error", EVALS,
                f"the task entry {case['id']} has no family, so it joins no split",
                "set family on the entry; the draft needs a family for it"))
            continue
        item = dict(case)
        if kind == "task" and scores_task and not item.get("files"):
            findings.append(_finding("cases-invalid", "error", EVALS, f"the task entry {case['id']} has no files, so run "
                                     + "refuses its case", TASK_FIXTURE))
        drafted.append(DraftCase(str(case["id"]), family, kind, str(case["request"]), "skill",
                                 text_map(item.get("files", {})), case.get("expected"), journey_of(item, kind in journeys),
                                 origin=(origins or {}).get(str(case["id"]))))
    return drafted

def _fixture_findings(target: Path, drafted: Sequence[DraftCase], file_of: Callable[[DraftCase], str],
                      findings: list[Finding]) -> None:
    """Add one `case-fixture-missing` finding for each file whose cases name a known fixture that they do not stage."""
    by_file: dict[str, list[tuple[DraftCase, str]]] = {}
    for case, path in fixture_misses(target, drafted):
        by_file.setdefault(file_of(case), []).append((case, path))
    for file, misses in by_file.items():
        findings.append(_failure(fixture_error(misses), file))


def _criteria_findings(contract: Contract, cases: Sequence[IntakeCase], file: str) -> list[Finding]:
    """Return one finding for each case that `check_criteria` refuses, so one pass shows every case that `run` stops on."""
    prefix = "/cases" if Path(file).read_text(encoding="utf-8").lstrip().startswith("{") else ""
    found: list[Finding] = []
    for index, case in enumerate(cases):
        try:
            check_criteria(contract, [case])
        except CodedError as error:
            found.append(_finding(error.code, "error", file, str(error), CRITERIA_FIX,
                                  f"{prefix}/{index}/expected/criteria"))
    return found


def _gate_findings(target: Path, raw: object, journeys: Sequence[str], drafted: Sequence[DraftCase] | None) -> list[Finding]:
    """Check journey gates with required items against a null trace."""
    must = {case.kind for case in drafted or [] if case.kind in journeys and isinstance(case.expected, dict)
            and cast(dict[str, object], case.expected).get("must")}
    return [_finding(item.code, item.severity, item.gate, item.message, item.fix) for item in probe_gates(target, raw, must)]


def validate(target: Path, draft: Path | None = None, seed: int | None = None,
             kinds: Sequence[str] = (), edit: Edit | None = None, *, preview: bool = False,
             repeats: int | None = None, planning_call_cap: int | None = None, multi_pass: bool = False,
             model: str | None = None, judge_model: str | None = None, harness: str | None = None,
             harness_config: Path | None = None, command: list[str] | None = None, effort: str | None = None,
             sandbox_read: list[Path] | None = None, sandbox_seconds: int | None = None, nominate_on: str | None = None) -> dict[str, object]:
    """Report eval problems and the projected split. Trusted gate probes can write files."""
    if draft is None and (multi_pass or nominate_on is not None):
        raise ValueError("plan --multi-pass needs --draft to review the cases for this run" if multi_pass else "plan --nominate-on needs --draft to check criterion coverage")
    findings: list[Finding] = []
    source = "skill" if os.path.lexists(target / LOCATION) else "intake"
    document = None
    try:
        document = read_contract(target) if source == "skill" else None
        contract = draft_contract(target, findings, document)
        status = mapping(document)["status"] if document is not None else None
    except FAILURES as error:
        contract, status = None, "draft" if findings else None
        findings.append(_failure(error, LOCATION))
        try:
            _ = frozen_targets(target, edit or "prose+cli")
        except FAILURES as error:
            findings.append(_failure(error, "wedge.toml"))
    journeys = contract.journey_kinds() if contract is not None else ("journey",)
    chosen: tuple[str, ...] | None = None
    if contract is not None:
        try:
            chosen = scored_kinds(contract, kinds)
        except FAILURES as error:
            findings.append(_failure(error, LOCATION))
    scores_task = chosen is None or any(kind not in journeys for kind in chosen)
    seeded: list[dict[str, object]] | None = None
    origins: dict[str, tuple[str, str]] = {}
    try:
        seeded = seed_cases(target, origins=origins, findings=findings)
    except FAILURES as error:
        findings.append(_failure(error, JOURNEYS if str(error).startswith(JOURNEYS) else EVALS))

    drafted: list[DraftCase] | None = None
    origin = "none"
    if draft is not None:
        origin = "draft"
        try:
            drafted = load_draft(draft, journeys, scores_task, findings=findings)
        except FAILURES as error:
            findings.append(_failure(error, str(draft)))
        if drafted is not None:
            if contract is not None:
                try:
                    check_helper_input(contract, drafted)
                except FAILURES as error:
                    findings.append(_failure(error, str(draft)))
            try:
                check_coverage(target, drafted)
            except FAILURES as error:
                findings.append(_failure(error, str(draft)))
            _fixture_findings(target, drafted, lambda _case: str(draft), findings)
    elif seeded is not None:
        origin = "seed"
        try:
            drafted = _from_seed(seeded, journeys, findings, scores_task, origins)
        except FAILURES as error:
            findings.append(_failure(error, EVALS))
        else:
            _fixture_findings(target, drafted, lambda case: JOURNEYS if case.journey is not None else EVALS, findings)

    split_seed = DEFAULT_SEED if seed is None else seed
    split: dict[str, object] = {"seed": split_seed, "train": None, "validation": None, "holdout": None,
                                "holdout_minimum": HOLDOUT_MINIMUM, "families_minimum": MINIMUM_FAMILIES,
                                "train_minimum": TRAIN_MINIMUM, "train_families_minimum": TRAIN_FAMILIES_MINIMUM}
    planned: list[IntakeCase] | None = None
    if contract is not None and chosen is not None and drafted is not None:
        plain = [kind for kind in chosen if kind not in journeys]
        extra = [] if kinds else [kind for kind in journeys if kind not in chosen]
        where = str(draft) if draft is not None else EVALS
        try:
            planned = split_cases(drafted, split_seed, plain[0] if plain else None,
                                  [kind for kind in chosen if kind in journeys], extra)
        except FAILURES as error:
            findings.append(_failure(error, where))
        else:
            # A seed case has no criteria until the agent drafts them, so only the draft gets the check that `run` makes.
            if draft is not None:
                findings.extend(_criteria_findings(contract, planned, where))
            for name in ("train", "validation", "holdout"):
                split[name] = sum(case.split == name and case.scored and case.kind in chosen for case in planned)
            shortfall = too_few(Counter(case.family for case in planned if case.scored and case.kind in chosen))
            if shortfall is not None:
                findings.append(_failure(shortfall, where))
        try:
            budgets = resolve_statistics(contract, {}).family_budgets
        except FAILURES as error:
            findings.append(_failure(error, LOCATION))
        else:
            families = {case.family for case in drafted}
            for name in sorted(set(budgets) - families):
                findings.append(_finding(
                    "contract-family-unknown", "error", LOCATION,
                    f"the contract family_budgets names no case family: {name}; the case families are {', '.join(sorted(families))}",
                    "rename the family_budgets entry to a case family, or remove it", f"/statistics/family_budgets/{name}"))

    blocking = next((str(found["code"]) for found in findings if found["severity"] == "error"), None)
    sizing_ready = draft is not None and planned is not None and blocking is None
    preview_data: dict[str, object] | None = None
    unavailable_reason = "valid-draft-required" if draft is None else blocking or "sizing-prerequisite-failed"
    # Without --kind, run also evaluates every journey kind.
    evaluated = tuple(dict.fromkeys((*(chosen or ()), *(() if kinds or chosen is None else journeys))))
    measurement: dict[str, object] = {}
    if contract is not None:
        options = ClaudeOptions()
        try:
            adapter = configured_selection(harness, harness_config, command)
            for name, value in (("--model", model), ("--judge-model", judge_model)):
                if value is not None:
                    _ = string(value, name)
            flags = {"effort": effort, "sandbox_seconds": sandbox_seconds,
                     "sandbox_read": None if sandbox_read is None else list(map(str, sandbox_read))}
            given = {key: value for key, value in flags.items() if value is not None}
            if (harness_config or command) and (given or judge_model is not None):
                raise CodedError("usage", "judge model, effort and sandbox flags apply only to built-in harnesses")
            capture_kinds = set(chosen or ()) | {case.kind for case in planned or () if case.scored}
            required = {"require_conversation": any(case.journey is not None and case.kind in evaluated for case in drafted or []),
                        "require_capture": any(contract.kinds[kind].capture for kind in capture_kinds)}
            if harness_config is not None:
                if harness_config.resolve().is_relative_to(target.resolve()):
                    raise ValueError("harness configuration must stay outside the candidate")
                options, measurement = Configuration.preview_file(harness_config, model, **required)
            else:
                options = Configuration.options(adapter, given, flags=True) if adapter else ClaudeOptions.parse(given)
                measurement = Configuration.measurement_flags(adapter, model, judge_model, options, command, **required)
        except FAILURES as error:
            findings.append(_failure(error, str(harness_config) if harness_config is not None else ""))
            sizing_ready = False
            unavailable_reason = "configuration-invalid"
        try:
            preview_data = plan(target, contract, planned if sizing_ready else None, edit=edit, repeats=repeats, options=options,
                                planning_call_cap=planning_call_cap, kinds=evaluated, harness=measurement.get("roles"), multi_pass=multi_pass, nominate_on=nominate_on)
            if failure := preview_data.pop("_failure", None):
                detail = cast(dict[str, str], failure)
                findings.append(_finding(detail["code"], "error", detail.get("file", ""), detail["message"]))
            elif not sizing_ready:
                cast(dict[str, object], preview_data["unavailable"])["estimate"] = unavailable_reason
            for warning in cast(list[str], preview_data["warnings"]):
                findings.append(_finding("edit-warning", "warning", "wedge.toml", warning))
        except FAILURES as error:
            if isinstance(error, CodedError) and error.code == "nomination-coverage":
                findings.append(_finding("invalid", "error", str(draft), str(error)))
            else:
                findings.append(_failure(error, "wedge.toml"))
    checks = CaseProofs(contract, evaluated if multi_pass or not preview else chosen)
    findings.extend(checks.validate(drafted or []))
    if contract is not None and document is not None:
        findings.extend(_gate_findings(target, document, journeys, drafted))
    if multi_pass:
        checks.review(drafted or [], planned, preview_data, findings, measurement)
    used = None if seeded is None else seed_size(seeded)
    capacity = None if used is None else {"bytes": used, "limit": SEED_LIMIT, "remaining": SEED_LIMIT - used}
    if capacity is not None and capacity["remaining"] * 10 < SEED_LIMIT:
        findings.append(_finding("seed-capacity-warning", "warning", EVALS, f"{capacity['remaining']} seed bytes remain"))
    report: dict[str, object] = {"ok": not any(found["severity"] == "error" for found in findings),
            "contract": {"source": source, "status": status, "kinds": sorted(contract.kinds) if contract else [],
                         "hash": contract.identity if contract else None},
            "cases": {"source": origin, "count": len(drafted or []),
                      "kinds": dict(sorted(Counter(case.kind for case in drafted or []).items())),
                      "families": dict(sorted(Counter(case.family for case in drafted or []).items()))},
            "split": split, "findings": findings, **({"seed": capacity} if capacity is not None else {})}
    if preview:
        unavailable = {"estimate": unavailable_reason}
        report["preview"] = (preview_data if preview_data is not None else {
            "edit": {"requested": edit, "resolved": None, "fallback_reason": None}, "editable_files": None,
            "estimate": None, "inputs": {}, "unavailable": unavailable, "not_checked": []})
        shown = cast(dict[str, object], report["preview"])
        shown["measurement"] = measurement
        shown["review_hash_covers"] = dict.fromkeys(("--model", "--judge-model", "--harness", "--harness-config", "--effort",
                                                     "--command", "--sandbox-read", "--sandbox-seconds"), "review_hash" in shown)
        shown["seed"] = None if seeded is None else {"count": len(seeded),
                                                     "split": seed_projection(seeded, chosen or (), journeys), **(capacity or {})}
        if seeded is None:
            cast(dict[str, object], shown["unavailable"])["seed"] = "seed-not-present"
        shown["assignments"] = [] if planned is None else [
            {"id": case.identifier, "kind": case.kind, "family": case.family, "split": case.split,
             "scored": case.scored, "source": origin} for case in planned]
        cast(dict[str, object], shown["inputs"]).update({"seed": split_seed, "kinds": list(chosen or ()),
                                                            "config_source": str(harness_config) if harness_config else None})
    return report
