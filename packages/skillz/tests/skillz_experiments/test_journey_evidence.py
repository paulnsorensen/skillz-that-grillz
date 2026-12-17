from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path

import pytest
from typing_extensions import override

from skillz_experiments._candidate import Candidate
from skillz_experiments._cases import Case, Split, digest
from skillz_experiments.evaluation import CheckMemo, evaluate
from test_journey import LEVEL_3, Judge, Talker, contract, journey_case


class Task(Talker):
    def invoke(self, prompt: str, candidate: Candidate | None = None, case: Case | None = None,
               *, holdout: bool = False, schema: dict[str, object] | None = None) -> dict[str, object]:
        del prompt, candidate, case, holdout, schema
        pytest.fail("a journey task must converse")


@pytest.mark.parametrize("split", ["train", "validation"])
def test_journey_evidence_matches_the_actual_judge_input(tmp_path: Path, split: Split) -> None:
    case, candidate = journey_case(tmp_path, contract())
    case = replace(case, split=split)
    judge = Judge([{"reply": "yes", "done": True}, LEVEL_3])
    retained: list[dict[str, object]] = []
    steps: list[dict[str, object]] = [{"turn": 1, "role": "assistant", "text": "decision"}]

    def capture(payload: dict[str, object], transcript: object, events: object) -> None:
        assert transcript
        assert events is steps
        retained.append(payload)

    with evaluate.record_evidence(capture):
        result = evaluate(Task(), judge, candidate, case, checks=CheckMemo(), steps=lambda _: steps)
    prompt, schema = judge.prompts[-1], judge.schemas[-1]
    assert retained == [{"prompt": prompt, "schema": schema, "levels": {"must-0": 3},
                         "digest": digest({"prompt": prompt, "schema": schema}), "score": 2 / 3}]
    assert result["score"] == 2 / 3 and "prompt" not in result and "evidence" not in result
    assert len(judge.prompts) == 2


@pytest.mark.parametrize(("split", "holdout", "request_text", "exit_code"), [
    ("holdout", False, "normal request", 0),
    ("train", True, "normal request", 0),
    ("train", False, "see https://example.invalid for details", 0),
    ("train", False, "x" * 65_536, 0),
    ("train", False, "normal request", 1),
])
def test_journey_evidence_declines_ineligible_runs_without_changing_the_grade(
        tmp_path: Path, split: Split, holdout: bool, request_text: str, exit_code: int) -> None:
    class Gate(Task):
        @override
        def sandbox(self, workspace: Path, argv: list[str]) -> tuple[int, str, str]:
            _, stdout, stderr = super().sandbox(workspace, argv)
            return exit_code, stdout, stderr

    case, candidate = journey_case(tmp_path, contract())
    judge = Judge([{"reply": "yes", "done": True}, LEVEL_3])
    with evaluate.record_evidence(lambda _payload, _transcript, _steps: pytest.fail("ineligible evidence")):
        result = evaluate(Gate(), judge, candidate, replace(case, split=split, request=request_text),
                          holdout=holdout, checks=CheckMemo())
    assert result["score"] == (0.0 if exit_code else 2 / 3)
    assert len(judge.prompts) == (1 if exit_code else 2)


def test_evidence_scope_resets_after_nested_judge_failure(tmp_path: Path) -> None:
    case, candidate = journey_case(tmp_path, contract())
    retained: list[dict[str, object]] = []
    done: dict[str, object] = {"reply": "yes", "done": True}
    judge = Judge([done, {}, done, LEVEL_3, done, LEVEL_3])
    checks = CheckMemo()
    task = Task()

    with evaluate.record_evidence(lambda payload, _transcript, _steps: retained.append(payload)):
        with pytest.raises(ValueError, match="invalid judge response"), evaluate.record_evidence(None):
            _ = evaluate(task, judge, candidate, case, checks=checks)
        _ = evaluate(task, judge, candidate, case, checks=checks)
    _ = evaluate(task, judge, candidate, case, checks=checks)
    assert len(retained) == 1
    assert len(judge.prompts) == 6


def test_journey_judge_with_attachments_does_not_emit_text_only_evidence(tmp_path: Path) -> None:
    class Capture(Task):
        @override
        def sandbox(self, workspace: Path, argv: list[str]) -> tuple[int, str, str]:
            if argv == ["capture"]:
                (workspace / "capture").mkdir(exist_ok=True)
                _ = (workspace / "capture" / "result.txt").write_text("result")
                return 0, "", ""
            return super().sandbox(workspace, argv)

    class Viewer(Judge):
        def view(self, prompt: str, attachments: Mapping[str, bytes], *, holdout: bool = False,
                 schema: dict[str, object] | None = None) -> dict[str, object]:
            assert attachments == {"result.txt": b"result"}
            return self.invoke(prompt, holdout=holdout, schema=schema)

    rules = contract()
    rules = replace(rules, kinds={"journey": replace(rules.grader("journey"), capture=("capture",))})
    case, candidate = journey_case(tmp_path, rules)
    judge = Viewer([{"reply": "yes", "done": True}, LEVEL_3])
    with evaluate.record_evidence(lambda _payload, _transcript, _steps: pytest.fail("capture is not text-only")):
        result = evaluate(Capture(), judge, candidate, case, checks=CheckMemo())
    assert result["score"] == 2 / 3
    assert result["capture_files"] == ["result.txt"]
