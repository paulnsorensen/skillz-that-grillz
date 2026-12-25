"""Run one saved case through the real CLI with synthetic vendor executables."""
from __future__ import annotations

import json
import tempfile
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import cast

import pytest

from skillz_experiments._budget import Budget, BudgetExhausted
from skillz_experiments._cli import main
from skillz_experiments._candidate import NEW_CLI, Candidate
from skillz_experiments._cases import digest
from skillz_experiments._intake import DRAFT_NAME, IntakeCase, case_hash, freeze, intake_contract, load_draft
from skillz_experiments._records import SCHEMA_VERSION, read, write
from skillz_experiments.harness import ClaudeOptions, Configuration
from support import Scenario, call_cli, cli_error, make_scenario, make_vendor_bin, read_cases, read_events, snapshot


def saved(base: Path, monkeypatch: pytest.MonkeyPatch, harness: str, mode: str = "rerun-normal",
          arm: str = "seed", *, partial: bool = False, judged: bool = True) -> tuple[Scenario, Path, list[str]]:
    scenario = make_scenario(base)
    if judged:
        contract_file = scenario.target / "evals/autoimprove.json"
        write(contract_file, read(contract_file) | {"kinds": {"task": {"grader": "judge", "rubric": "Match the reference."}}})
    contract = intake_contract(scenario.target)
    seed = Candidate.capture(scenario.target, [], contract).identity
    if arm == "winner":
        _ = (scenario.target / "SKILL.md").write_text(scenario.original.replace("Copy fixture.md unchanged.", "Uppercase fixture.md."))
    selected = Candidate.capture(scenario.target, [], contract).identity
    case_file = base / "trusted.json"
    _ = case_file.write_text(json.dumps(scenario.draft[:1]))
    draft, = load_draft(case_file)
    case = IntakeCase(draft.identifier, draft.family, draft.kind, draft.request, draft.source, draft.files,
                      draft.expected, split="validation")
    hidden = replace(case, identifier="hidden", family="hidden", split="holdout", request="UNRELATED-HOLDOUT")
    manifest = scenario.out / "cases.json"
    freeze(manifest, [case, hidden], 1, case_hash([case, hidden], 1))
    # Keep synthetic process state outside the saved run.
    vendor = replace(scenario, out=base / "vendor")
    vendor.out.mkdir()
    binary = make_vendor_bin(vendor, base, harness, mode)
    monkeypatch.setenv("PATH", str(binary), prepend=":")
    identity = Configuration.single(harness, "offline-test").identity()
    outcome = {"case_id": case.identifier, "case_hash": digest(case.identifier), "split": "validation",
               "arm": "baseline" if partial else "search", "repeat": 0, "candidate_hash": selected,
               "scores": {"judge": 0.5}} | ({} if partial else {"search_candidate": selected})
    write(scenario.out / "run.json", {
        "schema_version": SCHEMA_VERSION, "run_id": "offline-fixture", "dataset_hash": digest(read(manifest)),
        "contract": contract.data(), "contract_hash": contract.identity, "harness": identity,
        "target_root": "/not-a-local-target", "command": ["/not-a-local-launcher"],
        "seed_hash": seed, "approve_budget": 999, "approve_cases": "old-approval",
        **({"winner_hash": selected} if arm == "winner" else {}),
        "outcomes": [outcome, outcome | {"case_id": hidden.identifier, "split": "holdout"},
                     outcome | {"arm": "search", "search_candidate": "another-candidate"}],
    })
    args = ["rerun", str(scenario.out), "--target", str(scenario.target), "--case-file", str(case_file),
            "--case", case.identifier, "--arm", arm, "--harness", harness, "--model", "offline-test", "--json"]
    return scenario, vendor.out / "vendor.jsonl", args


@pytest.mark.ac("gh-306:AC-3")
@pytest.mark.parametrize(("harness", "arm", "preflight"), [("codex", "seed", 0), ("claude", "winner", 6)])
def test_free_rerun_preview(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, harness: str, arm: str, preflight: int) -> None:
    scenario, log, args = saved(tmp_path, monkeypatch, harness, arm=arm)
    before = snapshot(scenario.out), snapshot(scenario.target)
    status, shown, error = call_cli(args, tmp_path)
    assert status == 0, error
    assert shown["source"] == "rerun-preview"
    assert shown["arm"] == arm
    assert shown["estimate"] == {"preflight": preflight, "task": 1, "judge": 1, "calls": preflight + 2, "retries": 0}
    assert shown["live_calls"] == 0
    assert shown["visibility"] == "missing"
    disclosure = str(shown["disclosure"])
    assert "matching local case to the model provider" in disclosure
    assert harness in disclosure and "visibility label is missing" in disclosure and "--approve-send" in disclosure
    assert isinstance(shown["approval"], str) and len(shown["approval"]) == 64
    assert not log.exists()
    assert (snapshot(scenario.out), snapshot(scenario.target)) == before


@pytest.mark.ac("gh-306:AC-3")
def test_previews_seed_from_partial_baseline(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _, log, args = saved(tmp_path, monkeypatch, "codex", partial=True)
    status, preview, error = call_cli(args, tmp_path)
    assert status == 0, error
    assert preview["arm"] == "seed" and preview["live_calls"] == 0
    assert not log.exists()


@pytest.mark.ac("gh-306:AC-3")
@pytest.mark.ac("gh-306:AC-4")
def test_previews_reserved_seed_from_ordinary_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    scenario, log, args = saved(tmp_path, monkeypatch, "codex")
    _ = (scenario.target / "SKILL.md").write_text(scenario.original.replace(
        "Copy fixture.md unchanged.", "Sort the lines in fixture.md."))
    # Prepare a separate genuine run without --live. Only its scored outcome is synthetic.
    ordinary = tmp_path / "ordinary"
    ordinary.mkdir(mode=0o700)
    write(ordinary / DRAFT_NAME, scenario.draft)
    config = tmp_path / "codex.json"
    write(config, {"schema_version": 1, "adapter": "codex"})
    command = ["run", "--target", str(scenario.target), "--out", str(ordinary), "--harness-config", str(config),
               "--model", "offline-test", "--json"]
    status, plan, error = call_cli(command, tmp_path)
    assert status == 1 and cli_error(error)["code"] == "cases-unapproved", (plan, error)
    estimate = cast(dict[str, int], plan["estimate"])
    status, _, error = call_cli([*command, "--approve-cases", str(plan["case_hash"]),
                                 "--approve-budget", str(estimate["calls"])], tmp_path)
    assert status == 1 and cli_error(error)["code"] == "live-required", error
    record_path = ordinary / "run.json"
    record = read(record_path)
    assert cast(dict[str, str], record["seed"])[NEW_CLI] == ""
    case = next(row for row in read_cases(ordinary) if row["split"] == "validation")
    identifier = str(case["id"])
    write(tmp_path / "trusted.json", [row for row in scenario.draft if row["id"] == identifier])
    write(record_path, record | {"outcomes": [{
        "case_id": identifier, "case_hash": digest(identifier), "split": "validation", "arm": "baseline",
        "repeat": 0, "candidate_hash": record["seed_hash"], "scores": {"judge": 0.5},
    }]})
    args[1] = str(ordinary)
    change(args, "--case", identifier)
    before = snapshot(ordinary), snapshot(scenario.target)
    status, preview, error = call_cli(args, tmp_path)
    assert status == 0 and preview["live_calls"] == 0, error
    assert (snapshot(ordinary), snapshot(scenario.target)) == before
    assert not log.exists()

    _ = (scenario.target / "SKILL.md").write_text(scenario.original)
    status, result, error = call_cli(args, tmp_path)
    assert status == 3 and not result and "frozen candidate" in error
    assert not log.exists()


@pytest.mark.ac("gh-306:AC-3")
@pytest.mark.ac("gh-306:AC-4")
def test_rerun_effort_must_match_from_local_cli(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    scenario, log, args = saved(tmp_path, monkeypatch, "claude")
    record = scenario.out / "run.json"
    identity = Configuration.single("claude", "offline-test", ClaudeOptions.parse({"effort": "high"})).identity()
    write(record, read(record) | {"harness": identity, "claude_options": {"effort": "high"}})
    status, preview, error = call_cli([*args, "--effort", "high"], tmp_path)
    assert status == 0 and preview["live_calls"] == 0, error
    assert preview["effort"] == "high"
    for extras in ([], ["--effort", "low"]):
        status, result, error = call_cli([*args, *extras], tmp_path)
        assert status == 3 and not result and "harness configuration" in error
    status, result, error = call_cli([*args, "--effort", "invalid"], tmp_path)
    assert status == 2 and not result and "invalid rerun arguments" in error
    assert not log.exists()


@pytest.fixture
def scratch(monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    # Use a short path without the harness-managed /tmp/.git ancestor.
    with tempfile.TemporaryDirectory(prefix="sz-", dir="/var/tmp") as directory:
        monkeypatch.setenv("TMPDIR", directory)
        monkeypatch.setattr(tempfile, "tempdir", directory)
        yield Path(directory)


def approval(args: list[str], base: Path, *, send: bool = True) -> list[str]:
    status, preview, error = call_cli(args, base)
    assert status == 0, error
    flags = ["--live", "--approve-rerun", str(preview["approval"]),
             "--approve-budget", str(cast(dict[str, int], preview["estimate"])["calls"])]
    return flags + ["--approve-send"] if send and preview["visibility"] == "missing" else flags


def change(args: list[str], option: str, value: str) -> None:
    args[args.index(option) + 1] = value


def set_visibility(scenario: Scenario, value: object) -> None:
    manifest = scenario.out / "cases.json"
    document = read(manifest)
    cast(list[dict[str, object]], document["cases"])[0]["visibility"] = value
    write(manifest, document)
    record = scenario.out / "run.json"
    write(record, read(record) | {"dataset_hash": digest(document)})


@pytest.mark.ac("gh-306:AC-4")
@pytest.mark.parametrize("invalid", [
    "no-live", "no-token", "no-budget", "old-token", "low-budget", "high-budget", "stale-plan", "stale-visibility",
])
def test_refuses_missing_stale_or_wrong_approval(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, invalid: str) -> None:
    scenario, log, args = saved(tmp_path, monkeypatch, "codex")
    flags = approval(args, tmp_path)
    if invalid == "stale-plan":
        record = scenario.out / "run.json"
        write(record, read(record) | {"run_id": "different-fixture"})
    elif invalid == "stale-visibility":
        set_visibility(scenario, "public")
    elif invalid.startswith("no-"):
        flag = {"no-live": "--live", "no-token": "--approve-rerun", "no-budget": "--approve-budget"}[invalid]
        index = flags.index(flag)
        del flags[index:index + (1 if flag == "--live" else 2)]
    elif invalid == "old-token":
        change(flags, "--approve-rerun", "old-approval")
    else:
        change(flags, "--approve-budget", "1" if invalid == "low-budget" else "3")
    before = snapshot(scenario.out), snapshot(scenario.target)
    status, result, error = call_cli([*args, *flags], tmp_path)
    assert status == 3 and not result and "preview first" in error, (status, result, error)
    assert not log.exists()
    assert (snapshot(scenario.out), snapshot(scenario.target)) == before


@pytest.mark.ac("gh-306:AC-4")
@pytest.mark.parametrize(("invalid", "reason"), [
    ("holdout", "development case"), ("unknown", "development case"), ("wrong-arm", "frozen candidate"),
    ("candidate", "frozen candidate"), ("contract", "frozen record"), ("case", "frozen case"),
    ("symlink", "symlinks"), ("record-link", "valid run.json"), ("command", "invalid rerun arguments"),
    ("model", "harness configuration"), ("outcome", "stored outcome"),
])
def test_refuses_unmatched_or_unsafe_inputs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, invalid: str, reason: str,
) -> None:
    scenario, log, args = saved(tmp_path, monkeypatch, "codex")
    flags = approval(args, tmp_path)
    record = scenario.out / "run.json"
    if invalid in ("holdout", "unknown"):
        change(args, "--case", "hidden" if invalid == "holdout" else "PRIVATE-CASE-ID")
    elif invalid == "wrong-arm":
        change(args, "--arm", "winner")
    elif invalid == "candidate":
        _ = (scenario.target / "SKILL.md").write_text(scenario.original + "\nChanged.\n")
    elif invalid == "contract":
        contract = scenario.target / "evals/autoimprove.json"
        write(contract, read(contract) | {"invocation": "$transform-skill changed"})
    elif invalid == "case":
        write(tmp_path / "trusted.json", [scenario.draft[0] | {"request": "PRIVATE-DRAFT-TEXT"}])
    elif invalid == "symlink":
        link = tmp_path / "target-alias"
        link.symlink_to(scenario.target)
        change(args, "--target", str(link))
    elif invalid == "record-link":
        copy = tmp_path / "run-copy.json"
        _ = record.rename(copy)
        record.symlink_to(copy)
    elif invalid == "command":
        change(args, "--harness", "PRIVATE-WRAPPER")
    elif invalid == "model":
        change(args, "--model", "PRIVATE-MODEL")
    elif invalid == "outcome":
        document = read(record)
        cast(list[dict[str, object]], document["outcomes"])[0]["case_hash"] = "not-the-case"
        write(record, document)
    before = snapshot(scenario.out), snapshot(scenario.target)
    status, result, error = call_cli([*args, *flags], tmp_path)
    assert status in (2, 3) and not result and reason in error, (status, result, error)
    assert "PRIVATE-" not in error
    assert not log.exists()
    assert (snapshot(scenario.out), snapshot(scenario.target)) == before


@pytest.mark.ac("gh-306:AC-4")
@pytest.mark.parametrize("visibility", ["private", None, "missing"])
def test_refuses_explicit_private_or_invalid_visibility(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, visibility: object,
) -> None:
    scenario, log, args = saved(tmp_path, monkeypatch, "codex")
    flags = approval(args, tmp_path)
    assert "--approve-send" in flags
    set_visibility(scenario, visibility)
    before = snapshot(scenario.out), snapshot(scenario.target)
    for extras in ([], flags):
        status, result, error = call_cli([*args, *extras], tmp_path)
        assert status == 3 and not result and "marked private or with invalid visibility" in error
    assert not log.exists()
    assert (snapshot(scenario.out), snapshot(scenario.target)) == before


@pytest.mark.ac("gh-306:AC-4")
@pytest.mark.parametrize(("invalid", "reason"), [
    ("run-schema", "run record schema"), ("dataset", "dataset differs"), ("rows", "must be lists"),
    ("absent-outcome", "no stored outcome"), ("failed-outcome", "no stored outcome"),
    ("split", "outcome split"), ("repeat", "numbered repeat"), ("duplicate-repeat", "duplicate stored repeat"),
    ("extra-local-case", "just the selected case"), ("bad-local-case", "cannot validate"),
])
def test_refuses_incomplete_or_inconsistent_records(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, invalid: str, reason: str,
) -> None:
    scenario, log, args = saved(tmp_path, monkeypatch, "codex")
    flags = approval(args, tmp_path)
    record = scenario.out / "run.json"
    document = read(record)
    outcomes = cast(list[dict[str, object]], document["outcomes"])
    if invalid == "run-schema":
        document["schema_version"] = "unsupported"
    elif invalid == "dataset":
        document["dataset_hash"] = "not-the-frozen-dataset"
    elif invalid == "rows":
        document["outcomes"] = None
    elif invalid == "absent-outcome":
        document["outcomes"] = []
    elif invalid == "failed-outcome":
        outcomes[0]["status"] = "evaluation-failed"
    elif invalid == "split":
        outcomes[0]["split"] = "train"
    elif invalid == "repeat":
        outcomes[0]["repeat"] = None
    elif invalid == "duplicate-repeat":
        outcomes.extend(outcomes[:])
    elif invalid == "extra-local-case":
        write(tmp_path / "trusted.json", scenario.draft)
    else:
        write(tmp_path / "trusted.json", {"PRIVATE-INVALID-DRAFT": True})
    write(record, document)
    before = snapshot(scenario.out), snapshot(scenario.target)
    status, result, error = call_cli([*args, *flags], tmp_path)
    assert status == 3 and not result and reason in error, (status, result, error)
    assert "PRIVATE-" not in error
    assert not log.exists()
    assert (snapshot(scenario.out), snapshot(scenario.target)) == before


@pytest.mark.ac("gh-306:AC-4")
def test_refuses_matching_case_with_command_grader(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _, log, args = saved(tmp_path, monkeypatch, "codex", judged=False)
    status, result, error = call_cli(args, tmp_path)
    assert status == 3 and not result and "judge grader" in error, (status, result, error)
    assert not log.exists()

@pytest.mark.ac("gh-306:AC-4")
def test_refuses_matching_contract_with_custom_agent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    scenario, log, args = saved(tmp_path, monkeypatch, "claude")
    contract_file = scenario.target / "evals/autoimprove.json"
    write(contract_file, read(contract_file) | {"surface": {"agents": ["agents/worker.md"]}})
    agent = scenario.target / "agents/worker.md"
    agent.parent.mkdir()
    _ = agent.write_text("PRIVATE-CUSTOM-AGENT")
    contract = intake_contract(scenario.target)
    record = scenario.out / "run.json"
    write(record, read(record) | {"contract": contract.data(), "contract_hash": contract.identity,
                                  "seed_hash": Candidate.capture(scenario.target, [], contract).identity})
    status, result, error = call_cli(args, tmp_path)
    assert status == 3 and not result and "custom agents" in error, (status, result, error)
    assert "PRIVATE-" not in error
    assert not log.exists()


@pytest.mark.ac("gh-306:AC-4")
def test_unlabeled_rerun_needs_separate_send_approval(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scratch: Path,
) -> None:
    scenario, log, args = saved(tmp_path, monkeypatch, "codex")
    assert "visibility" not in read_cases(scenario.out)[0]
    flags = approval(args, tmp_path, send=False)
    before = snapshot(scenario.out), snapshot(scenario.target), snapshot(scratch)
    status, result, error = call_cli([*args, *flags], tmp_path)
    assert status == 3 and not result and "--approve-send" in error, (status, result, error)
    assert not log.exists()
    assert (snapshot(scenario.out), snapshot(scenario.target), snapshot(scratch)) == before


@pytest.mark.ac("gh-306:AC-5")
@pytest.mark.parametrize(("harness", "arm", "setup", "level"), [
    ("codex", "seed", ["sandbox-probe"] * 3, 1), ("claude", "winner", ["preflight"] * 6, 4),
])
def test_approved_rerun_scores_one_trial_and_keeps_no_transcript(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scratch: Path, harness: str, arm: str, setup: list[str], level: int,
) -> None:
    scenario, log, args = saved(tmp_path, monkeypatch, harness, arm=arm)
    if harness == "claude":
        set_visibility(scenario, "public")
    before = snapshot(scenario.out), snapshot(scenario.target), snapshot(scratch)
    flags = approval(args, tmp_path)
    assert not log.exists()
    status, result, error = call_cli([*args, *flags], tmp_path)
    assert status == 0, error
    assert result == {"case": "t0", "arm": arm, "split": "validation", "source": "rerun", "harness": harness,
                      "model": "offline-test", "judge_model": "offline-test",
                      "live_calls": 8 if harness == "claude" else 2, "status": "scored", "loaded": True,
                      "calls_by_role": {"task": 1, "judge": 1} | ({"preflight": 6} if harness == "claude" else {}),
                      "judge_score": 1.0 if level == 4 else 0.0, "criteria": [{"id": "text", "level": level}]}
    events = read_events(log.parent)
    assert [entry["role"] for entry in events] == [*setup, "task", "judge"]
    assert "Transform fixture.md" in str(events[-2]["prompt"])
    assert "UNRELATED-HOLDOUT" not in json.dumps(events)
    assert (snapshot(scenario.out), snapshot(scenario.target), snapshot(scratch)) == before


@pytest.mark.ac("gh-306:AC-6")
@pytest.mark.parametrize(("harness", "mode", "reason", "calls"), [
    ("codex", "rerun-rate-limit", "evaluation rate limited", ["sandbox-probe"] * 3 + ["task"]),
    ("claude", "rerun-judge-fails", "evaluation failed", ["preflight"] * 6 + ["task", "judge"]),
    ("claude", "rerun-preflight-fails", "preflight failed", ["preflight"]),
    ("claude", "rerun-preflight-no-result", "preflight failed", ["preflight"]),
])
def test_rerun_stops_after_failed_attempt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scratch: Path, harness: str, mode: str, reason: str, calls: list[str],
) -> None:
    scenario, log, args = saved(tmp_path, monkeypatch, harness, mode=mode)
    before = snapshot(scenario.out), snapshot(scenario.target), snapshot(scratch)
    flags = approval(args, tmp_path)
    status, result, error = call_cli([*args, *flags], tmp_path)
    assert status == 3 and not result and reason in error and "no retry" in error, (status, result, error)
    assert f"after {sum(call != 'sandbox-probe' for call in calls)} claimed calls" in error
    assert "PRIVATE-RERUN-DIAGNOSTIC" not in error
    assert [entry["role"] for entry in read_events(log.parent)] == calls
    assert (snapshot(scenario.out), snapshot(scenario.target), snapshot(scratch)) == before


@pytest.mark.ac("gh-306:AC-6")
def test_rerun_does_not_retry_timed_out_model_process(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scratch: Path, capsys: pytest.CaptureFixture[str],
) -> None:
    scenario, log, args = saved(tmp_path, monkeypatch, "codex", mode="rerun-timeout")
    flags = approval(args, tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("CODEX_HOME", raising=False)
    # Keep the real subprocess and timeout path; shorten only its deadline.
    def short_timeout(_budget: Budget, _prompt_chars: int = 0) -> float:
        return 3.0

    monkeypatch.setattr(Budget, "call_timeout", short_timeout)
    before = snapshot(scenario.out), snapshot(scenario.target), snapshot(scratch)
    assert main([*args, *flags]) == 3
    output = capsys.readouterr()
    assert not output.out and "evaluation timed out" in output.err and "no retry" in output.err
    assert [entry["role"] for entry in read_events(log.parent)] == ["sandbox-probe"] * 3 + ["task"]
    assert (snapshot(scenario.out), snapshot(scenario.target), snapshot(scratch)) == before


@pytest.mark.ac("gh-306:AC-6")
def test_rerun_budget_limits_roles_and_retries_at_claim() -> None:
    budget = Budget(3, 15, reserve=0, rerun_preflight=1)
    budget.claim(role="preflight")
    with pytest.raises(BudgetExhausted):
        budget.claim(role="preflight")
    with pytest.raises(BudgetExhausted):
        budget.claim(role="reflection")
    with pytest.raises(BudgetExhausted):
        budget.claim(holdout=True)
    with pytest.raises(BudgetExhausted):
        budget.retry()
    budget.claim(role="task")
    with pytest.raises(BudgetExhausted):
        budget.claim(role="task")
    budget.claim(role="judge")
    assert budget.calls_by_role == {"preflight": 1, "task": 1, "judge": 1}
