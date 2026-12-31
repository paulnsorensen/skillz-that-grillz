"""The `need` workflow: approvals before any model call, two arms of trials, and the record in the run directory."""
from __future__ import annotations

import fcntl
import json
from collections.abc import Mapping
from pathlib import Path
from typing import TextIO, cast

import pytest

from _need_journey_skill import write_journey_skill
from _need_skill import CRITERION, FakeNeed, entry, tree_digest, write_json, write_skill
from claude_need import need
from claude_run import run
from in_process_claude import in_process_claude
from skillz_experiments._cases import CodedError
from skillz_experiments.harness import Configuration
from skillz_experiments.run import Stop, _need, _need_suite, _run
from skillz_experiments.run._resume import open_lock

MODEL = "claude-test-model"


def stop_of(target: Path, out: Path, fake: FakeNeed, **arguments: object) -> Stop:
    with pytest.raises(Stop) as stopped:
        _ = need(target, out, MODEL, factory=fake.open, **arguments)  # pyright: ignore[reportArgumentType]
    return stopped.value


def approvals(target: Path, out: Path) -> dict[str, object]:
    data = stop_of(target, out, FakeNeed()).data
    return {"approve_cases": data["suite_hash"], "approve_budget": cast(dict[str, int], data["estimate"])["calls"]}


def measured(target: Path, out: Path, fake: FakeNeed, **arguments: object) -> dict[str, object]:
    return need(target, out, MODEL, live=True, factory=fake.open, **approvals(target, out), **arguments)  # pyright: ignore[reportArgumentType]


def record_of(result: Mapping[str, object]) -> dict[str, object]:
    return cast(dict[str, object], result["record"])


def rows_of(result: Mapping[str, object]) -> list[dict[str, object]]:
    return cast(list[dict[str, object]], result["trials"])


@pytest.mark.ac("gh-933:AC-1")
def test_the_first_call_asks_for_approval_and_opens_no_harness(tmp_path: Path) -> None:
    target, out, fake = write_skill(tmp_path, prompts={"c1": "Write it."}), tmp_path / "run", FakeNeed()

    stopped = stop_of(target, out, fake)

    assert stopped.code == "cases-unapproved" and fake.opened == 0
    estimate = cast(dict[str, object], stopped.data["estimate"])
    assert estimate == {"skill": {"calls": 4}, "control": {"calls": 4}, "control_retries": {"calls": 4},
                        "preflight": {"calls": 6}, "calls": 18, "seconds": 270}
    question = cast(str, stopped.data["question"])
    assert question.startswith("Skill snapshot (not locked): ")
    assert "Approve this suite and its call budget" in question
    assert "c1 (family default, control prompt)" in question
    assert "at most 18 model calls? 4 of those calls run only when a control trial touches a skill and runs again." in question
    assert not (out / "need.json").exists()


@pytest.mark.ac("gh-933:AC-2")
def test_a_wrong_hash_or_a_small_budget_stops_before_a_model_call(tmp_path: Path) -> None:
    target, out, fake = write_skill(tmp_path), tmp_path / "run", FakeNeed()
    granted = approvals(target, out)

    wrong = stop_of(target, out, fake, live=True, approve_cases="nope", approve_budget=granted["approve_budget"])
    small = stop_of(target, out, fake, live=True, approve_cases=granted["approve_cases"],
                    approve_budget=cast(int, granted["approve_budget"]) - 1)
    unset = stop_of(target, out, fake, live=True, approve_cases=granted["approve_cases"])
    offline = stop_of(target, out, fake, **granted)

    assert [stop.code for stop in (wrong, small, unset, offline)] == [
        "cases-unapproved", "budget-unapproved", "budget-unapproved", "live-required"]
    assert fake.opened == 0 and not (out / "need.json").exists()


@pytest.mark.ac("gh-933:AC-4")
def test_a_live_run_scores_each_case_twice_per_arm_and_leaves_the_skill_alone(tmp_path: Path) -> None:
    target, out, fake = write_skill(tmp_path), tmp_path / "run", FakeNeed()
    before = tree_digest(target)

    preview = stop_of(target, out, fake, keep=False).data
    result = measured(target, out, fake, keep=False)
    plan = cast(dict[str, object], preview["trial_plan"])
    assert result["trial_plan"] == plan and "trial_plan" not in record_of(result)
    assert plan["private_record"] == str(out / "need.json") and "kept_record" not in plan
    assert plan["repeats"] == 2 and plan["arms"] == ["skill", "control"]
    assert set(cast(dict[str, object], plan["cases"])) == {row["case_id"] for row in rows_of(result)}
    assert plan["skill_hash"] == record_of(result)["skill_hash"]

    assert sorted((row["arm"], row["repeat"], row["score"], row["status"], row["task_tokens"]) for row in rows_of(result)) == [
        ("control", 0, 0.0, "scored", 25), ("control", 1, 0.0, "scored", 25),
        ("skill", 0, 1.0, "scored", 25), ("skill", 1, 1.0, "scored", 25)]
    assert [row["arm"] for row in rows_of(result)] == ["skill", "control", "skill", "control"]
    assert result["phase"] == "complete" and json.loads((out / "need.json").read_text()) == result
    assert tree_digest(target) == before and fake.closed == 1


def test_a_second_call_on_a_complete_run_returns_the_stored_result(tmp_path: Path) -> None:
    target, out = write_skill(tmp_path), tmp_path / "run"
    result = measured(target, out, FakeNeed())
    fake = FakeNeed()

    assert need(target, out, MODEL, factory=fake.open) == result
    assert fake.opened == 0


def test_a_failed_run_keeps_its_trials_and_needs_a_new_directory(tmp_path: Path) -> None:
    target, out, fake = write_skill(tmp_path), tmp_path / "run", FakeNeed(fail_after=2)

    with pytest.raises(CodedError, match="the fake stops here"):
        _ = measured(target, out, fake)

    stored = cast(dict[str, object], json.loads((out / "need.json").read_text()))
    assert (stored["phase"], stored["error"], len(rows_of(stored)), fake.closed) == ("failed", "isolation-failed", 2, 1)
    with pytest.raises(CodedError) as again:
        _ = need(target, out, MODEL, factory=fake.open)
    assert again.value.code == "need-run-incomplete"


def test_a_second_runner_of_one_directory_stops(tmp_path: Path) -> None:
    target, out, fake = write_skill(tmp_path), tmp_path / "run", FakeNeed()
    out.mkdir(mode=0o700)

    with (out / "run.lock").open("w") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        stopped = stop_of(target, out, fake)

    assert stopped.code == "run-in-progress" and fake.opened == 0


def test_the_run_directory_of_a_measurement_run_is_refused(tmp_path: Path) -> None:
    target, out = write_skill(tmp_path), tmp_path / "run"
    write_json(out / "run.json", {})
    out.chmod(0o700)

    with pytest.raises(CodedError) as error:
        _ = need(target, out, MODEL)

    assert error.value.code == "run-directory-in-use"


def test_a_run_directory_inside_the_skill_is_refused(tmp_path: Path) -> None:
    target = write_skill(tmp_path)

    with pytest.raises(CodedError) as error:
        _ = need(target, target / "run", MODEL)

    assert error.value.code == "out-inside-target" and not (target / "run").exists()


@pytest.mark.parametrize("arguments", [{"judge_model": " "}, {"judge_model": "j"}, {"effort": "high"}],
                         ids=["blank-judge", "judge-with-factory", "effort-with-factory"])
def test_a_setting_that_the_harness_cannot_take_is_refused(tmp_path: Path, arguments: dict[str, object]) -> None:
    fake = FakeNeed()

    with pytest.raises(ValueError):
        _ = need(write_skill(tmp_path), tmp_path / "run", MODEL, factory=fake.open, **arguments)  # pyright: ignore[reportArgumentType]


@pytest.mark.ac("gh-933:AC-14")
def test_run_refuses_the_directory_of_a_need_run(tmp_path: Path) -> None:
    target, out = write_skill(tmp_path), tmp_path / "run"
    _ = measured(target, out, FakeNeed())

    with pytest.raises(CodedError) as error:
        _ = run(target, out, MODEL)

    assert error.value.code == "need-run-closed" and not (out / "run.json").exists()


@pytest.mark.ac("gh-933:AC-14")
def test_run_checks_for_a_need_record_again_when_it_holds_the_lock(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target, out = write_skill(tmp_path), tmp_path / "run"

    def finishing(directory: Path) -> TextIO:
        write_json(directory / "need.json", {"phase": "complete"})  # A `need` run ends after the first check of `run`.
        return open_lock(directory)

    monkeypatch.setattr(_run, "open_lock", finishing)

    with pytest.raises(CodedError) as error:
        _ = run(target, out, MODEL)

    assert error.value.code == "need-run-closed" and not (out / "run.json").exists()


@pytest.mark.ac("gh-933:AC-19")
@pytest.mark.usefixtures("host_login", "claude_in_process")
def test_the_record_holds_the_task_model_of_a_supplied_configuration(tmp_path: Path) -> None:
    target, out, config = write_skill(tmp_path), tmp_path / "run", tmp_path / "harness.json"
    role = {"schema_version": 1, "adapter": "claude", "command": [str(in_process_claude(tmp_path, "control"))]}
    write_json(config, role | {"model": "configured-model"})
    configuration = Configuration.load(config, MODEL)
    with pytest.raises(Stop) as stopped:
        _ = _need.need(target, out, MODEL, configuration=configuration)
    approved = {"approve_cases": cast(str, stopped.value.data["suite_hash"]),
                "approve_budget": cast(dict[str, int], stopped.value.data["estimate"])["calls"]}

    result = _need.need(target, out, MODEL, live=True, configuration=configuration, **approved)  # pyright: ignore[reportArgumentType]

    record = record_of(result)
    assert (record["requested_model"], record["judge_model"]) == ("configured-model", "configured-model")
    write_json(config, role | {"model": "other-model"})
    with pytest.raises(CodedError) as error:
        _ = _need.need(target, out, MODEL, configuration=Configuration.load(config, MODEL))
    assert error.value.code == "run-directory-in-use" and "model, judge" in str(error.value)

@pytest.mark.ac("gh-933:AC-15")
def test_an_adapter_with_no_control_capability_stops(tmp_path: Path) -> None:
    config = tmp_path / "harness.json"
    write_json(config, {"schema_version": 1, "adapter": "command", "identity": "fixture", "command": ["/bin/false"]})
    fake = FakeNeed()

    with pytest.raises(CodedError) as error:
        _ = _need.need(write_skill(tmp_path), tmp_path / "run", MODEL, factory=fake.open,
                       configuration=Configuration.load(config, MODEL))

    assert error.value.code == "control-unsupported" and "run with --harness claude or codex" in str(error.value)
    assert fake.opened == 0


@pytest.mark.ac("gh-933:AC-11")
@pytest.mark.ac("gh-933:AC-12")
def test_each_arm_gets_its_own_prompt_and_a_skipped_case_runs_in_neither(tmp_path: Path) -> None:
    entries = [entry("named", "Run /skillz on this."), entry("skipped", "Run /skillz on that.")]
    target = write_skill(tmp_path, entries, prompts={"named": "Report on this."})
    fake = FakeNeed()
    preview = stop_of(target, tmp_path / "run", fake).data
    budget = stop_of(target, tmp_path / "run", fake, approve_cases=preview["suite_hash"])
    plan = cast(dict[str, object], preview["trial_plan"])
    assert budget.code == "budget-unapproved" and budget.data["trial_plan"] == plan
    assert plan["kept_record"] == str(target / "evals/need.json")
    cases = cast(dict[str, dict[str, object]], plan["cases"])
    assert set(cases) == {"named"} and cases["named"]["control_prompt"] == "Report on this."
    result = measured(target, tmp_path / "run", fake)

    assert {(arm, case, sent) for arm, case, sent, _ in fake.calls} == {
        ("skill", "named", "Run /skillz on this."), ("control", "named", "Report on this.")}
    assert record_of(result)["skipped"] == [{"case_id": "skipped", "reason": "not-applicable"}]
    assert "skipped skipped: not-applicable" in cast(str, result["report"]).splitlines()


def schema_properties(call: Mapping[str, object]) -> set[str]:
    argv = cast(list[str], call["argv"])
    if "--json-schema" not in argv:
        return set()
    return set(cast(dict[str, dict[str, object]], json.loads(argv[argv.index("--json-schema") + 1]))["properties"])


@pytest.mark.ac("gh-933:AC-11")
@pytest.mark.usefixtures("host_login", "claude_in_process")
def test_the_built_prompts_hold_the_request_in_the_skill_arm_and_the_control_prompt_in_the_other(tmp_path: Path) -> None:
    request, replaced = "Run /skillz on this.", "Report on this."
    target, out = write_skill(tmp_path, [entry("named", request)], prompts={"named": replaced}), tmp_path / "run"
    executable = in_process_claude(tmp_path, "control")
    config = tmp_path / "harness.json"
    write_json(config, {"schema_version": 1, "adapter": "claude", "command": [str(executable)]})
    configuration = Configuration.load(config, MODEL)
    with pytest.raises(Stop) as stopped:
        _ = _need.need(target, out, MODEL, configuration=configuration)

    _ = _need.need(target, out, MODEL, live=True, configuration=configuration,
                   approve_cases=cast(str, stopped.value.data["suite_hash"]),
                   approve_budget=cast(dict[str, int], stopped.value.data["estimate"])["calls"])

    calls = [cast(dict[str, object], json.loads(line))
             for line in executable.with_name("claude.log").read_text().splitlines()]
    skill = [cast(str, call["prompt"]) for call in calls if schema_properties(call) == {"result_json", "load_marker"}]
    control = [cast(str, call["prompt"]) for call in calls if schema_properties(call) == {"result_json"}]
    assert (len(skill), len(control)) == (2, 2)
    assert all(request in prompt and replaced not in prompt for prompt in skill)
    assert all(replaced in prompt and request not in prompt for prompt in control)


@pytest.mark.ac("gh-933:AC-18")
@pytest.mark.ac("gh-933:AC-19")
def test_the_record_holds_each_field_with_no_model_or_dollars_when_none_is_reported(tmp_path: Path) -> None:
    result = measured(write_skill(tmp_path), tmp_path / "run", FakeNeed())

    record = record_of(result)
    assert set(record) == {
        "harness", "cli_version", "engine_hash", "requested_model", "observed_model", "judge_model", "effort", "suite_hash",
        "skill_hash", "date", "trials_per_arm", "families", "answer", "reason", "skipped", "cost", "controls", "skill_only",
        "kinds", "case_ids", "dropped_checks"}
    assert record["case_ids"] == ["c1"]
    assert (record["harness"], record["requested_model"], record["observed_model"], record["effort"]) == ("claude", MODEL, None, None)
    assert record["judge_model"] is None  # A supplied factory chooses its own judge.
    assert (record["trials_per_arm"], record["skill_only"]) == (2, [])
    assert record["controls"] == {"presence": {"passed": 2, "total": 2}, "absence": {"passed": 2, "total": 2},
                                  "grading": {"passed": 4, "total": 4}}
    assert cast(dict[str, dict[str, object]], record["cost"])["skill"] == {"task_tokens": 50, "usd": None}
    assert "skill 50 task tokens, control 50 task tokens, spend ratio 1.00;" in cast(str, result["report"])


@pytest.mark.ac("gh-933:AC-18")
@pytest.mark.ac("gh-933:AC-19")
def test_the_record_holds_the_models_and_dollars_that_the_trials_report(tmp_path: Path) -> None:
    fake = FakeNeed(skill={"model": "claude-b", "cost_usd": 0.25}, control={"model": "claude-a", "cost_usd": 0.125})

    result = measured(write_skill(tmp_path), tmp_path / "run", fake)

    assert record_of(result)["observed_model"] == "claude-a+claude-b"
    assert "skill 50 task tokens ($0.5000), control 50 task tokens ($0.2500)" in cast(str, result["report"])


@pytest.mark.ac("gh-933:AC-8")
@pytest.mark.parametrize("replaced, status", [
    ({"control": {"status": "control-contaminated"}}, "control-contaminated"),
    ({"skill": {"loaded": False}}, "not-loaded"),
], ids=["contaminated", "not-loaded"])
def test_a_failed_control_leaves_the_family_unscored(
        tmp_path: Path, replaced: dict[str, dict[str, object]], status: str) -> None:
    fake = FakeNeed(skill=replaced.get("skill"), control=replaced.get("control"))
    result = measured(write_skill(tmp_path), tmp_path / "run", fake)

    failed = [row for row in rows_of(result) if row["status"] != "scored"]
    assert [(row["status"], row["score"]) for row in failed] == [(status, None)] * 2
    [family] = cast(list[dict[str, object]], record_of(result)["families"])
    assert family["finding"] == "unscored"


@pytest.mark.ac("gh-933:AC-40")
def test_a_contaminated_control_row_holds_what_the_control_touched(tmp_path: Path) -> None:
    touched = [{"tool": "Bash", "input": "ls .claude/skills"}]
    fake = FakeNeed(control={"status": "control-contaminated", "touched": touched})

    result = measured(write_skill(tmp_path), tmp_path / "run", fake)

    rows = rows_of(result)
    assert [row["touched"] for row in rows if row["status"] == "control-contaminated"] == [touched] * 2
    assert all("touched" not in row for row in rows if row["status"] == "scored")
    saved = cast(list[dict[str, object]], json.loads((tmp_path / "run/need.json").read_text())["trials"])
    assert [row["touched"] for row in saved if row["arm"] == "control"] == [touched] * 2

@pytest.mark.ac("gh-933:AC-20")
def test_an_earlier_record_of_another_model_is_compared(tmp_path: Path) -> None:
    target = write_skill(tmp_path)
    first = record_of(measured(target, tmp_path / "first", FakeNeed(skill={"model": "claude-old"})))
    write_json(target / "evals/need.json", {"version": 1, "records": [first]})

    result = measured(target, tmp_path / "second", FakeNeed(skill={"model": "claude-new"}))

    comparison = cast(dict[str, object], result["comparison"])
    assert comparison["comparable"] is True
    assert "model change from claude-old to claude-new" in cast(str, result["report"]).splitlines()


@pytest.mark.ac("gh-933:AC-6")
def test_the_record_names_each_surface_part_that_only_the_skill_arm_has(tmp_path: Path) -> None:
    target = write_skill(tmp_path)
    _ = (target / "mcp.json").write_text(json.dumps({"mcpServers": {"docs": {"command": "docs"}}}))
    (target / "agents").mkdir()
    _ = (target / "agents/reviewer.md").write_text("---\nname: reviewer\n---\nReview.\n")
    (tmp_path / "helper").mkdir()
    _ = (tmp_path / "helper/SKILL.md").write_text("---\nname: helper\ndescription: help\n---\nHelp.\n")
    write_json(target / "evals/autoimprove.json", {
        "schema_version": 1, "status": "approved", "skill": "skillz", "invocation": "/skillz",
        "kinds": {"task": {"grader": "judge", "rubric": "Grade it."}}, "editable": [],
        "surface": {"mcp_config": "mcp.json", "agents": ["agents/reviewer.md"], "companions": ["../helper"]}})

    result = measured(target, tmp_path / "run", FakeNeed())

    assert record_of(result)["skill_only"] == ["companion helper", "agent reviewer", "mcp server docs"]
    assert ("the skill arm also had: companion helper, agent reviewer, mcp server docs; the control arm had none"
            in cast(str, result["report"]).splitlines())


@pytest.mark.ac("gh-933:AC-10")
@pytest.mark.usefixtures("host_login", "claude_in_process")
def test_the_judge_of_both_arms_gets_the_committed_criteria_only(tmp_path: Path) -> None:
    target, out = write_skill(tmp_path), tmp_path / "run"
    executable = in_process_claude(tmp_path, "control")
    config = tmp_path / "harness.json"
    write_json(config, {"schema_version": 1, "adapter": "claude", "command": [str(executable)]})
    configuration = Configuration.load(config, MODEL)
    with pytest.raises(Stop) as stopped:
        _ = _need.need(target, out, MODEL, configuration=configuration)

    result = _need.need(target, out, MODEL, live=True, configuration=configuration,
                        approve_cases=cast(str, stopped.value.data["suite_hash"]),
                        approve_budget=cast(dict[str, int], stopped.value.data["estimate"])["calls"])

    calls = [cast(dict[str, object], json.loads(line))
             for line in executable.with_name("claude.log").read_text().splitlines()]
    argvs = [cast(list[str], call["argv"]) for call in calls]
    schemas = [cast(dict[str, dict[str, dict[str, object]]], json.loads(argv[argv.index("--json-schema") + 1]))
               for argv in argvs if "--json-schema" in argv]
    judged = [schema["properties"]["criteria"]["required"] for schema in schemas if "criteria" in schema["properties"]]
    assert judged == [[CRITERION["id"]]] * 4
    prompts = [cast(str, call["prompt"]) for call in calls]
    assert not any("never shown to the judge" in prompt for prompt in prompts)
    assert [row["status"] for row in rows_of(result)] == ["scored"] * 4
    assert record_of(result)["observed_model"] == "claude-observed"
    assert record_of(result)["cli_version"] == "9.8.7"  # From the `init` event, not from the `skillz` package.


def test_a_later_capture_kind_rejects_a_supplied_judge_before_preflight(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target, out = write_journey_skill(tmp_path), tmp_path / "run"
    contract_path = target / "evals/autoimprove.json"
    contract = cast(dict[str, dict[str, dict[str, object]]], json.loads(contract_path.read_text()))
    contract["kinds"]["journey"]["capture"] = ["/bin/true"]
    write_json(contract_path, contract)
    config = tmp_path / "harness.json"
    write_json(config, {"schema_version": 1, "roles": {
        "task": {"adapter": "claude"}, "reflection": {"adapter": "claude"}, "judge": {"adapter": "codex"},
    }})
    configuration = Configuration.load(config, MODEL)
    kinds = ("task", "journey")
    approved = _need_suite.load(target, kinds).identity
    fake = FakeNeed()

    def preflight() -> dict[str, object]:
        pytest.fail("an unsupported judge reached preflight")

    monkeypatch.setattr(fake, "preflight", preflight)
    with pytest.raises(CodedError) as error:
        _ = _need.need(target, out, MODEL, configuration=configuration, factory=fake.open, kinds=kinds,
                       live=True, approve_cases=approved, approve_budget=100)

    assert error.value.code == "contract-capture-unsupported" and "journey" in str(error.value)
    assert fake.opened == 0 and fake.calls == [] and not (out / "need.json").exists()
