from __future__ import annotations

import json
import sys
from collections.abc import Callable, Generator
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import Literal, cast

import fromargs

from skillz_experiments._cases import CodedError
from skillz_experiments.gate import CHEAPER_SCENARIOS, POWER_EFFECTS, simulate as simulate_gate, simulate_cheaper, simulate_power
from skillz_experiments._schemas import SchemaName, render as render_schema
from skillz_experiments._records import open_record
from skillz_experiments._budget import Budget
from skillz_experiments.search import Edit
from skillz_experiments.harness import Configuration, Effort, configured_selection, doctor, stop_kind
from skillz_experiments.proof import CaseProofs
from skillz_experiments.wrapper import register as register_wrappers

Harness = Literal["claude", "codex"]
RunHarness = Literal["claude", "codex", "command"]
Metric = Literal[
    "false_promotions_2se", "false_promotions_one_holdout", "rate_2se", "rate_one_holdout",
    "true_promotions_effect_10", "true_promotions_effect_20", "true_promotions_effect_30",
    "power_effect_10", "power_effect_20", "power_effect_30",
    "cheaper_loss_5_margin_0", "cheaper_loss_5_margin_2", "cheaper_loss_5_margin_5", "cheaper_loss_0_margin_5",
    "cheaper_loss_0_margin_5_fixed_1"]
REMOVED_COMMANDS = frozenset({"dataset", "baseline", "search", "evaluate"})

class _Reported(BaseException):
    """A coded error that the command already wrote to stderr; `fromargs` lets it pass."""

@contextmanager
def _coded() -> Generator[None]:
    """Report a `CodedError` as JSON with its `code` on stderr. Then raise `_Reported`.
    A `Stop` also prints its question data on stdout, so the outer agent can read it.
    """
    try:
        yield
    except CodedError as error:
        from skillz_experiments.run import Stop
        if isinstance(error, Stop):
            print(json.dumps(error.data))
        report: dict[str, object] = {"error": str(error), "exit_code": 1, "code": error.code}
        if error.details is not None:
            report["data"] = dict(error.details)
        print(json.dumps(report), file=sys.stderr)
        raise _Reported from None

app = fromargs.App("skillz-experiment", help="Local, bounded skill experiments. No automatic installation.")

def _run_harness(model: str, harness: RunHarness | None, harness_config: Path | None,
                 command: list[str] | None, out: Path, search: bool) -> tuple[str, Configuration | Callable[[], Configuration] | None]:
    """Parse the selection without running a manager. A saved report needs no installation."""
    adapter = configured_selection(harness, harness_config, command)
    if harness_config is None and command is None:
        return adapter, None
    def load() -> Configuration:
        return (Configuration.load(harness_config, model) if harness_config is not None
                else Configuration.command(cast(list[str], command), model))

    try:
        return adapter, load()
    except (ValueError, OSError):
        from skillz_experiments.run import summary
        with suppress(OSError, ValueError):
            record = open_record(out / "run.json")
            finished = record.get("partial_finished") is True or summary(record)["baseline_finished"]
            if (not search and finished) or record.get("phase") == "complete" or stop_kind(record.get("failure_code")) == "terminal":
                return adapter, load
        raise

@app.command(name="run")
def run_command(*, target: Path, out: Path, model: str, judge_model: str | None = None, harness: RunHarness | None = None,
                harness_config: Path | None = None, command: list[str] | None = None,
                live: bool = False, edit: Edit | None = None, repeats: int | None = None, seed: int | None = None,
                approve_cases: str | None = None, approve_budget: int | None = None,
                effort: Effort | None = None, sandbox_read: list[Path] | None = None,
                sandbox_seconds: int | None = None, min_gain: float | None = None,
                min_lower_bound: float | None = None, family_budget: float | None = None,
                max_token_increase_per_gain: float | None = None,
                min_token_saving: float | None = None, min_coverage: float | None = None,
                max_quality_loss: float | None = None, history: bool | None = None,
                kind: list[str] | None = None, case: list[str] | None = None, val_policy: Literal["full", "subset"] | None = None,
                record_evidence: bool = False, nominate_on: str | None = None, reviewed_plan: str | None = None,
                search: bool = False, objective: Literal["quality", "journey-progress", "tokens", "quality-then-tokens"] | None = None) -> dict[str, object]:
    """Measure the seed. --reviewed-plan HASH defers holdout. --record-evidence saves judge inputs. --nominate-on tests a required journey criterion.
    Parameters
    ----------
    harness
        claude (default) or codex, or command for your own command (requires --command).
    harness_config
        Per-role configuration. Cannot combine with --harness or --command.
    command
        Command adapter argument array: --command EXECUTABLE ARG...
    judge_model
        Judge model. Defaults to --model.
    edit
        prose+cli edits helpers and own wedge sources; prose edits Markdown. Omitted mode can fall back.
    effort
        Claude Code effort level for every role (claude harness only).
    sandbox_read
        Absolute host path that the runner's OS sandbox mounts read-only. Repeat for more paths.
    sandbox_seconds
        Time limit of one OS sandbox command, in seconds.
    min_gain
        Smallest mean holdout delta that can promote. At least 0. Overrides the contract value.
    min_lower_bound
        Margin that the delta must clear beyond 2·SE. At least 0. Overrides the contract value.
    family_budget
        Regression budget of every holdout family. At least 0. A family in the contract `family_budgets` keeps its own.
    max_token_increase_per_gain
        Largest token change per unit of score gain. At least 0. Turns the token rule on. Overrides the contract value.
    min_token_saving
        Smallest token saving, as a share above 0 and below 1. Turns the token rule on. Overrides the contract value.
    min_coverage
        Minimum scored holdout share, from 0 to 1. Zero disables the rule.
    max_quality_loss
        Maximum plausible quality loss per case. `--min-token-saving` needs it.
    search
        Continue from the baseline into search, gate, and replay.
    objective
        If omitted, show the default token-phase plan or skip before search. Use quality to opt out. Repeat until approval.
    kind
        Repeat to score only named kinds. Otherwise score task and evaluate journeys, or score all journey kinds if no task. Frozen on first run.
    case
        Repeat for a named seed check. No holdout, search, or promotion. Not a suite baseline.
    """
    flags = {"min_gain": min_gain, "min_lower_bound": min_lower_bound, "family_budget": family_budget,
             "max_token_increase_per_gain": max_token_increase_per_gain, "min_token_saving": min_token_saving,
             "min_coverage": min_coverage, "max_quality_loss": max_quality_loss}
    statistics = {name: value for name, value in flags.items() if value is not None}
    with _coded():
        from skillz_experiments.run import run
        adapter, configuration = _run_harness(model, harness, harness_config, command, out, search)
        return run(target, out, model, adapter=cast(RunHarness, adapter), configuration=configuration, live=live, edit=edit,
                   review=(reviewed_plan, CaseProofs.review_hash) if reviewed_plan is not None else None,
                   repeats=repeats, seed=seed, approve_cases=approve_cases, approve_budget=approve_budget, effort=effort,
                   sandbox_read=None if sandbox_read is None else [str(path) for path in sandbox_read], objective=objective,
                   sandbox_seconds=sandbox_seconds, statistics=statistics or None,
                   judge_model=judge_model, history=history, kinds=kind or (), case_ids=case or (), val_policy=val_policy,
                   search=search, record_evidence=record_evidence, nominate_on=nominate_on)

@app.command(name="doctor")
def doctor_command(*, harness: Harness = "claude") -> dict[str, object]:
    """Check the host for a run with no model call: tools, login, sandbox, and skill isolation, in one pass.

    The command exits 0 even when a check fails. Read `ok` in the report: it is false when any check fails.
    """
    with _coded():
        return doctor(harness)

@app.command(name="export")
def export_command(run: Path, *, out: Path) -> dict[str, object]:
    """Write the winner as a private local patch and a redacted report, without installation."""
    from skillz_experiments.run import export as export_run
    with _coded():
        return export_run(run, out)

@app.command(name="watch")
def watch_command(out: Path, *, port: int = 0) -> None:
    """Serve a read-only page of `<out>/run.json` on 127.0.0.1 until Ctrl-C. Stdout gives its `url`; port 0 picks one."""
    from skillz_experiments.run import watch
    with _coded():
        watch(out, port)
@app.command(name="audit-facts")
def audit_facts_command(directory: Path) -> dict[str, object]:
    """Report fixed rubric checks for a skill directory as facts, without grading it."""
    from skillz_experiments._facts import audit_facts
    return audit_facts(directory)

@app.command(name="scaffold")
def scaffold_command(*, target: Path) -> dict[str, object]:
    """Write a draft journey contract to `<target>/evals/autoimprove.json`. It makes no model call and never replaces a contract."""
    from skillz_experiments._scaffold import scaffold
    with _coded():
        return scaffold(target)

def _checked(report: dict[str, object]) -> dict[str, object]:
    if not report["ok"]:
        print(json.dumps(report))
        raise _Reported
    return report

@app.command(name="test")
def test_command(*, target: Path, draft: Path, case: str | None = None, baseline: Path | None = None,
                 kind: list[str] | None = None, check_proofs: bool = False, regrade: Path | None = None) -> dict[str, object]:
    """Inspect one draft case offline. Grading proofs or using saved observations requires an approved contract."""
    from skillz_experiments._validate import assess
    with _coded():
        return _checked(assess(target, draft, case, kind or (), baseline, check_proofs, regrade))

@app.command(name="validate")
def validate_command(*, target: Path, draft: Path | None = None, seed: int | None = None,
                     kind: list[str] | None = None, edit: Edit | None = None) -> dict[str, object]:
    """Check target diagnostics and the run-matched free edit mode. Exit 1 for error findings."""
    from skillz_experiments._validate import validate as check_target
    return _checked(check_target(target, draft, seed, kind or (), edit))

@app.command(name="plan")
def plan_command(*, target: Path, draft: Path | None = None, seed: int | None = None,
                 kind: list[str] | None = None, edit: Edit | None = None, repeats: int | None = None,
                 planning_call_cap: int | None = None, harness_config: Path | None = None,
                 sandbox_seconds: int | None = None, multi_pass: bool = False, nominate_on: str | None = None) -> dict[str, object]:
    """Preview a free run. --multi-pass checks trusted controls. --nominate-on checks a required journey criterion."""
    from skillz_experiments._validate import validate as check_target
    return _checked(check_target(target, draft, seed, kind or (), edit, preview=True, repeats=repeats, multi_pass=multi_pass,
                                 planning_call_cap=planning_call_cap, harness_config=harness_config, sandbox_seconds=sandbox_seconds, nominate_on=nominate_on))

@app.command(name="schema")
def schema_command(name: SchemaName) -> None:
    """Print the JSON Schema of an author file: evals, journeys, contract, or draft. Python stays the source of truth."""
    _ = sys.stdout.write(render_schema(name))

def _simulation_report() -> dict[str, object]:
    result = simulate_gate()
    report: dict[str, object] = {
        "trials": result.trials, "cases": result.cases,
        "false_promotions_2se": result.false_promotions_2se,
        "false_promotions_one_holdout": result.false_promotions_one_holdout,
        "rate_2se": result.rate_2se, "rate_one_holdout": result.rate_one_holdout, "live_calls": 0}
    for effect in POWER_EFFECTS:
        power = simulate_power(effect)
        label = round(effect * 100)
        report[f"true_promotions_effect_{label}"] = power.promotions
        report[f"power_effect_{label}"] = power.rate
    for loss, margin, fixed in CHEAPER_SCENARIOS:
        report[_cheaper_key(loss, margin, fixed)] = simulate_cheaper(loss, margin, fixed=fixed).rate
    return report

def _cheaper_key(loss: float, margin: float, fixed: int) -> str:
    """Name a `promote-cheaper` rate by its true loss and margin in hundredths of a score, and its fixed cases."""
    key = f"cheaper_loss_{round(loss * 100)}_margin_{round(margin * 100)}"
    return f"{key}_fixed_{fixed}" if fixed else key

def _simulation_figure(metric: Metric) -> int | float:
    """Compute only the figure that `metric` names; it equals the same key of the full report."""
    for effect in POWER_EFFECTS:
        label = round(effect * 100)
        if metric == f"true_promotions_effect_{label}":
            return simulate_power(effect).promotions
        if metric == f"power_effect_{label}":
            return simulate_power(effect).rate
    for loss, margin, fixed in CHEAPER_SCENARIOS:
        if metric == _cheaper_key(loss, margin, fixed):
            return simulate_cheaper(loss, margin, fixed=fixed).rate
    return cast(int | float, getattr(simulate_gate(), metric))

@app.command(name="self-test")
def self_test(*, model: str | None = None, preflight_only: bool = False, simulate: bool = False,
              metric: Metric | None = None, harness_config: Path | None = None, max_invocations: int = 20,
              max_seconds: float = 1200) -> dict[str, object] | int | float:
    """Check the harness without a run (--preflight-only) or print the gate's false-promotion rates and power (--simulate).
    With --simulate, --metric NAME prints only that number, so `ratchet.py measure` can read it.
    With --preflight-only and no --harness-config, every role runs on Claude Code, as `run` does.
    """
    if preflight_only == simulate:
        raise ValueError("choose exactly one of --preflight-only or --simulate")
    if metric is not None and not simulate:
        raise ValueError("--metric requires --simulate")
    if simulate:
        return _simulation_report() if metric is None else _simulation_figure(metric)
    with _coded():
        if model is None and harness_config is None:
            raise CodedError("usage", "--preflight-only needs models for task, reflection, judge; pass --model or a --harness-config with each model")
        configuration = (Configuration.load(harness_config, model) if harness_config is not None
                         else Configuration.single("claude", cast(str, model)))
        adapter = configuration.installed().create(model or "", Budget(max_invocations, max_seconds, reserve=0), lambda: None)
        warning: str | None = None
        try:
            result = adapter.preflight()
        finally:
            try:
                adapter.close()
            except CodedError as error:
                if stop_kind(error.code) != "notice":
                    raise
                warning = str(error)
        return result if warning is None else result | {"close_warning": warning}
@app.command(name="replay")
def replay(run: Path, *, case: str, arm: str, judge_detail: bool = False, rerun: bool = False) -> dict[str, object]:
    """Inspect saved development evidence. Use --arm seed or --arm winner. Never starts a rerun."""
    try:
        return CaseProofs.replay(run, case=case, arm=arm, judge_detail=judge_detail, rerun=rerun)
    except ValueError as error:
        raise fromargs.CliError(str(error), exit_code=3) from None
@app.command(name="rerun")
def rerun(saved: Path, *, target: Path, case_file: Path, case: str, arm: Literal["seed", "winner"], harness: Harness, model: str,
          judge_model: str | None = None, effort: Effort | None = None, live: bool = False, approve_rerun: str | None = None,
          approve_budget: int | None = None, approve_send: bool = False) -> dict[str, object]:
    """Preview one trial. Running needs live and budget approvals, plus --approve-send if the case has no visibility label."""
    from skillz_experiments.run import run
    try:
        return run.rerun(saved, target=target, case_file=case_file, case=case, arm=arm, harness=harness, model=model, judge_model=judge_model,
                         effort=effort, live=live, approve_rerun=approve_rerun, approve_budget=approve_budget, approve_send=approve_send)
    except ValueError as error:
        raise fromargs.CliError(str(error), exit_code=3) from None
register_wrappers(app.group("harness-wrapper", help="Reference wrappers for the command adapter. Each speaks JSON protocol version 1."))
def main(argv: list[str] | None = None) -> int:
    arguments = sys.argv[1:] if argv is None else argv
    try:
        if arguments and arguments[0] in REMOVED_COMMANDS:
            with _coded():
                raise CodedError("command-removed", f"`{arguments[0]}` is removed; use `run` for the whole flow, "
                                 + "then `export` to write the patch")
        return CaseProofs.replay_diagnostics(app.run, arguments)
    except _Reported:
        return 1
    except (OSError, ValueError, RuntimeError) as error:
        print(json.dumps({"error": str(error), "exit_code": 1}), file=sys.stderr)
        return 1