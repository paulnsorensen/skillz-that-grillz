from __future__ import annotations

import json
import sys
from collections.abc import Callable, Generator
from contextlib import contextmanager
from pathlib import Path
from typing import Literal, cast

import fromargs

from skillz_experiments._cases import CodedError, digest
from skillz_experiments.gate import simulate as simulation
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
REMOVED_COMMANDS = frozenset({"dataset", "baseline", "search", "evaluate", "test"})

class _Reported(BaseException):
    """A coded error that the command already wrote to stderr; `fromargs` lets it pass."""

@contextmanager
def _coded(**evidence: object) -> Generator[None]:
    """Report the coded error on stderr and any Stop question on stdout."""
    try:
        yield
    except CodedError as error:
        from skillz_experiments.run import Stop
        report: dict[str, object] = {"error": str(error), "exit_code": 1, "code": error.code}
        if isinstance(error, Stop):
            print(json.dumps(error.data | evidence))
        else:
            report.update(evidence)
        if error.details is not None:
            report["data"] = dict(error.details)
        print(json.dumps(report), file=sys.stderr)
        raise _Reported from None

app = fromargs.App("skillz-experiment", help="Local, bounded skill experiments. No automatic installation.")

def _run_harness(model: str, harness: RunHarness | None, harness_config: Path | None,
                 command: list[str] | None, out: Path, search: bool) -> tuple[str | None, Configuration | Callable[[], Configuration] | None]:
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
        try:
            record = open_record(out / "run.json")
            finished = record.get("partial_finished") is True or summary(record)["baseline_finished"]
            if (not search and finished) or record.get("phase") == "complete" or stop_kind(record.get("failure_code")) == "terminal":
                return adapter, load
        except (OSError, ValueError) as error:
            if isinstance(error, CodedError) and error.code == "run-schema-old":
                return adapter, load  # Let the run reject the record under its lock.
        raise

@app.command(name="run")
def run_command(*, target: Path, out: Path, model: str, judge_model: str | None = None, harness: RunHarness | None = None,
                harness_config: Path | None = None, command: list[str] | None = None, live: bool = False, edit: Edit | None = None,
                repeats: int | None = None, seed: int | None = None, approve_cases: str | None = None, approve_budget: int | None = None, compare_cut: Path | None = None,
                effort: Effort | None = None, sandbox_read: list[Path] | None = None, sandbox_seconds: int | None = None, min_gain: float | None = None,
                min_lower_bound: float | None = None, family_budget: float | None = None, max_token_increase_per_gain: float | None = None,
                min_token_saving: float | None = None, min_coverage: float | None = None, max_quality_loss: float | None = None,
                history: bool | None = None, kind: list[str] | None = None, case: list[str] | None = None, record_evidence: bool = False,
                val_policy: Literal["full", "subset"] | None = None, nominate_on: str | None = None, reviewed_plan: str | None = None,
                search: bool = False, objective: Literal["quality", "journey-progress", "tokens", "quality-then-tokens"] | None = None) -> dict[str, object]:
    """Measure the seed. --reviewed-plan HASH defers holdout. --record-evidence saves judge inputs. --nominate-on tests a required journey criterion.
    Parameters
    ----------
    harness
        claude, codex, or command for your own command (requires --command). No default.
    harness_config
        Per-role configuration. Cannot combine with --harness or --command.
    command
        Repeat for each command argument: --command=EXECUTABLE --command=ARG.
    judge_model
        Judge model. Defaults to --model.
    edit
        prose+cli edits helpers and own wedge sources; prose edits Markdown. Omitted mode can fall back.
    effort
        Reasoning effort for every role (claude or codex harness). ultra and persistent need a codex model that lists them.
    sandbox_read
        Absolute host path that the runner's OS sandbox mounts read-only (claude harness only). Repeat for more paths.
    sandbox_seconds
        Time limit of one OS sandbox command, in seconds (claude harness only).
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
        Repeat for a named seed check. --reviewed-plan pins the full draft. No holdout, search, or promotion. Not a suite baseline.
    compare_cut
        Compare one shorter SKILL.md with the current version on exactly three approved tasks. Never eligible for search.
    """
    flags = {"min_gain": min_gain, "min_lower_bound": min_lower_bound, "family_budget": family_budget,
             "max_token_increase_per_gain": max_token_increase_per_gain, "min_token_saving": min_token_saving,
             "min_coverage": min_coverage, "max_quality_loss": max_quality_loss}
    statistics = {name: value for name, value in flags.items() if value is not None}
    evidence: dict[str, object] = {}
    if approve_cases is not None or approve_budget is not None:
        evidence["approval_input"] = {"cases_digest": digest(approve_cases) if approve_cases is not None else None, "budget": approve_budget}
    with _coded(**evidence):
        from skillz_experiments.run import run
        adapter, configuration = _run_harness(model, harness, harness_config, command, out, search)
        return run(target, out, model, adapter=adapter, configuration=configuration, live=live, edit=edit, review=reviewed_plan, repeats=repeats, seed=seed, compare_cut=compare_cut,
                   approve_cases=approve_cases, approve_budget=approve_budget, effort=effort, sandbox_seconds=sandbox_seconds, objective=objective,
                   sandbox_read=None if sandbox_read is None else [str(path) for path in sandbox_read], statistics=statistics or None, search=search,
                   judge_model=judge_model, history=history, kinds=kind or (), case_ids=case or (), val_policy=val_policy, record_evidence=record_evidence, nominate_on=nominate_on) | evidence

@app.command(name="doctor")
def doctor_command(*, harness: Harness | None = None) -> dict[str, object]:
    """Check tools, login, sandbox, and skill isolation without a model call.
    Name the harness: there is no default. Exit 0 even on failed checks. Read `ok` in the report.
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

@app.command(name="review")
def review_command(*, target: Path, out: Path, approve_cases: str | None = None) -> dict[str, object]:
    """Write the skill's whole eval set to the HTML page --out. --approve-cases HASH records the user's approval of that set."""
    from skillz_experiments._validate import draft_contract
    from skillz_experiments.run import review
    with _coded():
        return review(target, draft_contract(target, []), out, approve_cases)

def _checked(report: dict[str, object]) -> dict[str, object]:
    if not report["ok"]:
        print(json.dumps(report))
        raise _Reported
    return report

@app.command(name="validate")
def validate_command(*, target: Path, draft: Path | None = None, seed: int | None = None,
                     kind: list[str] | None = None, edit: Edit | None = None) -> dict[str, object]:
    """Check target diagnostics and the run-matched free edit mode. Exit 1 for error findings."""
    from skillz_experiments._validate import validate as check_target
    return _checked(check_target(target, draft, seed, kind or (), edit))

@app.command(name="plan")
def plan_command(*, target: Path, draft: Path | None = None, seed: int | None = None,
                 kind: list[str] | None = None, edit: Edit | None = None, repeats: int | None = None,
                 planning_call_cap: int | None = None, model: str | None = None, judge_model: str | None = None,
                 harness: RunHarness | None = None, harness_config: Path | None = None, command: list[str] | None = None,
                 effort: Effort | None = None, sandbox_read: list[Path] | None = None, sandbox_seconds: int | None = None,
                 multi_pass: bool = False, nominate_on: str | None = None) -> dict[str, object]:
    """Preview a free run. --multi-pass binds reviewed inputs. --nominate-on checks a required journey criterion."""
    from skillz_experiments._validate import validate as check_target
    return _checked(check_target(target, draft, seed, kind or (), edit, preview=True, repeats=repeats, multi_pass=multi_pass,
                                 model=model, judge_model=judge_model, harness=harness, harness_config=harness_config, command=command,
                                 effort=effort, sandbox_read=sandbox_read, sandbox_seconds=sandbox_seconds,
                                 planning_call_cap=planning_call_cap, nominate_on=nominate_on))

@app.command(name="schema")
def schema_command(name: SchemaName) -> None:
    """Print the JSON Schema of a skill file: evals, journeys, contract, draft, grading, or need. Python stays the source of truth."""
    _ = sys.stdout.write(render_schema(name))

@app.command(name="compare")
def compare_command(base: Path, candidate: Path, *, base_seed: str, candidate_seed: str) -> dict[str, object]:
    """Compare two finished development baselines offline. Supply each skill's independently saved seed hash."""
    from skillz_experiments.run import run
    with _coded():
        return run.compare(base, candidate, base_seed=base_seed, candidate_seed=candidate_seed)

@app.command(name="need")
def need_command(*, target: Path, out: Path, model: str, harness: Harness | None = None, judge_model: str | None = None,
                 effort: Effort | None = None, live: bool = False, approve_cases: str | None = None,
                 approve_budget: int | None = None, kind: list[str] | None = None, routing: bool = False, keep: bool = True) -> dict[str, object]:
    """Score a skill with the skill and with no skill. Approve the cases and the calls first. With no --kind, run task.
    --routing also probes which skill each trigger and near-miss prompt starts.
    The complete run writes its record into evals/need.json of the skill. --no-keep leaves the skill unchanged."""
    from skillz_experiments.run import run
    with _coded():
        return run.need(target, out, model, adapter=harness, judge_model=judge_model, effort=effort, live=live,
                        approve_cases=approve_cases, approve_budget=approve_budget, kinds=kind or (), routing=routing, keep=keep)

@app.command(name="self-test")
def self_test(*, model: str | None = None, preflight_only: bool = False, simulate: bool = False,
              metric: Metric | None = None, harness: Harness | None = None, harness_config: Path | None = None,
              max_invocations: int = 20, max_seconds: float = 1200) -> dict[str, object] | int | float:
    """Check the harness without a run (--preflight-only) or print the gate's false-promotion rates and power (--simulate).
    With --simulate, --metric NAME prints only that number, so `ratchet.py measure` can read it.
    --preflight-only needs --harness, which runs every role on it, or --harness-config."""
    if preflight_only == simulate:
        raise ValueError("choose exactly one of --preflight-only or --simulate")
    if metric is not None and not simulate:
        raise ValueError("--metric requires --simulate")
    if simulate:
        return simulation.report() if metric is None else simulation.figure(metric)
    with _coded():
        _ = configured_selection(harness, harness_config, None)
        if model is None and harness_config is None:
            raise CodedError("usage", "--preflight-only needs models for task, reflection, judge; pass --model or a --harness-config with each model")
        configuration = (Configuration.load(harness_config, model) if harness_config is not None
                         else Configuration.single(harness, cast(str, model)))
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
                raise CodedError("command-removed", f"`{arguments[0]}` is removed; use `validate` to check a skill that you trust "
                                 + "(it can run the gate files), `run` for the whole flow, then `export` to write the patch")
        return CaseProofs.replay_diagnostics(app.run, arguments)
    except _Reported:
        return 1
    except (OSError, ValueError, RuntimeError) as error:
        print(json.dumps({"error": str(error), "exit_code": 1}), file=sys.stderr)
        return 1