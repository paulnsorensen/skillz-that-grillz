"""One offline measurement, immutable input and grade replay through the public test command."""
from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import cast

import pytest
from test_contract import set_contract
from test_development_check import check_draft
from test_graders import JOURNEY_GATE
from test_journey import Judge, contract, journey_case
from test_journey_evidence import Task
from test_journey_kinds import RUBRIC_B, journey_kind, journeys
from test_journey_progress import CHECKS, journey_expected
from test_run_search import MODEL, Provider, Search

from skillz_experiments._candidate import Candidate
from skillz_experiments._cases import Case, digest, mapping
from skillz_experiments._intake import DRAFT_NAME
from skillz_experiments._records import DEVELOPMENT, read, write
from skillz_experiments.evaluation import CheckMemo, evaluate
from skillz_experiments.proof._regrade import observation_keys, regrade
from skillz_experiments.run import run
from skillz_experiments.run._observations import recording, recording_identity


@pytest.mark.usefixtures("host_login")
def test_regrade_one_recorded_trial_without_opening_holdout_or_repeating_the_provider(
        tmp_path: Path, make_target: Callable[..., Path], approvals: Callable[..., tuple[str, int]],
        monkeypatch: pytest.MonkeyPatch) -> None:
    target, out = make_target(tmp_path), tmp_path / "run"
    set_contract(target, kinds={"journey": journey_kind(JOURNEY_GATE, RUBRIC_B)})
    out.mkdir(mode=0o700)
    draft = out / DRAFT_NAME
    cases = [item | {"max_turns": 2, "expected": journey_expected()} for item in journeys("journey", "j", families=6)]
    write(draft, cases)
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
    approved, calls = approvals(target, out)
    for _ in range(2):
        _ = run(target, out, MODEL, live=True, approve_cases=approved, approve_budget=calls,
                factory=state.factory, record_evidence=True)
    index = mapping(read(out / DEVELOPMENT))
    rows = mapping(index["cases"])
    assert len(list(out.glob("observation-*.json"))) == 2 * len(rows) < 2 * len(cases)
    name = next(iter(rows))
    key = cast(list[str], mapping(rows[name])["observations"])[0]
    path = out / f"observation-{key}.json"
    assert path.stat().st_mode & 0o777 == 0o600
    entry = mapping(read(path))
    assert digest(entry) == key and entry["repeat"] == 0 and entry["case_id"] == name
    assert "ASSISTANT_SENTINEL" not in json.dumps(index)
    saved = path.read_bytes()
    (out / "report.json").unlink()
    (out / "run.json").unlink()
    request = tmp_path / "grade.json"
    args = ("--baseline", str(out), "--case", name, "--regrade", str(request))
    for data, expected in [({"observation": key}, 2 / 3),
                           ({"observation": key, "levels": dict.fromkeys(CHECKS, 4)}, 1.0)]:
        write(request, data)
        result = check_draft(target, draft, *args)
        assert result["live_calls"] == 0 and "ASSISTANT_SENTINEL" not in json.dumps(result)
        history = mapping(mapping(mapping(result["cases"])[name])["baseline"])
        replay = mapping(history["regrade"])
        assert replay["new_trials"] == 0 and replay["strict_score"] == expected
        assert replay["evidence"] == "judge-input"
        assert replay["original_score"] == 2 / 3 and replay["required_progress"] == expected
        assert replay["conformance"] == ("pass" if expected == 1 else "fail")
        assert replay["decision_counts"] == {"pass": 1}
    assert path.read_bytes() == saved and read(out / DEVELOPMENT) == index
    for bad in ({"observation": "../run"}, {"observation": key, "levels": {"handoff": 4}},
                {"observation": key, "levels": dict.fromkeys(CHECKS, True)}):
        write(request, bad)
        assert "error" in check_draft(target, draft, *args, code=1)
    write(request, {"observation": key})
    assert "error" in check_draft(target, draft, *args, "--check-proofs", code=1)
    write(path, entry | {"repeat": 1})
    assert "differs" in str(check_draft(target, draft, *args, code=1)["error"])
    write(draft, [item | {"brief": "different"} for item in cases])
    assert "case-changed" in str(check_draft(target, draft, *args, code=1)["error"])


@pytest.mark.parametrize("observations", [None, ["a" * 64], ["../other", None], ["a" * 64, "a" * 64]])
def test_invalid_observation_index_is_not_an_authority(observations: object) -> None:
    with pytest.raises(ValueError, match="observation"):
        _ = observation_keys({"observations": observations})


def test_redaction_keeps_arithmetic_and_never_preserves_the_prompt(tmp_path: Path) -> None:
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
    assert "example.invalid" not in json.dumps(entry) and "ASSISTANT_SENTINEL" not in json.dumps(entry)
    request = tmp_path / "input.json"
    index = record | {"identity": recording_identity(record)}

    def replay(item: dict[str, object], source: dict[str, object] = index) -> dict[str, object]:
        identity = digest(item)
        write(tmp_path / f"observation-{identity}.json", item)
        write(request, {"observation": identity})
        row: dict[str, object] = {"observations": [identity, None], "scores": [1, 1]}
        return regrade(tmp_path, source, row, case, request)

    assert replay(entry)["evidence"] == "grades-only"
    assert replay(entry | {"decisions": [{"status": "fail"}]})["conformance"] == "fail"
    assert replay(entry | {"decisions": [{"status": "unknown"}]})["conformance"] == "unknown"
    for change in ({"schema_hash": "wrong"}, {"digest": "wrong"}, {"score": 0.5}):
        with pytest.raises(ValueError, match="schema|digest|score"):
            _ = replay(entry | {"evidence": evidence | change})
    with pytest.raises(ValueError, match="identity"):
        _ = replay(entry, index | {"identity": dict[str, object]()})
    for invalid in (None, [{"status": "forged"}]):
        with pytest.raises(ValueError, match="decision"):
            _ = replay(entry | {"decisions": invalid})
    with pytest.raises(ValueError, match="development journey"):
        _ = regrade(tmp_path, index, {}, replace(case, split="holdout"), request)
