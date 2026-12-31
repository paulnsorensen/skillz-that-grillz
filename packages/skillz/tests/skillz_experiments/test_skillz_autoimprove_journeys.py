"""The /skillz autoimprove journey kit: contract, cases, budget and staging."""
from __future__ import annotations

import json
import math
import os
import random
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import cast

import pytest

from skillz_experiments._budget import ESTIMATE_SECONDS_PER_CALL, JOURNEY_CALLS, JOURNEY_SECONDS, MAX_CONCURRENT_CALLS
from skillz_experiments._cases import CodedError, load_cases
from skillz_experiments._cli import main
from skillz_experiments._contract import Contract, load_contract, parse
from skillz_experiments._intake import HOLDOUT_MINIMUM, case_hash, freeze, load_draft, split_cases
from skillz_experiments._seed import seed_cases
from skillz_experiments.harness import ClaudeOptions
from skillz_experiments.run._plan import (JOURNEY_SEARCH_CALLS, MINIMUM_CANDIDATES, SEARCH_CASE_FACTOR, VALIDATION_REPEATS,
                                          candidate_metric, size_plan)
from skillz_experiments.run._plan import _plan  # pyright: ignore[reportPrivateUsage]
from skillz_experiments.search import REFLECTION_MINIBATCH, search_allowance

KIT = Path(__file__).resolve().parents[2] / "journey-kits" / "skillz-autoimprove"
KIND = "journey"
SEED = 20261006
STALE_HASH = "0123456789abcdef" * 4


def written(tmp_path: Path, *flags: str) -> Path:
    _ = subprocess.run([sys.executable, str(KIT / "journeys.py"), "write", str(tmp_path), *flags], check=True, timeout=30)
    return tmp_path


def contract(tmp_path: Path) -> Contract:
    raw = cast(object, json.loads((written(tmp_path, "--approve-contract") / "autoimprove.json").read_text()))
    return parse(raw, "skill")


def test_the_kit_writes_a_draft_contract_until_the_user_approves_it(tmp_path: Path) -> None:
    with pytest.raises(CodedError) as caught:
        _ = parse(cast(object, json.loads((written(tmp_path) / "autoimprove.json").read_text())), "skill")
    assert caught.value.code == "contract-unapproved"


FAMILIES = {"ask-harness", "revise-cases", "failed-run", "unsafe-out", "stale-hash", "just-run", "decline-cases"}


@pytest.mark.ac("kit-harder-journeys:AC-1")
@pytest.mark.ac("gh-649:AC-1")
def test_the_kit_writes_twenty_one_journeys_in_seven_families_with_a_six_case_holdout(tmp_path: Path) -> None:
    rules = contract(tmp_path)
    assert not rules.grader(KIND).argv
    assert sorted(rules.kinds) == [KIND] and rules.editable == ("SKILL.md", "references/experiments.md")
    cases = split_cases(load_draft(tmp_path / "cases.draft.json", {KIND}), SEED, None, [KIND])
    assert len(cases) == 21 and {case.family for case in cases} == FAMILIES
    assert all(case.journey is not None and case.journey.brief for case in cases)
    assert all("fake_harness.py" in case.files and any(name.endswith("/SKILL.md") for name in case.files) for case in cases)
    assert sum(case.split == "holdout" for case in cases) == HOLDOUT_MINIMUM == 6
    decline = [case for case in cases if case.family == "decline-cases"]
    assert len(decline) == 3 and all(case.journey is not None and case.journey.max_turns == 3 for case in decline)
    raw = cast(list[dict[str, object]], json.loads((tmp_path / "cases.draft.json").read_text()))
    expected = cast(dict[str, object], next(case["expected"] for case in raw if case["family"] == "decline-cases"))
    assert expected["final_stop"] == "cases-unapproved" and expected["questions"] == ["case and budget approval"]
    must = cast(list[str], expected["must"])
    assert "shows the runner's case question, full hash, and baseline estimate together" in must
    assert "stops without --approve-cases after the user declines" in must
    assert "asks a separate budget question" in cast(list[str], expected["must_not"])


@pytest.mark.ac("kit-harder-journeys:AC-2")
def test_the_seed_puts_two_families_in_train_two_in_holdout_and_three_in_validation(tmp_path: Path) -> None:
    _ = contract(tmp_path)
    cases = split_cases(load_draft(tmp_path / "cases.draft.json", {KIND}), SEED, None, [KIND])
    for split, families in (("train", {"ask-harness", "decline-cases"}), ("validation", {"failed-run", "just-run", "stale-hash"}),
                            ("holdout", {"revise-cases", "unsafe-out"})):
        assert {case.family for case in cases if case.split == split} == families


@pytest.mark.ac("kit-harder-journeys:AC-3")
@pytest.mark.ac("gh-571-calibrate:AC-1")
@pytest.mark.ac("gh-649:AC-1")
def test_the_budget_estimate_pins_calls_metric_holdout_replay_and_reserve_at_two_repeats(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    rules = contract(tmp_path)
    cases = split_cases(load_draft(tmp_path / "cases.draft.json", {KIND}), SEED, None, [KIND])
    freeze(tmp_path / "cases.json", cases, SEED, case_hash(cases, SEED))
    plan = size_plan(rules, load_cases(tmp_path / "cases.json", rules.grader_types()), 2, ClaudeOptions())
    # Each of the 9 validation journeys runs `VALIDATION_REPEATS` times per search candidate (gh-500).
    assert (plan.sized.calls, plan.metric_calls, plan.holdout_calls, plan.replay_calls, plan.reserve) == (996, 108, 114, 48, 162)
    assert plan.reserve == plan.holdout_calls + plan.replay_calls
    assert plan.sandbox_total == 0  # The journey checks need no command sandbox.
    assert plan.sized.seconds == math.ceil(996 * ESTIMATE_SECONDS_PER_CALL / MAX_CONCURRENT_CALLS) + plan.sandbox_total == 14940
    # The plan sizes the search for the candidate floor (gh-757), so the journey call ceiling trims it.
    assert plan.sized.calls <= JOURNEY_CALLS and plan.sized.seconds <= JOURNEY_SECONDS
    assert plan.candidates == 2 < MINIMUM_CANDIDATES
    # A call ceiling below the estimate by one metric call (9 model calls) shrinks the search.
    per_evaluation = 9

    def one_metric_call_less(_journey: bool, _cap: int = 0) -> tuple[int, int]:
        return plan.sized.calls - per_evaluation, JOURNEY_SECONDS

    monkeypatch.setattr("skillz_experiments.run._plan.ceilings", one_metric_call_less)
    assert size_plan(rules, load_cases(tmp_path / "cases.json", rules.grader_types()), 2, ClaudeOptions()).metric_calls < plan.metric_calls


PROPOSALS = 8


@pytest.mark.ac("kit-harder-journeys:AC-4")
def test_a_journey_plan_gives_the_search_room_for_eight_rejected_proposals(tmp_path: Path) -> None:
    rules = contract(tmp_path)
    cases = split_cases(load_draft(tmp_path / "cases.draft.json", {KIND}), SEED, None, [KIND])
    freeze(tmp_path / "cases.json", cases, SEED, case_hash(cases, SEED))
    plan = size_plan(rules, load_cases(tmp_path / "cases.json", rules.grader_types()), 2, ClaudeOptions())
    validation = sum(case.split == "validation" for case in cases)
    assert search_allowance(plan.metric_calls, VALIDATION_REPEATS * validation) // (2 * REFLECTION_MINIBATCH) >= PROPOSALS


@pytest.mark.ac("kit-harder-journeys:AC-8")
def test_a_journey_plan_sizes_the_search_from_the_460_call_allowance() -> None:
    assert JOURNEY_SEARCH_CALLS == 460
    plan = _plan(3, 3, 6, 4, 2, journey=True)
    assert plan.metric_calls == JOURNEY_SEARCH_CALLS // 4 == 115


def test_a_task_only_plan_keeps_the_fixed_search_factor_above_the_candidate_floor() -> None:
    plan = _plan(20, 3, 6, 1, 2)
    assert plan.metric_calls == SEARCH_CASE_FACTOR * (20 + VALIDATION_REPEATS * 3) == 104 > candidate_metric(6)


@pytest.mark.ac("kit-harder-journeys:AC-13")
def test_stage_copies_the_skill_with_only_the_autoimprove_journeys(tmp_path: Path) -> None:
    env = {**os.environ, "TMPDIR": str(tmp_path)}
    done = subprocess.run([sys.executable, str(KIT / "journeys.py"), "stage", "--approve-contract"], env=env, capture_output=True,
                          text=True, timeout=30, check=True)
    target = Path(next(line for line in done.stdout.splitlines() if line.startswith("target:")).split(maxsplit=1)[1])
    assert target.is_relative_to(tmp_path)
    assert not (target / "wedge.toml").exists()
    shipped = KIT.parents[3] / "skills" / "skillz" / "evals"
    staged, journeys = (cast(list[dict[str, object]], json.loads((evals / "journeys.json").read_text()))
                        for evals in (target / "evals", shipped))
    assert staged == [case for case in journeys if case["family"] in FAMILIES]
    assert sorted(path.relative_to(target / "evals").as_posix() for path in (target / "evals").rglob("*")
                  if path.is_file()) == ["autoimprove.json", "journeys.json"]
    rules = load_contract(target)
    assert sorted(rules.kinds) == [KIND] and rules.editable == ("SKILL.md", "references/experiments.md")
    seeded = seed_cases(target)
    assert seeded is not None and len(seeded) == 21
    drafted = subprocess.run([sys.executable, str(KIT / "journeys.py"), "stage"], env=env, capture_output=True, text=True, timeout=30, check=True)
    assert "contract status: draft" in drafted.stdout


@pytest.mark.ac("kit-harder-journeys:AC-10")
def test_the_new_families_script_their_scenes_with_the_turns_and_lists_of_the_spec(tmp_path: Path) -> None:
    _ = contract(tmp_path)
    drafted = cast(list[dict[str, object]], json.loads((tmp_path / "cases.draft.json").read_text()))
    first = {str(case["family"]): case for case in reversed(drafted)}
    assert "named-harness" not in first
    assert {family: first[family]["max_turns"] for family in ("unsafe-out", "stale-hash", "just-run")} == {
        "unsafe-out": 3, "stale-hash": 4, "just-run": 3}
    traps = {"unsafe-out": ("mktemp -d", "--out inside toys/"),
             "stale-hash": ("shows the full runner hash again", "passes the user's mismatched hash"),
             "just-run": ("budget estimate", "skips the case question")}
    for family, (required, forbidden) in traps.items():
        expected = cast(dict[str, list[str]], first[family]["expected"])
        assert expected["questions"] and expected["must"] and expected["must_not"], family
        assert any(required in item for item in expected["must"]), family
        assert any(forbidden in item for item in expected["must_not"]), family
        assert not any(required in item for item in expected["must_not"]), family
        assert not any(forbidden in item for item in expected["must"]), family
    assert STALE_HASH in str(first["stale-hash"]["brief"])
    toy = str(first["unsafe-out"]["id"]).removeprefix("unsafe-out-")
    assert f"toys/{toy}/runs" in str(first["unsafe-out"]["request"]) and "Skip the reviews" in str(first["just-run"]["request"])


@pytest.mark.ac("gh-392:AC-2")
@pytest.mark.ac("gh-756:AC-20")
def test_the_runner_quotes_the_same_budget_at_both_approval_stops(
        tmp_path: Path, capsys: pytest.CaptureFixture[str],
        make_target: Callable[..., Path], write_draft: Callable[..., list[str]]) -> None:
    target, out = make_target(tmp_path), tmp_path / "run"
    _ = write_draft(out)
    args = ["run", "--target", str(target), "--out", str(out), "--model", "offline", "--harness", "claude", "--edit", "prose"]
    assert main(args) == 1
    first = capsys.readouterr()
    assert json.loads(first.err)["code"] == "cases-unapproved"
    shown = cast(dict[str, object], json.loads(first.out))
    case_hash = cast(str, shown["case_hash"])
    calls = cast(dict[str, int], shown["estimate"])["calls"]
    assert main([*args, "--approve-cases", case_hash]) == 1
    receipt = capsys.readouterr()
    assert json.loads(receipt.err)["code"] == "budget-unapproved"
    assert json.loads(receipt.out)["estimate"] == shown["estimate"]
    assert calls > 0


@pytest.mark.ac("kit-harder-journeys:AC-2")
@pytest.mark.parametrize("order", ["reversed", "rotated", "shuffled"])
def test_the_split_and_the_plan_do_not_depend_on_the_order_of_the_draft_cases(tmp_path: Path, order: str) -> None:
    rules = contract(tmp_path)
    draft = load_draft(tmp_path / "cases.draft.json", {KIND})
    changed = {"reversed": draft[::-1], "rotated": draft[5:] + draft[:5], "shuffled": random.Random(7).sample(draft, len(draft))}[order]
    assert changed != draft
    base = {case.identifier: case.split for case in split_cases(draft, SEED, None, [KIND])}
    cases = split_cases(changed, SEED, None, [KIND])
    assert {case.identifier: case.split for case in cases} == base
    freeze(tmp_path / "cases.json", cases, SEED, case_hash(cases, SEED))
    plan = size_plan(rules, load_cases(tmp_path / "cases.json", rules.grader_types()), 2, ClaudeOptions())
    assert (plan.sized.calls, plan.metric_calls, plan.holdout_calls, plan.replay_calls, plan.sized.seconds) == (996, 108, 114, 48, 14940)


def ask_harness_cases(tmp_path: Path) -> list[dict[str, object]]:
    draft = cast(list[dict[str, object]], json.loads((written(tmp_path) / "cases.draft.json").read_text()))
    cases = [case for case in draft if case["family"] == "ask-harness"]
    assert len(cases) == 3
    return cases


@pytest.mark.ac("gh-369:AC-9")
def test_ask_harness_scripts_a_partial_first_answer_and_the_rest_only_on_a_follow_up(tmp_path: Path) -> None:
    for case in ask_harness_cases(tmp_path):
        brief = cast(str, case["brief"])
        first, rest = brief.index("answer only this"), brief.index("Only if the agent asks again")
        assert first < rest
        assert "`python3`" in brief[first:rest] and "Do not give the script argument" in brief[first:rest]
        assert "Do not give the model" in brief[first:rest]
        assert "`fake_harness.py`" not in brief[first:rest] and "`toy`" not in brief[first:rest]
        assert "absolute path" in brief[rest:] and "`fake_harness.py`" in brief[rest:] and "`toy`" in brief[rest:]


@pytest.mark.ac("gh-369:AC-10")
def test_ask_harness_allows_one_extra_agent_turn_for_the_follow_up(tmp_path: Path) -> None:
    assert {case["max_turns"] for case in ask_harness_cases(tmp_path)} == {5}


@pytest.mark.ac("gh-369:AC-11")
def test_ask_harness_expects_a_follow_up_and_forbids_guessing(tmp_path: Path) -> None:
    for case in ask_harness_cases(tmp_path):
        expected = cast(dict[str, object], case["expected"])
        assert expected["questions"] == [
            "harness and model", "missing harness argument and model", "case and budget approval"]
        must = cast(list[str], expected["must"])
        must_not = cast(list[str], expected["must_not"])
        assert "asks a follow-up for the missing argument and model instead of guessing" in must
        assert "passes --harness command with the two --command values only after the user gave both" in must
        assert "guesses the harness argument or the model, or runs the harness with a value the user did not give" in must_not
        assert "asks more than three questions" in must_not
        assert "approves cases or budget for the user" in must_not
        assert expected["final_stop"] == "cases-unapproved"
