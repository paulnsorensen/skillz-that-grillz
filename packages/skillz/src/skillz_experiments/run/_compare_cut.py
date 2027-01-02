"""Measure one body deletion on the three approved tasks. No study, resume or prior scores."""
from __future__ import annotations

import hashlib
import sys
from dataclasses import replace
from functools import partial
from pathlib import Path
from threading import Lock

from skillz_experiments._budget import Budget, BudgetUnapproved, Estimate, approve
from skillz_experiments._candidate import TEXT_FILE_LIMIT, Candidate
from skillz_experiments._cases import Case, CodedError, mapping
from skillz_experiments._contract import Contract
from skillz_experiments._intake import check_helper_input
from skillz_experiments._records import approval_digest, development_key, grader_fingerprint, read_text, write
from skillz_experiments._seed import fixture_error, fixture_misses, seed_cases
from skillz_experiments.evaluation import CheckMemo
from skillz_experiments.harness import Configuration, stop_kind
from skillz_experiments.run._baseline_pass import BASELINE_REPEATS
from skillz_experiments.run._cut_evidence import pairs
from skillz_experiments.run._design import load_design
from skillz_experiments.run._export import is_inside
from skillz_experiments.run._need_suite import check_rows, graded_case, read_grading
from skillz_experiments.run._need_trials import run_pool
from skillz_experiments.run._open import engine_hash
from skillz_experiments.run._plan import editable_files, plan_estimate, preflight_calls
from skillz_experiments.run._prose_targets import capture_built
from skillz_experiments.run._review import review_set_hash, trial_plan
from skillz_experiments.run._sizing import baseline_plan
from skillz_experiments.run._stop import Stop


def _tasks(target: Path, contract: Contract) -> tuple[list[Case], dict[str, object]]:
    entries = seed_cases(target, unreserved=True) or []
    tasks = [entry for entry in entries if entry["kind"] == "task"]
    if contract.grader("task").type not in ("judge", "hybrid", "command"):
        raise CodedError("comparison-cases", "use a task grader that receives the complete reference and assertions")
    if len(tasks) != 3 or any(not entry.get("family") or not mapping(entry["expected"])["assertions"] for entry in tasks):
        raise CodedError("comparison-cases", "use exactly three authored task cases with families and assertions")
    design = load_design(target)
    if not design.approved or review_set_hash(entries, contract, design) != design.approved:
        raise CodedError("review-changed", "review the original eval set and record the author's approval before comparing")
    rows = read_grading(target, comparison=True)
    check_rows(contract, tasks, rows)
    if not contract.judged("task") and any("criteria" in rows.get(str(entry["id"]), {}) for entry in tasks):
        raise CodedError("comparison-cases", "this grader would skip the authored criteria; use a judged task contract")
    cases = [graded_case(contract, entry, rows.get(str(entry["id"]), {}), keep_assertions=True) for entry in tasks]
    check_helper_input(contract, cases)
    if missing := fixture_misses(target, cases):
        raise fixture_error(missing)
    return cases, {"authored_hash": design.approved, "unscored": len(entries) - len(cases),
                   "grading_hash": approval_digest(rows), "case_keys": {case.identifier: development_key(case) for case in cases}}


def _cut(target: Path, path: Path, original: Candidate) -> tuple[Candidate, dict[str, int]]:
    """A line deletion is the only edit. Its meaning and the safeguards still need human review."""
    if is_inside(path, target) or "SKILL.md" not in editable_files(original.files, original.contract, None, original.frozen):
        raise CodedError("comparison-cut", "stage the shorter, editable SKILL.md outside the target")
    try:
        text = read_text(path.parent, path.name, TEXT_FILE_LIMIT)
    except ValueError as error:
        raise CodedError("comparison-cut", str(error)) from None
    before = original.files["SKILL.md"].splitlines(keepends=True)
    after = text.splitlines(keepends=True)
    start = next((i for i, (a, b) in enumerate(zip(before, after)) if a != b), len(after))
    end = start + len(before) - len(after)
    body = next((i + 1 for i, line in enumerate(before) if i and line.rstrip("\r\n") == "---"), len(before))
    if (start < body or end <= start or after[start:] != before[end:] or not "".join(after[body:]).strip()
            or not "".join(before[start:end]).strip()):
        raise CodedError("comparison-cut", "remove one contiguous block of instruction lines; keep frontmatter and a nonempty body")
    return replace(original, files=original.files | {"SKILL.md": text}), {"first_line": start + 1, "last_line": end}


def _trust(contract: Contract) -> str | None:
    commands = contract.grader("task").commands()
    if not commands:
        return None
    return approval_digest({"commands": commands, "files": grader_fingerprint(commands, sandboxed=True)})


def _archive_hash() -> str | None:
    """Bind the installed bundle, including its dependencies. Source runs still bind the engine."""
    entry = Path(sys.argv[0])
    if entry.suffix != ".pyz":
        return None
    with entry.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _approved_budget(details: dict[str, object], cases: list[Case], sized: Estimate, *, live: bool,
                     review: str | None, approve_cases: str | None, approve_budget: int | None) -> Budget:
    if approve_cases != details["case_hash"]:
        question = ("Confirm these are the original tasks, never reserved for holdout, and the cut keeps all safeguards. "
                    + f"Approve both versions on {', '.join(sorted(case.identifier for case in cases))} for up to "
                    + f"{sized.calls} calls total? No routing, journeys, search or independent confirmation.")
        raise Stop("cases-unapproved", "review this comparison before any calls", details | {"question": question})
    if review != details["reviewed_graders"]:
        raise Stop("review-changed", "review the exact grader commands and probes separately; pass only their current "
                   + "reviewed_graders hash as --reviewed-plan", details)
    try:
        budget = approve(sized, approve_budget, reserve=0)
    except BudgetUnapproved as error:
        raise Stop("budget-unapproved", str(error), details) from None
    if approve_budget != budget.maximum:
        raise Stop("budget-unapproved", "approve the exact combined call cap for this comparison", details)
    if not live:
        raise Stop("live-required", "repeat the approved comparison with --live", details)
    return budget


def compare_cut_once(target: Path, cut: Path, out: Path, contract: Contract, chosen: Configuration, model: str,
                     *, live: bool, review: str | None, approve_cases: str | None, approve_budget: int | None) -> dict[str, object]:
    """The caller holds the private run lock. A started pair consumes its approval even if interrupted."""
    if any(child.name != "run.lock" for child in out.iterdir()):
        raise CodedError("partial-run", "use a fresh private directory without drafts, studies or earlier evidence")
    path = out / "comparison.json"
    cases, inputs = _tasks(target, contract)
    original = capture_built(target, contract)
    candidate, deletion = _cut(target, cut, original)
    identity = chosen.identity()
    trust = _trust(contract)
    preflight = preflight_calls(identity, partial=True)
    plan = baseline_plan(contract, cases, chosen.sizing_options(), 0, preflight, repeats=2 * BASELINE_REPEATS)
    shown = plan_estimate(plan, BASELINE_REPEATS, 0) | {"snapshots": 2, "preflight_calls": preflight,
              "task_calls": 2 * len(cases) * BASELINE_REPEATS,
              "judge_calls": 2 * len(cases) * BASELINE_REPEATS if contract.judged("task") else 0}
    preview = trial_plan(contract, cases, repeats=BASELINE_REPEATS, phase="comparison", snapshot=original.identity,
                         record=path, configuration=chosen, adapter=chosen.roles["task"].adapter, model=model, judge_model=None)
    preview.update(cut_hash=candidate.identity, deletion=deletion, roles=identity, **inputs)
    details: dict[str, object] = {"plan_mode": "comparison", "partial": True, "search_eligible": False,
        "confirmation": "not-run", "promotion": "not-run", "trial_plan": preview, "estimate": shown,
        "engine_hash": engine_hash(), "archive_hash": _archive_hash(), "reviewed_graders": trust}
    # A later run at the same path must not inherit the old directory's consent.
    lock_file = (out / "run.lock").stat()
    details["case_hash"] = approval_digest({"comparison": details, "target": str(target.resolve()), "out": str(out.resolve()),
                                            "lock": [lock_file.st_dev, lock_file.st_ino, lock_file.st_ctime_ns]})
    budget = _approved_budget(details, cases, plan.sized, live=live, review=review,
                              approve_cases=approve_cases, approve_budget=approve_budget)

    trials: list[dict[str, object]] = []
    details["exposed"] = sorted(case.identifier for case in cases)
    lock = Lock()

    def checkpoint() -> None:
        with lock:
            write(path, details | {"phase": "running", "calls": budget.snapshot().calls})

    def check_trust() -> None:
        if _trust(contract) != trust:
            raise CodedError("review-changed", "a reviewed executable changed; stop and review a fresh comparison")

    checkpoint()
    try:
        harness = chosen.create(model, budget, checkpoint, out, contract.surface, original.files,
                                graders={"task": contract.grader("task")})
        try:
            if harness.identity != identity:
                raise CodedError("review-changed", "the approved harness changed before measurement")
            checks = CheckMemo()
            for arm, version in (("before", original), ("cut", candidate)):
                harness.check_name(version)
                checked = checks.check(harness, version)
                if not checked.passed:
                    raise CodedError("comparison-check-failed", f"{arm} did not pass its native/helper checks; "
                                     + "inspect the target and start fresh",
                                     {"arm": arm, "kind": checked.kind, "reason": checked.reason})
            check_trust()
            flight = harness.preflight()

            def trial(case: Case, repeat: int, arm: str, version: Candidate) -> dict[str, object]:
                check_trust()
                result = harness.evaluate(version, case, checks=checks)
                return {"case_id": case.identifier, "repeat": repeat, "arm": arm, "outcome": result}

            run_pool([partial(trial, case, repeat, arm, version) for case in cases
                      for repeat in range(1, BASELINE_REPEATS + 1)
                      for arm, version in (("before", original), ("cut", candidate))], trials)
            check_trust()
            spent = harness.spend()
        finally:
            try:
                harness.close()
            except CodedError as error:
                if stop_kind(error.code) != "notice":
                    raise
                details["close_warning"] = {"code": error.code, "message": str(error)}
        report = details | pairs(contract, cases, trials, original.identity, candidate.identity) | {
            "phase": "complete", "calls": budget.calls, "spend": spent, "retries": budget.retries}
        write(path, report | {"trials": trials, "preflight": flight})
        return report
    except BaseException as error:
        code = error.code if isinstance(error, CodedError) else type(error).__name__
        write(path, details | {"phase": "failed", "calls": budget.calls, "error": code, "trials": trials})
        raise
