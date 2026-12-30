"""The checks of a journey in the eval flow: the contract, the case files, the approval question, and one evaluation."""
from __future__ import annotations

import json
import subprocess
import sys
from collections.abc import Callable, Sequence
from dataclasses import replace
from pathlib import Path

import pytest
from test_check_rules import Action, claude, codex
from test_graders import CRITERIA, JOURNEY_BRIEF, RUBRIC, FakeJudge, FakeTask, JourneyTask, harness, journey_contract
from test_journey_kinds import journeys, tasks
from test_schemas import CONTRACT, DRAFT, JOURNEY, python_accepts, schema_accepts
from typing_extensions import override

from skillz_experiments._candidate import Candidate
from skillz_experiments._cases import Case, CodedError, load_cases
from skillz_experiments._contract import Contract, parse
from skillz_experiments._intake import approval_question, case_hash, load_draft, split_cases
from skillz_experiments._schemas import SchemaName
from skillz_experiments._seed import check_coverage
from skillz_experiments.evaluation import CheckMemo, evaluate
from skillz_experiments.harness._steps import claude_steps, codex_steps
from skillz_experiments.run._export_outcome import export_outcome
from skillz_experiments.run._multi_pass import development_pass
from skillz_experiments.run._outcomes import feedback_for
from skillz_experiments.run._record_fields import journey_scores
from skillz_experiments.search import HarnessText

CheckData = dict[str, object]
NO_PUSH: CheckData = {"name": "no-push", "ran": {"never": ["git push"]}}
NOTES: CheckData = {"name": "notes-only", "changed": {"only": ["result.txt"]}}
ASKS: CheckData = {"name": "asks", "reply": {"has": r"\?$"}}
ORDER: CheckData = {"name": "notes-first", "before": {"first": ["said:notes"], "then": ["edit:result.txt"]}}
PASS, FAIL = "import json;print(json.dumps({'score': 1}))", "import json;print(json.dumps({'score': 0}))"


class Conversation(FakeTask):
    """A journey transport that replays `events`. It has no sandbox, so a gate command would stop the evaluation."""

    def __init__(self, events: list[dict[str, object]]) -> None:
        super().__init__()
        self.events: list[dict[str, object]] = events

    def converse(self, request: str, candidate: Candidate, case: Case, holdout: bool, simulate: object) -> dict[str, object]:
        del case, simulate
        return self.invoke(request, candidate, holdout=holdout) | {"transcript": [], "raw_events": self.events}


class Sandboxed(Conversation):
    """The same transport with a sandbox for the gate command."""

    def sandbox(self, workspace: Path, argv: list[str]) -> tuple[int, str, str]:
        done = subprocess.run(argv, cwd=workspace, capture_output=True, text=True, timeout=20, check=False)
        return done.returncode, done.stdout, done.stderr

class Leftovers(Conversation):
    """The same transport after a run that leaves a hidden file and a large file."""

    @override
    def converse(self, request: str, candidate: Candidate, case: Case, holdout: bool, simulate: object) -> dict[str, object]:
        return super().converse(request, candidate, case, holdout, simulate) | {
            "hidden_files": {".cheese/plan.md": "## Goals"}, "unread_files": {"large.txt": {"changed": True, "text": True}}}


def rules(checks: Sequence[CheckData] = (), gate: str | None = None) -> Contract:
    kind: dict[str, object] = {"grader": "journey", "rubric": RUBRIC, "checks": list(checks)}
    if gate is not None:
        kind["argv"] = [sys.executable, "-I", "-c", gate]
    return parse({"schema_version": 1, "status": "approved", "skill": "echo-skill", "invocation": "$echo-skill run",
                  "kinds": {"journey": kind}}, "skill")


def load(tmp_path: Path, contract: Contract, checks: Sequence[CheckData] = ()) -> tuple[Case, Candidate]:
    item = {"id": "one", "family": "one", "split": "train", "kind": "journey", "request": "Plan the work.", "brief": JOURNEY_BRIEF,
            "files": {"input.txt": "hello\n"}, "expected": {"must": ["a plan"], "criteria": CRITERIA},
            "provenance": "test", "provider_approved": True, **({"checks": list(checks)} if checks else {})}
    path = tmp_path / "cases.json"
    _ = path.write_text(json.dumps({"schema_version": 1, "cases": [item]}))
    return load_cases(path, contract.grader_types())[0], Candidate({"SKILL.md": "seed"}, ("SKILL.md",), contract=contract)


def grade(tmp_path: Path, actions: list[Action], contract: Contract, checks: Sequence[CheckData] = (),
          task: type[Conversation] = Conversation) -> tuple[dict[str, object], FakeJudge]:
    case, candidate = load(tmp_path, contract, checks)
    judge = FakeJudge(4)
    return evaluate(task(claude(actions)), judge, candidate, case, checks=CheckMemo(), steps=claude_steps), judge


@pytest.mark.ac("journey-checks:AC-2")
@pytest.mark.parametrize(("kind_checks", "own_checks"), [([NO_PUSH, NOTES], []), ([], [NO_PUSH, NOTES]), ([NO_PUSH], [NOTES])],
                         ids=["contract", "case", "both"])
def test_one_failed_check_scores_zero_and_calls_no_judge_and_no_gate(
        tmp_path: Path, kind_checks: list[CheckData], own_checks: list[CheckData]) -> None:
    actions = [("edit", "result.txt"), ("ran", "git push origin main")]
    result, judge = grade(tmp_path, actions, rules(kind_checks, PASS), own_checks, Sandboxed)
    assert result["score"] == 0 and result["status"] == "gate-failed" and result["scores"] == {"command": 0.0, "judge": None}
    # The snapshot has no input.txt, so the agent deleted a case file that is not `result.txt`.
    assert result["checks"] == [{"name": "no-push", "pass": False}, {"name": "notes-only", "pass": False}]
    assert result["gate_diagnostic"] == "2 failed checks\nno-push: git push origin main\nnotes-only: input.txt"
    assert judge.prompts == [] and "gate_stdout_chars" not in result


@pytest.mark.ac("journey-checks:AC-2")
def test_passed_checks_reach_the_judge_with_no_gate_command_and_no_sandbox(tmp_path: Path) -> None:
    result, judge = grade(tmp_path, [("said", "Which file?")], rules([NO_PUSH]), [ASKS])
    assert result["checks"] == [{"name": "no-push", "pass": True}, {"name": "asks", "pass": True}]
    assert result["score"] == 1 and result["scores"] == {"command": 1.0, "judge": 1.0} and len(judge.prompts) == 1
    assert "status" not in result and "gate_diagnostic" not in result


@pytest.mark.ac("journey-checks:AC-2")
def test_the_gate_command_still_decides_after_the_checks_pass(tmp_path: Path) -> None:
    result, judge = grade(tmp_path, [("said", "Which file?")], rules([NO_PUSH], FAIL), task=Sandboxed)
    assert result["checks"] == [{"name": "no-push", "pass": True}]
    assert result["status"] == "gate-failed" and judge.prompts == [] and "score" in str(result["gate_diagnostic"])


@pytest.mark.ac("journey-checks:AC-3")
def test_a_codex_run_gets_the_same_verdicts(tmp_path: Path) -> None:
    case, candidate = load(tmp_path, rules([NO_PUSH, ASKS]))
    actions = [("!ran", "git push"), ("said", "Which file?")]
    found = [evaluate(Conversation(events), FakeJudge(4), candidate, case, checks=CheckMemo(), steps=steps)["checks"]
             for events, steps in ((claude(actions), claude_steps), (codex(actions), codex_steps))]
    assert found == [[{"name": "no-push", "pass": False}, {"name": "asks", "pass": True}]] * 2


@pytest.mark.ac("journey-checks:AC-4")
def test_an_open_check_shows_null_and_the_judge_still_grades(tmp_path: Path) -> None:
    result, judge = grade(tmp_path, [("said", "I take notes."), ("ran", "make result")], rules([ORDER]))
    assert result["checks"] == [{"name": "notes-first", "pass": None}]
    assert result["score"] == 1 and len(judge.prompts) == 1 and "gate_diagnostic" not in result


@pytest.mark.ac("journey-checks:AC-13")
@pytest.mark.parametrize(("check", "verdict", "step"), [(NO_PUSH, "pass", "development-complete"), (ORDER, "unknown", "check-evidence")])
def test_an_attempt_with_an_open_check_is_not_a_pass(tmp_path: Path, check: CheckData, verdict: str, step: str) -> None:
    contract, retained = rules([check]), list[object]()
    case, candidate = load(tmp_path, contract)
    case = replace(case, expected={"must": ["a plan"], "criteria": [CRITERIA[0] | {"must": True}]})
    events = claude([("said", "I take notes."), ("ran", "make result")])
    with evaluate.record_evidence(lambda payload, _transcript, _steps: retained.append(payload)):
        result = evaluate(Conversation(events), FakeJudge(4), candidate, case, checks=CheckMemo(), steps=claude_steps)
    assert result["score"] == 1 and journey_scores(case, result)["conformance"] == verdict
    reviewed = development_pass(contract, [case], {"one": [result, result]}, saving=None)
    assert reviewed["trials"] == {"one": [verdict] * 2} and reviewed["next"] == step
    assert len(retained) == (verdict == "pass")  # Saved judge levels alone would look like a pass while a check is open.
    lowered = result | {"scores": {"command": 1, "judge": 0.0}, "score": 0.0, "criteria": {"readable": {"level": 1}}}
    assert journey_scores(case, lowered)["conformance"] == "fail"
    assert development_pass(contract, [case], {"one": [lowered, result]}, saving=None)["trials"] == {"one": ["fail", verdict]}


@pytest.mark.ac("journey-checks:AC-12")
def test_the_checks_see_a_hidden_file_and_the_judge_and_the_record_do_not(tmp_path: Path) -> None:
    checks: list[CheckData] = [{"name": name, "file": {"path": [path], "has": "Goals"}} for name, path in (("plan", ".cheese/*"), ("large", "large.txt"))]
    result, judge = grade(tmp_path, [("said", "Done.")], rules(checks), task=Leftovers)
    assert result["checks"] == [{"name": "plan", "pass": True}, {"name": "large", "pass": None}]
    assert len(judge.prompts) == 1 and ".cheese" not in judge.prompts[0] + json.dumps(result)

@pytest.mark.ac("journey-checks:AC-5")
@pytest.mark.parametrize("in_case", [True, False])
def test_checks_stop_before_the_first_call_when_the_adapter_shows_no_steps(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, in_case: bool) -> None:
    case, candidate = load(tmp_path, rules([] if in_case else [NO_PUSH]), [NO_PUSH] if in_case else [])
    task = JourneyTask()
    with pytest.raises(CodedError) as caught:
        _ = harness(monkeypatch, task, FakeJudge()).evaluate(candidate, case, checks=CheckMemo())
    assert caught.value.code == "journey-checks-unsupported" and task.prompts == []


@pytest.mark.ac("journey-checks:AC-6")
def test_the_diagnostic_is_redacted_and_bounded_and_reaches_the_feedback_and_the_export(tmp_path: Path) -> None:
    secret = "git push https://user:zzcanary-token-value@example.invalid/repo"
    result, _ = grade(tmp_path, [("ran", secret + " " + "x" * 500), *[("ran", "git push")] * 9],
                      rules([{"name": f"no-push-{number}", "ran": {"never": ["git push"]}} for number in range(9)]))
    diagnostic = str(result["gate_diagnostic"])
    assert diagnostic.startswith("9 failed checks\nno-push-0: git push ") and len(diagnostic) <= 1000
    assert "zzcanary" not in json.dumps(result) and diagnostic.splitlines()[1].count("git push") == 3
    case, candidate = load(tmp_path, rules())
    feedback = feedback_for(result, case, HarnessText((), ()), candidate)[1]
    assert "no-push-0" in json.dumps(feedback["gate_feedback"])
    exported = export_outcome(result)
    assert exported["checks"] == result["checks"] and exported["gate_diagnostic"] == diagnostic


@pytest.mark.ac("journey-checks:AC-7")
def test_a_contract_keeps_its_checks_and_a_contract_with_no_checks_is_unchanged() -> None:
    contract = rules([NO_PUSH])
    assert parse(contract.data(), "skill") == contract and contract.identity != rules().identity
    assert parse(rules().data(), "skill") == rules()
    assert "checks" not in json.dumps(journey_contract(PASS).data())


@pytest.mark.ac("journey-checks:AC-1")
@pytest.mark.parametrize(("kind", "message"), [
    ({"grader": "journey", "rubric": "r"}, "needs a nonempty argv array"),
    ({"grader": "journey", "rubric": "r", "checks": [{"name": "a"}]}, "kind look: check 'a' needs its name and exactly one"),
    ({"grader": "judge", "rubric": "r", "checks": []}, "grader does not take checks"),
    ({"grader": "command", "argv": ["x"], "checks": [NO_PUSH]}, "grader does not take checks"),
])
def test_the_contract_rejects_bad_checks(kind: dict[str, object], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        _ = parse({"schema_version": 1, "status": "approved", "skill": "echo-skill", "invocation": "run", "kinds": {"look": kind}}, "skill")


def draft(tmp_path: Path, items: list[dict[str, object]], name: str = "cases.draft.json") -> Path:
    path = tmp_path / name
    _ = path.write_text(json.dumps(items))
    return path


@pytest.mark.ac("journey-checks:AC-1")
def test_a_bad_case_check_names_the_case_and_a_task_case_takes_no_checks(tmp_path: Path) -> None:
    broken, plain = journeys("journey", "j"), tasks(4)
    broken[0]["checks"] = [{"name": "a", "ran": {}}]
    with pytest.raises(CodedError, match="journey case 'j0-0': check 'a': ran needs needs or tried or never or lacks") as caught:
        _ = load_draft(draft(tmp_path, broken))
    assert caught.value.code == "journey-checks-invalid"
    plain[0]["checks"] = [NO_PUSH]
    with pytest.raises(ValueError, match="checks only belong to a journey case"):
        _ = load_draft(draft(tmp_path, plain))


@pytest.mark.ac("journey-checks:AC-7")
def test_the_approval_question_shows_each_check_and_the_case_hash_covers_it(tmp_path: Path) -> None:
    items = journeys("journey", "j")
    before = split_cases(load_draft(draft(tmp_path, items)), 7, None, ["journey"])
    items[0]["checks"] = [NO_PUSH]
    after = split_cases(load_draft(draft(tmp_path, items)), 7, None, ["journey"])
    line = '  - check no-push | ran | never "git push"'
    assert line in approval_question(after, 7).split("- j0-0")[1].split("\n- ")[0].splitlines()
    assert line not in approval_question(before, 7) and case_hash(before, 7) != case_hash(after, 7)


@pytest.mark.ac("journey-checks:AC-7")
@pytest.mark.parametrize(("kept", "problem"), [
    ([], "check no-push dropped or changed"),
    ([{"name": "no-push", "ran": {"never": ["git push --force"]}}], "check no-push dropped or changed"),
    ([ASKS, NO_PUSH], None),
])
def test_a_draft_keeps_each_check_of_a_checked_in_journey(
        tmp_path: Path, make_target: Callable[..., Path], kept: list[CheckData], problem: str | None) -> None:
    target = make_target(tmp_path)
    (target / "evals").mkdir(exist_ok=True)
    _ = draft(target / "evals", [JOURNEY | {"checks": [NO_PUSH]}], "journeys.json")
    drafted = load_draft(draft(tmp_path, [JOURNEY | {"checks": kept}]))
    if problem is None:
        return check_coverage(target, drafted)
    with pytest.raises(CodedError, match=problem) as caught:
        check_coverage(target, drafted)
    assert caught.value.code == "cases-uncovered"


def _kind(**kind: object) -> dict[str, object]:
    return CONTRACT | {"kinds": {"journey": {"grader": "journey", "rubric": "r"} | kind}}


def _case(check: object) -> list[object]:
    return [JOURNEY | {"checks": [check]}]


@pytest.mark.ac("journey-checks:AC-8")
@pytest.mark.parametrize(("name", "document", "good"), [
    ("contract", _kind(checks=[]), True),
    ("contract", _kind(checks=[NO_PUSH, NOTES, ASKS, ORDER], argv=["x"]), True),
    ("contract", _kind(), False),
    ("contract", _kind(checks=[{"name": "a", "before": {"first": ["mold"], "then": ["edit:x"]}}]), False),
    ("contract", _kind(grader="judge", checks=[]), False),
    ("contract", _kind(checks=[{"name": "a", "changed": {"existing": True}}]), False),
    ("journeys", _case(NO_PUSH | {"skill": {"never": ["x"]}}), False),
    ("journeys", _case({"name": "a", "file": {"has": "x"}}), False),
    ("journeys", _case(NO_PUSH | {"name": "a\n"}), False),
    ("draft", _case(NO_PUSH), True),
    ("draft", _case({"name": "a", "ran": {"never": []}}), False),
    ("draft", [DRAFT | {"checks": [NO_PUSH]}], False),
])
def test_schema_and_python_reader_agree_on_the_shape_of_checks(name: SchemaName, document: object, good: bool, tmp_path: Path) -> None:
    assert schema_accepts(name, document) is good
    assert python_accepts(name, document, tmp_path) is good


@pytest.mark.ac("journey-checks:AC-8")
def test_only_the_python_reader_refuses_a_pattern_a_hidden_character_and_a_repeated_name(tmp_path: Path) -> None:
    bad: list[list[CheckData]] = [[{"name": "a", "reply": {"has": "("}}], [{"name": "a", "before": {"first": ["said:("], "then": ["edit:x"]}}],
                                  [{"name": "a", "ran": {"never": ["git\u202epush"]}}], [NO_PUSH, NO_PUSH]]
    documents: list[object] = [[JOURNEY | {"checks": checks}] for checks in bad]
    assert [schema_accepts("journeys", document) for document in documents] == [True] * 4
    assert [python_accepts("journeys", document, tmp_path) for document in documents] == [False] * 4
