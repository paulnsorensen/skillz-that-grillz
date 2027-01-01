"""`--record-evidence` saves one private, bound record per development trial and nothing about holdout.

It records a full baseline and a named-case check, because both measure the unchanged seed.
"""
from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import replace
from functools import partial
from pathlib import Path
from typing import cast

import pytest
from test_contract import set_contract
from test_graders import JOURNEY_GATE
from test_journey import Judge, contract, journey_case
from test_journey_evidence import Task
from test_journey_kinds import RUBRIC_B, journey_kind, journeys
from test_journey_progress import CHECKS, journey_expected
from test_run_search import MODEL, Provider, Search

from skillz_experiments._candidate import Candidate
from skillz_experiments._cases import Case, digest, mapping
from skillz_experiments._intake import DRAFT_NAME, load_draft, split_cases
from skillz_experiments._records import DEVELOPMENT, read, write
from skillz_experiments.evaluation import CheckMemo, evaluate
from claude_run import run
from skillz_experiments.run import Stop
from skillz_experiments.run._observations import recording

SEED = 20261006


def _scene(tmp_path: Path, make_target: Callable[..., Path],
           monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path, list[dict[str, object]], Search]:
    """Draft six journey families. Judge each trial offline, with one delivered decision in its tool trace."""
    target, out = make_target(tmp_path), tmp_path / "run"
    set_contract(target, kinds={"journey": journey_kind(JOURNEY_GATE, RUBRIC_B)})
    out.mkdir(mode=0o700)
    cases = [item | {"max_turns": 2, "expected": journey_expected()} for item in journeys("journey", "j", families=6)]
    write(out / DRAFT_NAME, cases)
    state = Search(target)
    original = Provider.evaluate
    preflight = Provider.preflight
    decision = {"decision_id": "review-1", "receiver_skill": "cook", "selected_ids": ["a"], "excluded_ids": ["b"]}
    monkeypatch.setattr("test_journey.REQUEST", json.dumps(decision))

    def environment(provider: Provider, recorded: dict[str, object] | None = None) -> dict[str, object]:
        return preflight(provider, recorded) | {"environment_hash": digest("offline")}

    def judged(provider: Provider, candidate: Candidate, case: Case, *, holdout: bool = False,
               checks: object = None) -> dict[str, object]:
        row = original(provider, candidate, case, holdout=holdout, checks=checks)
        grades = {name: {"level": 3, "reason": "observed"} for name in CHECKS}
        judge = Judge([{"reply": "ok", "done": True}, {"criteria": grades}])
        steps: list[dict[str, object]] = [{"turn": 1, "tool": "Skill", "input": {"skill": "cook", "args": json.dumps(decision)},
                  "output": "ok", "error": False}]
        return row | evaluate(Task(), judge, candidate, case, checks=CheckMemo(), steps=lambda _: steps, holdout=holdout)

    monkeypatch.setattr(Provider, "preflight", environment)
    monkeypatch.setattr(Provider, "evaluate", judged)
    return target, out, cases, state


@pytest.mark.usefixtures("host_login")
def test_each_development_trial_gets_one_private_record_and_a_rerun_adds_none(
        tmp_path: Path, make_target: Callable[..., Path], approvals: Callable[..., tuple[str, int]],
        monkeypatch: pytest.MonkeyPatch) -> None:
    target, out, cases, state = _scene(tmp_path, make_target, monkeypatch)
    approved, calls = approvals(target, out)
    saved: list[dict[str, bytes]] = []
    for _ in range(2):
        _ = run(target, out, MODEL, live=True, approve_cases=approved, approve_budget=calls,
                factory=state.factory, record_evidence=True)
        saved.append({path.name: path.read_bytes() for path in out.glob("observation-*.json")})
    index = mapping(read(out / DEVELOPMENT))
    rows = mapping(index["cases"])
    assert saved[0] == saved[1] and len(saved[0]) == 2 * len(rows) < 2 * len(cases)
    assert "ASSISTANT_SENTINEL" not in json.dumps(index)
    counted = [row["case_id"] for row in cast(list[dict[str, object]], read(out / "run.json")["outcomes"])
               if row["split"] != "holdout" and row.get("decision_counts") == {"pass": 1}]
    assert sorted(cast(list[str], counted)) == sorted([*rows] * 2)
    for name, row in rows.items():
        for repeat, key in enumerate(cast(list[str], mapping(row)["observations"])):
            path = out / f"observation-{key}.json"
            entry = mapping(read(path))
            assert path.stat().st_mode & 0o777 == 0o600 and digest(entry) == key
            assert (entry["case_id"], entry["repeat"], entry["key"]) == (name, repeat, mapping(row)["key"])
            assert entry["identity"] == index["identity"]
            evidence = mapping(entry["evidence"])
            assert "ASSISTANT_SENTINEL" in str(evidence["prompt"])
            assert evidence["score"] == 2 / 3 and evidence["levels"] == dict.fromkeys(CHECKS, 3)
            assert [mapping(item)["status"] for item in cast(list[object], entry["decisions"])] == ["pass"]


@pytest.mark.usefixtures("host_login")
def test_a_named_case_check_gets_one_private_record_for_each_trial_and_a_rerun_adds_none(
        tmp_path: Path, make_target: Callable[..., Path], monkeypatch: pytest.MonkeyPatch) -> None:
    target, out, _, state = _scene(tmp_path, make_target, monkeypatch)
    split = split_cases(load_draft(out / DRAFT_NAME, {"journey"}, False), SEED, None, ("journey",))
    named = next(case.identifier for case in split if case.split == "train")
    repeats = 3
    check = partial(run, target, out, MODEL, factory=state.factory, case_ids=[named], repeats=repeats, seed=SEED,
                    record_evidence=True)
    with pytest.raises(Stop) as preview:
        _ = check()
    assert preview.value.code == "cases-unapproved"
    approved = cast(str, preview.value.data["case_hash"])
    calls = cast(dict[str, int], preview.value.data["estimate"])["calls"]
    saved: list[dict[str, bytes]] = []
    reports: list[dict[str, object]] = []
    for _ in range(2):
        reports.append(check(live=True, approve_cases=approved, approve_budget=calls))
        saved.append({path.name: path.read_bytes() for path in out.glob("observation-*.json")})
    assert reports[0] == reports[1] and reports[0]["selected_cases"] == [named]
    outcomes = cast(list[dict[str, object]], read(out / "run.json")["outcomes"])
    assert saved[0] == saved[1] and sorted(saved[0]) == sorted(f"observation-{row.get('observation')}.json" for row in outcomes)
    entries = {name: mapping(read(out / name)) for name in saved[0]}
    assert sorted(cast(int, entry["repeat"]) for entry in entries.values()) == list(range(repeats))
    for name, entry in entries.items():
        assert (out / name).stat().st_mode & 0o777 == 0o600 and name == f"observation-{digest(entry)}.json"
        assert (entry["case_id"], entry["split"]) == (named, "train")
        prompt = str(mapping(entry["evidence"])["prompt"])
        assert "ASSISTANT_SENTINEL" in prompt and '"tool": "Skill"' in prompt
        assert [mapping(item)["status"] for item in cast(list[object], entry["decisions"])] == ["pass"]


def test_redaction_keeps_the_grades_and_never_preserves_the_prompt(tmp_path: Path) -> None:
    case, candidate = journey_case(tmp_path, contract())
    case = replace(case, request="see https://example.invalid for details", expected=journey_expected())
    record: dict[str, object] = {"engine_hash": "engine", "environment_hash": "environment", "run_id": "pilot",
                                 "seed_hash": "seed", "contract_hash": "contract", "plan_mode": "baseline"}
    grades = {name: {"level": 4, "reason": "observed"} for name in CHECKS}

    def measure(directory: Path, enabled: bool = True) -> dict[str, object]:
        judge = Judge([{"reply": "yes", "done": True}, {"criteria": grades}])
        with recording(directory, record, case, 0, enabled) as attachment:
            outcome = evaluate(Task(), judge, candidate, case, checks=CheckMemo())
        assert outcome["score"] == 1.0
        assert "example.invalid" in judge.prompts[-1]
        return attachment

    assert measure(tmp_path, False) == {}
    assert measure(tmp_path / "missing") == {"observation": None}
    key = str(measure(tmp_path)["observation"])
    entry = mapping(read(tmp_path / f"observation-{key}.json"))
    evidence = mapping(entry["evidence"])
    assert set(evidence) == {"schema_hash", "score", "levels", "digest"}
    assert evidence["levels"] == dict.fromkeys(CHECKS, 4)
    assert "example.invalid" not in json.dumps(entry) and "ASSISTANT_SENTINEL" not in json.dumps(entry)
