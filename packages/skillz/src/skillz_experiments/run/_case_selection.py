"""Freeze named development cases without creating a suite baseline."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from contextlib import suppress
from pathlib import Path

from skillz_experiments._cases import CodedError, mapping
from skillz_experiments._contract import Contract
from skillz_experiments._intake import IntakeCase, check_criteria, intake_contract, load_draft, skill_facts, split_cases
from skillz_experiments._records import write
from skillz_experiments._seed import SEED_NAME, check_draft, seed_cases, seed_document, seed_inferred, seed_projection, seed_summary
from skillz_experiments.harness import Configuration, run_with, supporting
from skillz_experiments.run._plan import scored_kinds
from skillz_experiments.run._record_fields import int_field
from skillz_experiments.run._stop import Stop, partial_run


def draft_missing(target: Path, draft: Path, report: Mapping[str, object] | None) -> Stop:
    data: dict[str, object] = {"draft": str(draft), "facts": skill_facts(target)}
    seed_file = draft.parent / SEED_NAME
    # Remove an old seed first, so a skill that lost or broke its evals.json leaves no stale seed file.
    seed_file.unlink(missing_ok=True)
    seeded = seed_cases(target)
    if seeded is not None:
        write(seed_file, seed_document(seeded))
        split: dict[str, object] | None = None
        with suppress(CodedError, ValueError):
            planned = intake_contract(target)
            split = seed_projection(seeded, scored_kinds(planned), planned.journey_kinds())
        data |= {"seed_file": str(seed_file), "seed_summary": seed_summary(seeded, seed_inferred(target), split)}
    start = "" if seeded is None else f", starting from the seed cases in {seed_file}"
    return Stop("cases-missing", f"write the case draft to {draft}{start}, then call run again",
               data | ({"doctor": report} if report else {}))


def check_captures(contract: Contract, kinds: Sequence[str], configuration: Configuration | None, adapter: str) -> None:
    captures = configuration.judge_captures() if configuration is not None else adapter in supporting("capture")
    for kind in kinds:
        if contract.kinds[kind].capture and not captures:
            raise CodedError("contract-capture-unsupported", f"the kind {kind} declares capture, and the judge role cannot "
                             + f"show capture files to the judge; {run_with(supporting('capture'))}")


def split_draft(target: Path, draft: Path, contract: Contract, kinds: Sequence[str], include_journeys: bool,
                split_seed: int, configuration: Configuration | None, adapter: str) -> list[IntakeCase]:
    """Validate the whole draft and assign every split before any named selection."""
    check_captures(contract, kinds, configuration, adapter)
    journeys = contract.journey_kinds()
    extra = [kind for kind in journeys if kind not in kinds] if include_journeys else []
    plain = [kind for kind in kinds if kind not in journeys]
    drafted = load_draft(draft, journeys, bool(plain))
    task_adapter = configuration.roles["task"].adapter if configuration is not None else adapter
    if not Configuration.supports_conversation(task_adapter) and any(case.journey is not None and case.kind in (*kinds, *extra) for case in drafted):
        retry = "; or pass --kind task" if "task" in contract.kinds and "task" not in journeys else ""
        raise CodedError("journey-unsupported", "a journey case needs a task transport that can hold a conversation; "
                         + f"{run_with(supporting('conversation'))}{retry}")
    check_draft(contract, target, drafted)
    cases = split_cases(drafted, split_seed, plain[0] if plain else None, [kind for kind in kinds if kind in journeys], extra)
    check_criteria(contract, cases)
    return cases


def select_cases(cases: Sequence[IntakeCase], case_ids: Sequence[str]) -> list[IntakeCase]:
    """Resolve ids after the full draft has been split, so a named case cannot move out of holdout."""
    by_id = {case.identifier: case for case in cases}
    selected: list[IntakeCase] = []
    for name in sorted(set(case_ids)):
        case = by_id.get(name)
        if case is None:
            raise CodedError("case-unknown", f"no case named {name!r} in the draft")
        if case.split == "holdout":
            raise CodedError("case-holdout", f"case {name!r} is in holdout; named checks cannot measure it")
        if not case.scored:
            raise CodedError("case-not-scored", f"case {name!r} is not scored with these run options")
        selected.append(case)
    return selected


def check_selection_mode(record: dict[str, object] | None, case_ids: Sequence[str],
                         search: bool, review: str | None, repeats: int | None, approve_budget: int | None) -> None:
    """Check the frozen selection before returning a saved report or opening a provider."""
    partial = record is not None and record.get("partial") is True
    if search and (partial or case_ids):
        raise partial_run()
    if record is None:
        return
    if partial and review is not None and "case_review" not in record:
        raise partial_run()
    if case_ids and sorted(set(case_ids)) != record.get("selected_cases"):
        raise CodedError("run-config-differs", "--case differs from this run; use a new output directory")
    if partial and repeats is not None and repeats != record.get("repeats"):
        raise CodedError("run-config-differs", "--repeats differs from this named check; use a new output directory")
    if partial and approve_budget is not None and approve_budget < int_field(mapping(record["estimate"]), "calls"):
        raise CodedError("budget-unapproved", "--approve-budget is below the frozen estimate for this named check")
