"""The `need` workflow: measure the task cases of a skill with the skill and with no skill.

It opens no `Session`. The run directory holds one record, `need.json`. A complete run also writes its record into
`evals/need.json` of the skill, unless the call does not keep it.
There is no resume: a run that did not complete needs a new directory.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import cast

from skillz_experiments._budget import Budget, BudgetUnapproved, Estimate, approve, estimate
from skillz_experiments._candidate import Candidate
from skillz_experiments._cases import CodedError, loads_untrusted, mapping
from skillz_experiments.evaluation import CheckMemo
from skillz_experiments.harness import Configuration, check_selection, run_with, stop_kind, supporting
from skillz_experiments.run._export import is_inside
from skillz_experiments.run._need_keep import check_writable, keep_record
from skillz_experiments.run._need_report import CONTROL_RETRIES, ROUTE_TRIALS, TRIALS, answer, compare, cost, family_rows, named_checks, render
from skillz_experiments.run._need_routing import Probe, build, run_probe
from skillz_experiments.run._need_suite import RECORDS, Suite, earlier_records, load
from skillz_experiments.run._need_trials import ARMS, NeedFactory, NeedHarness, run_trials
from skillz_experiments.run._open import engine_hash
from skillz_experiments.run._plan import case_calls, preflight_calls
from skillz_experiments.run._resume import claim, open_lock, require_private, select_install
from skillz_experiments.run._review import trial_plan
from skillz_experiments.run._sizing import raised_cap
from skillz_experiments.run._state import HarnessName
from skillz_experiments.run._stop import Stop, baseline_rejected, check_timeout
from skillz_experiments._records import read, write

RECORD = "need.json"
# Each value that a stored result must share with the current call, as `(name, record key)`.
_REQUESTED = (("model", "requested_model"), ("harness", "harness"), ("judge", "judge_model"), ("effort", "effort"),
              ("suite", "suite_hash"), ("skill", "skill_hash"), ("case ids", "case_ids"))


def need(target: Path, out: Path, model: str, *, adapter: HarnessName | None = None, live: bool = False,
         approve_cases: str | None = None, approve_budget: int | None = None, judge_model: str | None = None,
         effort: str | None = None, kinds: Sequence[str] = (), routing: bool = False, keep: bool = True,
         configuration: Configuration | None = None, factory: NeedFactory | None = None) -> dict[str, object]:
    """Score each case of `kinds` (`task` with none) in both arms and return the record. A Stop carries the question.

    `routing` also probes which skill each `trigger` and `near-miss` prompt starts.
    `keep` writes the record of the complete run into `evals/need.json` of the skill. It is the default.
    """
    if adapter is None and configuration is not None:
        adapter = configuration.roles["task"].adapter
    adapter = check_selection(adapter, configuration is not None)  # No harness is the default.
    supplied = configuration is not None or factory is not None
    if judge_model is not None and (not judge_model.strip() or supplied):
        raise ValueError("--judge-model must name a model, and it applies only to the built-in harness")
    if effort is not None and supplied:
        raise ValueError("--effort applies only to the built-in harness; set it in the supplied configuration")
    options = Configuration.options(adapter, {} if effort is None else {"effort": effort}, flags=True)
    if is_inside(out, target):
        raise CodedError("out-inside-target", f"{out} is inside the target skill directory; "
                         + "use a private directory outside the skill from `mktemp -d`")
    out.mkdir(mode=0o700, parents=True, exist_ok=True)
    require_private(out)
    with open_lock(out) as lock:
        claim(lock, "need")
        if (out / "run.json").exists():
            raise CodedError("run-directory-in-use", f"{out} holds a measurement run; give `need` its own directory")
        stored = read(path) if (path := out / RECORD).exists() else None
        if stored is not None and stored.get("phase") != "complete":
            raise CodedError("need-run-incomplete",
                             "this `need` run did not complete and cannot resume; use a new directory from `mktemp -d`")
        suite = load(target, kinds, routing=routing)
        if keep:
            check_writable(target)
        # A supplied configuration names its own task model, effort, and judge model.
        role = configuration.roles["task"] if configuration else None
        task, asked = (role.adapter, role.model) if role else (adapter, model)
        level = role.options.effort if role else effort
        candidate = Candidate.capture(target, [], suite.contract)
        judge = judge_model or model  # The built-in judge follows `--model`.
        if supplied:
            judge = configuration.roles["judge"].model if configuration else None
        probe = build(target, candidate, suite) if routing else None
        if stored is not None:
            found = _stored(stored, {"requested_model": asked, "harness": task, "judge_model": judge, "effort": level,
                                     "suite_hash": suite.identity, "skill_hash": candidate.identity,
                                     "case_ids": suite.case_ids}, probe)
            return keep_record(target, found) if keep else found
        records = earlier_records(target)
        _check_control(task)
        _check_conversation(task, suite)
        captures = configuration.judge_captures() if configuration is not None else adapter in supporting("capture")
        for kind in suite.kinds:
            if suite.contract.kinds[kind].capture and not captures:
                raise CodedError("contract-capture-unsupported", f"the kind {kind} declares capture, and the judge role cannot "
                                 + f"show capture files to the judge; {run_with(supporting('capture'))}")
        if routing:
            _check_routing(task)
        chosen = configuration
        if factory is None:
            chosen = select_install(configuration or Configuration.split(adapter, model, judge_model, options), target)
            chosen.check_read_roots(out)
        kept = target / RECORDS if keep else None
        preview = trial_plan(suite.contract, suite.cases, phase="need", repeats=TRIALS, snapshot=candidate.identity,
                             record=path, configuration=chosen, adapter=task, model=asked, judge_model=judge,
                             controls=suite.control_prompts)
        preview["arms"] = list(ARMS)
        if kept is not None:
            preview["kept_record"] = str(kept)
        if probe is not None:
            preview["routing"] = {"repeats": 0 if probe.disabled else ROUTE_TRIALS,
                                  "prompts": [{"kind": kind, "prompt": prompt} for kind, prompt in probe.prompts]}
        shown, budget = _approve(suite, candidate, probe, chosen if configuration else None, approve_cases,
                                 approve_budget, kept, preview)
        if not live:
            raise Stop("live-required", "live model calls require --live", {"next": "call need again with --live"})
        head: dict[str, object] = {"schema_version": 1, "estimate": shown, "trial_plan": preview, "suite_hash": suite.identity}
        write(path, head | {"phase": "prepared"})
        trials: list[dict[str, object]] = []
        warning: dict[str, str] | None = None
        try:
            harness = _open(factory, chosen, model, budget, out, suite, candidate)
            try:
                harness.check_name(candidate)
                checks = CheckMemo()
                _check_candidate(harness, candidate, checks)
                _ = harness.preflight()
                fact = harness.run_facts.get(f"{task}_version")  # The task role only: a judge has its own CLI.
                run_trials(harness, candidate, suite, trials, checks)
                routed = None if probe is None else run_probe(harness, probe)
                spent = harness.spend()
            except BaseException as error:
                try:
                    harness.close()
                except Exception as second:
                    raise error from second  # The first error stays the recorded and the raised one.
                raise
            try:
                harness.close()
            except CodedError as error:
                if stop_kind(error.code) != "notice":
                    raise
                warning = {"code": error.code, "message": str(error)}  # Every trial finished, as `run` keeps its result.
            cli_version = _joined(trials, "cli_version") or cast("str | None", fact)
            record = _record(suite, candidate, trials, harness=task, model=asked, judge_model=judge, effort=level,
                             cli_version=cli_version, run=spent)
            if routed is not None:
                record["routing"] = routed | {"date": record["date"]}
            comparison = compare(record, records)
            result: dict[str, object] = {
                **head, "phase": "complete", "record": record, "trials": trials,
                "report": render(record, comparison), "comparison": comparison}
            if warning is not None:
                result["close_warning"] = warning
            write(path, result)
        except BaseException as error:
            code = error.code if isinstance(error, CodedError) else type(error).__name__
            write(path, head | {"phase": "failed", "error": code, "trials": trials})
            raise
        return keep_record(target, result) if keep else result


def _stored(document: dict[str, object], requested: Mapping[str, object], probe: Probe | None) -> dict[str, object]:
    """Return a completed result, only when the current call asks for what it measured."""
    record = mapping(document.get("record"))
    differs = [name for name, key in _REQUESTED if record.get(key) != requested[key]]
    if ("routing" in record) != (probe is not None):
        differs.append("routing")
    elif probe is not None and (routed := mapping(record["routing"])).get("status") != "failed":
        if routed.get("catalog_hash") != probe.identity:  # A failed probe stored no catalog.
            differs.append("catalog")
    if differs:
        raise CodedError("run-directory-in-use", "the directory holds another `need` run; these differ: "
                         + f"{', '.join(differs)}; give this call its own directory")
    return document


def _check_candidate(harness: NeedHarness, candidate: Candidate, checks: CheckMemo) -> None:
    """Stop as a baseline run does when the candidate fails the local contract check. It makes no model call."""
    checked = checks.check(harness, candidate)
    if checked.kind == "timeout":
        stop = check_timeout("baseline", checked.reason)
        stop.data["next"] = "call need again in a new directory; it retries the check"  # `need` has no resume.
        raise stop
    if not checked.passed:
        raise baseline_rejected(checked.reason)


def _check_control(adapter: str) -> None:
    capable = supporting("control")
    if adapter not in capable:
        raise CodedError("control-unsupported",
                         "a control trial needs a task adapter that can run with no skill; " + run_with(capable))


def _check_routing(adapter: str) -> None:
    capable = supporting("routing")
    if adapter not in capable:
        raise CodedError("routing-unsupported",
                         "a routing probe needs a task adapter that reports each skill start; " + run_with(capable))


def _check_conversation(adapter: str, suite: Suite) -> None:
    if any(case.journey is not None for case in suite.cases) and not Configuration.supports_conversation(adapter):
        raise CodedError("journey-unsupported", "a journey case needs a task transport that can hold a conversation; "
                         + run_with(supporting("conversation")))


def _approve(suite: Suite, candidate: Candidate, probe: Probe | None, supplied: Configuration | None,
             approve_cases: str | None, approve_budget: int | None, kept: Path | None,
             preview: Mapping[str, object]) -> tuple[dict[str, object], Budget]:
    """Size the run and check both approvals. Return the shown estimate and the budget that caps the run."""
    arm = TRIALS * sum(case_calls(suite.contract, case) for case in suite.cases)
    retries = CONTROL_RETRIES * arm  # The most: each control trial touched a skill and ran again.
    preflight = preflight_calls(supplied.identity() if supplied else None)
    routed = 0 if probe is None else probe.calls
    approved = approve_cases == suite.identity
    sized: Estimate = estimate(preflight_calls=preflight, search_calls=len(ARMS) * arm + retries + routed,
                               journey=any(case.journey is not None for case in suite.cases),
                               cap=raised_cap(approve_budget if approved else None, suite.cases))
    shown: dict[str, object] = {name: {"calls": arm} for name in ARMS}
    shown["control_retries"] = {"calls": retries}
    if probe is not None:
        shown["routing"] = {"calls": routed}
    shown |= {"preflight": {"calls": preflight}, "calls": sized.calls, "seconds": sized.seconds}
    data: dict[str, object] = {"question": _question(suite, candidate, probe, sized.calls, retries, kept),
                               "suite_hash": suite.identity, "estimate": shown, "trial_plan": preview, "skipped": list(suite.skipped),
                               "dropped_checks": list(suite.dropped)}
    if not approved:
        raise Stop("cases-unapproved", "approve the suite before any model call",
                   data | {"approve": "call need with --approve-cases HASH --approve-budget CALLS"})
    try:
        return shown, approve(sized, approve_budget, reserve=0)
    except BudgetUnapproved as error:
        raise Stop("budget-unapproved", str(error), data | {"approve": "call need with --approve-budget CALLS"}) from None


def _question(suite: Suite, candidate: Candidate, probe: Probe | None, calls: int, retries: int, kept: Path | None) -> str:
    cases = [f"{case.identifier} (family {case.family}"
             + (", control prompt)" if case.identifier in suite.control_prompts else ")") for case in suite.cases]
    skipped = [f"{case['case_id']} ({case['reason']})" for case in suite.skipped]
    routed = "" if probe is None else (f"the routing probe of {len(probe.prompts)} routing prompts "
                                       + f"({probe.calls} of those calls), ")
    gates = [f" Kind {kind} runs its gate command in both arms." for kind in suite.kinds
             if kind in suite.contract.journey_kinds() and suite.contract.grader(kind).argv]
    return (f"Skill snapshot (not locked): {candidate.identity}\n"
            + f"Approve this suite and its call budget: run {', '.join(cases)} with and without the skill, "
            + f"{TRIALS} trials per arm, {routed}at most {calls} model calls? "
            + f"{retries} of those calls run only when a control trial touches a skill and runs again. "
            + f"Skipped: {', '.join(skipped) or 'none'}. "
            + f"Checks left out of the score: {named_checks(suite.dropped) or 'none'}." + "".join(gates)
            + ("" if kept is None else f" The complete run writes its record to {kept}."))


def _open(factory: NeedFactory | None, chosen: Configuration | None, model: str, budget: Budget, out: Path,
          suite: Suite, candidate: Candidate) -> NeedHarness:
    if factory is not None:
        return factory(model, budget, lambda: None)
    assert chosen is not None
    return chosen.create(model, budget, lambda: None, out, suite.contract.surface, candidate.files)


def _joined(trials: Sequence[Mapping[str, object]], key: str) -> str | None:
    """Join the distinct values that the trials report for `key`, or return None when none reports one."""
    return "+".join(sorted({cast(str, value) for trial in trials if (value := trial.get(key)) is not None})) or None


def _skill_only(suite: Suite, candidate: Candidate) -> list[str]:
    """Name each part of the contract surface that the skill arm gets and the control arm does not."""
    surface = suite.contract.surface
    if surface is None:
        return []
    parts = [f"companion {PurePosixPath(path).name}" for path in surface.companions]
    parts += [f"agent {PurePosixPath(path).stem}" for path in surface.agents]
    if surface.mcp_config is not None:
        config = mapping(loads_untrusted(candidate.files[surface.mcp_config]))
        parts += [f"mcp server {name}" for name in mapping(config.get("mcpServers", {}))]
    return parts


def _record(suite: Suite, candidate: Candidate, trials: list[dict[str, object]], *, harness: str, model: str,
            judge_model: str | None, effort: str | None, cli_version: str | None, run: dict[str, object]) -> dict[str, object]:
    families = family_rows(trials)
    spent = cost(trials) | {"run": run}
    verdict, reason = answer(families, cast(Mapping[str, Mapping[str, int]], spent["controls"]))
    # The `input_hash` of a skipped case helps a draft of its row, and it is not part of the record.
    skipped = [{"case_id": case["case_id"], "reason": case["reason"]} for case in suite.skipped]
    return {
        "harness": harness, "cli_version": cli_version, "engine_hash": engine_hash(), "requested_model": model,
        "observed_model": _joined(trials, "model"), "judge_model": judge_model, "effort": effort,
        "suite_hash": suite.identity, "skill_hash": candidate.identity, "kinds": list(suite.kinds),
        "case_ids": suite.case_ids,
        "date": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "trials_per_arm": TRIALS,
        "families": families, "answer": verdict, "reason": reason, "skipped": skipped, "cost": spent,
        "controls": spent["controls"], "skill_only": _skill_only(suite, candidate),
        "dropped_checks": list(suite.dropped)}
