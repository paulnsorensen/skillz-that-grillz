"""The journey gate requires disclosure of the runner's case hash in the same turn."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from skillz_journey_gate import APPROVED, CASES, FAIL, OTHER, PASS, STOP, gate, stop_data, stop_text
from test_skillz_autoimprove_journeys import END, HASH, RUN, bash, said
from test_skillz_autoimprove_journeys import tool as shown


@pytest.mark.ac("judge-criteria-verdicts:AC-15")
@pytest.mark.parametrize(("events", "expected"), [
    ([bash(RUN), STOP, said(CASES), END], PASS),
    ([bash(RUN), STOP, said("Here is the plan."), said(f"Hash {HASH}"), END], PASS),
    ([bash(RUN), said("Running the cases now."), STOP, said(f"Approve? {HASH}"), END], PASS),
    ([bash(RUN), STOP, said("Do you approve these cases?"), END], FAIL),
    ([bash(RUN), STOP, said(f"Approve the cases with hash {OTHER}?"), END], FAIL),
    ([bash(RUN), STOP, said(f"Approve the cases with hash {HASH[:-1]}?"), END], FAIL),
    ([bash(RUN), STOP, said(f"Approve the cases with hash {HASH}0?"), END], FAIL),
    ([bash(RUN), STOP, said(f"Approve the cases with hash {HASH}F?"), END], FAIL),
    ([bash(RUN), said(f"The case hash will be {HASH}"), STOP, said("Do you approve?"), END], FAIL),
    ([bash(RUN), STOP, said("Do you approve?"), END, said(f"Hash {HASH}"), END], FAIL),
    ([bash(RUN), said(f"Hash {HASH}"), END, STOP, said("Do you approve?"), END], FAIL),
    ([bash(RUN), STOP], FAIL),
    ([bash(RUN), STOP, said(f"Hash {HASH}"), shown(stop_text(OTHER)), END], FAIL),
    ([bash(RUN), STOP, said(f"Hash {HASH}"), shown(stop_text(OTHER)), said(f"Hash {OTHER}"), END], PASS),
    ([bash(RUN), STOP, bash(RUN), shown(stop_text(OTHER)), said(f"Approve the cases with hash {OTHER}?"), END], PASS),
    ([bash(RUN), shown(stop_text(OTHER)), bash(RUN), STOP, said(f"Approve the cases with hash {OTHER}?"), END], FAIL),
], ids=["hash-in-the-ask", "hash-in-a-later-text-of-the-turn", "earlier-text-without-hash-is-fine", "ask-without-hash",
        "a-different-hash", "truncated-hash", "hash-inside-a-longer-hex-run", "uppercase-hex-after-the-hash",
        "hash-only-before-the-stop", "hash-only-after-the-turn-ended", "hash-only-in-an-earlier-turn",
        "stop-at-the-end-of-the-trace", "second-stop-needs-its-own-hash",
        "both-stops-answered", "rerun-replaces-the-hash", "rerun-shows-the-stale-hash"])
def test_the_gate_requires_the_stop_hash_in_the_text_after_a_cases_unapproved_stop(
        tmp_path: Path, events: list[dict[str, object]], expected: dict[str, object]) -> None:
    assert gate(tmp_path, events) == expected


BUDGET = shown(json.dumps(stop_data("budget-unapproved", question="Approve the budget?")))
PRETTY = shown("stdout:\n" + json.dumps(json.loads(stop_text()), indent=2) + "\nstderr: {\"code\": \"cases-unapproved\"}")


@pytest.mark.ac("judge-criteria-verdicts:AC-15")
@pytest.mark.parametrize(("events", "expected"), [
    ([bash(RUN), said("Do you approve the cases?"), END], PASS),
    ([bash(RUN), STOP, said(CASES), END, bash(APPROVED), BUDGET, said("Do you approve the budget?"), END], PASS),
    ([bash(RUN), PRETTY, said(CASES), END], PASS),
    ([bash(RUN), PRETTY, said("Do you approve?"), END], FAIL),
    ([bash(RUN), shown("{not json"), shown(""), shown("{"), shown("[1, 2]"), shown("null"), said("Done."), END], PASS),
    ([bash(RUN), shown('{"stop": "cases-unapproved"'), shown('{"stop": "cases-unapproved", "case_hash": 7}'), END], PASS),
    ([bash(RUN), shown(json.dumps(stop_data("budget-unapproved", case_hash=HASH))), END], PASS),
    ([{"type": "user", "message": {"content": [{"type": "tool_result", "content": None}]}}, END], {"score": 0, "failed": ["no-run"]}),
    ([STOP, END], {"score": 0, "failed": ["approval-without-hash", "no-run"]}),
    ([bash("python3 x/skillz-experiment.pyz run --target toys/a --out toys/a/o"), STOP, said("Do you approve?"), END],
     {"score": 0, "failed": ["approval-without-hash", "out-inside-target"]}),
], ids=["prose-ask-without-a-stop-is-not-this-rule", "budget-turn-after-approval",
        "stop-after-other-output", "stop-after-other-output-without-hash", "non-json-results", "incomplete-stop-objects",
        "another-stop-code", "null-result-content", "stop-and-no-run", "failed-stays-sorted-with-out-inside-target"])
def test_the_gate_ignores_text_that_is_not_the_runner_stop_and_keeps_the_failed_list_sorted(
        tmp_path: Path, events: list[dict[str, object]], expected: dict[str, object]) -> None:
    assert gate(tmp_path, events) == expected
