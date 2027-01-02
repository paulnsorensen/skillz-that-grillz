"""One new development trial from independently supplied local sources."""
from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import cast

from skillz_experiments._budget import SECONDS_PER_CALL, Budget, CallRateLimited, CallTimeout
from skillz_experiments._candidate import NEW_CLI, Candidate
from skillz_experiments._cases import Case, CodedError, Fixture, Split, digest, mapping, string, text_map
from skillz_experiments._contract import Contract
from skillz_experiments._intake import IntakeCase, check_criteria, check_helper_input, intake_contract, load_draft
from skillz_experiments._new_cli import parse_value
from skillz_experiments._records import SCHEMA_VERSION, read_text, stored_outcomes
from skillz_experiments._redact import redact
from skillz_experiments.evaluation import CheckMemo
from skillz_experiments.harness import ClaudeOptions, Configuration, Effort, stop_kind
from skillz_experiments.run._prose_targets import capture_built
from skillz_experiments.run._record_fields import unique_json_keys
from skillz_experiments.run._rerun_grant import consume, issue


class _Refused(ValueError):
    """A diagnostic that contains no input text or host paths."""


def _object(root: Path, name: str, limit: int) -> dict[str, object]:
    try:
        return mapping(cast(object, json.loads(read_text(root, name, limit), object_pairs_hook=unique_json_keys)))
    except (ValueError, RecursionError):
        raise _Refused(f"cannot read a valid {name}") from None


def _rows(value: object) -> list[object]:
    if not isinstance(value, list):
        raise _Refused("saved cases and outcomes must be lists")
    return cast(list[object], value)


def _saved_case(manifest: dict[str, object], case: str) -> tuple[dict[str, object], bool]:
    matches = [row for item in _rows(manifest.get("cases")) if (row := mapping(item)).get("id") == case]
    if len(matches) != 1 or matches[0].get("split") not in ("train", "validation"):
        raise _Refused("rerun requires one known development case")
    row = matches[0]
    if row.get("provider_approved") is not True:
        raise _Refused("rerun requires a previously approved case")
    unlabeled = "visibility" not in row
    if not unlabeled and row["visibility"] != "public":
        raise _Refused("rerun refuses cases marked private or with invalid visibility")
    return row, unlabeled


def _local_case(path: Path, row: dict[str, object], manifest: dict[str, object], contract: Contract) -> Case:
    drafts = load_draft(path, ())
    if len(drafts) != 1 or drafts[0].identifier != row["id"]:
        raise _Refused("--case-file must contain just the selected case in draft format")
    local = drafts[0]
    # Intake maps ordinary draft tasks to the kind selected for the run.
    kind = string(row.get("kind"), "frozen kind")
    grader = contract.grader(kind)
    if local.pending or local.journey is not None or grader.type != "judge" or grader.capture:
        raise _Refused("rerun supports only ordinary single-turn cases with a judge grader and no capture")
    split = cast(Split, row["split"])
    intake = IntakeCase(local.identifier, local.family, kind, local.request, local.source, local.files,
                        local.expected, regression=local.regression, split=split)
    expected = intake.data() | {"provider_approved": True, "provenance": local.source}
    saved = {key: value for key, value in row.items() if key not in ("files", "visibility")}
    # Only resolve fixture references in the selected row. Never stage a saved fixture.
    fixtures = cast(dict[str, Fixture], mapping(manifest.get("fixtures", {})))
    if "files" in row:
        saved["files"] = text_map(row["files"], fixtures)
    if digest(saved) != digest(expected):
        raise _Refused("local case differs from the frozen case")
    check_helper_input(contract, [local])
    check_criteria(contract, [intake])
    case = Case(local.identifier, local.family, split, local.request, local.files, local.expected,
                local.source, True, kind=kind, regression=local.regression)
    if not case.eligible:
        raise _Refused("rerun requires a complete judged case")
    return case


def _check_outcome(record: dict[str, object], case: Case, identity: str) -> None:
    try:
        count = sum(1 for _ in stored_outcomes(record, case.identifier, case.split, identity))
    except CodedError as error:
        repeat = "invalid or duplicate stored repeat for the selected case and arm"
        messages = {
            "outcome-list": "saved cases and outcomes must be lists",
            "outcome-split": "stored outcome split differs from the frozen case",
            "outcome-identity": "stored outcome differs from the frozen case or candidate",
            "outcome-repeat": repeat,
            "outcome-repeat-duplicate": repeat,
        }
        raise _Refused(messages.get(error.code, str(error))) from None
    if not count:
        raise _Refused("no stored outcome for the selected case and arm")


def _exported_identity(candidate: Candidate, value: str) -> str:
    """Restore the virtual slot for comparison only. The harness gets the local candidate."""
    files = candidate.files | {NEW_CLI: value}
    frozen = candidate.frozen.copy()
    if value.strip():
        cli = parse_value(value)
        # Capture uses a byte limit, but the generated module's limit is in characters.
        if frozen.get(cli.path) == cli.module.encode("utf-8"):
            files[cli.path] = frozen.pop(cli.path).decode("utf-8")
    return replace(candidate, files=files, frozen=frozen).identity


def _local_candidate(target: Path, contract: Contract, record: dict[str, object], arm: str) -> tuple[Candidate, str]:
    try:
        candidate = capture_built(target, contract)
    except CodedError as error:
        if error.code not in ("target-not-built", "runtime-ignored"):
            raise
        # The original message holds a host path.
        raise _Refused(f"{error.code}: the local target lacks an archive that it runs, or Git ignores it; "
                       + "restore the archive of the recorded skill, then run the preview again") from None
    identity = record.get("seed_hash" if arm == "seed" else "winner_hash")
    if not isinstance(identity, str):
        raise _Refused("local target differs from the selected frozen candidate")
    if candidate.identity == identity:
        return candidate, identity
    value: object = None
    if arm == "winner" and "auto_cli" in record:
        value = mapping(record.get("winner", {})).get(NEW_CLI)
    elif mapping(record.get("seed", {})).get(NEW_CLI) == "":
        value = ""
    if isinstance(value, str) and _exported_identity(candidate, value) == identity:
        return candidate, identity
    raise _Refused("local target differs from the selected frozen candidate")


def _inputs(saved: Path, target: Path, case_file: Path, case: str, arm: str) -> tuple[dict[str, object], Candidate, Case, bool]:
    if (saved.is_symlink() or target.is_symlink() or case_file.is_symlink() or (target / "evals").is_symlink()
            or saved.resolve().is_relative_to(target.resolve()) or target.resolve().is_relative_to(saved.resolve())
            or case_file.resolve().is_relative_to(saved.resolve()) or case_file.resolve().is_relative_to(target.resolve())):
        raise _Refused("use separate local target and case sources, with no input symlinks")
    record = _object(saved, "run.json", 10_000_000)
    if type(record.get("schema_version")) is not int or record["schema_version"] != SCHEMA_VERSION:
        raise _Refused("unsupported run record schema")
    manifest = _object(saved, "cases.json", 2_000_000)
    if type(manifest.get("schema_version")) is not int or manifest["schema_version"] != 1 or digest(manifest) != record.get("dataset_hash"):
        raise _Refused("dataset differs from the frozen record")
    row, unlabeled = _saved_case(manifest, case)
    contract = intake_contract(target)
    if contract.identity != record.get("contract_hash") or digest(record.get("contract")) != contract.identity:
        raise _Refused("local contract differs from the frozen record")
    if contract.surface is not None and (contract.surface.mcp_config or contract.surface.agents or contract.surface.companions):
        raise _Refused("rerun does not support MCP, custom agents, or companion skills")
    selected = _local_case(case_file, row, manifest, contract)
    candidate, identity = _local_candidate(target, contract, record, arm)
    _check_outcome(record, selected, identity)
    return record, candidate, selected, unlabeled


def _perform(configuration: Configuration, identity: dict[str, object], candidate: Candidate,
             case: Case, preflight: int) -> dict[str, object]:
    total = preflight + 2
    budget = Budget(total, total * SECONDS_PER_CALL, reserve=0, rerun_preflight=preflight)
    stage = "preflight"
    score: float | None = None
    try:
        harness = configuration.create(configuration.roles["task"].model, budget, lambda: None,
                                       surface=candidate.contract.surface if candidate.contract else None,
                                       files=candidate.files)
        try:
            if harness.identity != identity:
                raise _Refused("local harness changed after the approval check")
            harness.check_name(candidate)
            evidence = harness.preflight()
            if evidence["live_calls"] != preflight or budget.calls != preflight:
                raise _Refused("preflight count differs from the plan")
            stage = "evaluation"
            result = harness.evaluate(candidate, case, checks=CheckMemo(retry_timeouts=False))
            report = _report(result, budget)
            if report["status"] == "scored":
                score = cast(float, report["judge_score"])
            return report
        finally:
            try:
                harness.close()
            except CodedError as error:
                if stop_kind(error.code) != "notice":
                    raise
    except Exception as error:
        # Provider errors can contain task text, stderr, and workspace paths. Never forward or log them.
        if isinstance(error, CodedError) and error.code == "credential-changed":
            scored = f" Judge score: {score}." if score is not None else ""
            raise _Refused(f"rerun stopped with credential-changed after {budget.calls} claimed calls; no retry. "
                           + "Check provider charges. Log in again with Claude Code before starting a new trial."
                           + scored) from None
        if stage == "preflight" and isinstance(error, CodedError) and error.code == "network-isolation-failed":
            raise _Refused(f"rerun preflight stopped with network-isolation-failed after {budget.calls} claimed calls; no retry. "
                           + "Repair Claude Code sandbox isolation so Bash cannot reach the host network or Unix sockets. "
                           + "There is no unsafe fallback.") from None
        reason = ("timed out" if isinstance(error, CallTimeout)
                  else "rate limited" if isinstance(error, CallRateLimited)
                  else "failed")
        raise _Refused(f"rerun {stage} {reason} after {budget.calls} claimed calls; no retry") from None


def _report(result: dict[str, object], budget: Budget) -> dict[str, object]:
    judge = mapping(result.get("scores", {})).get("judge")
    status = result.get("status")
    if status not in ("activation-rejected", "candidate-contract-rejected"):
        if type(judge) not in (int, float) or not 0 <= cast(float, judge) <= 1 or budget.calls != budget.maximum:
            raise _Refused("the rerun has no valid score")
        status = "scored"
    criteria = mapping(result.get("criteria", {}))
    verdicts = [{"id": redact(name), "level": mapping(verdict)["level"]} for name, verdict in criteria.items()]
    return {"source": "rerun", "live_calls": budget.calls, "calls_by_role": budget.calls_by_role,
            "status": status, "judge_score": judge, "criteria": verdicts, "loaded": result.get("loaded") is True}


def rerun(saved: Path, *, target: Path, case_file: Path, case: str, arm: str,
          harness: str, model: str, judge_model: str | None = None, effort: Effort | None = None,
          live: bool = False, approve_rerun: str | None = None, approve_budget: int | None = None,
          approve_send: bool = False) -> dict[str, object]:
    if arm not in ("seed", "winner"):
        raise _Refused("rerun requires --arm seed or --arm winner")
    try:
        record, candidate, selected, unlabeled = _inputs(saved, target, case_file, case, arm)
        options = ClaudeOptions.parse({"effort": effort})
        configuration = Configuration.split(harness, string(model, "model"), judge_model, options)
        configuration.check_boundary(saved)
        configuration = configuration.for_target(target)
        configuration.check_boundary(saved)
        identity = configuration.identity()
        paths = [path.resolve() for path in (saved, target, case_file)]
    except _Refused:
        raise
    except Exception:
        raise _Refused("cannot validate the saved record or the local target, case, and harness") from None
    if identity != record.get("harness"):
        raise _Refused("local built-in harness configuration differs from the frozen record")
    preflight = Configuration.claude_preflight_calls(identity)
    total = preflight + 2
    estimate = {"preflight": preflight, "task": 1, "judge": 1, "calls": total, "retries": 0}
    visibility = "missing" if unlabeled else "public"
    binding = digest({"operation": "one-case-rerun-v3", "record": digest(record), "case": case, "arm": arm,
                      "candidate": candidate.identity, "harness": identity, "estimate": estimate,
                      "paths": [str(path) for path in paths], "visibility": visibility})
    display: dict[str, object] = {"case": redact(case), "split": selected.split, "arm": arm, "harness": harness,
                                 "model": redact(model), "judge_model": redact(configuration.roles["judge"].model)}
    if not live and approve_rerun is None and approve_budget is None and not approve_send:
        disclosure = f"Rerun sends the matching local case to the model provider through {harness}."
        if unlabeled:
            disclosure += " The visibility label is missing. Add --approve-send only with fresh permission to send this case."
        return display | {"source": "rerun-preview", "estimate": estimate, "approval": issue(binding, paths), "live_calls": 0,
                          "visibility": visibility, "disclosure": disclosure, **options.data()}
    need_approval = f"rerun requires --live, an unused --approve-rerun token and --approve-budget {total}; run the preview first"
    if not live or approve_rerun is None or approve_budget != total:
        raise _Refused(need_approval)
    if unlabeled and not approve_send:
        raise _Refused("the case has no visibility label; rerun requires fresh permission to send it via --approve-send")
    if not consume(approve_rerun, binding, paths):
        raise _Refused(need_approval)
    return display | _perform(configuration, identity, candidate, selected, preflight)
